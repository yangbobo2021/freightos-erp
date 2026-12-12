# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import io

from django.http import FileResponse
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .access import DESK, next_number, record_event, revise, scoped
from .checks import FIELDS
from .extraction import MAIL_KEYS, extract, normalize_fields
from .files import limited, parse_email, read_file
from .models import Attachment, Audit, Customer, Document, Enquiry, Shipment
from .records import ReadRecords, RecordSerializer, ensure_open, text_input


def proposal_evidence(request, record, fields):
    event_id = request.data.get("proposal")
    if not event_id:
        return {}
    event = scoped(request, Audit, event_id)
    if (
        event.user_id != request.user.pk
        or event.resource != record._meta.model_name
        or event.target != record.pk
        or event.action not in ("vision_extract", "model_extract")
        or event.changes.get("version") != record.version
    ):
        raise ValidationError("请对当前版本重新识别，或还原后人工复核。")
    proposed = event.changes["fields"]
    return {
        "proposal": event.pk,
        "matched": [k for k, v in proposed.items() if fields.get(k) == v],
        "adjusted": [k for k, v in proposed.items() if fields.get(k) != v],
    }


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
        exclude = ("workspace", "source_hash")
        read_only_fields = RecordSerializer.Meta.read_only_fields + ("state", "fields")


class Inbound(ReadRecords):
    write_roles = DESK
    queryset = Enquiry.objects.prefetch_related("attachments")
    serializer_class = MailSerializer
    filters = {"state": "state", "customer": "customer_id"}
    search_fields = ("subject", "number", "body", "sender")

    def create(self, request):
        attachments = []
        if upload := request.FILES.get("file"):
            if not upload.name.lower().endswith(".eml"):
                raise ValidationError("请上传 EML 文件。")
            data = limited(upload)
            payload, attachments = parse_email(data)
            fingerprint = data
        else:
            payload = request.data
            fingerprint = "\n".join(
                str(payload.get(key, "")).strip() for key in ("sender", "subject", "body")
            ).encode()
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        info = serializer.validated_data
        fields = extract(info["subject"] + "\n" + info["body"], MAIL_KEYS)
        for attachment in attachments:
            for key, value in extract(attachment["text"], MAIL_KEYS).items():
                fields.setdefault(key, value)
        item = serializer.save(
            workspace=request.workspace,
            number=next_number(request.workspace, "E"),
            source_hash=hashlib.sha256(fingerprint).hexdigest(),
            fields=fields,
        )
        for file in attachments:
            Attachment.objects.create(enquiry=item, workspace=request.workspace, **file)
        record_event(request, item, "receive", attachments=len(attachments))
        return Response(self.get_serializer(item).data, status=201)

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        item = self.get_object()
        if item.state in ("won", "archived"):
            raise ValidationError("该委托已结束。")
        fields = normalize_fields(request.data.get("fields"), MAIL_KEYS)
        customer = item.customer
        if request.data.get("customer"):
            customer = scoped(request, Customer, request.data["customer"])
            if item.quotes.exclude(customer=customer).exists():
                raise ValidationError("委托已关联其他客户报价。")
        changes = {
            "before": item.fields,
            "after": fields,
            **proposal_evidence(request, item, fields),
        }
        revise(
            item,
            fields=fields,
            customer=customer,
            state="reviewed" if item.state == "new" else item.state,
        )
        record_event(request, item, "review", **changes)
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        item = self.get_object()
        if item.state in ("won", "archived") or item.quotes.exclude(state="void").exists():
            raise ValidationError("委托已结束或存在有效报价。")
        reason = text_input(request, "reason")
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
    for file in enquiry.attachments.all():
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
            fields=extract(file.text),
        )
        record_event(request, document, "inherit", shipment=job.number, enquiry=enquiry.number)


class DocumentSerializer(RecordSerializer):
    shipment_number = serializers.CharField(source="shipment.number", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Document
        exclude = ("workspace", "data", "text")


class Original(DocumentSerializer):
    text = serializers.CharField(read_only=True)

    class Meta(DocumentSerializer.Meta):
        exclude = ("workspace", "data")


class Documents(ReadRecords):
    write_roles = DESK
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
        if upload:
            file = read_file(upload.name, limited(upload))
        else:
            content = text_input(request, "text", 60000)
            filename = text_input(request, "filename", 180, required=False) or f"{kind}.txt"
            if not filename.lower().endswith(".txt"):
                filename += ".txt"
            file = read_file(filename, content.encode())
        document = Document.objects.create(
            **file,
            workspace=request.workspace,
            shipment=job,
            kind=kind,
            number=next_number(request.workspace, "D"),
            fields=extract(file["text"]),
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

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        doc = self.get_object()
        ensure_open(doc.shipment)
        if doc.archived_reason:
            raise ValidationError("已归档单证不可更改。")
        before = doc.fields
        fields = normalize_fields(request.data.get("fields"), FIELDS)
        evidence = proposal_evidence(request, doc, fields)
        method = "review"
        note = text_input(
            request, "note", 300, required=not fields or (doc.reviewed_by_id and fields != before)
        )
        revise(doc, fields=fields, reviewed_by=request.member, method=method)
        record_event(request, doc, "review", before=before, after=fields, note=note, **evidence)
        record_event(request, doc.shipment, "review_document", document=doc.number, note=note)
        return self.saved(doc)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        doc = self.get_object()
        ensure_open(doc.shipment)
        if doc.archived_reason:
            raise ValidationError("单证已归档。")
        revise(doc, archived_reason=text_input(request, "reason"))
        record_event(request, doc, "archive", reason=doc.archived_reason)
        record_event(
            request,
            doc.shipment,
            "archive_document",
            document=doc.number,
            reason=doc.archived_reason,
        )
        return self.saved(doc)
