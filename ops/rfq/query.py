# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read a whole company scope once, group before pagination, retain filterable evidence."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from heapq import nsmallest

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import DESK, SALES, require
from ..metrics.query import instant
from ..movement import Direction, Mode
from ..sales.models import LOST
from .progress import STAGES, project, records

LENSES = (
    "all",
    "open",
    "mine",
    "unowned",
    "soon",
    "late",
    "today",
    "no_reply",
    "no_quote",
    "closed",
    "issued",
)
SIZE = 30


class Selection(s.Serializer):
    scope = s.ChoiceField(choices=LENSES, default="all")
    q = s.CharField(max_length=120, allow_blank=True, default="")
    stage = s.ChoiceField(choices=tuple(STAGES), allow_blank=True, default="")
    channel = s.ChoiceField(
        choices=("portal", "mail", "desk", "studio"), allow_blank=True, default=""
    )
    owner = s.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    customer = s.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    mode = s.ChoiceField(choices=Mode.choices, allow_blank=True, default="")
    direction = s.ChoiceField(choices=Direction.choices, allow_blank=True, default="")
    origin = s.RegexField(r"^[a-zA-Z0-9]{2,5}$", required=False, allow_blank=True)
    destination = s.RegexField(r"^[a-zA-Z0-9]{2,5}$", required=False, allow_blank=True)
    loss = s.ChoiceField(choices=LOST, required=False, allow_blank=True)
    from_on = s.DateField(required=False)
    through = s.DateField(required=False)
    order = s.ChoiceField(choices=("due", "recent", "oldest"), default="due")
    page = s.IntegerField(min_value=1, max_value=1000000, default=1)

    def validate(self, attrs):
        start = attrs.get("from_on", date(1900, 1, 1))
        end = attrs.get("through", date(9998, 12, 31))
        if not date(1900, 1, 1) <= start <= end <= date(9998, 12, 31):
            raise ValidationError("请核对日期。")
        return attrs


def filters(req, params):
    require(req, DESK)
    form = Selection(data=params)
    if set(params) - set(form.fields) - {"format", "lang"}:
        raise ValidationError("请核对询价筛选条件。")
    form.is_valid(raise_exception=True)
    f = form.validated_data
    if f.get("loss"):
        require(req, SALES)
    return f


def source_rows(req, f):
    source = records(req.workspace)
    if f.get("customer"):
        source = source.filter(customer_id=f["customer"])
    if start := f.get("from_on"):
        source = source.filter(created_at__gte=instant(start))
    if end := f.get("through"):
        source = source.filter(created_at__lt=instant(end + timedelta(days=1)))
    if term := f.get("q"):
        source = source.filter(
            Q(number__icontains=term)
            | Q(subject__icontains=term)
            | Q(sender__icontains=term)
            | Q(body__icontains=term)
            | Q(customer__name__icontains=term)
        )
    for k in ("mode", "direction"):
        if f.get(k):
            source = source.filter(**{"fields__" + k: f[k]})
    for k in ("origin", "destination"):
        if f.get(k):
            source = source.filter(**{"fields__" + k + "__istartswith": f[k].upper()})
    return source.order_by("-pk")


def lenses(row, req, today):
    yield "all"
    if timezone.localdate(row["received_at"]) == today:
        yield "today"
    if row["issued_at"]:
        yield "issued"
    if not row["active"]:
        yield "closed"
        return
    yield "open"
    if row["owner"] == req.member.pk:
        yield "mine"
    if not row["owner"]:
        yield "unowned"
    if row["urgency"] in ("soon", "late"):
        yield row["urgency"]
    if not row["first_at"]:
        yield "no_reply"
    if not row["issued_at"]:
        yield "no_quote"


def rank(row, order):
    if order == "due":
        return (not row["active"], row["due"] or datetime.max.replace(tzinfo=UTC), -row["id"])
    return row["id"] if order == "oldest" else -row["id"]


def browse(req, params, *, now=None, size=SIZE, observe=None):
    f = filters(req, params)
    now = now or timezone.now()
    today = timezone.localdate(now)
    counts = Counter(dict.fromkeys(LENSES, 0))
    stages = Counter()
    first = (f["page"] - 1) * size

    def selected():
        for item in source_rows(req, f).iterator(chunk_size=400):
            row = project(item, now, role=req.member.role)
            if any(f.get(k) and f[k] != row.get(k) for k in ("owner", "channel", "loss")):
                continue
            options = list(lenses(row, req, today))
            if f["scope"] in options:
                stages[row["stage"]] += 1
            if f["stage"] and f["stage"] != row["stage"]:
                continue
            counts.update(options)
            if f["scope"] not in options:
                continue
            if observe:
                observe(row)
            yield row

    rows = nsmallest(first + size, selected(), key=lambda row: rank(row, f["order"]))[first:]
    return dict(
        results=rows,
        count=counts[f["scope"]],
        counts=counts,
        stages=stages,
        page=f["page"],
        size=size,
        zone=req.workspace.time_zone,
        as_of=now,
    )
