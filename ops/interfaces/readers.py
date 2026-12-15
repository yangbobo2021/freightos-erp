# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Wire the opt-in readers to their workflows at the HTTP boundary."""

from django.conf import settings
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import FINANCE, Scoped, check_version, record_event, require, revise, scoped
from ..application.review import finish
from ..notices import podai, proofs
from ..notices.views import Notices as NoticeRecords
from ..notices.views import open_notice
from ..payables import reader, service
from ..payables.models import SupplierPacket
from ..payables.views import describe, packets
from ..reading import receipts, supplier


class Notices(NoticeRecords):
    @action(
        detail=True,
        methods=["post"],
        url_path="read-pod",
        readonly_post=True,
        throttle_classes=[ScopedRateThrottle],
    )
    def read_pod(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        proofs.ensure(request, item)
        return Response(podai.extract(self, request, item, receipts.annotate))


class PacketReader(Scoped, APIView):
    # OCR and provider calls run outside the company transaction.
    readonly_post = True
    commercial_only = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request, pk):
        require(request, FINANCE)
        p = scoped(request, SupplierPacket, pk)
        check_version(request, p)
        service.unlocked(p)
        mode = serializers.ChoiceField(choices=("vision", "local", "model")).run_validation(
            request.data.get("method")
        )
        if mode == "model" and request.data.get("share") is not True:
            raise PermissionDenied("请确认本次提供给模型的原件范围。")
        text, extraction = reader.read(p, request, mode, supplier.from_model)
        with finish(request, external=mode == "model"):
            p = scoped(request, SupplierPacket, pk)
            check_version(request, p)
            service.unlocked(p)
            revise(
                p,
                method=mode,
                scanned=text,
                extracted=extraction,
                kind="credit" if extraction.get("credit") else p.kind,
            )
            record_event(
                request,
                p,
                "extract",
                method=mode,
                model=settings.OPENAI_MODEL if mode == "model" else "",
                checksum=p.checksum,
                scan={k: v for k, v in extraction.get("scan", {}).items() if k != "positions"},
                version=p.version,
            )
            return Response(describe(packets().defer(None).get(pk=p.pk)))
