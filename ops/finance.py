# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError

from . import product
from .access import FINANCE, LEADS, record_event, revise, scoped
from .billing import account
from .billing.identity import check_reference
from .charge_sources import ensure_editable, manual, origin, with_sources
from .directory.references import DirectorySerializer
from .ledger import received, reverse_allocations, settle
from .models import Charge, Payment, Role
from .money import AmountOutput, formatted, require_amount
from .movement import CostStage
from .records import CreateRecords, RecordSerializer, ensure_open, text_input


def summarize(charges):
    """Keep original currencies. An estimate is not an outstanding invoice."""
    totals = defaultdict(
        lambda: {
            key: Decimal("0.00")
            for key in ("ar", "ap", "margin", "unpaid_ar", "unpaid_ap", "paid_ar", "paid_ap")
        }
    )
    for charge in charges:
        if charge.state == "void":
            continue
        row = totals[charge.currency]
        side = charge.direction.lower()
        row[side] += charge.amount
        row["margin"] = row["ar"] - row["ap"]
        if charge.state != "estimated":
            paid = received(charge)
            row["paid_" + side] += paid
            row["unpaid_" + side] += charge.amount - paid
    return {
        key: {k: formatted(v, key) for k, v in values.items()}
        for key, values in sorted(totals.items())
    }


class PaymentSerializer(AmountOutput, RecordSerializer):
    bank_share = serializers.SerializerMethodField()

    def get_bank_share(self, obj):
        from .billing.snapshot import bank_share

        return bank_share(obj)

    remittance_number = serializers.CharField(
        source="remittance.number", read_only=True, default=""
    )
    actor_name = serializers.CharField(source="actor.user.username", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Payment


class ChargeSerializer(AmountOutput, DirectorySerializer):
    procurement = serializers.SerializerMethodField()

    def get_procurement(self, obj):
        if obj.direction != "AP":
            return
        for line in obj.contract_costs.all():
            if line.active:
                check = line.decision
                plan = check.draw.plan
                return dict(
                    number=plan.number,
                    link=f"/work/capacity-plans/{plan.pk}",
                    revision=check.revision,
                )

    carrier_order = serializers.SerializerMethodField()

    def get_carrier_order(self, obj):
        for p in obj.carrier_prices.all():
            if p.state == "posted":
                return dict(
                    number=p.order.number,
                    link=f"/work/carrier-orders/{p.order_id}",
                    revision=p.revision,
                )

    service = serializers.SerializerMethodField()

    def get_service(self, obj):
        if entry := getattr(obj, "service_posting", None):
            case = entry.plan.case
            return dict(
                number=case.number,
                link=f"/work/service-cases/{case.pk}",
                revision=entry.plan.revision,
            )

    origin = serializers.SerializerMethodField()

    def get_origin(self, obj):
        data = origin(obj)
        if (
            data
            and data.get("state") in ("opening", "returned")
            and self.context["request"].member.role not in (*FINANCE, Role.AUDITOR)
        ):
            return dict(link="", number="", held=data["held"], state=data["state"])
        if (
            data
            and data.get("state") in ("opening", "returned")
            and getattr(self.context.get("view"), "action", None) == "retrieve"
        ):
            from .opening.evidence import charge_reference

            data["prior_job"] = charge_reference(obj.opening_balance)
        if data and not product.has_access(self.context["request"].workspace, data["link"]):
            return {**data, "link": ""}
        return data

    payments = PaymentSerializer(many=True, read_only=True)
    shipment_number = serializers.CharField(source="shipment.number", read_only=True, default="")
    paid = serializers.SerializerMethodField()
    outstanding = serializers.SerializerMethodField()

    class Meta(RecordSerializer.Meta):
        model = Charge
        extra_kwargs = {"shipment": {"required": True, "allow_null": False}}
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "state",
            "invoice",
            "due_on",
            "void_reason",
        )

    def get_paid(self, obj):
        return formatted(received(obj), obj.currency)

    def get_outstanding(self, obj):
        return formatted(obj.amount - received(obj) if obj.state == "invoiced" else 0, obj.currency)

    def validate(self, attrs):
        super().validate(attrs)
        attrs["amount"] = require_amount(attrs["amount"], attrs["currency"])
        return attrs

    def validate_shipment(self, obj):
        ensure_open(obj)
        return obj


