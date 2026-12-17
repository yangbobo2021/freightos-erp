# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only dossier shared by desk and assistant, scoped by the current role."""

from ..access import SALES
from ..sales.service import summary
from ..sales.views import person
from ..semantics.rfq import MEANINGS
from . import actions, purchase, routing
from .accessibility import availability
from .guidance import clarify, vendor
from .models import BidDocument
from .progress import project, reference, released


def details(req, item, *, now):
    from ..ownership.read import Book

    row = project(item, now, role=req.member.role)
    Book(req.workspace, now, resources=["enquiry"], targets=[item.pk]).enquiry(row, req.member)
    advice = clarify(item)
    row.update(
        as_of=now,
        zone=req.workspace.time_zone,
        fields=item.fields,
        reviewed=bool(item.reviewed_by_id),
        stage_meaning=MEANINGS[row["stage"]].split("|"),
        missing=advice["missing"],
        conflicts=advice["conflicts"],
        portal=bool(item.portal_id),
        draft=advice["draft"] if row["active"] else {},
        attachment_count=item.attachments.filter(replaced_by=None).count(),
        questions=list(item.questions.values("id", "message", "created_at", "answered_id")),
        replies=list(
            item.replies.values("id", "subject", "created_at", "edition").order_by("-edition")
        ),
    )
    if req.member.role not in SALES:
        return row
    case = getattr(item, "rfq", None)
    opp = getattr(item, "opportunity", None)
    item.bid_files = (
        BidDocument.objects.filter(workspace=req.workspace, bid__enquiry=item)
        .defer("data")
        .order_by("pk")
    )
    quotes = []
    for q in item.alternatives:
        r = released(q)
        quotes.append(
            dict(
                **summary(q),
                predecessor=q.predecessor_id,
                approval=q.approved_at,
                issued_at=r.created_at if r else None,
                decision=r.status if r else None,
                follow_on=r.follow_on if r else None,
                replied_on=r.replied_on if r else None,
                accepted_at=q.accepted_at,
                revision_needed=bool(
                    r
                    and r.status == "change"
                    and not r.abandoned_at
                    and not hasattr(q, "successor")
                ),
            )
        )
    row.update(
        file=case.pk if case else None,
        supplier_draft=vendor(item) if row["active"] else {},
        rule=case.rule if case else {},
        basis=reference(item),
        me=req.member.pk,
        customer_active=bool(item.customer_id and item.customer.active),
        opportunity_version=opp.version if opp else None,
        sales_number=opp.number if opp else "",
        follow_on=opp.next_on if opp else None,
        next_at=case.next_at if case else None,
        follow=case.next_step if case else "",
        staff=routing.candidates(req.workspace, item.customer_id)
        if row["active"] or row["stage"] == "lost"
        else [],
        offers=quotes,
        bids=purchase.compare(item, now, row["active"]),
        alternatives=actions.open_versions(item),
        events=[
            dict(
                id=e.pk,
                actor=person(e.actor),
                at=e.created_at,
                kind=e.kind,
                evidence=e.evidence,
                details=e.details,
            )
            for e in item.rfq_events.select_related("actor__user")
        ],
    )
    row["entry_blocks"] = availability(row)
    return row
