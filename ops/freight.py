# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shipment packing details, planned legs and hand-offs on the same file."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import operator_hooks as optional
from . import product
from .access import OPERATIONS, record_event, revise
from .directory.references import DirectorySerializer
from .models import CargoLine, Leg, Role, Stage
from .money import require_amount
from .movement import REVIEWED, Category, Mode
from .records import EditRecords, RecordSerializer, ensure_open, text_input
from .regions import COUNTRY_CODES


def active(rows):
    return [item for item in rows if not item.void_reason]


def cargo_summary(rows):
    rows = active(rows)
    return {
        "lines": len(rows),
        "packages": sum(d.packages for d in rows),
        "weight": format(sum(d.weight for d in rows), ".3f"),
        "volume": format(sum(d.volume for d in rows), ".3f"),
    }


def verify_cargo(job, rows=None):
    lines = active(job.cargo_lines.all() if rows is None else rows)
    if job.category in REVIEWED and not any(
        line.category == job.category and line.clearance_ref for line in lines
    ):
        raise ValidationError("本票货物需要专项复核，请在对应货物明细记录凭据。")
    if not lines:
        return
    amounts = cargo_summary(lines)
    for key in ("packages", "weight", "volume"):
        value = getattr(job, key)
        if value is None and key == "volume" and not Decimal(amounts[key]):
            continue
        if value != Decimal(amounts[key]):
            raise ValidationError({key: "货物明细与单票不符，请核对总数。"})


def verify_legs(job, rows=None):
    legs = active(job.legs.all() if rows is None else rows)
    if job.mode == Mode.MULTIMODAL and len({leg.mode for leg in legs}) < 2:
        raise ValidationError("多式联运需要至少两种运输方式，请先安排分段。")
    if not legs:
        return
    if job.mode != Mode.MULTIMODAL and job.mode not in {leg.mode for leg in legs}:
        raise ValidationError("全程分段应包含单票主运输方式。")
    previous = None
    for seq, leg in enumerate(legs, 1):
        if seq != leg.sequence or leg.origin != (previous.destination if previous else job.origin):
            raise ValidationError("分段须从第 1 段连续排列，起讫地点须衔接。")
        if previous and leg.depart_at < previous.arrive_at:
            raise ValidationError("本段启运不能早于上段到达。")
        previous = leg
    if previous.destination != job.destination:
        raise ValidationError("末段到达地点与单票不符。")


def editable(job, cargo):
    from .air.guards import linked

    ensure_open(job)
    from .carriage.guards import child

    child(job, cargo)
    optional.uncommitted(job)
    if job.hub_plans.exclude(state="void").exists():
        raise ValidationError("枢纽已预留该票运力，请在联运计划中管理分段。")
    if cargo:
        optional.cargo(job)
    if linked(job):
        raise ValidationError("航空档案已核对，请在航空作业中管理配载和各段。")
    if cargo:
        from .sea.guards import protect_cargo

        protect_cargo(job)
        if job.stage not in (Stage.DRAFT, Stage.BOOKED):
            raise ValidationError("货物资料已锁定。")
    elif job.stage != Stage.DRAFT:
        raise ValidationError("订舱确认后分段已锁定。")


class ChildSerializer(DirectorySerializer):
    class Meta(RecordSerializer.Meta):
        read_only_fields = RecordSerializer.Meta.read_only_fields + ("void_reason",)

    def validate(self, attrs):
        super().validate(attrs)
        job = self.value(attrs, "shipment")
        if self.instance and (self.instance.void_reason or self.instance.shipment_id != job.pk):
            raise ValidationError("不能更改已作废的条目或跨票转移。")
        # A preview can validate child fields against an unsaved shipment.
        # Every write goes through the scoped parent lookup again.
        if job.pk is not None:
            editable(job, self.Meta.model == CargoLine)
        return attrs


class CargoSerializer(ChildSerializer):
    class Meta(ChildSerializer.Meta):
        model = CargoLine

    def validate(self, attrs):
        super().validate(attrs)

        def get(key):
            return self.value(attrs, key)

        if get("net") is not None and get("net") > get("weight"):
            raise ValidationError({"net": "净重不能大于毛重。"})
        if get("planned_unit") is not None and get("planned_unit") > get("shipment").quantity:
            raise ValidationError({"planned_unit": "单元序号应在本票计划数量内。"})
        if get("country") not in COUNTRY_CODES:
            raise ValidationError({"country": "请选择原产地。"})
        if bool(get("currency")) != (get("value") is not None):
            raise ValidationError({"value": "货值和币种须一并填写。"})
        if get("currency") and (
            not self.instance
            or self.instance.currency != get("currency")
            or self.instance.value != get("value")
        ):
            try:
                require_amount(get("value"), get("currency"), positive=False)
            except ValidationError as exc:
                raise ValidationError({"value": exc.detail}) from exc
        low, high = get("temp_min"), get("temp_max")
        if low is not None or high is not None or get("category") == Category.COLD:
            if low is None or high is None or low > high:
                raise ValidationError({"temp_max": "请核对温度下限与上限。"})
        if get("category") in REVIEWED and not get("clearance_ref"):
            raise ValidationError({"clearance_ref": "请提供专项复核依据或文件编号。"})
        dims = [get(key) for key in ("length_cm", "width_cm", "height_cm")]
        if any(dims):
            if not all(dims):
                raise ValidationError("请同时填写长、宽、高。")
            with localcontext() as precision:
                precision.prec = 48
                volume = dims[0] * dims[1] * dims[2] * get("packages") / Decimal(1000000)
                rounded = volume.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            if rounded >= Decimal(10) ** 8:
                raise ValidationError("体积超出范围。")
            attrs["volume"] = rounded
        elif get("volume") is None:
            raise ValidationError({"volume": "请填写总体积或单件尺寸。"})
        return attrs


