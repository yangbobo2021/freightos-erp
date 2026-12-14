# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Select live forwarding commitments and the existing work that can resolve them."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Prefetch

from ..boards.freight import canonical_digest
from ..models import Task
from ..sea.models import Booking, CarrierRequest
from ..sea.service import AWAITING, DEVIATION, path
from .desk import hours
from .query import instant
from .sea_history import EMPTY, MIN_TAIL, Cohort, history, key, local, show

LIVE = ("requested", "change", "confirmed", "cancelling")


def bookings(ws):
    pending = CarrierRequest.objects.filter(workspace=ws, reply="pending").only(
        "booking_id", "kind", "seq", "at", "version"
    )
    return (
        Booking.objects.filter(workspace=ws, state__in=LIVE)
        .select_related("consol")
        .prefetch_related(Prefetch("requests", queryset=pending, to_attr="pending"))
    )


def tasks(ws, rows):
    result = defaultdict(list)
    items = (
        Task.objects.filter(
            workspace=ws,
            managed=True,
            work_link__in=[path(b) for b in rows],
            source__in=(AWAITING, DEVIATION),
            completed_at=None,
        )
        .select_related("owner__user")
        .order_by("due_on", "pk")
    )
    for t in items:
        result[t.work_link].append(
            dict(
                id=t.pk,
                number=t.number,
                owner=t.owner.user.get_username() if t.owner and t.owner.active else "",
                due=str(t.due_on),
                priority=t.priority,
                version=t.version,
                source=t.source,
            )
        )
    return result


@dataclass(slots=True)
class Review:
    booking: Booking
    day: date
    cohort: Cohort
    work: list

    @property
    def signature(self):
        b = self.booking
        return canonical_digest(
            b.workspace_id,
            b.pk,
            b.version,
            b.state,
            b.partner_space,
            b.consol_id,
            b.consol.version,
            key(b),
            b.consol.etd,
            b.consol.cutoff,
            self.day,
            self.cohort.digest,
            self.work,
            [(p.pk, p.kind, p.at, p.version) for p in b.pending],
        )

    def evaluate(self):
        b = self.booking
        c = b.consol
        cutoff = c.cutoff or c.etd
        ref = self.cohort.reference(b.pk)
        pending = b.pending[0] if b.pending and not b.partner_space else None
        elapsed = hours(pending.at, instant(self.day)) if pending else None
        if pending and elapsed is None:
            elapsed = 0
        flags = []
        late = c.etd < self.day
        missed = bool(c.cutoff and c.cutoff < self.day and b.state != "confirmed")
        soon = b.state != "confirmed" and self.day <= cutoff <= self.day + timedelta(days=1)
        deviation = any(w["source"] == DEVIATION for w in self.work)
        slow = None
        if pending and pending.kind == "book" and ref.p90 is not None:
            slow = elapsed > ref.p90
        for test, flag in (
            (late, "late"),
            (missed, "missed"),
            (b.state == "change", "correct"),
            (deviation and b.state != "change", "revision"),
            (soon, "soon"),
            (slow, "slow"),
        ):
            if test:
                flags.append(flag)
        return ref, flags, elapsed, slow

    def data(self):
        b = self.booking
        c = b.consol
        ref, flags, elapsed, slow = self.evaluate()
        pending = b.pending[0] if b.pending and not b.partner_space else None
        return dict(
            number=b.number,
            booking=b.pk,
            customer_ref=b.service_ref,
            source=path(b),
            carrier=c.carrier,
            origin=c.origin,
            destination=c.destination,
            etd=str(c.etd),
            cutoff=str(c.cutoff) if c.cutoff else None,
            vessel=c.vessel,
            voyage=c.voyage,
            state=b.state,
            partner=b.partner_space,
            reference=ref.data(),
            enough=ref.n >= MIN_TAIL,
            flags=flags,
            wait=show(elapsed),
            slow=slow,
            work=self.work,
            submission=dict(kind=pending.kind, at=local(pending.at), revision=pending.seq)
            if pending
            else None,
        )


def examine(ws, booking, day):
    lane = key(booking)
    cohort = history(ws, day, lane).get(lane, EMPTY)
    work = tasks(ws, [booking])[path(booking)]
    return Review(booking, day, cohort, work)
