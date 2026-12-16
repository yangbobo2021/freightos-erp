# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import pricing
from .access import LEADS, SALES, Conflict, next_number, positive_id, record_event, revise
from .contracts import space
from .correspondence import require_current
from .directory.references import DirectorySerializer, on_conversion, price_party
from .documents import inherit_attachments
from .models import Charge, Quote, Rate, RateSource, Shipment
from .money import digits, unit_text
from .movement import TARIFF_FIELDS
from .ratefiles import READERS
from .records import EditRecords, RecordSerializer, text_input
from .rfq import purchase
from .sales import offers, presentation
from .sales import service as pipeline
from .workflow import trigger


class PriceSerializer(DirectorySerializer):
    def to_representation(self, obj):
        result = super().to_representation(obj)
        for field in ("buy", "sell", "minimum_buy", "minimum_sell"):
            result[field] = unit_text(getattr(obj, field))
        return result

    def validate_breaks(self, value):
        return pricing.normalize_breaks(value)

    def validate(self, attrs):
        super().validate(attrs)
        if self.value(attrs, "breaks"):
            if self.value(attrs, "basis") not in ("kg", "chargeable"):
                raise ValidationError({"breaks": "重量档适用于毛重或计费重量。"})
            if not self.value(attrs, "buy") or not self.value(attrs, "sell"):
                raise ValidationError({"breaks": "请提供正数基础价。"})
        return attrs


class RateSerializer(PriceSerializer):
    contract = serializers.SerializerMethodField()

    def get_contract(self, instance):
        return space.summary(getattr(instance, "agreement", None))

    class Meta(RecordSerializer.Meta):
        model = Rate

    def validate(self, attrs):
        super().validate(attrs)
        if self.instance and hasattr(self.instance, "agreement"):
            raise ValidationError("协议价请在客户协议中提交新版本。")
        if self.value(attrs, "valid_from") > self.value(attrs, "valid_until"):
            raise ValidationError({"valid_until": "有效期结束日早于生效日。"})
        return attrs


class Rates(EditRecords):
    commercial_only = True
    write_roles = SALES
    prefix = "R"
    queryset = Rate.objects.select_related("agreement__quota__pool", "agreement__quota__customer")
    serializer_class = RateSerializer
    filters = {
        "origin": "origin",
        "mode": "mode",
        "direction": "direction",
        "category": "category",
        "basis": "basis",
        "destination": "destination",
        "equipment": "equipment",
        "currency": "currency",
        "active": "active",
    }
    search_fields = ("origin", "destination", "carrier", "number")
    order = ("currency", "buy", "id")

    def retrieve(self, request, *args, **kwargs):
        result = super().retrieve(request, *args, **kwargs)
        if request.member.role in READERS:
            result.data["imported_from"] = (
                RateSource.objects.filter(
                    workspace=request.workspace,
                    source__workspace=request.workspace,
                    rate_id=result.data["id"],
                )
                .values("row", "source_id", "source__filename")
                .first()
            )
        return result

    def filter_queryset(self, query):
        query = super().filter_queryset(query)
        if not self.detail:
            client = self.request.query_params.get("customer")
            if client:
                query = query.filter(space.private_rates(positive_id(client)))
            else:
                query = query.filter(agreement__isnull=True)
        if not self.detail and self.request.query_params.get("current") == "1":
            today = timezone.localdate()
            query = query.filter(active=True, valid_from__lte=today, valid_until__gte=today)
        return query


