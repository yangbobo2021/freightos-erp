# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Project only affected business identities. A roster change reconciles the full live set."""

from collections import defaultdict
from datetime import UTC
from itertools import chain
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from ..foundation.fingerprints import digest
from ..foundation.models import Workspace
from ..foundation.roles import LEADS
from .catalog import EXCHANGE, catalogue, model
from .ledger import Clock, current, decide, offer_basis
from .models import DutyOffer, DutyRoster
from .roster import roster, serving
from .sources import fetch

# Each changed child refreshes both its former and its current parent.
PARENTS = {
    "rfqfile": ("enquiry", "enquiry_id"),
    "opportunity": ("enquiry", "enquiry_id"),
    "clientquestion": ("enquiry", "enquiry_id"),
    "supplierbid": ("enquiry", "enquiry_id"),
    "quoterelease": ("quote", "quote_id"),
    "quote": ("enquiry", "enquiry_id"),
    "shipment": ("consol", "consol_id"),
    "planassignment": ("brief", "plan_id"),
    "taskallocation": ("task", "task_id"),
    "payment": ("charge", "charge_id"),
    "billline": ("freightbill", "bill_id"),
    "billcontact": ("freightbill", "bill_id"),
    "supplierlink": ("supplierpacket", "source_id"),
    "suppliercorrection": ("supplierpacket", "source_id"),
    "portinvoice": ("supplierpacket", "packet_id"),
}


def touched(ws, changes):
    ids = defaultdict(set)
    old = {}
    for cls, items in changes.items():
        k = cls._meta.model_name
        if k in catalogue() or k in PARENTS:
            ids[k].update(items)
            old[k] = items
    for child in (
        "rfqfile",
        "opportunity",
        "clientquestion",
        "supplierbid",
        "quoterelease",
        "quote",
        "shipment",
        "planassignment",
        "taskallocation",
        "payment",
        "billline",
        "billcontact",
        "supplierlink",
        "suppliercorrection",
        "portinvoice",
    ):
        if not ids.get(child):
            continue
        parent, field = PARENTS[child]
        related = (
            model(child)
            .objects.filter(workspace=ws, pk__in=ids[child])
            .values_list(field, flat=True)
        )
        before = [getattr(o, field) for o in old.get(child, {}).values() if o]
        ids[parent].update(filter(None, chain(related, before)))

    def children(parent, child, fk):
        if ids.get(parent):
            ids[child].update(
                model(child)
                .objects.filter(workspace=ws, **{fk + "__in": ids[parent]})
                .values_list("pk", flat=True)
            )

    children("enquiry", "supplierbid", "enquiry_id")
    children("enquiry", "quote", "enquiry_id")
    children("shipment", "leg", "shipment_id")
    children("shipment", "document", "shipment_id")
    children("booking", "oceanbill", "booking_id")
    children("freightbill", "supplierlink", "bill_id")
    if ids.get("supplierlink"):
        ids["supplierpacket"].update(
            model("supplierlink")
            .objects.filter(workspace=ws, pk__in=ids["supplierlink"])
            .values_list("source_id", flat=True)
        )
    if ids.get("charge"):
        ids["freightbill"].update(
            model("billline")
            .objects.filter(workspace=ws, charge_id__in=ids["charge"], reserved=True)
            .values_list("bill_id", flat=True)
        )
    from .derived import settlement_changes

    settlement_changes(ws, ids, old)
    return {k: targets for k, targets in ids.items() if targets and k in catalogue()}


def reconcile(clock, targets=None):
    ws = clock.workspace
    previous = current(ws, targets)
    if targets is None:
        # Include pre-upgrade rows, even when they had never been explicitly assigned.
        targets = {k: None for k, spec in catalogue().items() if spec.allowed(ws)}

    def items():
        from .exchange import exchange_work

        linked = {}
        for key, ids in sorted(targets.items()):
            if key in EXCHANGE or key == "officetransfer":
                linked[key] = ids
            else:
                yield from fetch(ws, key, ids, clock.now, clock.people)
        if linked:
            yield from exchange_work(ws, linked)

    offers = {
        (o.span.resource, o.span.target): o
        for o in DutyOffer.objects.filter(workspace=ws, state="pending").select_related("span")
    }
    invalidated = []

    def checked():
        for work in items():
            # A contact can revise an enquiry without changing its stage or
            # clock. Do not leave an offer exposed that can no longer be accepted.
            if offer := offers.get((work.resource, work.target)):
                member = clock.people.get(offer.recipient_id)
                sender = clock.people.get(offer.sender_id)
                if (
                    not work.permits(member)
                    or member.version != offer.recipient_version
                    or not sender
                    or (sender.pk != offer.span.owner_id and sender.role not in LEADS)
                ):
                    decide(offer, "ineligible", clock.actor, clock.now, "membership_changed")
                elif offer.basis != offer_basis(offer.span, work, sender, member):
                    decide(offer, "superseded", clock.actor, clock.now, "source_changed")
                if offer.state != "pending":
                    invalidated.append((offer.pk, offer.state))
            yield work

    stamp = clock.sync(previous, checked() if offers else items())
    return digest([stamp, sorted(invalidated)]) if invalidated else stamp


def record(request, operation, changes, events):
    from .exchange import affected, project_partner

    if not changes and not any(
        e.resource in ("officetransfer", "officelink", "handover", "dossier") for e in events
    ):
        return False
    changed = {m._meta.model_name for m in changes}
    full = bool(changed & {"membership", "dutyroster"})
    ws = (
        request.workspace
        if request.workspace.pk == operation.workspace_id
        else Workspace.objects.get(pk=operation.workspace_id)
    )
    targets = None if full else touched(ws, changes)
    destinations = affected(ws, changes, events)
    local = destinations.pop(ws.pk, set())
    if not full and local:
        targets.update({k: local for k in ("officetransfer", *EXCHANGE)})
    if not full and not targets and not destinations:
        return False
    actor = getattr(request, "member", None)
    actor_id = actor.pk if actor and actor.workspace_id == ws.pk else None
    with timezone.override(ZoneInfo(ws.time_zone)):
        people = serving(ws)
        duty = roster(ws, people, save=True)
        clock = Clock(
            ws, people, duty, operation.happened_at.astimezone(UTC), actor_id, operation.uid
        )
        stamp = reconcile(clock, targets) if full or targets else ""
        if stamp:
            operation.context = {**operation.context, "duty_digest": stamp}
        partner = project_partner(operation, destinations)
        return bool(stamp or partner)


@transaction.atomic
def bootstrap(pk, *, force=False):
    ws = Workspace.objects.select_for_update().get(pk=pk)
    if not force and DutyRoster.objects.filter(workspace=ws).exists():
        return False
    with timezone.override(ZoneInfo(ws.time_zone)):
        people = serving(ws)
        duty = roster(ws, people, save=True)
        clock = Clock(
            ws, people, duty, timezone.now(), partial=True, note="历史接管|Existing work taken over"
        )
        reconcile(clock)
    return True


def provision():
    for pk in (
        Workspace.objects.exclude(pk__in=DutyRoster.objects.values("workspace_id"))
        .order_by("pk")
        .values_list("pk", flat=True)
    ):
        bootstrap(pk)
