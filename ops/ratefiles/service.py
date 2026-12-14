# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Tickets bind file contents, field choices, trial, signer and current pricing context."""

import hashlib
import io

from django.core import signing
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import SALES, Scoped, positive_id, require
from ..files import TYPES, limited
from ..models import RateFile, RateSource
from ..records import Pagination
from ..tables import save_rows
from . import READERS
from .analysis import review, snapshot
from .books import digest, parse

SALT = "portfold.rate-file.preview.v1"


def basic(source):
    return dict(
        id=source.pk,
        filename=source.filename,
        created_at=source.created_at,
        count=source.count,
        batch=source.batch_id,
    )


class Inspect(Scoped, APIView):
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request):
        require(request, SALES)
        upload = request.FILES.get("file")
        if not upload:
            raise ValidationError("请选择文件。")
        tabs, header_hash = parse(request, upload.name, limited(upload), inspect=True)
        previous = (
            RateFile.objects.filter(workspace=request.workspace, header_hash=header_hash)
            .defer("original")
            .order_by("-id")
            .first()
        )
        return Response(
            dict(
                tabs=[s.inspect(len(tabs) > 1) for s in tabs],
                header_hash=header_hash,
                previous=dict(
                    **basic(previous), fields=[t["fields"] for t in previous.layout["tabs"]]
                )
                if previous
                else None,
            )
        )


def check(request, filename, blob):
    tabs, header_hash = parse(request, filename, blob)
    records, data = review(request, tabs)
    checksum = hashlib.sha256(blob).hexdigest()
    claim = [
        request.member.pk,
        request.member.role,
        request.workspace.pk,
        filename,
        checksum,
        header_hash,
        digest(data),
    ]
    return records, data, claim


def preview(request, filename, blob):
    _, data, claim = check(request, filename, blob)
    return Response(
        dict(
            **data,
            unverified_phones=[],
            sample=[dict(row=x["row"], values=x["values"]) for x in data["lines"][:15]],
            ticket=signing.dumps(claim, salt=SALT) if not data["invalid"] else "",
        )
    )


def confirm(request, filename, blob):
    ticket = request.data.get("ticket", "")
    try:
        expected = signing.loads(ticket, salt=SALT, max_age=1800)
    except signing.BadSignature as e:
        raise ValidationError("预览凭据无效或已过期，请重新预览。") from e
    rows, data, claim = check(request, filename, blob)
    if expected != claim or data["invalid"]:
        raise ValidationError("价表、列对应、试算或适用条件已变化，请重新预览。")
    checksum, header_hash = claim[4:6]
    batch, created = save_rows(request, "rates", rows, checksum)
    source = RateFile.objects.create(
        workspace=request.workspace,
        batch=batch,
        filename=filename,
        checksum=checksum,
        header_hash=header_hash,
        original=blob,
        layout=data["layout"],
        trial=data["trial"],
        count=len(created),
    )
    RateSource.objects.bulk_create(
        [
            RateSource(
                workspace=request.workspace, source=source, rate=rate, row=line["row"], details=line
            )
            for rate, line in zip(created, data["lines"], strict=True)
        ],
        batch_size=100,
    )
    return Response({"created": len(rows), "batch": batch.pk, "source": source.pk}, status=201)


def current(line):
    rate = line.rate
    return dict(
        **line.details,
        rate=rate.pk,
        number=rate.number,
        version=rate.version,
        current=snapshot(rate) if rate.version != 1 else None,
    )


class History(Scoped, APIView):
    def get(self, request, pk=None):
        require(request, READERS)
        qs = RateFile.objects.filter(workspace=request.workspace).defer("original").order_by("-id")
        if pk is None:
            pager = Pagination()
            page = pager.paginate_queryset(
                qs.only("pk", "filename", "created_at", "batch_id", "count"), request
            )
            return pager.get_paginated_response([basic(x) for x in page])
        source = get_object_or_404(qs.select_related("batch__user"), pk=positive_id(pk))
        lines = (
            source.lines.select_related("rate")
            .filter(workspace=request.workspace, rate__workspace=request.workspace)
            .order_by("row")
        )
        return Response(
            dict(
                **basic(source),
                layout=source.layout,
                trial=source.trial,
                checksum=source.checksum,
                author=source.batch.user.get_username() if source.batch.user_id else "",
                lines=[current(line) for line in lines],
            )
        )


class Original(Scoped, APIView):
    def get(self, request, pk):
        require(request, READERS)
        source = get_object_or_404(RateFile, workspace=request.workspace, pk=positive_id(pk))
        data = bytes(source.original)
        if hashlib.sha256(data).hexdigest() != source.checksum:
            raise ValidationError("运价原件与登记摘要不符，请联系管理员核查。")
        response = FileResponse(
            io.BytesIO(data),
            as_attachment=True,
            filename=source.filename,
            content_type=TYPES[".csv" if source.filename.lower().endswith(".csv") else ".xlsx"],
        )
        response["Cache-Control"] = "private, no-store"
        return response
