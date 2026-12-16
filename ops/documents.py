# SPDX-FileCopyrightText: 2026 yangbobo2021
import io

from django.db.models import Prefetch
from django.http import FileResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import correspondence, product, reuse
from . import operator_hooks as optional
from .access import DESK, next_number, record_event, revise, scoped
from .air import disclosure as air_exchange
from .application.confirmation import latest, proposal_evidence
from .checks import FIELDS, normalize
from .directory.match import by_mail
from .dossiers.service import on_document
from .extraction import MAIL_KEYS, extract, normalize_fields
from .files import limited, read_file
from .freight import Cargo
from .loadsheet.calculation import suggestions
from .loadsheet.reader import analyze
from .loadsheet.review import confirmation, rescan
from .models import Attachment, Customer, Document, Enquiry, EnquiryReply, Shipment, Task
from .parsing.grid import mail_notes, notices
from .recall import examine, validate_recall
from .records import ReadRecords, RecordSerializer, ensure_open, text_input
from .sales.service import protect_mail
from .sales.tracking import tracing


def download(file):
    return FileResponse(
        io.BytesIO(bytes(file.data)),
        filename=file.filename,
        as_attachment=True,
        content_type="application/octet-stream",
    )


class AttachmentSerializer(RecordSerializer):
    class Meta(RecordSerializer.Meta):
        model = Attachment
        exclude = ("workspace", "data", "text")


class MailSerializer(RecordSerializer):
    attachments = AttachmentSerializer(many=True, read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Enquiry
        exclude = ("workspace", "original", "recalled", "portal", "client_price")
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "state",
            "fields",
            "source_name",
            "source_hash",
            "candidates",
            "reviewed_by",
            "reviewed_at",
            "customer",
        )


def conflicts(item):
    return [
        key
        for key, options in item.candidates.items()
        if len({normalize(key, option["value"]) for option in options}) > 1
    ]


class ReplyDetail(RecordSerializer):
    class Meta(RecordSerializer.Meta):
        model = EnquiryReply
        exclude = ("workspace", "original")


class MailDetail(MailSerializer):
    channel = serializers.SerializerMethodField()

    def get_channel(self, obj):
        from .rfq.progress import source

        return source(obj)

    scan_review = serializers.SerializerMethodField()

    def get_scan_review(self, obj):
        return latest(obj)

    table_notes = serializers.SerializerMethodField()

    def get_table_notes(self, obj):
        return mail_notes(obj)

    client = serializers.SerializerMethodField()

    def get_client(self, obj):
        from .portal.inquiries import for_staff

        return for_staff(obj)

    progress = serializers.SerializerMethodField()

    def get_progress(self, obj):
        return tracing(self.context["request"], obj)

    replies = serializers.SerializerMethodField()
    requests = serializers.SerializerMethodField()
    outdated = serializers.SerializerMethodField()

    def get_replies(self, obj):
        return ReplyDetail(obj.replies.defer("original").order_by("-edition"), many=True).data

    def get_requests(self, obj):
        return list(
            Task.objects.filter(originating_brief__enquiry=obj, workspace=obj.workspace_id)
            .order_by("-id")
            .values("id", "title", "number", "completed_at", "owner_id", "due_on")
        )

    def get_outdated(self, obj):
        req = self.context.get("request")
        if req and req.commercial and obj.edition:
            return list(
                obj.quotes.exclude(state="void")
                .exclude(enquiry_edition=obj.edition)
                .order_by("id")
                .values("id", "number", "state", "enquiry_edition")
            )
        return []

    opportunity = serializers.SerializerMethodField()

    def get_opportunity(self, obj):
        req = self.context.get("request")
        if req and req.commercial and (item := getattr(obj, "opportunity", None)):
            return dict(id=item.pk, version=item.version, number=item.number, phase=item.phase)

    recall = serializers.SerializerMethodField()

    history_scope = serializers.SerializerMethodField()
    history_setting = serializers.SerializerMethodField()

    def history(self, obj):
        req = self.context["request"]
        if req.member.role not in DESK:
            return None, None
        if getattr(self, "_checked", None) is not obj:
            self._checked = obj
            self._result = examine(obj)
        return self._result

    def get_recall(self, obj):
        return self.history(obj)[0]

    def get_history_scope(self, obj):
        return self.history(obj)[1]

    def get_history_setting(self, obj):
        return reuse.setting(self.context["request"], obj)

    conflicts = serializers.SerializerMethodField()
    customer_matches = serializers.SerializerMethodField()

    def get_conflicts(self, obj):
        return conflicts(obj)

    def get_customer_matches(self, obj):
        if not obj.sender:
            return []
        return list(
            by_mail(obj.workspace_id, [obj.sender])
            .values("id", "number", "name")
            .order_by("name")[:8]
        )


