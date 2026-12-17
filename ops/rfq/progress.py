# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One live projection for the desk, action checks, work list and assistant."""

from datetime import UTC, datetime, time, timedelta

from django.db.models import Exists, OuterRef, Prefetch, Subquery
from django.utils import timezone

from ..access import SALES
from ..foundation.fingerprints import digest
from ..models import Enquiry, Quote
from ..portal.models import ClientQuestion
from ..sales.service import rep_ok
from ..sales.views import person
from ..semantics.rfq import CLOSED, STEPS
from . import purchase
from .models import RfqFile, SupplierBid


def records(ws, *, details=False, analysis=False):
    questions = ClientQuestion.objects.filter(workspace=ws, enquiry_id=OuterRef("pk"))
    offers = (
        Quote.objects.filter(workspace=ws)
        .select_related("publication", "successor", "shipment")
        .order_by("-pk")
    )
    bids = SupplierBid.objects.filter(workspace=ws).order_by("-pk")
    if not details:
        bids = bids.only("version", "enquiry_id", "edition", "cargo", "due_at", "status", "terms")
        offers = offers.only(
            "number",
            "version",
            "state",
            "enquiry_id",
            "enquiry_edition",
            "valid_until",
            "updated_at",
            "successor__id",
            "publication__status",
            "publication__created_at",
            "publication__follow_on",
            "publication__replied_on",
            "publication__owner_id",
            "publication__abandoned_at",
            "publication__version",
            "shipment__number",
            *(["publication__presentation"] if analysis else []),
        )
    else:
        offers = offers.select_related("selection").defer("publication__presentation")
    excluded = ["original", "body", "recalled"]
    if not details:
        excluded.append("candidates")
    return (
        Enquiry.objects.filter(workspace=ws)
        .defer(*excluded)
        .select_related("customer", "rfq__owner__user", "opportunity__owner__user")
        .annotate(
            first_question=Subquery(questions.order_by("created_at").values("created_at")[:1]),
            unanswered=Exists(questions.filter(answered=None)),
        )
        .prefetch_related(
            Prefetch("quotes", queryset=offers, to_attr="alternatives"),
            Prefetch("bids", queryset=bids, to_attr="orders"),
        )
    )


def released(q):
    return getattr(q, "publication", None)


def manager(item):
    return getattr(item, "opportunity", None) or getattr(item, "rfq", None)


def holder(item):
    member = getattr(manager(item), "owner", None)
    return (
        member if member and member.workspace_id == item.workspace_id and rep_ok(member) else None
    )


def source(item):
    if item.portal_id:
        return "portal"
    if item.source_name:
        return "mail"
    if getattr(getattr(item, "rfq", None), "rule", {}).get("brief_actor"):
        return "studio"
    return "desk"


def live(item):
    return [
        q
        for q in item.alternatives
        if q.state not in ("won", "void") and q.enquiry_edition == item.edition
    ]


def revision(q):
    r = released(q)
    return r and r.status == "change" and not r.abandoned_at and not hasattr(q, "successor")


def phase(item, case, opp, today):
    if item.state == "won" or (opp and opp.phase == "won"):
        return "contract" if opp and opp.contract_id else "won"
    if case.loss or (opp and opp.phase == "lost"):
        return "lost"
    if item.state == "archived":
        return "archived"
    if item.edition and not item.reviewed_by_id:
        return "supplement"
    if item.unanswered or case.waiting_edition == item.edition:
        return "waiting"
    if not item.reviewed_by_id or not item.customer_id:
        return "review"
    options = live(item)
    approved = [q for q in options if q.state == "approved" and q.valid_until >= today]
    if any(released(q) and released(q).status == "accepted" for q in approved):
        return "accepted"
    if any(revision(q) for q in item.alternatives):
        return "revise"
    if any(not released(q) for q in approved):
        return "release"
    if approved:
        return "feedback"
    if any(q.state == "draft" and q.valid_until >= today for q in options):
        return "approval"
    if any(q.valid_until < today for q in options):
        return "expired"
    if any(q.state == "rejected" for q in options):
        return "revise"
    if item.alternatives and (r := released(item.alternatives[0])) and r.status == "declined":
        return "declined"
    if any(not purchase.unavailable(b, item, today) for b in item.orders):
        return "price"
    if any(b.status == "pending" and purchase.matches(b, item) for b in item.orders):
        return "buying"
    return "source"


def phase_on(item, day):
    """Evaluate the same facts on a given local business date without changing the file."""
    return phase(
        item,
        getattr(item, "rfq", None) or RfqFile(version=0),
        getattr(item, "opportunity", None),
        day,
    )


