# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An evidence change must reach each affected declaration, including after filing."""

from django.db.models import Q

from ..access import record_event, revise
from ..boards.duties import request_action, resolve_action
from ..models import Stage, Task
from .common import detail_path
from .models import Entry, EntryItem

TICKET = "declaration-evidence"


def outstanding(e):
    return Task.objects.filter(
        workspace=e.workspace_id,
        work_link=detail_path(e),
        managed=True,
        source=TICKET,
        completed_at=None,
    ).exists()


def flag(req, condition, reference):
    ids = EntryItem.objects.filter(
        condition, workspace=req.workspace, invoice__void_reason=""
    ).values("invoice__entry_id")
    affected(req, ids, reference)


def affected(req, ids, reference):
    for e in (
        Entry.objects.filter(pk__in=ids, workspace=req.workspace)
        .exclude(state="void")
        .exclude(shipment__stage__in=(Stage.CLOSED, Stage.CANCELLED))
        .select_related("shipment")
    ):
        revise(e)
        request_action(
            req,
            detail_path(e),
            TICKET,
            e.shipment.number + " · 申报依据已变动",
            "请由关务人员核实当前申报，必要时更正。",
            shipment=e.shipment,
        )
        record_event(req, e, "changed_evidence", reference=reference, revision=e.revision)


def on_document(req, doc):
    if doc.kind == "invoice":
        flag(req, Q(invoice__document=doc), doc.number)
    else:
        ids = doc.filing_sources.filter(
            filing__state__in=(
                "sent",
                "registered",
                "accepted",
                "held",
                "query",
                "released",
                "cleared",
            )
        ).values("filing__entry_id")
        affected(req, ids, doc.number)

    messages = doc.customs_events.filter(
        status__in=("approved", "recorded"),
        filing__state__in=(
            "sent",
            "registered",
            "accepted",
            "held",
            "query",
            "released",
            "cleared",
        ),
    ).values("filing__entry_id")
    affected(req, messages, doc.number)


def on_certificate(req, cert):
    flag(req, Q(origin_proof=cert) | Q(permit=cert), cert.number)


def on_binding(req, x):
    flag(req, Q(binding=x), x.classification.number)


def finish(req, e, reason):
    resolve_action(req, detail_path(e), TICKET, reason)
