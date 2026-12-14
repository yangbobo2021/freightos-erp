# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local ocean booking comparisons. Each live booking is excluded from its own reference."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import islice

from django.db.models.fields.json import KT
from django.utils import timezone

from ..boards.freight import canonical_digest
from ..money import rounded
from ..sea.models import CarrierRequest
from .desk import hours
from .query import instant

DAYS = 90
MIN_TAIL = 10


def local(value):
    return timezone.localtime(value).isoformat(timespec="minutes")


def show(hours):
    return str(rounded(hours, 2)) if hours is not None else None


def key(b):
    c = b.consol
    return c.carrier, c.origin, c.destination


@dataclass(frozen=True, slots=True)
class Observation:
    booking: int
    number: str
    record: int
    revision: int
    submitted: datetime
    answered: datetime
    result: str
    elapsed: Decimal

    def data(self):
        return dict(
            booking=self.booking,
            number=self.number,
            revision=self.revision,
            submitted=local(self.submitted),
            answered=local(self.answered),
            reply=self.result,
            hours=show(self.elapsed),
        )


@dataclass(frozen=True, slots=True)
class Reference:
    n: int
    yes: int
    no: int
    change: int
    median: Decimal | None
    p90: Decimal | None

    @property
    def rate(self):
        return Decimal(100 * self.yes) / self.n if self.n else None

    def data(self):
        return dict(
            count=self.n,
            accepted=self.yes,
            rejected=self.no,
            amend=self.change,
            median=show(self.median),
            p90=show(self.p90),
            percent=show(self.rate),
        )


class Cohort:
    """Rank replies once per lane. Skip a self observation in constant time."""

    def __init__(self, observations):
        self.rows = observations
        self.tally = Counter(v.result for v in observations)
        self.ranked = sorted(observations, key=lambda x: (x.elapsed, x.booking))
        self.index = {r.booking: i for i, r in enumerate(self.ranked)}
        self.digest = canonical_digest(
            [
                (r.record, r.booking, r.revision, r.submitted, r.answered, r.result)
                for r in observations
            ]
        )

    def reference(self, booking_id):
        index = self.index.get(booking_id)
        exclude = index is not None
        n = len(self.ranked) - int(exclude)
        counts = self.tally.copy()
        if exclude:
            counts[self.ranked[index].result] -= 1

        def value(pos):
            return self.ranked[pos + int(exclude and pos >= index)].elapsed

        median = (value((n - 1) // 2) + value(n // 2)) / 2 if n else None
        p90 = value((9 * n - 1) // 10) if n >= MIN_TAIL else None
        return Reference(n, counts["accept"], counts["reject"], counts["change"], median, p90)

    def sample(self, pk, offset, limit):
        rows = (r for r in self.rows if r.booking != pk)
        return [r.data() for r in islice(rows, offset, offset + limit)]


EMPTY = Cohort([])


def history(ws, day, scope=None):
    end = instant(day)
    first = instant(day - timedelta(days=DAYS))
    rows = (
        CarrierRequest.objects.filter(
            workspace=ws,
            booking__workspace=ws,
            booking__partner_space=False,
            kind="book",
            reply__in=("accept", "change", "reject"),
            at__gte=first,
            at__lt=end,
            reply_time__lt=end,
        )
        .exclude(submitted_via="verified")
        .exclude(replied_via="verified")
        .annotate(
            line_name=KT("snapshot__carrier"),
            start_port=KT("snapshot__origin"),
            end_port=KT("snapshot__destination"),
        )
    )
    if scope:
        rows = rows.filter(
            snapshot__carrier=scope[0], snapshot__origin=scope[1], snapshot__destination=scope[2]
        )
    data = defaultdict(list)
    for row in (
        rows.order_by("-at", "-pk")
        .values_list(
            "pk",
            "booking_id",
            "booking__number",
            "seq",
            "line_name",
            "start_port",
            "end_port",
            "at",
            "reply_time",
            "reply",
        )
        .iterator(chunk_size=400)
    ):
        (
            pk,
            booking,
            number,
            revision,
            line_name,
            start_port,
            end_port,
            submitted,
            answered,
            result,
        ) = row
        elapsed = hours(submitted, answered)
        if elapsed is not None:
            data[(line_name, start_port, end_port)].append(
                Observation(booking, number, pk, revision, submitted, answered, result, elapsed)
            )
    return {group: Cohort(rows) for group, rows in data.items()}
