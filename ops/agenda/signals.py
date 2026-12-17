# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cached_property
from heapq import nsmallest

from django.utils import timezone
from rest_framework import serializers

from ..access import STAFF
from ..boards.forms import pair

GROUPS = {
    "freight": "运输|Transport",
    "air": "空运|Air",
    "sea": "海运|Ocean",
    "docs": "单证|Documents",
    "money": "结算|Finance",
    "sales": "委托与报价|Sales",
    "plan": "智能方案|Plans",
    "task": "团队任务|Tasks",
}
END_OF_DAY = datetime.max.replace(tzinfo=UTC)


def repeated_offset(local):
    """Only a repeated wall minute needs its UTC offset to identify the deadline."""
    if local.utcoffset() != local.replace(fold=1 - local.fold).utcoffset():
        return local.isoformat(timespec="minutes")[16:]
    return ""


@dataclass
class Context:
    req: object
    now: datetime

    @property
    def today(self):
        return self.now.date()

    @cached_property
    def instant(self):
        # Same-zone datetime comparison and arithmetic ignore a repeated hour.
        return self.now.astimezone(UTC)

    @property
    def role(self):
        return self.req.member.role

    @property
    def ws(self):
        return self.req.workspace

    @cached_property
    def book(self):
        from ..ownership.read import Book

        return Book(self.ws, self.instant)

    @cached_property
    def serving(self):
        return {pk: member.role for pk, member in self.book.people.items()}

    def signal(
        self,
        obj,
        kind,
        group,
        label,
        path,
        why,
        step,
        *,
        priority=2,
        due=None,
        owner=None,
        owner_roles=STAFF,
        review=False,
        refs=(),
        **extra,
    ):
        if owner and self.serving.get(owner) not in owner_roles:
            owner = None
        moment = None
        if isinstance(due, datetime):
            moment = timezone.localtime(due, self.now.tzinfo)
            late = moment.astimezone(UTC) < self.instant
            if offset := repeated_offset(moment):
                extra["utc_offset"] = offset
            due = moment.date()
        else:
            late = due and due < self.today
        deadline = "late" if late else "today" if due == self.today else "future" if due else "none"
        return dict(
            key=f"{kind}.{obj.number}.{obj.pk}",
            kind=kind,
            group=group,
            number=obj.number,
            id=obj.pk,
            path=path,
            priority=priority,
            due=due,
            at=moment.isoformat() if moment else None,
            window=deadline,
            owner=owner,
            mine=bool(owner and owner == self.req.member.pk),
            review=review,
            label=pair(label),
            why=pair(why),
            step=pair(step),
            refs=list(dict.fromkeys(str(x) for x in refs if x)),
            **extra,
        )


class Filters(serializers.Serializer):
    scope = serializers.ChoiceField(choices=["", "mine", "review", "unowned"], default="")
    window = serializers.ChoiceField(
        choices=["", "due", "late", "today", "future", "none"], default=""
    )
    nature = serializers.ChoiceField(choices=["", "task", "signal"], default="")
    group = serializers.ChoiceField(choices=["", *GROUPS], default="")
    priority = serializers.ChoiceField(choices=["", "0", "1", "2"], default="")
    q = serializers.CharField(max_length=120, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)
    order = serializers.ChoiceField(choices=["", "time"], default="")
    from_on = serializers.DateField(required=False)
    through = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs.get("from_on", date.min) > attrs.get("through", date.max):
            raise serializers.ValidationError("结束日期不得早于起始日期。")
        return attrs


def score(row, chronological=False):
    deadline = row["due"] or date.max
    # For date-only commitments do not invent a midnight deadline.
    clock = datetime.fromisoformat(row["at"]) if row["at"] else END_OF_DAY
    priority = row["priority"]
    if chronological:
        return (deadline, clock, priority, not row["mine"], row["key"])
    return (
        priority,
        row["kind"] != "mismatch",
        not row["mine"],
        deadline,
        clock,
        not row["review"],
        row["key"],
    )


def matches(row, terms):
    if not terms:
        return True
    text = " ".join(
        [
            row["number"],
            row.get("title") or "",
            row.get("customer") or "",
            *row["refs"],
            *row["label"],
            *row["why"],
            *row["step"],
        ]
    ).casefold()
    return all(t in text for t in terms)


def rank(row, params):
    by_time = params.get("order") == "time"
    late_first = params.get("window") == "due" and not by_time
    return (late_first and row["window"] != "late", score(row, by_time))


def nature(row):
    # A risk and its open follow-up already share one entry in the queue.
    return "task" if row["kind"] == "task" or row.get("task") else "signal"


def select(stream, params, size=30, *, observe=None):
    form = Filters(data=params)
    form.is_valid(raise_exception=True)
    f = form.validated_data
    stop = f["page"] * size
    terms = f["q"].casefold().split()
    groups = Counter()
    scopes = Counter()
    windows = Counter()
    levels = Counter()
    types = Counter()
    through_today = f["window"] == "due"
    start, end = f.get("from_on"), f.get("through")

    def passing():
        for row in stream:
            # The signal already carries the local day of any timed deadline.
            if (start or end) and (
                not row["due"] or (start and row["due"] < start) or (end and row["due"] > end)
            ):
                continue
            kind = nature(row)
            if (f["nature"] and f["nature"] != kind) or not matches(row, terms):
                continue
            scope = [k for k in ("mine", "review") if row[k]]
            if row.get("responsibility", {}).get("capacity") == "dispatch" or (
                not row["owner"] and not row["review"]
            ):
                scope.append("unowned")
            in_window = (
                not f["window"]
                or row["window"] == f["window"]
                or (through_today and row["window"] in ("late", "today"))
            )
            in_level = not f["priority"] or str(row["priority"]) == f["priority"]
            basic = in_window and in_level
            group = not f["group"] or row["group"] == f["group"]
            personal = not f["scope"] or f["scope"] in scope
            if basic and group:
                scopes.update(["all", *scope])
            if basic and personal:
                groups.update(["all", row["group"]])
            if group and personal:
                if in_level:
                    windows.update(["all", row["window"]])
                if in_window:
                    levels.update(["all", row["priority"]])
                if basic:
                    types[kind] += 1
                    if observe:
                        observe(row)
                    yield row

    results = nsmallest(stop, passing(), key=lambda row: rank(row, f))
    return dict(
        results=results[stop - size :],
        count=groups[f["group"] or "all"],
        scopes=dict(scopes),
        windows=dict(windows),
        levels=dict(levels),
        types=dict(types),
        groups=[
            dict(code=k, label=pair(name), count=groups[k])
            for k, name in GROUPS.items()
            if groups[k] or f["group"] == k
        ],
    )
