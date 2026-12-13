# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recognize a pending supplier cost once and clear it on the actual invoice."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ..access import FINANCE, LEADS, Conflict, next_number, record_event, revise
from ..charge_sources import with_sources
from ..models import Charge
from ..money import formatted, require_amount
from ..records import ReadRecords, text_input
from . import lock
from .models import CostAccrual
from .service import eligible


def clear(req, c, day):
    a = CostAccrual.objects.filter(charge=c, state="open").first()
    if not a:
        return
    lock.check(req, max(a.service_on, day))
    revise(
        a,
        state="cleared",
        closed_on=max(a.service_on, day),
        closed_by=req.member,
        actual=c.amount,
        invoice=c.invoice,
    )
    record_event(
        req,
        a,
        "clear",
        invoice=c.invoice,
        amount=c.amount,
        variance=c.amount - a.amount,
        closed_on=a.closed_on,
    )


class Item(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1)
    amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001"))


class Recognize(serializers.Serializer):
    service_on = serializers.DateField()
    due_on = serializers.DateField()
    items = Item(many=True, allow_empty=False, max_length=100)
    evidence = serializers.CharField(max_length=300)


def accrue(req):
    form = Recognize(data=req.data)
    form.is_valid(raise_exception=True)
    d = dict(form.validated_data)
    lines = d.pop("items")
    ids = {x["charge"] for x in lines}
    if len(ids) != len(lines):
        raise ValidationError("同一费用只能计提一次。")
    ws = req.workspace
    lock.check(req, d["service_on"])
    if d["service_on"] > timezone.localdate() or d["due_on"] < d["service_on"]:
        raise ValidationError("请核对已发生的服务日期和预计收单日。")
    if (
        CostAccrual.objects.filter(workspace=ws, charge_id__in=ids)
        .filter(Q(closed_on=None) | Q(closed_on__gt=d["service_on"]))
        .exists()
    ):
        raise Conflict("该费用已有未清预提或服务日期与原预提重叠。")
    rows = with_sources(Charge.objects.filter(workspace=ws), ws).in_bulk(ids)
    if len(rows) != len(ids) or any(rows[x["charge"]].version != x["version"] for x in lines):
        raise Conflict()
    results = []
    for x in lines:
        c = rows[x["charge"]]
        eligible(c)
        if c.direction != "AP":
            raise ValidationError("成本预提仅限单票应付费用。")
        amount = require_amount(x["amount"], c.currency)
        a = CostAccrual.objects.create(
            workspace=ws,
            charge=c,
            number=next_number(ws, "AC"),
            amount=amount,
            estimate=c.amount,
            actor=req.member,
            **d,
        )
        revise(c, amount=amount)
        record_event(
            req,
            a,
            "accrue",
            charge=c.number,
            estimate=a.estimate,
            amount=amount,
            service_on=a.service_on,
            evidence=a.evidence,
        )
        record_event(req, c, "accrue", number=a.number, before=a.estimate, amount=amount)
        results.append(a.pk)
    return results


def status_as_of(a, day):
    from datetime import date

    events = [v for v in a.contacts if v["date"] <= str(day)]
    due = date.fromisoformat(events[-1]["due"]) if events else a.due_on
    state = "open" if not a.closed_on or a.closed_on > day else a.state
    return events, due, state


def data(a, day):
    c = a.charge
    events, due, state = status_as_of(a, day)
    closed = state != "open"
    return dict(
        id=a.pk,
        number=a.number,
        version=a.version,
        charge=c.pk,
        charge_number=c.number,
        shipment=c.shipment_id,
        job=c.shipment.number,
        party=c.party,
        currency=c.currency,
        item=c.item,
        state=state,
        actual_state=a.state,
        service_on=a.service_on,
        due_on=due,
        overdue=state == "open" and due < day,
        actor=a.actor.user.username,
        evidence=a.evidence,
        contacts=events,
        estimate=formatted(a.estimate, c.currency),
        amount=formatted(a.amount, c.currency),
        closed_on=a.closed_on if closed else None,
        closed_by=a.closed_by.user.username if closed else "",
        invoice=a.invoice if closed else "",
        reason=a.reason if closed else "",
        actual=formatted(a.actual, c.currency) if state == "cleared" else None,
        variance=formatted(a.actual - a.amount, c.currency) if state == "cleared" else None,
    )


class Summary(serializers.BaseSerializer):
    def to_representation(self, instance):
        return data(instance, timezone.localdate())


def cutoff(req):
    day = serializers.DateField().run_validation(
        req.query_params.get("as_of", str(timezone.localdate()))
    )
    if day > timezone.localdate():
        raise ValidationError("请选择不晚于今天的截止日。")
    return day


