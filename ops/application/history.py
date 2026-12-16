# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Projection boundary for live and historical facts. A past grant never grants access."""

from dataclasses import dataclass

from django.db import models
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound

from ..access import DESK, FINANCE, LEADS, OPERATIONS, SALES, Role, positive_id
from ..air.models import AirAdvice, AirFile
from ..billing.models import AccountEntry, BillCredit, BillLine
from ..explore.models import BusinessConcept
from ..facts.models import Original
from ..foundation.roles import COMMERCIAL, STAFF
from ..models import Attachment, EnquiryReply, Milestone, RateFile
from ..notices import intake
from ..opening.models import OpeningBatch
from ..payables.models import SupplierEnvelope, SupplierLink, SupplierPacket
from ..portal.models import ReceiptAdvice
from ..quality.models import JobEffort
from ..ratefiles import READERS
from ..rfq.models import BidDocument, BidSelection, RfqEvent, RfqFile, RfqPolicy, SupplierBid
from ..sea.models import OceanAdvice
from ..semantics.catalogue import INTERNAL, SUBJECTS, permitted_fields
from ..semantics.fields import scalar
from .advice import visible
from .proofs import PROOFS
from .subjects import query_for

AUDITORS = (*LEADS, Role.AUDITOR)
BOOKKEEPERS = (*FINANCE, Role.AUDITOR)

# Non-catalogue attachments and transaction children retain the rules of the originating endpoint.
EXTRAS = {
    **PROOFS,
    "rfq-bids": (
        SupplierBid,
        SALES,
        "number enquiry edition cargo party supplier service requester channel request_proof due_at status response_proof responded_at received_by terms withdrawn",
    ),
    "rfq-selections": (BidSelection, SALES, "bid quote actor reason procurement"),
    "rfq-documents": (BidDocument, SALES, "bid actor filename mime checksum data"),
    "rfq-files": (
        RfqFile,
        SALES,
        "enquiry owner rule reply_due initial_due price_due warning_minutes contacted_at waiting_edition next_step next_at loss ended_at",
    ),
    "rfq-events": (RfqEvent, SALES, "enquiry actor kind evidence details"),
    "rfq-policies": (RfqPolicy, LEADS, "reply_minutes price_minutes warning_minutes routes"),
    "concepts": (
        BusinessConcept,
        LEADS,
        "title summary parameters team roles editor active counts result_hash",
    ),
    "job-effort": (
        JobEffort,
        (*STAFF, Role.AUDITOR),
        "shipment actor worked_on process assisted minutes basis void_reason voided_by",
    ),
    "attachments": (Attachment, INTERNAL, "enquiry reply replaced_by filename mime checksum kind"),
    "replies": (
        EnquiryReply,
        INTERNAL,
        "enquiry edition subject sender body source_name source_hash",
    ),
    "milestones": (Milestone, INTERNAL, "shipment stage occurred_on actor evidence"),
    "air-files": (AirFile, INTERNAL, "number consol waybill state pieces weight volume"),
    "air-advice": (AirAdvice, OPERATIONS, "file booking checksum kind actor"),
    "ocean-advice": (
        OceanAdvice,
        OPERATIONS,
        "booking actor at checksum kind received confirmation",
    ),
    "bill-lines": (
        BillLine,
        (*BOOKKEEPERS, Role.SALES, Role.PRICING),
        "bill edition sequence charge shipment item estimate amount tax reason note reserved",
    ),
    "postings": (
        AccountEntry,
        BOOKKEEPERS,
        "charge payment actor event effective_on inferred reference delta tax_delta",
    ),
    "credits": (BillCredit, BOOKKEEPERS, "bill number kind state reason"),
    "payables": (
        SupplierPacket,
        BOOKKEEPERS,
        "number envelope filename kind checksum text method actor archived_reason",
    ),
    "supplier-mails": (SupplierEnvelope, BOOKKEEPERS, "filename checksum"),
    "matches": (SupplierLink, BOOKKEEPERS, "source bill actor method checked evidence"),
    "receipts": (
        ReceiptAdvice,
        BOOKKEEPERS,
        "number state filename checksum currency amount paid_on reference remittance",
    ),
    "rate-files": (RateFile, READERS, "filename checksum count"),
    "carrier-notices": (
        intake.CarrierNotice,
        (*OPERATIONS, Role.DISPATCH),
        "number mode state subject sender filename checksum owner",
    ),
    "opening-shipments": (
        OpeningBatch,
        (*OPERATIONS, Role.AUDITOR),
        "number kind source_name checksum state cutoff",
    ),
    "opening-balances": (
        OpeningBatch,
        BOOKKEEPERS,
        "number kind source_name checksum state cutoff",
    ),
}