class Inbound(ReadRecords):
    def get_throttles(self):
        self.throttle_scope = "intake" if self.action in ("create", "reply") else None
        return [ScopedRateThrottle()] if self.throttle_scope else super().get_throttles()

    write_roles = DESK
    queryset = Enquiry.objects.defer("original").prefetch_related(
        Prefetch("attachments", Attachment.objects.defer("data", "text").order_by("id"))
    )
    serializer_class = MailSerializer
    filters = {"state": "state", "customer": "customer_id"}
    search_fields = ("subject", "number", "body", "sender")

    def get_serializer_class(self):
        return (
            MailDetail if self.action in ("retrieve", "review", "reply", "ask") else MailSerializer
        )

    @action(detail=True, methods=["post"], url_path="history-fields")
    def history_fields(self, request, pk=None):
        return Response(reuse.configure(request, self.get_object()))

    @action(detail=True)
    def original(self, request, pk=None):
        item = self.get_object()
        if not item.source_name or not item.original:
            raise ValidationError("此委托没有原始 EML 文件。")
        return FileResponse(
            io.BytesIO(bytes(item.original)),
            filename=item.source_name,
            as_attachment=True,
            content_type="application/octet-stream",
        )

    def create(self, request):
        from .application.inbound import trace

        data, files = correspondence.packet(request)
        correspondence.available(request.workspace, data)
        fields, candidates = correspondence.collect_fields(data["subject"], data["body"], files)
        item = Enquiry.objects.create(
            workspace=request.workspace,
            number=next_number(request.workspace, "E"),
            fields=fields,
            candidates=candidates,
            **data,
        )
        from .rfq.routing import register

        register(item)
        correspondence.attach(request, item, files)
        trace(request, "inbox", item)
        record_event(request, item, "receive", attachments=len(files), checksum=item.source_hash)
        return Response(self.get_serializer(item).data, status=201)

    @action(detail=True, methods=["post"])
    def ask(self, request, pk=None):
        from .portal.inquiries import ask

        item = self.get_object()
        ask(request, item)
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        item = self.get_object()
        correspondence.amend(request, item)
        return self.saved(item)

    @action(detail=True)
    def reply_file(self, request, pk=None):
        item = self.get_object()
        reply = scoped(request, EnquiryReply, request.query_params.get("id"))
        if item.pk != reply.enquiry_id or not reply.original or not reply.source_name:
            raise ValidationError("请选择该委托的原始补件邮件。")
        return FileResponse(
            io.BytesIO(bytes(reply.original)),
            filename=reply.source_name,
            as_attachment=True,
            content_type="application/octet-stream",
        )

    @action(detail=True)
    def preview(self, request, pk=None):
        item = self.get_object()
        file = scoped(request, Attachment, request.query_params.get("id"))
        if file.enquiry_id != item.pk:
            raise ValidationError("附件不属于该委托。")
        return Response(
            {
                "text": file.text,
                "checksum": file.checksum,
                "loadsheet": rescan(file) if file.loadsheet else None,
            }
        )

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        item = self.get_object()
        if item.state in ("won", "archived"):
            raise ValidationError("该委托已结束。")
        fields = normalize_fields(request.data.get("fields"), MAIL_KEYS)
        required = conflicts(item)
        confirmed = request.data.get("confirmed", [])
        if not isinstance(confirmed, list) or any(
            key not in confirmed or key not in fields for key in required
        ):
            raise ValidationError("请逐项确认原文与附件间存在差异的字段。")
        customer = item.customer
        if request.data.get("customer"):
            customer = scoped(request, Customer, request.data["customer"])
            if not customer.active:
                raise ValidationError("客户已停用。")
            if item.quotes.exclude(customer=customer).exists():
                raise ValidationError("委托已关联其他客户报价。")
        elif "customer" in request.data:
            if item.quotes.exists():
                raise ValidationError("不能清除已报价委托的客户。")
            customer = None
        if (
            product.tracked(request.workspace, "road")
            and item.cartage.exclude(state="void").exclude(customer=customer).exists()
        ):
            raise ValidationError("已生成提送委托，请核对对应客户。")
        protect_mail(item, customer)
        recalled, evidence = validate_recall(request.data.get("recall"), item, customer, fields)
        changes = {
            **evidence,
            "customer_before": item.customer_id,
            "customer_after": customer.pk if customer else None,
            "confirmed": required,
            "before": item.fields,
            "after": fields,
            **proposal_evidence(request, item, fields),
            **confirmation(request, item.attachments.all(), fields),
        }
        revise(
            item,
            recalled=recalled,
            fields=fields,
            customer=customer,
            reviewed_by=request.member,
            reviewed_at=timezone.now(),
            state="quoted"
            if item.quotes.filter(enquiry_edition=item.edition).exclude(state="void").exists()
            else "reviewed",
        )
        record_event(request, item, "review", **changes)
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        item = self.get_object()
        if item.state in ("won", "archived") or item.quotes.exclude(state="void").exists():
            raise ValidationError("委托已结束或存在有效报价。")
        reason = text_input(request, "reason")
        protect_mail(item, archive=True)
        revise(item, state="archived")
        record_event(request, item, "archive", reason=reason)
        return self.saved(item)

    @action(detail=True)
    def attachment(self, request, pk=None):
        item = self.get_object()
        file = scoped(request, Attachment, request.query_params.get("id"))
        if file.enquiry_id != item.pk:
            raise ValidationError("附件不属于该委托。")
        return download(file)


