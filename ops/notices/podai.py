# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authorize one receipt review and check the original again before saving evidence."""

from django.conf import settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict, check_version, record_event
from ..application.model_calls import invocation
from ..application.review import finish
from . import intake, podmatch, podtext, review
from .models import ProofReading

ELIGIBLE = {"agrees", "located"}


def enabled(req):
    return bool(settings.OPENAI_API_KEY and req.workspace.ai_enabled)


def basis(item, row):
    return review.checksum(
        [item.workspace_id, item.pk, item.checksum, item.version, row["key"], row["lines"]]
    )


def merge(row, reading):
    row = dict(
        row, values=dict(row["values"]), marks=dict(row["marks"]), issues=list(row["issues"])
    )
    if any(c["status"] == "different" for c in reading.checks.values()):
        row["issues"].append("model_conflict")
    if not any(c["status"] in ELIGIBLE for c in reading.checks.values()):
        row["issues"].append("unsupported")
    for key, check in reading.checks.items():
        if check["status"] in ELIGIBLE and key not in row["values"]:
            row["values"][key] = check["value"]
            row["marks"][key] = check["mark"]
    row["reading"] = reading.pk
    return row


def extract(view, req, item, annotate):
    if not enabled(req) or req.data.get("consent") is not True:
        raise PermissionDenied("请先在工作空间启用模型并同意本次读取。")
    intake.ensure_source(item)
    check_version(req, item)
    source = next(
        (r for r in podtext.inspect(item.sections)[0] if r["key"] == req.data.get("row")), None
    )
    if (
        set(req.data) != {"row", "consent"}
        or not source
        or source["issues"]
        or source["table"]
        or item.proofs.filter(row=source["key"]).exists()
    ):
        raise ValidationError("请从本次来件选择一份可以核对的签收记录。")
    text = "\n".join(x["quote"] for x in source["lines"])
    with invocation(req, item, "receipt", "fragment", row=source["key"]):
        checks = annotate(text, source)
    with finish(req, external=True):
        fresh = view.get_object()
        check_version(req, fresh)
        intake.ensure_source(fresh)
        if (
            fresh.state != "open"
            or fresh.mode != "pod"
            or fresh.sections != item.sections
            or fresh.checksum != item.checksum
            or fresh.proofs.filter(row=source["key"]).exists()
        ):
            raise Conflict()
        record = ProofReading.objects.create(
            workspace=req.workspace,
            notice=fresh,
            author=req.member,
            revision=fresh.version,
            row=source["key"],
            engine=settings.OPENAI_MODEL[:120],
            digest=basis(fresh, source),
            checks=checks,
        )
        record_event(
            req,
            fresh,
            "read-pod",
            reading=record.pk,
            row=record.row,
            engine=record.engine,
            digest=record.digest,
            fields={key: x["status"] for key, x in checks.items()},
        )
        candidate = merge(source, record)
        podmatch.lookup(fresh, [candidate])
        return dict(
            id=record.pk,
            engine=record.engine,
            checks=checks,
            candidate=candidate,
            version=fresh.version,
        )
