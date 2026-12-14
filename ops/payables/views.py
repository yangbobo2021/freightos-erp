# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.conf import settings
from django.db.models import Exists, OuterRef
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import (
    FINANCE,
    Conflict,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    revise,
    scoped,
)
from ..dwell.models import PortInvoice
from ..localization import message as localized
from ..models import Role
from ..reading.commit import finish
from ..reading.intake import trace
from ..records import ReadRecords, text_input
from . import credits, distribute, envelope, extract, reader, service
from .models import SupplierCorrection, SupplierLink, SupplierPacket


def port_history(item):
    newer = PortInvoice.objects.filter(
        calculation_id=OuterRef("calculation_id"), edition__gt=OuterRef("edition")
    )
    for row in (
        item.port_reviews.select_related("calculation__assessment")
        .filter(workspace=item.workspace)
        .annotate(superseded=Exists(newer))
    ):
        case = row.calculation.assessment
        yield dict(
            id=case.pk,
            number=case.number,
            revision=row.calculation.revision,
            edition=row.edition,
            held=row.held,
            state=case.state,
            current=not row.superseded
            and case.revision == row.calculation.revision
            and row.calculation.state in ("approved", "posted"),
        )


def describe(item, detail=True):
    fields = item.extracted
    data = dict(
        id=item.pk,
        kind=item.kind,
        number=item.number,
        filename=item.filename,
        mime=item.mime,
        checksum=item.checksum,
        method=item.method,
        created_at=item.created_at,
        actor=item.actor.user.username,
        archived_reason=item.archived_reason,
        version=item.version,
        vendor=fields["vendor"],
        reference=fields["reference"],
        currency=fields["currency"],
        total=fields["total"],
        warnings=fields["warnings"],
        count=len(fields["lines"]),
        linked=item.linked,
    )
    if detail:
        data.update(
            message=envelope.describe(item),
            text=item.scanned or item.text,
            extracted=fields,
            inspections=list(port_history(item)),
            corrections=credits.history(item) if item.kind == "credit" else [],
            results=[
                dict(
                    bill=x.bill_id,
                    number=x.bill.number,
                    state=x.bill.state,
                    checked=x.checked,
                    method=x.method,
                    items=x.assignments,
                    evidence=x.evidence,
                    actor=x.actor.user.username,
                    amended=x.proposal["matching"]["amended"],
                    accepted=sum(1 for y in x.assignments if y["accepted"]),
                    created_at=x.created_at,
                )
                for x in item.results.select_related("bill", "actor__user")
            ],
        )
    return data


class PacketOutput(serializers.BaseSerializer):
    def to_representation(self, instance):
        return describe(instance, self.context["view"].action != "list")


def packets():
    return (
        SupplierPacket.objects.defer("data", "text", "scanned")
        .select_related("actor__user")
        .annotate(
            linked=Exists(
                SupplierLink.objects.filter(source=OuterRef("pk")).exclude(bill__state="cancelled")
            )
            | Exists(
                PortInvoice.objects.filter(packet_id=OuterRef("pk")).exclude(
                    calculation__assessment__state="void"
                )
            )
            | Exists(
                SupplierCorrection.objects.filter(
                    source=OuterRef("pk"), state__in=("approved", "pending")
                )
            )
        )
    )


class Packets(ReadRecords):
    commercial_only = True
    queryset = packets()
    serializer_class = PacketOutput
    search_fields = (
        "filename",
        "number",
        "extracted__vendor",
        "extracted__reference",
        "extracted__original",
    )
    write_roles = FINANCE
    throttle_classes = [ScopedRateThrottle]

    def get_throttles(self):
        self.throttle_scope = "intake" if self.action == "create" else None
        return super().get_throttles()

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        q = super().get_queryset()
        if self.detail:
            return q.defer(None)
        match self.request.query_params.get("state"):
            case "pending":
                q = q.filter(archived_reason="", linked=False)
            case "review":
                q = q.filter(
                    Exists(
                        SupplierCorrection.objects.filter(
                            source=OuterRef("pk"), state="pending"
                        ).exclude(actor=self.request.member)
                    )
                )
            case "linked":
                q = q.filter(linked=True)
            case "archived":
                q = q.exclude(archived_reason="")
        return q

    def create(self, request):
        source = envelope.receive(request)
        old = SupplierPacket.objects.filter(
            workspace=request.workspace, checksum=source["checksum"]
        ).first()
        if old:
            raise Conflict(
                {"detail": localized("该原件已经收录 · {0}", old.number), "existing": old.id}
            )
        p = SupplierPacket(
            workspace=request.workspace,
            actor=request.member,
            number=next_number(request.workspace, "APD"),
            kind=serializers.ChoiceField(choices=("invoice", "credit")).run_validation(
                request.data.get("kind", "invoice")
            ),
            method="local",
            **source,
        )
        p.extracted = reader.parse(p)
        if p.extracted.get("credit"):
            p.kind = "credit"
        p.save()
        trace(request, "payable", p)
        record_event(
            request, p, "receive", filename=p.filename, method=p.method, checksum=p.checksum
        )
        return Response(describe(self.get_queryset().get(pk=p.pk)), status=201)

    @action(detail=True)
    def original(self, request, pk=None):
        return envelope.checked(self.get_object())

    @action(detail=True)
    def message(self, request, pk=None):
        return envelope.checked(self.get_object(), message=True)

    @action(detail=True, methods=["post"])
    def match(self, request, pk=None):
        p = self.get_object()
        if p.kind == "credit":
            return Response(credits.match_note(request, p)[0])
        return Response(service.propose(request, p))

    @action(detail=True, methods=["post"])
    def allocation(self, request, pk=None):
        p = self.get_object()
        service.unlocked(p)
        if p.kind != "invoice":
            raise ValidationError("请从供应商贷项流程匹配原账单。")
        doc = service.verified(request.data.get("document", {}))
        return Response(distribute.preview(request, p, doc))

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        p = self.get_object()
        if p.kind == "credit":
            credits.submit(request, p)
            return Response(dict(id=p.pk, number=p.number, link=f"/payables/{p.pk}"))
        bill = service.submit(request, p)
        return Response(dict(id=bill.pk, number=bill.number, link=f"/bills/{bill.pk}"))

    @action(detail=True, methods=["post"])
    def classify(self, request, pk=None):
        p = self.get_object()
        service.unlocked(p)
        if p.results.exists() or p.corrections.exists():
            raise ValidationError("已有送审记录的凭据不能变更收付类型。")
        reason = text_input(request, "reason")
        before = p.kind
        p.kind = "credit" if before == "invoice" else "invoice"
        if p.scanned:
            result = extract.text(p.scanned, p.kind == "credit")
            reader.keep_scan(p, result)
        else:
            result = reader.parse(p)
        if p.kind == "invoice" and result.get("credit"):
            raise ValidationError("原件明确标识为贷项，不能用于增加应付。")
        revise(p, extracted=result, method="vision" if p.scanned else "local")
        record_event(request, p, "classify", before=before, after=p.kind, reason=reason)
        return Response(describe(self.get_queryset().get(pk=p.pk)))

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        p = self.get_object()
        credits.decide(request, p)
        return Response(describe(self.get_queryset().get(pk=p.pk)))

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        p = self.get_object()
        if p.linked:
            raise ValidationError("已有账单的原始凭据需要保留。")
        reason = text_input(request, "reason")
        action = "restore" if p.archived_reason else "archive"
        revise(p, archived_reason="" if p.archived_reason else reason)
        record_event(request, p, action, reason=reason)
        return self.saved(p)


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
        text, extraction = reader.read(p, request.workspace, mode)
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