def inherit_attachments(request, enquiry, job):
    seen = set()
    for file in enquiry.attachments.filter(replaced_by=None):
        if (file.checksum, file.kind) in seen:
            continue
        seen.add((file.checksum, file.kind))
        document = Document.objects.create(
            workspace=job.workspace,
            shipment=job,
            number=next_number(job.workspace, "D"),
            kind=file.kind,
            filename=file.filename,
            mime=file.mime,
            checksum=file.checksum,
            data=file.data,
            text=file.text,
            loadsheet=file.loadsheet,
            fields=suggestions(file.loadsheet)
            if file.loadsheet
            else extract(
                correspondence.source_lines({"filename": file.filename, "text": file.text})
            ),
        )
        record_event(request, document, "inherit", shipment=job.number, enquiry=enquiry.number)


class DocumentSerializer(RecordSerializer):
    shipment_number = serializers.CharField(source="shipment.number", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Document
        exclude = ("workspace", "data", "text")


class Original(DocumentSerializer):
    handoff = serializers.SerializerMethodField()

    def get_handoff(self, obj):
        from .care.papers import provenance

        return provenance(self.context["request"], obj)

    scan_review = serializers.SerializerMethodField()

    def get_scan_review(self, obj):
        return latest(obj)

    table_notes = serializers.SerializerMethodField()

    def get_table_notes(self, obj):
        return (
            notices(obj.text, obj.filename) if obj.mime in ("application/pdf", "text/plain") else []
        )

    text = serializers.CharField(read_only=True)

    class Meta(DocumentSerializer.Meta):
        exclude = ("workspace", "data")


def reviewable(doc):
    ensure_open(doc.shipment)
    if doc.archived_reason:
        raise ValidationError("已归档单证不可更改。")
    optional.protect_document(doc)
    if doc.certificates.filter(state__in=("received", "verified")).exists():
        raise ValidationError("已经作为签发凭据，请先登记原证明撤销。")


class Documents(ReadRecords):
    action_roles = {"prepare_cargo": Cargo.write_roles, "adopt": Cargo.write_roles}
    write_roles = (*DESK, "warehouse", "dispatch", "customs")
    queryset = Document.objects.select_related("shipment").defer("data")
    serializer_class = DocumentSerializer
    search_fields = ("number", "filename", "shipment__number", "shipment__customer_name")
    filters = {"shipment": "shipment_id", "kind": "kind"}
    throttle_classes = [ScopedRateThrottle]

    def get_throttles(self):
        self.throttle_scope = "intake" if self.action == "create" else None
        return super().get_throttles()

    def get_serializer_class(self):
        return Original if self.action == "retrieve" else DocumentSerializer

    def filter_queryset(self, query):
        query = super().filter_queryset(query)
        state = self.request.query_params.get("state")
        if self.detail:
            return query
        if state == "archived":
            return query.exclude(archived_reason="")
        if state in ("pending", "verified"):
            return query.filter(archived_reason="", reviewed_by__isnull=state == "pending")
        return query

    def create(self, request):
        job = scoped(request, Shipment, request.data.get("shipment"))
        ensure_open(job)
        kind = serializers.ChoiceField(
            choices=Document._meta.get_field("kind").choices
        ).run_validation(request.data.get("kind"))
        upload = request.FILES.get("file")
        if upload and upload.name.lower().endswith(".jsonld"):
            file = air_exchange.original_file(job, kind, upload.name, limited(upload))
        elif upload:
            file = read_file(upload.name, limited(upload))
        else:
            content = text_input(request, "text", 60000)
            filename = text_input(request, "filename", 180, required=False) or f"{kind}.txt"
            if not filename.lower().endswith(".txt"):
                filename += ".txt"
            file = read_file(filename, content.encode())
        grid = analyze(file)
        document = Document.objects.create(
            **file,
            workspace=request.workspace,
            shipment=job,
            kind=kind,
            number=next_number(request.workspace, "D"),
            fields={}
            if file["mime"] == "application/ld+json"
            else (suggestions(grid) if grid else extract(file["text"])),
        )
        record_event(
            request,
            document,
            "upload",
            filename=document.filename,
            shipment=job.number,
            checksum=document.checksum,
        )
        record_event(request, job, "document", document=document.number, kind=kind)
        return Response(self.get_serializer(document).data, status=201)

    @action(detail=True)
    def original(self, request, pk=None):
        return download(self.get_object())

    @action(detail=True)
    def packing(self, request, pk=None):
        from .loadsheet.transfer import state

        doc = self.get_object()
        grid = rescan(doc)
        return Response(dict(**grid, transfer=state(request, doc, grid)))

    @action(detail=True, methods=["post"])
    def prepare_cargo(self, request, pk=None):
        from .loadsheet.transfer import prepare

        return Response(prepare(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def adopt(self, request, pk=None):
        from .loadsheet.transfer import transfer

        return Response(transfer(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        doc = self.get_object()
        reviewable(doc)
        before = doc.fields
        fields = normalize_fields(request.data.get("fields"), FIELDS)
        evidence = proposal_evidence(request, doc, fields)
        evidence.update(confirmation(request, [doc], fields, "note"))
        method = "review"
        note = text_input(
            request, "note", 300, required=not fields or (doc.reviewed_by_id and fields != before)
        )
        revise(doc, fields=fields, reviewed_by=request.member, method=method)
        on_document(request, doc)
        optional.on_document(request, doc)
        air_exchange.invalidate(request, doc.disclosures, "document_changed")
        record_event(request, doc, "review", before=before, after=fields, note=note, **evidence)
        record_event(request, doc.shipment, "review_document", document=doc.number, note=note)
        return self.saved(doc)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        doc = self.get_object()
        ensure_open(doc.shipment)
        if doc.archived_reason:
            raise ValidationError("单证已归档。")
        optional.protect_document(doc)
        if doc.certificates.filter(state__in=("received", "verified")).exists():
            raise ValidationError("已经作为签发凭据，请先登记原证明撤销。")
        revise(doc, archived_reason=text_input(request, "reason"))
        on_document(request, doc)
        optional.on_document(request, doc)
        air_exchange.invalidate(request, doc.disclosures, "document_changed")
        record_event(request, doc, "archive", reason=doc.archived_reason)
        record_event(
            request,
            doc.shipment,
            "archive_document",
            document=doc.number,
            reason=doc.archived_reason,
        )
        return self.saved(doc)
