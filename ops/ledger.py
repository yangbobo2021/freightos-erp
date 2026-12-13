# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Outstanding invoices, aging and manual settlement allocation."""

from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import product
from .access import FINANCE, LEADS, Conflict, Scoped, record_event, revise
from .billing import account, allocation, payment_rules
from .charge_sources import ensure_editable, payable, with_sources
from .localization import message as localized
from .models import CURRENCIES, Charge, Payment, Remittance
from .money import AmountOutput, formatted, require_amount, rounded
from .records import Pagination, ReadRecords, RecordSerializer, text_input

ZERO = Decimal("0.00")
BUCKETS = ("current", "late30", "late60", "late90", "older")
DIRECTIONS = ("AR", "AP")


def received(charge):
    return sum((p.amount for p in charge.payments.all() if not p.reversed_reason), ZERO)


def settle(request, entries, paid_on, reference, total, *, order=None):
    """Every entry has the same bank reference, direction, party and currency."""
    if paid_on > timezone.localdate():
        raise ValidationError("收付款日期不能晚于今天。")
    payment_rules.check(request, entries, order)
    account.new_payments(request, [c for c, _ in entries], paid_on, reference)
    balances = {}
    for charge, amount in entries:
        ensure_editable(charge)
        payable(charge)
        if charge.state != "invoiced":
            raise ValidationError("请先登记尚未结清的账单。")
        balance = charge.amount - received(charge)
        if amount != balance:
            require_amount(amount, charge.currency)
        if amount > balance:
            raise ValidationError(localized("{0} 核销金额超过未结余额。", charge.number))
        balances[charge.pk] = balance
    if len(set((c.party, c.currency, c.direction) for c, _ in entries)) != 1:
        raise ValidationError("只能合并相同往来单位、币种和收付方向。")
    if total != sum(amount for _, amount in entries):
        raise ValidationError("本次实收付金额与分摊合计不符。")
    first = entries[0][0]
    group = payment_rules.bank_entry(
        request,
        first.direction,
        first.party,
        first.currency,
        reference,
        total,
        paid_on,
        internal=order is not None and order.kind == "advance",
    )
    for charge, amount in entries:
        payment = Payment.objects.create(
            workspace=request.workspace,
            charge=charge,
            amount=amount,
            paid_on=paid_on,
            reference=reference,
            actor=request.member,
            remittance=group,
        )
        account.payment(request, payment)
        revise(charge, state="paid" if amount == balances[charge.pk] else "invoiced")
        record_event(
            request,
            charge,
            "settle",
            payment=payment.pk,
            amount=amount,
            currency=charge.currency,
            reference=reference,
            remittance=group.number,
        )
    account.changed([c for c, _ in entries])
    record_event(
        request,
        group,
        "allocate",
        reference=reference,
        amount=total,
        currency=group.currency,
        items=len(entries),
    )
    return group


def reverse_allocations(request, payments, reason, group):
    if not payments:
        raise ValidationError("此流水没有有效核销。")
    for p in payments:
        charge = p.charge
        ensure_editable(charge)
        if (
            p.reversed_reason
            or p.workspace_id != request.workspace.pk
            or charge.workspace_id != request.workspace.pk
            or charge.state not in ("invoiced", "paid")
        ):
            raise ValidationError("账单已撤销或核销已冲回。")
        if (
            product.tracked(request.workspace, "customs")
            and charge.pass_through
            and (notice := getattr(charge, "duty_payable", None))
        ):
            if notice.moves.exclude(state__in=("void", "rejected")).exists():
                raise ValidationError("该付款已进入消费税运输，请先核对关联依据。")
        if (
            product.tracked(request.workspace, "liner")
            and charge.agency_movements.filter(voided="").exists()
        ):
            raise ValidationError("该核销已进入船代收支，须先核实原归集凭证。")
    for p in payments:
        charge = p.charge
        revise(p, reversed_reason=reason)
        account.payment(request, p, reverse=True)
        revise(charge, state="invoiced")
        record_event(request, charge, "reverse", payment=p.pk, reason=reason, amount=p.amount)
    if group:
        payment_rules.reversed_group(request, group, payments, reason)
        revise(group)
        record_event(
            request,
            group,
            "reverse",
            amount=sum(p.amount for p in payments),
            charges=[p.charge.number for p in payments],
            reason=reason,
        )
    account.changed([p.charge for p in payments])


class Allocation(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1)
    amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001"))


class AllocationRequest(serializers.Serializer):
    bills = allocation.Selection(many=True, allow_empty=False, max_length=100, required=False)
    paid_on = serializers.DateField()
    reference = serializers.CharField(max_length=100)
    amount = serializers.DecimalField(19, 3, min_value=Decimal("0.001"))
    items = Allocation(many=True, max_length=100, allow_empty=False)