class QuoteSerializer(PriceSerializer):
    source_changed = serializers.BooleanField(read_only=True)
    opportunity = serializers.SerializerMethodField()

    def get_opportunity(self, obj):
        item = pipeline.related(obj)
        if item:
            return dict(
                id=item.pk,
                version=item.version,
                number=item.number,
                title=item.title,
                commitment=item.commitment,
            )

    def create(self, validated_data):
        quote = super().create(validated_data)
        pipeline.on_quote_create(self.context["request"], quote, self.initial_data)
        offers.connect(self.context["request"], quote)
        return quote

    def update(self, instance, validated_data):
        if item := pipeline.related(instance):
            if validated_data.get("customer", instance.customer).pk != item.customer_id:
                raise ValidationError("不可更改已关联机会的报价客户。")
        quote = super().update(instance, validated_data)
        purchase.confirm(quote)
        pipeline.changed(self.context["request"], quote, "amend")
        return quote

    breakdown = serializers.SerializerMethodField()

    def get_breakdown(self, instance):
        return pricing.breakdown(instance)

    totals = serializers.SerializerMethodField()

    def get_totals(self, instance):
        return pricing.totals(instance)

    def validate_surcharges(self, value):
        return pricing.normalize_lines(value)

    shipment_id = serializers.IntegerField(source="shipment.pk", read_only=True, default=None)

    class Meta(RecordSerializer.Meta):
        model = Quote
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "state",
            "approved_at",
            "approved_by",
            "approval_note",
            "customer_snapshot",
            "cargo_snapshot",
            "contract_snapshot",
            "precisions",
            "accepted_at",
            "acceptance",
        )

    def validate(self, attrs):
        super().validate(attrs)
        if self.instance:
            require_current(self.instance)
        if self.instance and self.instance.state not in ("draft", "rejected"):
            raise ValidationError("已批准或终止的报价不能直接改价。")
        customer = self.value(attrs, "customer")
        if not customer.active:
            raise ValidationError({"customer": "该客户已停用。"})
        enquiry = self.value(attrs, "enquiry")
        if enquiry and (
            enquiry.state in ("archived", "won")
            or (enquiry.customer_id and enquiry.customer_id != customer.pk)
        ):
            raise ValidationError({"enquiry": "委托已关闭或客户不符。"})
        if enquiry:
            if not enquiry.reviewed_by_id:
                raise ValidationError({"enquiry": "请先复核原始委托。"})
            if not self.instance:
                prior = self.initial_data.get("enquiry_version")
                if prior is not None and str(prior) != str(enquiry.version):
                    raise ValidationError({"enquiry": "客户委托已更新，请重新核对后报价。"})
                if enquiry.edition and prior is None:
                    raise ValidationError({"enquiry": "请核实补件后的最新委托版本。"})
                attrs["enquiry_edition"] = enquiry.edition
                attrs["cargo_snapshot"] = {
                    k: enquiry.fields[k]
                    for k in ("shipper", "consignee", "packages", "volume", "weight", "incoterm")
                    if enquiry.fields.get(k)
                }
        today = timezone.localdate()
        if self.value(attrs, "valid_until") < today:
            raise ValidationError({"valid_until": "报价已过期。"})
        if not self.value(attrs, "sell") or not self.value(attrs, "buy"):
            raise ValidationError("买价与卖价需大于零。")
        rate = self.value(attrs, "rate")
        if rate:
            expected = self.initial_data.get("rate_version")
            if expected is not None and str(rate.version) != str(expected):
                raise ValidationError({"rate": "该运价已更新，请重新选择后再报价。"})
            if not rate.active or not rate.valid_from <= today <= rate.valid_until:
                raise ValidationError({"rate": "运价尚未生效或已过期。"})
            if rate.breaks and self.value(attrs, "sell") != rate.sell:
                raise ValidationError({"sell": "分档运价请整体引用，需要调整时请改为手动报价。"})
            if "breaks" not in attrs and (not self.instance or rate != self.instance.rate):
                attrs["breaks"] = rate.breaks
            for key in TARIFF_FIELDS:
                if self.value(attrs, key) != getattr(rate, key):
                    raise ValidationError({"rate": "运价已变更或航线不匹配，请重新选择。"})
            if self.value(attrs, "valid_until") > rate.valid_until:
                raise ValidationError({"valid_until": "报价须在运价有效期内。"})
        if not self.instance and enquiry:
            for key in ("weight", "volume"):
                if key not in attrs and enquiry.fields.get(key):
                    attrs[key] = self.fields[key].run_validation(enquiry.fields[key])
        if rate and hasattr(rate, "agreement") and "surcharges" not in attrs and not self.instance:
            attrs["surcharges"] = rate.agreement.extras
        provisional = Quote(
            customer=customer,
            ready_on=self.value(attrs, "ready_on"),
            **{
                key: self.value(attrs, key)
                for key in (*TARIFF_FIELDS, "quantity", "sell", "surcharges", "weight", "volume")
            },
        )
        attrs["contract_snapshot"] = (space.commercial(rate, provisional) if rate else None) or {}
        presentation.terms(self, attrs, rate, enquiry)
        offers.check_source(self, attrs)
        totals = pricing.breakdown(provisional)
        attrs["precisions"] = {item["currency"]: digits(item["currency"]) for item in totals}
        if any(not Decimal(totals[0][key]) for key in ("sell", "buy")):
            raise ValidationError("实际运费收付均须大于零。")
        original = (
            self.instance
            and self.instance.customer_id == customer.pk
            and "customer" not in self.initial_data.get("references", {})
        )
        if original:
            attrs["customer_snapshot"] = self.instance.customer_snapshot
        else:
            chosen = attrs.get("directory", {}).get("customer", {})
            branch = chosen.get("site", {})
            attrs["customer_snapshot"] = {
                k: (branch.get(k) if k in ("address", "contact", "email") else None)
                or chosen.get(k, getattr(customer, k))
                for k in ("name", "contact", "email", "address", "terms_days")
            }
        attrs.update(state="draft", approval_note="", approved_by=None, approved_at=None)
        if self.instance and "enquiry" in attrs and self.instance.enquiry != attrs["enquiry"]:
            raise ValidationError("不能更改来源委托。")
        return attrs


