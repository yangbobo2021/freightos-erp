# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Close and start intervals at the same instant inside the originating transaction."""

from dataclasses import asdict, dataclass
from datetime import UTC, timedelta
from uuid import uuid4

from django.db.models import Q
from django.utils import timezone

from ..foundation.fingerprints import digest
from ..foundation.roles import LEADS
from .models import DutyOffer, DutySpan
from .roster import name, resolve


def earlier(*dates):
    return min(x for x in dates if x is not None)


def evidence(span):
    return [
        span.workspace_id,
        span.resource,
        span.target,
        span.number,
        span.shipment,
        span.shipment_number,
        span.path,
        span.stage,
        str(span.phase),
        span.phase_at,
        span.since,
        span.expected,
        span.due,
        span.dispatch_by,
        span.source_due,
        span.owner_id,
        span.owner_name,
        span.allocation_id,
        span.capacity,
        span.reason,
        span.waiting,
        span.source_version,
        span.partial,
        span.actor_id,
        str(span.operation),
        span.note,
    ]


def offer_basis(span, work, sender, recipient):
    return digest(
        [evidence(span), asdict(work), sender.pk, sender.version, recipient.pk, recipient.version]
    )


def invalid_offer(offer, span, work, people):
    """An expired response window is a late response, not a silent reassignment."""
    member, sender = people.get(offer.recipient_id), people.get(offer.sender_id)
    if (
        not work.permits(member)
        or member.version != offer.recipient_version
        or not sender
        or (sender.pk != span.owner_id and sender.role not in LEADS)
    ):
        return "ineligible", "membership_changed"
    if offer.span_id != span.pk or offer.basis != offer_basis(span, work, sender, member):
        return "superseded", "source_changed"
    return None


def key(span):
    return span.resource, span.target


def current(ws, changes=None):
    rows = DutySpan.objects.filter(workspace=ws, until=None)
    if changes is not None:
        predicate = Q(pk__in=[])
        for resource, ids in changes.items():
            predicate |= Q(resource=resource, target__in=ids)
        rows = rows.filter(predicate)
    return {key(s): s for s in rows}


def decide(offer, state, actor, at, why):
    offer.state = state
    offer.decision_at = at
    offer.decision_by_id = actor
    offer.evidence = why[:500]
    offer.version += 1
    offer.save()


@dataclass
class Clock:
    workspace: object
    people: dict
    duty: object
    now: object
    actor: int | None = None
    uid: object = None
    note: str = ""
    partial: bool = False

    def replacement(
        self, work, prior=None, *, holder=None, wait=None, revised_due=None, force=False
    ):
        same = prior and work.stage == prior.stage
        holder = holder or resolve(work, self.people, self.duty, prior if same else None)
        person = holder.person
        now = self.now.astimezone(UTC)
        if prior:
            now = max(now, prior.since)
        phase_at = prior.phase_at if same else now
        nominal = work.deadline or phase_at + timedelta(minutes=self.duty.follow_minutes)
        expected = prior.expected if same else nominal
        if same and work.deadline == prior.source_due:
            nominal = prior.due
        due = revised_due or nominal
        dispatch_by = None
        if holder.capacity == "dispatch":
            dispatch_by = (
                prior.dispatch_by
                if prior and prior.dispatch_by
                else now + timedelta(minutes=self.duty.dispatch_minutes)
            )
        if wait is None:
            wait = prior.waiting if same else work.waiting
        if (
            same
            and not force
            and (
                prior.owner_id,
                prior.allocation_id,
                prior.capacity,
                prior.reason,
                prior.source_due,
                prior.due,
                prior.dispatch_by,
                prior.waiting,
                prior.shipment,
                prior.path,
            )
            == (
                person.pk,
                work.allocation,
                holder.capacity,
                holder.reason,
                work.deadline,
                due,
                dispatch_by,
                wait,
                work.shipment,
                work.path,
            )
        ):
            return None
        return DutySpan(
            workspace=self.workspace,
            resource=work.resource,
            target=work.target,
            number=work.number,
            shipment=work.shipment,
            shipment_number=work.shipment_number,
            path=work.path,
            stage=work.stage,
            phase=prior.phase if same else uuid4(),
            phase_at=phase_at,
            since=now,
            expected=expected,
            due=due,
            dispatch_by=dispatch_by,
            source_due=work.deadline,
            owner_id=person.pk,
            owner_name=name(person),
            allocation_id=work.allocation,
            capacity=holder.capacity,
            reason=holder.reason,
            waiting=wait,
            source_version=work.version,
            partial=prior.partial if same else self.partial,
            actor_id=self.actor,
            operation=self.uid,
            note=self.note[:500],
        )

    def close(self, old, reason, at=None):
        old.until = max(at or self.now, old.since)
        old.end_reason = reason
        old.end_operation = self.uid
        old.version += 1
        old.updated_at = timezone.now()

    def replace(self, old, new, reason):
        self.close(old, reason, new.since)
        old.save()
        for offer in DutyOffer.objects.filter(workspace=self.workspace, span=old, state="pending"):
            decide(offer, "superseded", self.actor, old.until, reason)
        new.save()
        return new

    def sync(self, previous, items):
        finished = []
        started = []
        for work in items:
            old = previous.pop((work.resource, work.target), None)
            new = self.replacement(work, old)
            if new is None:
                continue
            if old:
                end = (
                    "stage"
                    if new.phase != old.phase
                    else "holder"
                    if old.owner_id != new.owner_id
                    else "changed"
                )
                self.close(old, end, new.since)
                finished.append(old)
            started.append(new)
        for old in previous.values():
            self.close(old, "completed")
            finished.append(old)
        if finished:
            DutySpan.objects.bulk_update(
                finished,
                ["until", "end_reason", "end_operation", "version", "updated_at"],
                batch_size=150,
            )
            for offer in DutyOffer.objects.filter(
                workspace=self.workspace, span__in=finished, state="pending"
            ):
                decide(offer, "superseded", self.actor, self.now, "source_changed")
        if started:
            DutySpan.objects.bulk_create(started, batch_size=150)
        if finished or started:
            return digest(
                [[[d.pk, d.until, d.end_reason] for d in finished], [evidence(d) for d in started]]
            )
        return ""