class LegSerializer(ChildSerializer):
    class Meta(ChildSerializer.Meta):
        model = Leg
        read_only_fields = ChildSerializer.Meta.read_only_fields + (
            "arrived_at",
            "departed_at",
            "dispatch_evidence",
            "arrival_evidence",
            "departed_by",
            "arrived_by",
        )

    def validate(self, attrs):
        super().validate(attrs)
        if self.value(attrs, "mode") == Mode.MULTIMODAL:
            raise ValidationError({"mode": "每一段须指定实际运输方式。"})
        if self.value(attrs, "depart_at") >= self.value(attrs, "arrive_at"):
            raise ValidationError({"arrive_at": "预计到达须晚于预计启运。"})
        return attrs


class ChildRecords(EditRecords):
    filters = {"shipment": "shipment_id"}

    def touch(self, item):
        job = item.shipment
        revise(job)
        if isinstance(item, CargoLine):
            from .brokerage.service import on_job

            on_job(self.request, job)
        from .dossiers.declaration import on_job as declaration_change

        declaration_change(self.request, job)
        record_event(
            self.request,
            job,
            "items",
            resource_name=item._meta.model_name,
            record=item.pk,
            version=item.version,
            operation=self.action,
        )

    def perform_create(self, serializer):
        super().perform_create(serializer)
        self.touch(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        self.touch(serializer.instance)

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        item = self.get_object()
        editable(item.shipment, isinstance(item, CargoLine))
        if item.void_reason:
            raise ValidationError("记录已作废。")
        reason = text_input(request, "reason")
        revise(item, void_reason=reason)
        self.touch(item)
        record_event(request, item, "void", item.shipment.number, reason=reason)
        return self.saved(item)


class Cargo(ChildRecords):
    write_roles = (*OPERATIONS, Role.WAREHOUSE, Role.CUSTOMS)
    queryset = CargoLine.objects.select_related("shipment")
    serializer_class = CargoSerializer
    search_fields = ("sku", "goods", "lot", "serial", "shipment__number", "hs_code")
    order = ("id",)


class Legs(ChildRecords):
    write_roles = (*OPERATIONS, Role.DISPATCH)
    queryset = Leg.objects.select_related("shipment")
    serializer_class = LegSerializer
    order = ("sequence", "id")
    search_fields = ("service", "reference", "shipment__number", "carrier")

    @action(detail=True, methods=["post"])
    def event(self, request, pk=None):
        leg = self.get_object()
        kind = serializers.ChoiceField(choices=["depart", "arrive"]).run_validation(
            request.data.get("kind")
        )
        when = serializers.DateTimeField().run_validation(request.data.get("when"))
        evidence = text_input(request, "evidence")
        handoff(request, leg, kind, when, evidence)
        self.touch(leg)
        return Response(self.get_serializer(leg).data)


def handoff(request, leg, kind, when, evidence, *, order=None):
    job = leg.shipment
    if not order:
        from .carriage.guards import operator

        operator(job, "main", leg)
    if (
        product.tracked(request.workspace, "river")
        and leg.river_orders.exclude(state="void").exists()
    ):
        raise ValidationError("请在内河作业核实本段实绩。")
    if (
        product.tracked(request.workspace, "rail")
        and leg.rail_orders.exclude(state="void").exists()
    ):
        raise ValidationError("请在铁路作业核实本段实绩。")
    if hasattr(leg, "passage"):
        raise ValidationError("请在枢纽班次完成发运与分拨。")
    if leg.void_reason or job.stage != Stage.DEPARTED:
        raise ValidationError("请先登记单票启运，仅在途业务可办交接。")
    if (
        when > timezone.now()
        or job.milestones.filter(occurred_on__gt=timezone.localdate(when)).exists()
    ):
        raise ValidationError("实际时间不能在将来或早于全程启运日期。")
    previous = (
        job.legs.filter(sequence__lt=leg.sequence, void_reason="").order_by("-sequence").first()
    )
    from .advance.guards import guard as advance

    if kind == "depart" or leg.destination == job.destination:
        advance(job, kind, when)
        from .operator_hooks import transit_gate

        transit_gate(job, kind, when)
    if kind == "depart":
        from .controls.service import guard

        guard(job, day=timezone.localdate(when))
        if not previous:
            from .carriage.guards import start_haul

            start_haul(job, when)
        if leg.departed_at or (
            previous and (not previous.arrived_at or previous.arrived_at > when)
        ):
            raise ValidationError("本段已启运或上一段尚未完成交接。")
        revise(leg, departed_at=when, departed_by=request.member, dispatch_evidence=evidence)
    else:
        if not leg.departed_at or leg.departed_at > when or leg.arrived_at:
            raise ValidationError("请按实际启运、到达的时间顺序登记一次。")
        revise(leg, arrived_at=when, arrived_by=request.member, arrival_evidence=evidence)
    record_event(request, leg, kind, job.number, when=when, evidence=evidence)