def register_quote(request, form):
    quote = form.save(workspace=request.workspace, number=next_number(request.workspace, "Q"))
    record_event(request, quote, "create")
    if quote.enquiry:
        revise(quote.enquiry, state="quoted", customer=quote.customer)
        record_event(request, quote.enquiry, "quote", quote=quote.number)
    return quote


class QuoteDetail(QuoteSerializer):
    sourcing = serializers.SerializerMethodField()

    def get_sourcing(self, obj):
        if self.context["request"].member.role in SALES and (
            selection := getattr(obj, "selection", None)
        ):
            bid = selection.bid
            return dict(
                number=bid.number,
                supplier=bid.supplier,
                service=bid.service,
                reason=selection.reason,
            )
        return None

    exchange = serializers.SerializerMethodField()

    def get_exchange(self, obj):
        return offers.describe(obj)


def convert(request, quote, evidence, *, order=None):
    from .portal.models import FreightRequest
    from .portal.reservations import OPEN

    live = FreightRequest.objects.filter(
        workspace=request.workspace, release__quote=quote, state__in=OPEN
    ).first()
    if live != order:
        raise Conflict("已有关联客户订舱委托，请在客户订舱工作台核实并转单。")
    presentation.current(quote)
    if quote.state != "approved" or quote.valid_until < timezone.localdate():
        raise ValidationError("请使用已批准且未过期的报价。")
    if not quote.customer.active:
        raise ValidationError("客户已停用。")
    enquiry = quote.enquiry
    if enquiry and enquiry.state in ("won", "archived"):
        raise ValidationError("该委托已转单或归档。")
    opportunity = pipeline.validate_conversion(request, quote)
    contract = space.confirm(quote)
    workspace = request.workspace
    cargo = dict(quote.cargo_snapshot)
    if quote.direction == "import":
        cargo.setdefault("consignee", quote.customer_snapshot["name"])
    elif quote.direction in ("export", "domestic"):
        cargo.setdefault("shipper", quote.customer_snapshot["name"])
    for k in ("weight", "volume"):
        if getattr(quote, k) is not None:
            cargo[k] = getattr(quote, k)
    fields = {}
    if order:
        from .portal.reservations import checked

        fields = checked(order).cargo
        for k in ("shipper", "consignee", "incoterm", "weight", "volume", "packages"):
            if fields.get(k):
                cargo[k] = fields[k]
    job = Shipment.objects.create(
        workspace=workspace,
        number=next_number(workspace, "S"),
        quote=quote,
        customer=quote.customer,
        customer_name=quote.customer_snapshot["name"],
        directory=on_conversion(quote, cargo),
        **cargo,
        origin=quote.origin,
        mode=quote.mode,
        direction=quote.direction,
        category=quote.category,
        destination=quote.destination,
        equipment=quote.equipment,
        quantity=quote.quantity,
        goods=fields.get("goods") or quote.goods,
        ready_on=order.ready_on if order else quote.ready_on,
        accepted_due=order.deliver_by if order else None,
        owner=request.member,
        reference=order.reference if order else quote.number,
    )
    if contract:
        tariff = quote.rate.agreement
        space.draw(request, tariff.quota, job, contract, evidence, tariff)
    record_event(request, job, "conversion", quote=quote.number)
    for index, line in enumerate(pricing.entries(quote)):
        for direction, price, party in [
            ("AR", line["sell"], job.customer_name),
            ("AP", line["buy"], line["party"]),
        ]:
            if not price:
                continue
            directory = price_party(quote, direction, party)
            if direction == "AP":
                party, directory = purchase.payable(quote, party, directory)
            charge = Charge.objects.create(
                workspace=workspace,
                number=next_number(workspace, direction),
                shipment=job,
                direction=direction,
                party=party,
                directory=directory,
                item=line["item"],
                cost_stage="carriage" if index == 0 else "unclassified",
                currency=line["currency"],
                amount=price,
            )
            record_event(
                request,
                charge,
                "estimate",
                shipment=job.number,
                amount=charge.amount,
                quote=quote.number,
            )
    offers.conversion(request, quote, evidence)
    revise(quote, state="won", acceptance=evidence, accepted_at=timezone.now())
    record_event(request, quote, "accept", shipment=job.number, evidence=evidence)
    pipeline.conversion(request, opportunity, quote, job, evidence)
    if enquiry:
        inherit_attachments(request, enquiry, job)
        revise(enquiry, state="won")
        record_event(request, enquiry, "won", shipment=job.number)
        for other in enquiry.quotes.exclude(pk=quote.pk).exclude(state="void"):
            pipeline.check_order(other)
            revise(other, state="void")
            record_event(request, other, "void", reason="同一委托已有成交报价")
    trigger(request, job, timezone.localdate())
    return job


