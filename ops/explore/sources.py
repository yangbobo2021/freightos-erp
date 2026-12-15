# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Batch evidence reads. Historical reads never fall through to current business values."""

from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Q
from django.utils import timezone

from .. import product
from ..air.timetable import plan_day
from ..facts.history import validate
from ..facts.models import FactRevision
from ..metrics.jobs import timeline
from ..models import Attachment, Audit, EnquiryReply, Shipment, Task
from ..opening.dates import opened
from ..semantics.indicators import MONEY, TRANSPORT
from .expressions import UNSET
from .financial import amounts

GAP = "没有可核验的截至日版本|No verifiable revision at cut-off"
VOID = "历史记录无法核验|Unverifiable history"
UNREAD = "原件没有全文索引|Original not fully indexed"
RELATED = "缺关联记录|Related record unavailable"
SEARCH = {
    "shipments": "hbl reference shipper consignee customer_name booking notes goods",
    "tasks": "title notes resolution",
    "inbox": "body subject sender source_name source_hash",
    "documents": "filename checksum text",
    "quotes": "notes goods approval_note acceptance",
    "cargo": "goods marks sku lot serial hs_code",
    "legs": "reference dispatch_evidence arrival_evidence",
    "bills": "reference party reason",
    "consols": "mbl notes vessel voyage carrier",
    "customers": "name local_name contact country address email phone registration",
    "containers": "code seal",
    "charges": "item invoice party void_reason",
    "payments": "reference reversed_reason",
    "remittances": "reference party",
    "air-bookings": "request_ref confirmation reason",
    "ocean-bookings": "carrier_ref service_ref notes",
}


@dataclass
class Row:
    values: dict
    unknown: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    test: dict = field(default_factory=dict)
    flagged: bool = False
    revision: int | None = None
    digest: str = ""

    def source(self, kind, pk, number, **attrs):
        item = self.evidence.setdefault(
            (kind, pk, attrs.get("event")), dict(kind=kind, id=pk, number=str(number or pk))
        )
        item.update(attrs)

    def missing(self, key):
        self.unknown.setdefault(key, UNSET)

    def merge(self, other):
        self.evidence.update(other.evidence)


def revisions(node, ids):
    return (
        FactRevision.objects.select_related("operation")
        .filter(workspace=node.req.workspace, resource=node.subject.resource, target__in=ids)
        .order_by("target", "-ordinal")
    )


def restore(node, ids):
    out = {}
    for v in revisions(node, ids).filter(operation__happened_at__lte=node.at).iterator():
        if v.target in out:
            continue
        if not validate(v) or not v.after:
            out[v.target] = None
            continue
        row = out[v.target] = Row(dict(id=v.target), revision=v.ordinal, digest=v.seal)
        for key in node.keys:
            if key not in v.after:
                row.unknown[key] = GAP
                continue
            f = node.fields[key]
            row.values[key] = f.to_python(v.after[key]) if not f.is_relation else v.after[key]
    return {
        pk: out.get(pk) or Row(dict(id=pk), {k: GAP for k in node.keys if k != "id"}) for pk in ids
    }


def recent(node, rows):
    ws = node.req.workspace
    if node.derived & TRANSPORT:
        times = {}
        if node.derived - {"opened_on"}:
            times, _ = timeline(ws, rows)
        dates = Shipment.objects.filter(workspace=ws, id__in=rows).annotate(day=opened())
        if node.derived & {"arrival_delay", "on_time"}:
            dates = dates.annotate(plan=plan_day("eta")).values_list("pk", "day", "plan")
        else:
            dates = ((i, d, None) for i, d in dates.values_list("pk", "day"))
        for pk, day, eta in dates:
            facts = times.get(pk, {})
            arrive = facts.get("arrived")
            diff = (arrive - eta).days if arrive and eta else None
            rows[pk].values.update(
                opened_on=day,
                departed_on=facts.get("departed"),
                arrived_on=arrive,
                delivered_on=facts.get("delivered"),
                arrival_delay=diff,
                on_time=diff <= 0 if diff is not None else None,
            )
    if node.derived & MONEY:
        amounts(node.req, rows, node.fx)
    if node.mark and node.subject.key == "shipments":
        qs = product.tasks(
            ws, Task.objects.filter(workspace=ws, shipment_id__in=rows, completed_at=None)
        )
        for i in qs.filter(
            Q(priority="high") | Q(due_on__lt=node.today) | Q(target_at__lt=timezone.now())
        ).values_list("shipment_id", flat=True):
            rows[i].flagged = True