class Allocated(AmountOutput, RecordSerializer):
    number = serializers.CharField(source="charge.number", read_only=True)
    invoice = serializers.CharField(source="charge.invoice", read_only=True)
    item = serializers.CharField(source="charge.item", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Payment


class RemittanceSerializer(AmountOutput, RecordSerializer):
    actor_name = serializers.CharField(source="actor.user.username", read_only=True)
    allocations = Allocated(many=True, read_only=True)
    effective = serializers.SerializerMethodField()
    source = serializers.CharField(source="funds_move.kind", default="bank", read_only=True)
    funds = serializers.IntegerField(source="funds_move.order_id", default=None, read_only=True)
    cash = serializers.SerializerMethodField()

    def get_cash(self, obj):
        move = getattr(obj, "funds_move", None)
        if move and move.kind == "offset":
            return formatted(0, obj.currency)
        if move and move.kind in ("advance", "refund"):
            return formatted(obj.amount, obj.currency)
        return self.get_effective(obj)

    def get_effective(self, obj):
        return formatted(
            sum((part.amount for part in obj.allocations.all() if not part.reversed_reason), ZERO),
            obj.currency,
        )

    class Meta(RecordSerializer.Meta):
        model = Remittance


class Remittances(ReadRecords):
    commercial_only = True
    queryset = Remittance.objects.select_related("actor__user", "funds_move").prefetch_related(
        "allocations__charge"
    )
    serializer_class = RemittanceSerializer
    write_roles = FINANCE
    action_roles = {"reverse": LEADS}
    search_fields = ("number", "party", "reference")
    filters = {"direction": "direction", "currency": "currency", "party": "party"}
    order = ("-paid_on", "-id")

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        group = self.get_object()
        selected = [p for p in group.allocations.all() if not p.reversed_reason]
        reverse_allocations(request, selected, text_input(request, "reason"), group)
        return self.saved(group)

    @action(detail=False, methods=["post"])
    def suggest(self, request):
        form = allocation.Preview(data=request.data)
        form.is_valid(raise_exception=True)
        return Response(allocation.plan(request, **form.validated_data))

    def create(self, request):
        form = AllocationRequest(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if "bills" in data:
            allocation.check(request, data)
        items = data["items"]
        ids = {row["charge"] for row in items}
        if len(ids) != len(items):
            raise ValidationError("同一账单不能重复分摊。")
        jobs = (
            with_sources(Charge.objects.filter(workspace=request.workspace), request.workspace)
            .prefetch_related("payments")
            .in_bulk(ids)
        )
        if len(jobs) != len(ids) or any(jobs[r["charge"]].version != r["version"] for r in items):
            raise Conflict("账单信息已变化，请刷新并重新分配。")
        entries = [(jobs[r["charge"]], r["amount"]) for r in items]
        group = settle(request, entries, data["paid_on"], data["reference"], data["amount"])
        return Response(self.get_serializer(self.get_queryset().get(pk=group.pk)).data, status=201)


def outstanding(request, direction, currency, party):
    query = Charge.objects.filter(
        workspace=request.workspace, state="invoiced", direction=direction
    )
    if currency:
        query = query.filter(currency=currency)
    if party:
        query = query.filter(party=party)
    elif term := request.query_params.get("q", "").strip():
        query = query.filter(party__icontains=term[:160])
    return (
        query.values(
            "id",
            "version",
            "number",
            "shipment",
            "shipment__number",
            "item",
            "currency",
            "party",
            "due_on",
            "invoice",
            "amount",
        )
        .annotate(
            paid=Sum("payments__amount", filter=Q(payments__reversed_reason=""), default=ZERO)
        )
        .order_by("due_on", "id")
    )


def age_band(days):
    if days <= 0:
        return "current"
    if days > 90:
        return "older"
    return BUCKETS[1 + (days - 1) // 30]


class Aging(Scoped, APIView):
    commercial_only = True

    def get(self, request):
        today = timezone.localdate()
        direction = serializers.ChoiceField(choices=DIRECTIONS).run_validation(
            request.query_params.get("direction", "AR")
        )
        currency = request.query_params.get("currency", "")
        party = request.query_params.get("party", "")
        if currency:
            currency = serializers.ChoiceField(choices=CURRENCIES).run_validation(currency)
        if party and not currency:
            raise ValidationError("对账单必须指定币种。")
        groups = {}
        totals = {}
        lines = []

        def fresh():
            return {"count": 0, "balance": ZERO, **dict.fromkeys(BUCKETS, ZERO)}

        for row in outstanding(request, direction, currency, party).iterator(chunk_size=500):
            code = row["currency"]
            days = (today - row["due_on"]).days
            bucket = age_band(days)
            paid = rounded(row["paid"], 3)
            balance = row["amount"] - paid
            group = groups.setdefault(
                (row["party"], code), {"party": row["party"], "currency": code, **fresh()}
            )
            for unit in (group, totals.setdefault(code, fresh())):
                unit[bucket] += balance
                unit["balance"] += balance
                unit["count"] += 1
            if party:
                if len(lines) >= 3000:
                    raise ValidationError(
                        "当前往来单位未结记录超过 3000 条，请先在费用列表分批处理。"
                    )
                lines.append(
                    {
                        **row,
                        "amount": formatted(row["amount"], code),
                        "paid": formatted(paid, code),
                        "balance": formatted(balance, code),
                        "days": days,
                    }
                )

        def as_money(data, currency):
            return {
                k: formatted(v, currency) if isinstance(v, Decimal) else v for k, v in data.items()
            }

        rows = sorted(
            (as_money(g, g["currency"]) for g in groups.values()),
            key=lambda g: (g["currency"], -Decimal(g["balance"]), g["party"]),
        )
        pager = Pagination()
        portion = pager.paginate_queryset(rows, request)
        return Response(
            {
                "count": len(rows),
                "results": portion,
                "totals": {k: as_money(v, k) for k, v in totals.items()},
                "date": today,
                "direction": direction,
                "party": party,
                "currency": currency,
                "lines": lines,
            }
        )