@dataclass
class Source:
    kind: str
    qs: models.QuerySet
    columns: dict

    @property
    def model(self):
        return self.qs.model

    @property
    def resource(self):
        return self.model._meta.model_name

    def get(self, pk):
        return get_object_or_404(self.qs.only(*self.columns), pk=positive_id(pk))

    def project(self, row):
        if row is None:
            return None
        return {key: value for key, value in row.items() if key in self.columns}

    def values(self, obj):
        return {k: scalar(getattr(obj, f.attname)) for k, f in self.columns.items()}


def permitted(request, kind):
    role = request.member.role
    if spec := SUBJECTS.get(kind):
        return Source(kind, query_for(request, spec), permitted_fields(spec, role))
    if kind not in EXTRAS or role not in EXTRAS[kind][1]:
        raise NotFound()
    model, _, names = EXTRAS[kind]
    qs = model.objects.filter(workspace=request.workspace)
    if kind == "briefs":
        qs = visible(request)
    if kind == "assessments":
        qs = qs.filter(plan__in=visible(request))
    if kind == "signed-receipts":
        qs = qs.filter(notice__in=intake.visible(request))
    if model == JobEffort and role not in AUDITORS:
        qs = qs.filter(actor=request.member)
    if model == intake.CarrierNotice:
        qs = intake.visible(request)
    if model == OpeningBatch:
        qs = qs.filter(kind=kind.removeprefix("opening-"))
    fields = {
        key: model._meta.get_field(key)
        for key in ("id version created_at updated_at " + names).split()
    }
    return Source(kind, qs, fields)


def resources(request, *, history=True):
    role = request.member.role
    for kind, spec in SUBJECTS.items():
        if role in spec.roles:
            yield permitted(request, kind)
    for kind, (_, roles, _) in EXTRAS.items():
        if role in roles and (history or kind not in PROOFS):
            yield permitted(request, kind)


def related(request, source, obj):
    found = []
    for candidate in resources(request):
        outbound = [
            getattr(obj, f.attname)
            for f in source.columns.values()
            if f.is_relation and f.related_model == candidate.model
        ]
        inbound = [
            k
            for k, f in candidate.columns.items()
            if f.is_relation and f.related_model == source.model
        ]
        ids = {pk for pk in outbound if pk}
        if not ids and not inbound:
            continue
        query = models.Q(pk__in=ids)
        for field in inbound:
            query |= models.Q(**{field: obj.pk})
        rows = candidate.qs.filter(query).order_by("-pk")
        fields = ["id", "version"]
        if "number" in candidate.columns:
            fields.append("number")
        hits = list(rows.values(*fields)[:51])
        if hits:
            found.append(dict(kind=candidate.kind, records=hits[:50], more=len(hits) > 50))
    return found


def originals(request, source, pk):
    return Original.objects.filter(workspace=request.workspace, resource=source.resource, target=pk)


def audit_fields(request, source, event):
    role = request.member.role
    if role in AUDITORS:
        return True
    # A public operational record can also have events about a private
    # decision or a commercial conversion. Never re-expose hidden references.
    if role not in COMMERCIAL and event.action in ("quote", "conversion"):
        return False
    if source.kind in ("shipments", "tasks", "consols"):
        return role in COMMERCIAL and "plan" not in event.changes
    if source.kind in ("inbox", "documents"):
        return role in DESK
    return source.kind in ("charges", "quotes", "bills")