def reference(item):
    # Also detects an opportunity or alternative created without revising the original.
    opp = getattr(item, "opportunity", None)
    case = getattr(item, "rfq", None)
    rep = getattr(manager(item), "owner", None)
    return digest(
        [
            (rep.pk, rep.version, rep_ok(rep)) if rep else None,
            item.pk,
            item.version,
            case.version if case else 0,
            [opp.pk, opp.version] if opp else None,
            item.customer.version if item.customer_id else None,
            [(bid.pk, bid.version) for bid in item.orders],
            [
                [q.pk, q.version, released(q).version if released(q) else None]
                for q in item.alternatives
            ],
        ]
    )


def at_end(day):
    # A date-only promise is due through the whole local day.
    return timezone.make_aware(datetime.combine(day, time.max)).astimezone(UTC)


def clocks(item, case, stage, first, sent, opp, *, sale):
    if stage in CLOSED:
        return
    if not sent:
        for bid in item.orders:
            if bid.status == "pending" and purchase.matches(bid, item):
                yield bid.due_at, "supplier"
    if not first and case.reply_due:
        yield case.reply_due, "reply"
    if not sent and case.price_due:
        yield case.price_due, "price"
    if case.next_at and (case.waiting_edition is None or case.waiting_edition == item.edition):
        yield case.next_at, "follow"
    # Only commercial roles receive separate opportunity and offer reminders.
    # A hidden follow-up must not displace the next visible enquiry deadline.
    if not sale:
        return
    if opp:
        yield at_end(opp.next_on), "sale"
    for q in live(item):
        yield at_end(q.valid_until), "validity"
        r = released(q)
        if r and (day := r.follow_on or r.replied_on):
            yield at_end(day), "feedback"
    for q in item.alternatives:
        if revision(q):
            yield at_end(released(q).replied_on), "revision"


def project(item, now, *, role):
    case = getattr(item, "rfq", None) or RfqFile(version=0)
    opp = getattr(item, "opportunity", None)
    rep = holder(item)
    stage = phase(item, case, opp, timezone.localdate(now))
    active = stage not in CLOSED
    issued = min((r.created_at for q in item.alternatives if (r := released(q))), default=None)
    first, via = min(
        (
            (t, k)
            for t, k in (
                (case.contacted_at, "external"),
                (item.first_question, "portal"),
                (issued, "quote"),
            )
            if t
        ),
        default=(None, None),
    )
    sale = role in SALES
    due, clock = min(clocks(item, case, stage, first, issued, opp, sale=sale), default=(None, None))
    urgent = "none"
    if due:
        remaining = due - now.astimezone(UTC)
        urgent = (
            "late"
            if remaining < timedelta()
            else "soon"
            if remaining <= timedelta(minutes=case.warning_minutes)
            else "on_time"
        )
    route = {k: item.fields.get(k, "") for k in ("mode", "direction", "origin", "destination")}
    winner = next(
        (q.shipment for q in item.alternatives if q.state == "won" and hasattr(q, "shipment")), None
    )
    step = STEPS.get(stage, "|")
    if active and not rep:
        step = "确认承接人并跟踪接手。|Confirm who will handle this enquiry and follow up on acceptance."
    elif active and clock == "reply":
        step = "核实需求并回复客户，留存首次响应依据。|Verify the request and record your first response."
    elif active and clock == "follow" and case.next_step and sale:
        step = [case.next_step, case.next_step]
    row = dict(
        id=item.pk,
        number=item.number,
        subject=item.subject,
        version=item.version,
        edition=item.edition,
        customer=item.customer_id,
        customer_name=item.customer.name if item.customer_id else "",
        sender=item.sender,
        channel=source(item),
        received_at=item.created_at,
        stage=stage,
        active=active,
        owner=rep.pk if rep else None,
        owner_name=person(rep) if rep else "",
        next_step=step.split("|") if isinstance(step, str) else step,
        due=due,
        clock=clock,
        urgency=urgent,
        reply_due=case.reply_due,
        price_due=case.price_due,
        initial_due=case.initial_due,
        first_at=first,
        first_via=via,
        issued_at=issued,
        shipment=dict(id=winner.pk, number=winner.number) if winner else None,
        **route,
    )
    if sale:
        row.update(
            file=case.pk,
            quotes=len(item.alternatives),
            loss=(opp.outcome.get("reason") if opp and opp.phase == "lost" else case.loss),
            opportunity=opp.pk if opp else None,
            owner_missing=bool(active and manager(item) and manager(item).owner_id and not rep),
        )
    return row