def compute(node, rows):
    if not node.at:
        recent(node, rows)
    for row in rows.values():
        v = row.values
        for key, base in (("from_country", "origin"), ("to_country", "destination")):
            if key in node.derived:
                v[key] = (v.get(base) or "")[:2] or None
        if "late_days" in node.derived:
            due = v.get("due_on")
            closed = v.get("completed_at") or v.get("state") in ("paid", "void")
            v["late_days"] = max(0, (node.today - due).days) if due and not closed else None
        if node.mark:
            row.flagged = bool(
                row.flagged
                or v.get("late_days")
                or v.get("priority") == "high"
                and not v.get("completed_at")
                or v.get("state") in ("rejected", "held", "returned", "review", "adjusting")
                or v.get("review")
                or node.subject.key == "documents"
                and not v.get("reviewed_by")
                and not v.get("archived_reason")
            )


def log(node, rows, key, action, start, end, change):
    if change:
        qs = revisions(node, rows)
        path = "operation__happened_at"
    else:
        qs = Audit.objects.filter(
            workspace=node.req.workspace,
            resource=node.subject.resource,
            target__in=rows,
            action=action,
        )
        path = "created_at"
    if start:
        qs = qs.filter(**{path + "__gte": start})
    if end:
        qs = qs.filter(**{path + "__lte": end})
    for e in qs.iterator():
        row = rows[e.target]
        if row.test.get(key):
            continue
        if change:
            if not validate(e):
                row.unknown[key] = VOID
                row.test[key] = None
                continue
            if not e.before or not e.after or e.before.get(change) == e.after.get(change):
                continue
        row.test[key] = True
        row.source(
            node.subject.key,
            e.target,
            row.values.get(node.subject.identity),
            event=str(e.operation.uid) if change else str(e.pk),
            when=str(e.operation.happened_at if change else e.created_at),
            field=change,
            action=action,
        )


def search(node, rows, key, word):
    kind = node.subject.key

    def compare(row, source, pk, number, attributes, **meta):
        for name, value in attributes.items():
            if not isinstance(value, str):
                continue
            i = value.casefold().find(word)
            if i >= 0:
                row.source(
                    source,
                    pk,
                    number,
                    hit=name,
                    excerpt=value[max(0, i - 35) : i + len(word) + 55],
                    **meta,
                )
                row.test[key] = True
                return

    def unindexed(row, source, i, number, **meta):
        if not row.test.get(key):
            row.test[key] = None
            row.unknown[key] = UNREAD
        row.source(source, i, number, indexed=False, **meta)

    for i, row in rows.items():
        v = row.values
        name = v.get(node.subject.identity)
        compare(row, kind, i, name, {k: v.get(k) for k in node.search_keys})
        if kind == "documents" and not v.get("text"):
            unindexed(row, kind, i, name)
    if node.at or kind not in ("inbox", "documents"):
        return
    ws = node.req.workspace
    files = defaultdict(set)
    if kind == "inbox":
        qs = Attachment.objects.filter(workspace=ws, enquiry_id__in=rows)
        for i, parent, name, checksum, text in qs.values_list(
            "pk", "enquiry_id", "filename", "checksum", "text"
        ):
            row = rows[parent]
            files[parent].add((i, checksum))
            compare(
                row,
                "attachments",
                i,
                name,
                dict(filename=name, checksum=checksum, text=text),
                checksum=checksum,
            )
            if not text:
                unindexed(row, "attachments", i, name, checksum=checksum)
        replies = EnquiryReply.objects.filter(workspace=ws, enquiry_id__in=rows)
        for reply in replies.values("id", "enquiry_id", "body", "sender", "subject", "source_hash"):
            compare(
                rows[reply["enquiry_id"]],
                "replies",
                reply["id"],
                reply["subject"],
                reply,
                checksum=reply["source_hash"],
            )
    readings = Audit.objects.filter(
        workspace=ws, resource=node.subject.resource, target__in=rows, action="vision_extract"
    )
    for parent, data, pk in readings.values_list("target", "changes", "pk"):
        row = rows[parent]
        attachment = data.get("attachment")
        if (attachment, data.get("checksum")) not in files[parent] and (
            kind != "documents" or data.get("checksum") != row.values.get("checksum")
        ):
            continue
        for lines in data.get("readings", {}).values():
            for reading in lines:
                compare(
                    row,
                    kind,
                    parent,
                    row.values.get(node.subject.identity),
                    dict(recognition=reading.get("line")),
                    event=str(pk),
                    page=reading.get("page"),
                    attachment=attachment,
                    checksum=data.get("checksum"),
                )