class Charges(CreateRecords):
    commercial_only = True
    queryset = Charge.objects.prefetch_related(
        "payments__actor__user", "payments__remittance", "payments__bank_share"
    )

    def get_queryset(self):
        from django.db.models import Prefetch

        from .carriage.models import CarrierPrice
        from .contracts.models import ProcurementLine

        return (
            with_sources(super().get_queryset(), self.request.workspace)
            .select_related("service_posting__plan__case")
            .prefetch_related(
                Prefetch(
                    "contract_costs",
                    ProcurementLine.objects.filter(workspace=self.request.workspace, active=True)
                    .select_related("decision__draw__plan")
                    .only(
                        "charge_id", "active", "decision__revision", "decision__draw__plan__number"
                    ),
                ),
                Prefetch(
                    "carrier_prices",
                    CarrierPrice.objects.filter(state="posted")
                    .select_related("order")
                    .only("state", "revision", "charge_id", "order__number"),
                ),
            )
        )

    serializer_class = ChargeSerializer
    write_roles = FINANCE
    action_roles = {"void": LEADS, "reverse": LEADS}
    search_fields = (
        "item",
        "number",
        "party",
        "invoice",
        "shipment__number",
        "shipment__customer_name",
        "shipment__hbl",
        "shipment__reference",
    )
    filters = {
        "shipment": "shipment_id",
        "party": "party",
        "direction": "direction",
        "state": "state",
        "currency": "currency",
        "cost_stage": "cost_stage",
    }

    def perform_create(self, serializer):
        self.prefix = serializer.validated_data["direction"]
        super().perform_create(serializer)
        job = serializer.instance.shipment
        record_event(self.request, job, "charge", charge=serializer.instance.number)

    def filter_queryset(self, query):
        query = super().filter_queryset(query)
        if not self.detail and self.request.query_params.get("payable") == "1":
            query = (
                query.filter(state="invoiced")
                .exclude(funds_lines__active=True)
                .exclude(opening_balance__held=True)
            )
        if not self.detail and self.request.query_params.get("available") == "1":
            query = query.filter(
                state="estimated", shipment_id__isnull=False, pass_through=False
            ).exclude(bill_lines__reserved=True)
        if not self.detail and self.request.query_params.get("unaccrued") == "1":
            query = (
                query.filter(
                    state="estimated", shipment_id__isnull=False, pass_through=False, direction="AP"
                )
                .exclude(accruals__state="open")
                .exclude(bill_lines__reserved=True)
            )
        if not self.detail and self.request.query_params.get("charge"):
            from .access import positive_id

            query = query.filter(pk=positive_id(self.request.query_params["charge"]))
        if not self.detail and self.request.query_params.get("overdue") == "1":
            query = query.filter(state="invoiced", due_on__lt=timezone.localdate())
        return query

    @action(detail=True, methods=["post"])
    def classify(self, request, pk=None):
        charge = self.get_object()
        if not charge.shipment_id or charge.state == "void" or charge.pass_through:
            raise ValidationError("仅可对有效单票的自营费用标记发生环节。")
        if charge.state == "estimated" and charge.bill_lines.filter(reserved=True).exists():
            raise ValidationError("费用已列入在办账单，请先完成或退回账单。")
        choice = serializers.ChoiceField(choices=CostStage.choices).run_validation(
            request.data.get("cost_stage")
        )
        reason = text_input(request, "reason", 300)
        previous = charge.cost_stage
        if previous == choice:
            raise ValidationError("费用发生环节没有变化。")
        revise(charge, cost_stage=choice)
        record_event(request, charge, "classify", before=previous, cost_stage=choice, reason=reason)
        return self.saved(charge)

    @action(detail=True, methods=["post"])
    def invoice(self, request, pk=None):
        charge = self.get_object()
        manual(charge)
        ensure_editable(charge)
        if charge.state != "estimated":
            raise ValidationError("仅预估费用可登记账单。")
        invoice = text_input(request, "invoice", 100)
        due = serializers.DateField().run_validation(request.data.get("due_on"))
        check_reference(request.workspace, charge.direction, charge.party, invoice, manual=True)
        revise(charge, state="invoiced", invoice=invoice, due_on=due)
        when = (
            serializers.DateField().run_validation(request.data["issue_on"])
            if request.data.get("issue_on")
            else None
        )
        entry = account.invoice(request, charge, when)
        record_event(
            request,
            charge,
            "invoice",
            invoice=invoice,
            due=due,
            amount=charge.amount,
            issue_on=entry.effective_on,
            inferred=entry.inferred,
        )
        return self.saved(charge)

    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        charge = self.get_object()
        ensure_editable(charge)
        if charge.state != "invoiced":
            raise ValidationError("请先登记尚未结清的账单。")
        amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001")).run_validation(
            request.data.get("amount")
        )
        paid_on = serializers.DateField().run_validation(request.data.get("paid_on"))
        reference = text_input(request, "reference", 100)
        settle(request, [(charge, amount)], paid_on, reference, amount)
        return self.saved(charge)

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        charge = self.get_object()
        ensure_editable(charge)
        payment = scoped(request, Payment, request.data.get("payment"))
        if payment.charge_id != charge.pk or payment.reversed_reason:
            raise ValidationError("核销流水不属于本账单或已冲销。")
        if hasattr(payment, "bank_share"):
            raise ValidationError("异币收付须按原分摊整笔冲回，请核对实际流水。")
        reverse_allocations(request, [payment], text_input(request, "reason"), payment.remittance)
        return self.saved(charge)

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        charge = self.get_object()
        manual(charge)
        ensure_editable(charge)
        if charge.carrier_prices.filter(state="posted").exists():
            raise ValidationError("请从承运委托核对并解除费用归属。")
        if charge.funds_lines.filter(active=True).exists():
            raise ValidationError("请先撤回此费用的付款申请。")
        if charge.accruals.filter(state="open").exists():
            raise ValidationError("撤回待收单预提前不能作废此费用。")
        if charge.state == "void" or received(charge):
            raise ValidationError("账单已作废或有未冲销流水。")
        if charge.state == "invoiced":
            account.write(request, charge, "void", -charge.amount)
        revise(charge, state="void", void_reason=text_input(request, "reason"))
        record_event(request, charge, "void", reason=charge.void_reason)
        return self.saved(charge)