class Accruals(ReadRecords):
    commercial_only = True
    write_roles = FINANCE
    action_roles = {"release": LEADS}
    serializer_class = Summary
    queryset = CostAccrual.objects.select_related(
        "charge__shipment", "actor__user", "closed_by__user"
    )
    lookup_fields = (
        "number",
        "charge__number",
        "charge__shipment__number",
        "charge__party",
        "charge__item",
    )
    filters = {
        "party": "charge__party",
        "currency": "charge__currency",
        "shipment": "charge__shipment_id",
        "charge": "charge_id",
    }
    order = ("due_on", "id")

    def list(self, request):
        day = cutoff(request)
        state = serializers.ChoiceField(
            choices=("all", "open", "cleared", "released", "overdue")
        ).run_validation(request.query_params.get("state", "open"))
        q = self.filter_queryset(self.get_queryset()).filter(service_on__lte=day)
        if term := request.query_params.get("q", "").strip()[:120]:
            # A later invoice must not be discoverable in an earlier cut.
            match = Q(closed_on__lte=day, invoice__icontains=term)
            for key in self.lookup_fields:
                match |= Q(**{key + "__icontains": term})
            q = q.filter(match)
        if state in ("open", "overdue"):
            q = q.filter(Q(closed_on=None) | Q(closed_on__gt=day))
        elif state != "all":
            q = q.filter(state=state, closed_on__lte=day)
        totals = defaultdict(
            lambda: dict(
                open=Decimal(0),
                overdue=Decimal(0),
                cleared=Decimal(0),
                variance=Decimal(0),
                released=Decimal(0),
            )
        )
        records = []
        # Keep the sort key in memory. Only hydrate users and shipment details for one page.
        brief = (
            q.select_related(None)
            .select_related("charge")
            .only(
                "amount", "actual", "state", "due_on", "closed_on", "contacts", "charge__currency"
            )
        )
        for item in brief.iterator(chunk_size=400):
            _, due, stage = status_as_of(item, day)
            late = stage == "open" and due < day
            if state == "overdue" and not late:
                continue
            target = totals[item.charge.currency]
            target[stage] += item.amount
            if late:
                target["overdue"] += item.amount
            if stage == "cleared":
                target["variance"] += item.actual - item.amount
            records.append((stage != "open", due, item.pk))
        records.sort()
        ids = [entry[-1] for entry in self.paginate_queryset(records)]
        entries = self.get_queryset().in_bulk(ids)
        portion = [data(entries[i], day) for i in ids if i in entries]
        return Response(
            dict(
                as_of=day,
                count=len(records),
                results=portion,
                totals={
                    code: {k: formatted(v, code) for k, v in cells.items()}
                    for code, cells in sorted(totals.items())
                },
            )
        )

    def create(self, request):
        ids = accrue(request)
        return Response(
            dict(
                count=len(ids),
                results=self.get_serializer(self.get_queryset().filter(pk__in=ids), many=True).data,
            ),
            status=201,
        )

    @action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        a = self.get_object()
        c = a.charge
        eligible(c)
        if a.state != "open" or a.amount != c.amount:
            raise Conflict()
        reason = text_input(request, "reason")
        day = timezone.localdate()
        lock.check(request, day)
        revise(c, amount=a.estimate)
        revise(
            a,
            state="released",
            closed_by=request.member,
            closed_on=day,
            reason=reason,
        )
        record_event(request, c, "unaccrue", before=a.amount, amount=c.amount, number=a.number)
        record_event(request, a, "release", reason=reason)
        return self.saved(a)

    @action(detail=False, methods=["post"])
    def follow(self, request):
        class Row(serializers.Serializer):
            id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
            version = serializers.IntegerField(min_value=1)

        details = Row(data=request.data.get("items"), many=True, allow_empty=False, max_length=100)
        details.is_valid(raise_exception=True)
        lines = details.validated_data
        ids = {x["id"] for x in lines}
        entries = self.get_queryset().filter(state="open").in_bulk(ids)
        if len(lines) != len(entries) or any(
            entries[row["id"]].version != row["version"] for row in lines
        ):
            raise Conflict()
        if len({(a.charge.party, a.charge.currency) for a in entries.values()}) != 1:
            raise ValidationError("请按同一供应商和币种催单。")
        due = serializers.DateField().run_validation(request.data.get("due_on"))
        if due < timezone.localdate():
            raise ValidationError("下次跟进时间不能早于今天。")
        memo = dict(
            actor=request.user.username,
            date=str(timezone.localdate()),
            due=str(due),
            evidence=text_input(request, "evidence"),
        )
        for a in entries.values():
            revise(a, contacts=[*a.contacts, memo])
            record_event(request, a, "follow", **memo)
        return Response(dict(count=len(entries)))