class Quotes(EditRecords):
    commercial_only = True
    write_roles = SALES
    action_roles = {"review": LEADS}
    prefix = "Q"
    queryset = Quote.objects.select_related(
        "shipment", "customer", "enquiry", "offer__opportunity", "rate"
    ).defer("enquiry__original")
    serializer_class = QuoteSerializer
    filters = {
        "state": "state",
        "mode": "mode",
        "direction": "direction",
        "category": "category",
        "customer": "customer_id",
        "enquiry": "enquiry_id",
        "rate": "rate_id",
    }
    search_fields = ("number", "customer__name", "origin", "destination", "carrier")

    def get_serializer_class(self):
        return QuoteSerializer if self.action == "list" else QuoteDetail

    @action(detail=True)
    def released_copy(self, request, pk=None):
        q = self.get_object()
        item = getattr(q, "publication", None)
        if not item:
            raise ValidationError("这份报价尚未登记出具。")
        if presentation.checksum(item.presentation) != item.digest:
            raise Conflict("对外版本与出具时的内容摘要不符。")
        return HttpResponse(
            presentation.canonical(item.presentation),
            content_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{q.number}-v{item.version_sent}.json"'
            },
        )

    @action(detail=True)
    def recipients(self, request, pk=None):
        from .portal.quotes import recipients

        return Response(recipients(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        from .portal.quotes import publish

        q = self.get_object()
        publish(request, q)
        return self.saved(q)

    @action(detail=True, methods=["post"])
    def hide(self, request, pk=None):
        from .portal.quotes import hide

        q = self.get_object()
        hide(request, q)
        return self.saved(q)

    @action(detail=True, methods=["post"])
    def issue(self, request, pk=None):
        quote = self.get_object()
        offers.issue(request, quote)
        return self.saved(quote)

    @action(detail=True, methods=["post"])
    def respond(self, request, pk=None):
        quote = self.get_object()
        offers.reply(request, quote)
        return self.saved(quote)

    @action(detail=True, methods=["post"])
    def discontinue(self, request, pk=None):
        quote = self.get_object()
        offers.close(request, quote, text_input(request, "reason"))
        return self.saved(quote)

    def perform_create(self, serializer):
        register_quote(self.request, serializer)

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        quote = self.get_object()
        require_current(quote)
        if quote.state != "draft":
            raise ValidationError("仅草稿可审批。")
        decision = serializers.ChoiceField(choices=["approved", "rejected"]).run_validation(
            request.data.get("decision")
        )
        if decision == "approved" and quote.valid_until < timezone.localdate():
            raise ValidationError("报价已过期。")
        if decision == "approved":
            presentation.current(quote)
            space.confirm(quote)
        note = text_input(
            request, "note", 500, required=decision == "rejected" or pricing.is_loss(quote)
        )
        revise(
            quote,
            state=decision,
            approved_by=request.member,
            approved_at=timezone.now(),
            approval_note=note,
        )
        record_event(
            request,
            quote,
            decision,
            note=note,
            sell=quote.sell,
            buy=quote.buy,
            currency=quote.currency,
            totals=pricing.totals(quote),
            rate_version=quote.timing.get("rate_version"),
            current_version=quote.rate.version if quote.rate_id else None,
        )
        pipeline.changed(request, quote, decision)
        return self.saved(quote)

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        quote = self.get_object()
        job = convert(request, quote, text_input(request, "evidence"))
        return Response({"id": job.pk, "number": job.number}, status=201)

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        quote = self.get_object()
        if quote.state in ("won", "void"):
            raise ValidationError("报价已结束。")
        note = text_input(request, "reason")
        pipeline.check_order(quote)
        revise(quote, state="void")
        record_event(request, quote, "void", reason=note)
        pipeline.changed(request, quote, "withdraw")
        return self.saved(quote)
