# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review a frozen source extract and retry every check at the actual cutover."""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal, DecimalException

from django.core import signing
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict, next_number, record_event, revise
from ..files import limited
from .models import OpeningBatch

SALT = "portfold.opening.1"


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, cls=DjangoJSONEncoder, separators=(",", ":")
        ).encode()
    ).hexdigest()


class Header(serializers.Serializer):
    system = serializers.CharField(max_length=100)
    cutoff = serializers.DateField()
    evidence = serializers.CharField(max_length=400)

    def validate_cutoff(self, day):
        if day > timezone.localdate() or day.year < 1900:
            raise ValidationError("请核对交接日期，不能晚于本机构今天。")
        return day


class Vote(serializers.Serializer):
    action = serializers.ChoiceField(choices=("approve", "reject", "withdraw"))
    comment = serializers.CharField(max_length=400)
    digest = serializers.RegexField(r"^[a-f0-9]{64}$")


@dataclass
class Preview:
    fields: dict
    issues: list
    data: bytes

    def claim(self, request):
        return [request.workspace.pk, request.member.pk, self.fields["kind"], self.fields["digest"]]

    def public(self, request):
        return dict(
            **self.fields,
            errors=self.issues,
            invalid=len(self.issues),
            ticket="" if self.issues else signing.dumps(self.claim(request), salt=SALT),
        )


def analyze(request, handler, details, name, blob, own=None):
    rows, errors, summary = handler.analyze(request, details, name, blob, own)
    fields = dict(
        kind=handler.KIND,
        **details,
        source_name=name,
        checksum=hashlib.sha256(blob).hexdigest(),
        rows=rows,
        summary=summary,
    )
    return Preview(dict(**fields, digest=digest(fields)), errors, blob)


def inspect(request, handler):
    files = request.FILES.getlist("file")
    if len(files) != 1:
        raise ValidationError("请一次选择一份交接文件。")
    form = Header(data=request.data)
    form.is_valid(raise_exception=True)
    return analyze(request, handler, form.validated_data, files[0].name, limited(files[0]))


def submit(request, handler):
    preview = inspect(request, handler)
    try:
        claim = signing.loads(
            serializers.CharField(max_length=2000).run_validation(request.data.get("ticket")),
            salt=SALT,
            max_age=1800,
        )
    except signing.BadSignature as error:
        raise ValidationError("预览凭据无效或已过期，请重新预览。") from error
    if preview.issues or claim != preview.claim(request):
        raise Conflict("交接文件、单位资料或原记录已变化，请重新预检。")
    controls = handler.control_totals(request.data.get("controls"), preview.fields["summary"])
    ws = request.workspace
    batch = OpeningBatch.objects.create(
        workspace=ws,
        number=next_number(ws, "OB" if handler.KIND == "balances" else "OS"),
        data=preview.data,
        controls=controls,
        preparer=request.member,
        **preview.fields,
    )
    handler.reserve(request, batch)
    record_event(
        request,
        batch,
        "opening_submit",
        source=batch.system,
        cutoff=batch.cutoff,
        rows=len(batch.rows),
        digest=batch.digest,
        checksum=batch.checksum,
        controls=controls,
    )
    return batch


def source(batch):
    blob = bytes(batch.data)
    if hashlib.sha256(blob).hexdigest() != batch.checksum:
        raise Conflict("原件摘要不一致，请检查交接文件。")
    return blob


def decision(request, item, expected):
    form = Vote(data=request.data)
    form.is_valid(raise_exception=True)
    action = form.validated_data["action"]
    if item.state != "pending" or form.validated_data["digest"] != expected:
        raise Conflict("这份交接申请已变更或已处理，请刷新后核对。")
    if (item.preparer.user_id == request.user.pk) != (action == "withdraw"):
        raise PermissionDenied("提交人只能撤回，复核须由另一位获授权的同事完成。")
    return dict(
        state={"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[action],
        reviewer=request.member,
        comment=form.validated_data["comment"],
        decided_at=timezone.now(),
    )


def decide(request, handler, batch):
    changes = decision(request, batch, batch.digest)
    if changes["state"] == "approved":
        details = {k: getattr(batch, k) for k in ("system", "cutoff", "evidence")}
        current = analyze(request, handler, details, batch.source_name, source(batch), batch)
        if (
            current.issues
            or current.fields["digest"] != batch.digest
            or current.fields["rows"] != batch.rows
            or current.fields["summary"] != batch.summary
        ):
            raise Conflict("复核结果已变化，请退回并重新预检。")
        handler.control_totals(batch.controls, batch.summary)
        handler.apply(request, batch)
    else:
        handler.release(request, batch)
    revise(batch, **changes)
    record_event(
        request,
        batch,
        "opening_review",
        digest=batch.digest,
        state=batch.state,
        comment=batch.comment,
    )
    return batch


def controls(raw, expected, problem):
    try:
        if isinstance(raw, str) and not raw.lstrip().startswith("{"):
            raise ValueError
        pairs = (
            json.loads(raw, object_pairs_hook=lambda x: x)
            if isinstance(raw, str)
            else list(raw.items())
        )
        provided = dict(pairs)
        if len(provided) != len(pairs) or set(provided) != set(expected):
            raise ValueError
        for name, value in provided.items():
            if (
                not isinstance(value, str)
                or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,3})?", value)
                or Decimal(value) != Decimal(expected[name])
            ):
                raise ValueError
    except (AttributeError, ValueError, TypeError, DecimalException) as exc:
        raise ValidationError(problem) from exc
    return expected
