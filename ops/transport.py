# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError

from . import operator_hooks as optional
from . import product
from .access import DESK, LEADS, OPERATIONS, STAFF, record_event, require, revise
from .air.guards import protect_master, protect_milestone, protect_shipment
from .air.models import AirFile
from .brokerage import guards as brokerage
from .care import flow as service_cases
from .carriage import guards as carriage
from .carriage import outturn
from .checks import discrepancies
from .contracts import space
from .controls import service as controls
from .directory.references import DirectorySerializer
from .dispatches import service as notices
from .dossiers import service as trade_papers
from .finance import summarize
from .followups import followups
from .freight import (
    CargoSerializer,
    LegSerializer,
    active,
    cargo_summary,
    verify_cargo,
    verify_legs,
)
from .hubs import common as hubs
from .models import Consol, Container, Document, Milestone, Role, Shipment, Stage
from .movement import (
    CONTAINERS,
    LANE_FIELDS,
    Direction,
    actual_itinerary,
    itinerary,
    next_step,
    reached,
)
from .opening.reservations import guard as opening_number
from .portal import packing, submissions
from .quality import effort as inputs
from .records import EditRecords, RecordSerializer, ensure_open, text_input
from .report_read import consistent_read
from .sea import guards as sea
from .sea.models import RELEASED as SEA_RELEASED
from .sea.models import Booking as SeaBooking
from .sea.service import progress as ocean_progress
from .workflow import trigger

FINAL = Stage.terminal()
STEPS = itinerary(Direction.EXPORT)


class ConsolSerializer(DirectorySerializer):
    shipment_count = serializers.IntegerField(read_only=True, default=0)
    air_file = serializers.IntegerField(read_only=True, default=None)
    sea_booking = serializers.IntegerField(read_only=True, default=None)

    class Meta(RecordSerializer.Meta):
        model = Consol

    def validate(self, attrs):
        super().validate(attrs)
        protect_master(self, attrs)
        opening_number(self, attrs, "mbl")
        sea.guard_master(self.instance, attrs)
        carriage.master(self.instance, attrs)
        space.check_master(self.instance, carrier=attrs.get("carrier"), departure=attrs.get("etd"))
        etd = self.value(attrs, "etd")
        cutoff = self.value(attrs, "cutoff")
        if self.value(attrs, "eta") < etd or (cutoff and cutoff > etd):
            raise ValidationError("请按截止日、预计启运日、预计到达日的先后顺序填写。")
        if self.instance:
            jobs = self.instance.shipments.exclude(stage=Stage.CANCELLED)
            if jobs.filter(stage__in=Stage.concluded()).exists():
                raise ValidationError("关联业务已结案，集运只读。")
            if jobs.exists() and any(
                k in attrs and attrs[k] != getattr(self.instance, k) for k in LANE_FIELDS
            ):
                raise ValidationError("已有业务关联，无法修改航线。")
            if jobs.exists() and any(
                k in attrs and attrs[k] != getattr(self.instance, k)
                for k in ("etd", "eta", "cutoff")
            ):
                raise ValidationError("请先通过班期变更核对受影响的单票。")
            if any(
                k in attrs and attrs[k] != getattr(self.instance, k) for k in ("vessel", "voyage")
            ) and (
                self.instance.mode in ("ocean", "river")
                and jobs.exists()
                or jobs.filter(
                    tasks__completed_at=None,
                    tasks__source__startswith=f"sailing-{self.instance.pk}-",
                ).exists()
            ):
                raise ValidationError("请通过班期变更核对运输工具、班次及未完成的通知。")
            if (
                jobs.filter(milestones__stage=Stage.DEPARTED).exists()
                and self.value(attrs, "mbl") != self.instance.mbl
            ):
                raise ValidationError("已启运的集运需要保留主单号。")
        return attrs


class Consols(EditRecords):
    write_roles = OPERATIONS
    prefix = "M"
    queryset = Consol.objects.annotate(
        shipment_count=Count("shipments", filter=~Q(shipments__stage=Stage.CANCELLED)),
        air_file=Subquery(
            AirFile.objects.filter(consol=OuterRef("pk"))
            .exclude(state="cancelled")
            .values("pk")[:1]
        ),
        sea_booking=Subquery(
            SeaBooking.objects.filter(consol=OuterRef("pk"))
            .exclude(state__in=SEA_RELEASED)
            .values("pk")[:1]
        ),
    )
    serializer_class = ConsolSerializer
    search_fields = ("number", "vessel", "voyage", "carrier", "mbl", "origin", "destination")
    filters = {k: k for k in LANE_FIELDS}
    order = ("-etd", "-id")

    def perform_update(self, serializer):
        from .brokerage.service import on_job

        before = serializer.instance.mbl
        super().perform_update(serializer)
        notices.refresh(
            self.request,
            notices.DispatchNotice.objects.filter(shipment__consol=serializer.instance),
        )
        from .dossiers.declaration import on_master

        on_master(self.request, serializer.instance)
        if before != serializer.instance.mbl:
            for job in serializer.instance.shipments.filter(broker_cases__isnull=False).distinct():
                on_job(self.request, job)


class ContainerSerializer(RecordSerializer):
    shipment_number = serializers.CharField(source="shipment.number", read_only=True)
    equipment = serializers.CharField(source="shipment.equipment", read_only=True)

    class Meta(RecordSerializer.Meta):
        model = Container
        read_only_fields = RecordSerializer.Meta.read_only_fields + ("returned",)

    def validate(self, attrs):
        job = self.value(attrs, "shipment")
        opening_number(self, attrs, "code")
        optional.container(job.workspace, self.instance, self.value(attrs, "code"))
        sea.protect_container(self.instance, job.workspace, self.value(attrs, "code"))
        if job.equipment not in CONTAINERS:
            raise ValidationError("仅整柜运输可登记货柜。")
        if job.stage not in (Stage.BOOKED, Stage.DRAFT):
            raise ValidationError("请在装箱前登记货柜。")
        if self.instance:
            if self.instance.shipment_id != job.pk or self.instance.returned:
                raise ValidationError("不可转移或修改已释放的货柜记录。")
        elif job.pk is not None and job.containers.filter(returned=False).count() >= job.quantity:
            raise ValidationError("在用货柜数量已达计划箱量。")
        return attrs


class Containers(EditRecords):
    write_roles = OPERATIONS
    queryset = Container.objects.select_related("shipment")
    serializer_class = ContainerSerializer
    filters = {"shipment": "shipment_id", "returned": "returned"}
    search_fields = ("code", "seal", "shipment__number")

    @action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        box = self.get_object()
        optional.container(request.workspace, box)
        sea.protect_container(box, request.workspace)
        if box.returned or box.shipment.stage not in (Stage.DRAFT, Stage.BOOKED, Stage.DELIVERED):
            raise ValidationError("仅可在装箱前或签收后释放在用柜。")
        reason = text_input(request, "reason")
        revise(box, returned=True)
        record_event(request, box, "release", box.code, reason=reason, shipment=box.shipment.number)
        return self.saved(box)


class MilestoneSerializer(RecordSerializer):
    actor_name = serializers.CharField(source="actor.user.username")

    class Meta(RecordSerializer.Meta):
        model = Milestone


class ShipmentSerializer(DirectorySerializer):
    sailing = ConsolSerializer(source="consol", read_only=True)
    boxes = serializers.SerializerMethodField()
    itinerary = serializers.SerializerMethodField()
    requires_boxes = serializers.SerializerMethodField()

    def validate_owner(self, member):
        if member and (member.role not in DESK or not member.user.is_active):
            raise ValidationError("请选择可办理单票的在岗成员。")
        return member

    def get_itinerary(self, obj):
        return actual_itinerary(obj)

    def get_requires_boxes(self, obj):
        return obj.equipment in CONTAINERS

    class Meta(RecordSerializer.Meta):
        model = Shipment
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "stage",
            "customer_name",
            "quote",
        )

    def get_boxes(self, obj):
        return [c.code for c in obj.containers.all() if not c.returned]

    def validate(self, attrs):
        super().validate(attrs)
        protect_shipment(self, attrs)
        opening_number(self, attrs, "hbl")
        sea.protect(self.instance, attrs)
        optional.shipment(self.instance, attrs)
        space.protect(self.instance, attrs)
        hubs.protect(self.instance, attrs)
        previous = self.instance
        if previous:
            ensure_open(previous)
            service_cases.guard_edit(previous, attrs)
            notices.protect(previous, attrs)
            submissions.protect(previous, attrs)
            packing.protect(previous, attrs)
            if (
                hasattr(previous, "client_order")
                and attrs.get("customer", previous.customer) != previous.customer
            ):
                raise ValidationError("已关联客户订舱委托，请保留委托方。")
            carriage.protect(previous, attrs)
            brokerage.protect(previous, attrs)
            fixed = set()
            if (
                product.tracked(previous.workspace, "customs")
                and previous.entries.exclude(state="void").exists()
            ):
                fixed.update(("customer", *LANE_FIELDS))
            if (
                previous.dossiers.exclude(state="void").exists()
                or previous.trade_certificates.exclude(state__in=("void", "revoked")).exists()
            ):
                fixed.update(("direction", "customer"))
            if (
                previous.stage == Stage.DRAFT
                and previous.tasks.filter(source__startswith="sailing-", completed_at=None).exists()
            ):
                fixed.update(("consol", "customer", "origin", "destination"))
            if previous.customer_id != getattr(
                attrs.get("customer"), "pk", previous.customer_id
            ) and (
                previous.charges.exclude(state="void").exists()
                or previous.funds.filter(state__in=("review", "approved", "available")).exists()
                or previous.credit_releases.filter(state__in=("review", "active")).exists()
            ):
                fixed.add("customer")
            if previous.requested_on or previous.accepted_due:
                fixed.add("customer")
            if previous.quote_id or previous.stage != Stage.DRAFT:
                fixed.update(("customer", *LANE_FIELDS, "equipment", "quantity", "category"))
            if previous.stage != Stage.DRAFT:
                fixed.update(("consol", "booking", "direct"))
            if previous.stage not in (Stage.BOOKED, Stage.DRAFT):
                fixed.update(("packages", "weight", "volume", "goods"))
            if reached(previous, Stage.DEPARTED):
                fixed.add("hbl")
            for key in fixed:
                if key in attrs and attrs[key] != getattr(previous, key):
                    raise ValidationError({key: "已成交或已推进业务，请保留原始字段。"})
            if previous.containers.filter(
                returned=False
            ).exists() and previous.equipment != self.value(attrs, "equipment"):
                raise ValidationError("请先释放当前分配的货柜才能更改装载单元。")
            if previous.containers.filter(returned=False).count() > self.value(attrs, "quantity"):
                raise ValidationError("计划箱量不能少于已分配的货柜数。")
            if (
                self.value(attrs, "quantity") < previous.quantity
                and previous.cargo_lines.filter(
                    void_reason="", planned_unit__gt=self.value(attrs, "quantity")
                ).exists()
            ):
                raise ValidationError("单元序号应在本票计划数量内。")
        customer = self.value(attrs, "customer")
        if not previous or customer.pk != previous.customer_id:
            if not customer.active:
                raise ValidationError({"customer": "客户已停用。"})
            attrs["customer_name"] = customer.name
        consol = self.value(attrs, "consol")
        if consol and any(getattr(consol, k) != self.value(attrs, k) for k in LANE_FIELDS):
            raise ValidationError({"consol": "集运与单票的地点、方式或方向不符。"})
        if consol:
            others = consol.shipments.exclude(stage=Stage.CANCELLED)
            if previous:
                others = others.exclude(pk=previous.pk)
            if others.filter(direct=True).exists() or (
                self.value(attrs, "direct") and others.exists()
            ):
                raise ValidationError({"consol": "直单必须独占主运单。"})
        if self.value(attrs, "direct") and self.value(attrs, "hbl"):
            raise ValidationError({"hbl": "直单不使用分单号。"})
        return attrs


class ShipmentDetail(ShipmentSerializer):
    continuation = serializers.SerializerMethodField()

    def get_continuation(self, obj):
        entry = getattr(obj, "continuation", None)
        if not entry:
            return None
        data = dict(opened_on=entry.opened_on, cutoff=entry.batch.cutoff)
        if self.context["request"].member.role in (*OPERATIONS, Role.AUDITOR):
            data.update(
                batch=entry.batch_id,
                number=entry.batch.number,
                source=entry.external,
                row=entry.row,
                link=f"/opening-shipments/{entry.batch_id}",
                task=entry.followup_id,
            )
        return data

    notices = serializers.SerializerMethodField()

    def get_notices(self, obj):
        from .dispatches.panels import facts

        return facts(obj, self.context["request"])

    broker_cases = serializers.SerializerMethodField()

    def get_broker_cases(self, obj):
        from .brokerage.panels import facts

        return facts(obj)

    delivery_variance = serializers.SerializerMethodField()

    def get_delivery_variance(self, obj):
        return outturn.public(obj)

    carrier_orders = serializers.SerializerMethodField()

    def get_carrier_orders(self, obj):
        from .carriage.panels import facts

        return facts(obj)

    air_plan = serializers.SerializerMethodField()
    sea_plan = serializers.SerializerMethodField()
    commitment = serializers.SerializerMethodField()

    capacity = serializers.SerializerMethodField()

    def get_capacity(self, obj):
        if not self.context["request"].commercial:
            return None
        entry = space.current(obj)
        if entry:
            return dict(
                id=entry.pk,
                number=entry.number,
                plan=entry.plan_id,
                carrier=entry.quota.pool.carrier,
                state=entry.state,
                departure=entry.departure,
                arrival=entry.arrival,
            )
        return None

    def get_sea_plan(self, obj):
        from .sea.jobs import facts

        return facts(obj)

    def get_air_plan(self, obj):
        from .air.timetable import facts

        return facts(obj)

    def get_commitment(self, obj):
        from .sales.tracking import status

        return status(obj)

    cargo_lines = CargoSerializer(many=True, read_only=True)
    legs = LegSerializer(many=True, read_only=True)
    cargo_summary = serializers.SerializerMethodField()

    def get_cargo_summary(self, obj):
        return cargo_summary(obj.cargo_lines.all())

    followups = serializers.SerializerMethodField()

    def get_followups(self, obj):
        return [
            item
            for item in followups(obj)
            if self.context["request"].commercial or item["tab"] != "charges"
        ]

    milestones = MilestoneSerializer(many=True, read_only=True)
    discrepancies = serializers.SerializerMethodField()
    totals = serializers.SerializerMethodField()
    pending_tasks = serializers.SerializerMethodField()
    documents_count = serializers.SerializerMethodField()

    def get_discrepancies(self, obj):
        return discrepancies(obj)

    def get_totals(self, obj):
        return summarize(obj.charges.all()) if self.context["request"].commercial else {}

    def get_pending_tasks(self, obj):
        return sum(
            not task.completed_at
            and product.has_access(self.context["request"].workspace, task.work_link)
            for task in obj.tasks.all()
        )

    def get_documents_count(self, obj):
        return sum(not doc.archived_reason for doc in obj.documents.all())


def stage_checks(
    job, target, day=None, *, prospective=False, without_delivery=False, pending_call=None
):
    """Use the very same predicates for an inspection and an attempted transition."""
    from .advance import guards as advance

    if without_delivery:
        yield "operator", lambda: optional.undelivered(job)
    else:
        yield "air", lambda: protect_milestone(job, target, day)
    yield "operator", lambda: optional.guard_step(job, target, day)
    yield "sea", lambda: sea.guard_step(job, target, day, pending_call=pending_call)
    yield "dossiers", lambda: trade_papers.guard(job, target, day)
    yield "hubs", lambda: hubs.guard_step(job, target, day)
    yield "controls", lambda: controls.guard_step(job, target, day)
    yield "advance", lambda: advance.guard_step(job, target, day)
    yield "care", lambda: service_cases.guard_step(job, target)
    yield "notices", lambda: notices.guard(job, target)
    yield "submissions", lambda: submissions.guard(job, target)
    yield "packing", lambda: packing.guard(job, target)
    if target == Stage.DELIVERED:
        yield "delivery", lambda: outturn.guard(job, target, day, prospective)
    yield "carriage", lambda: carriage.guard_step(job, target, day, prospective)
    yield "brokerage", lambda: brokerage.guard_step(job, target, day)

    def funds():
        if job.funds.filter(state__in=["review", "approved", "available"]).exists():
            raise ValidationError("该票仍有待处理的预款申请或余额。")

    if target in Stage.terminal():
        yield "funds", funds


def settlement_checks(job, *, variance=None):
    def costs():
        if job.charges.exclude(state__in=["paid", "void"]).exists():
            raise ValidationError("仍有未核销费用。")

    def equipment():
        if job.containers.filter(returned=False).exists():
            raise ValidationError("请先登记还柜。")

    def pending():
        pending_tasks = job.tasks.filter(completed_at=None)
        if variance is not None:
            pending_tasks = pending_tasks.exclude(
                managed=True, source=outturn.DUTY, work_link=outturn.url(variance)
            )
        tasks = list(pending_tasks)
        if any(not product.has_access(job.workspace, t.work_link) for t in tasks):
            raise ValidationError("有未解决的历史业务限制，请联系管理员恢复相关模块办理。")
        if tasks:
            raise ValidationError("请处理未完成的任务。")

    def documents():
        if (
            discrepancies(job)
            or job.documents.filter(archived_reason="", reviewed_by=None).exists()
        ):
            raise ValidationError("仍有单证差异或未复核单证。")

    from .billing.feecheck import enforce

    yield "charges", costs
    yield "feecheck", lambda: enforce(job)
    yield "containers", equipment
    yield "tasks", pending
    yield "documents", documents


def milestone_checks(job, target, day=None, *, prospective=False, pending_call=None):
    """Yield the independent predicates in the order used by an actual transition."""
    yield from stage_checks(job, target, day, prospective=prospective, pending_call=pending_call)
    if target == Stage.CANCELLED:

        def cancel():
            if (
                job.stage not in (Stage.DRAFT, Stage.BOOKED)
                or job.charges.filter(state__in=["invoiced", "paid"]).exists()
                or job.charges.filter(bill_lines__reserved=True).exists()
                or job.charges.filter(accruals__state="open").exists()
            ):
                raise ValidationError(
                    "仅可在待订舱、已订舱、待预报或已预报时取消，请先处理已登记、制单中或已预提的费用。"
                )

        yield "cancel", cancel
        return
    if target != next_step(job):
        raise ValidationError("请按下一运输节点推进。")
    if target in (Stage.BOOKED, Stage.DELIVERED):
        from .billing.exposure import guard

        yield (
            "credit",
            lambda: guard(job.workspace, [job], "booking" if target == Stage.BOOKED else "release"),
        )
    if target == Stage.BOOKED:

        def booking():
            if not (job.consol_id and job.booking):
                raise ValidationError("请先关联集运主单并登记订舱或预报凭据。")

        yield "booking", booking
        yield "legs", lambda: verify_legs(job)
    if target == Stage.LOADED or (job.direction == Direction.IMPORT and target == Stage.DEPARTED):

        def equipment():
            if (
                job.equipment in CONTAINERS
                and len([c for c in job.containers.all() if not c.returned]) != job.quantity
            ):
                raise ValidationError("在用货柜数量须与计划箱量一致。")

        def commodity():
            if not job.packages or not job.weight or not job.goods:
                raise ValidationError("请先补齐品名、件数和毛重。")

        yield "equipment", equipment
        yield "commodity", commodity
        yield "cargo", lambda: verify_cargo(job)
    if target == Stage.DEPARTED:

        def waybill():
            if not ((job.direct or job.hbl) and job.consol_id and job.consol.mbl):
                raise ValidationError("启运前请补齐主单号和适用的分单号。")

        yield "waybill", waybill
    if target == Stage.ARRIVED:

        def connections():
            if any(not leg.arrived_at for leg in active(job.legs.all())):
                raise ValidationError("请完成各运输段交接再登记全程到达。")

        yield "legs", connections
    if target == Stage.CLOSED:
        yield from settlement_checks(job)


def validate_step(job, target, day=None, *, prospective=False, pending_call=None):
    ensure_open(job)
    if target == Stage.UNDELIVERED:
        raise ValidationError("请从短少交付独立复核未交付结案。")
    for _, check in milestone_checks(
        job, target, day, prospective=prospective, pending_call=pending_call
    ):
        check()


def stage_roles(target):
    if target in FINAL:
        return LEADS
    if target in (Stage.CLEARED, Stage.RELEASED):
        return (*OPERATIONS, Role.CUSTOMS)
    if target == Stage.LOADED:
        return (*OPERATIONS, Role.WAREHOUSE, Role.DISPATCH)
    if target in (Stage.DEPARTED, Stage.ARRIVED, Stage.DELIVERED):
        return (*OPERATIONS, Role.DISPATCH)
    return OPERATIONS


def verify_day(job, day, target=None):
    if day > timezone.localdate() or any(m.occurred_on > day for m in job.milestones.all()):
        raise ValidationError("节点日期应不早于上一节点且不晚于今天。")
    if target == Stage.ARRIVED and any(
        leg.arrived_at and timezone.localdate(leg.arrived_at) > day
        for leg in active(job.legs.all())
    ):
        raise ValidationError("到达日期不能早于末段到达。")


def record_stage(request, job, target, day, evidence, *, historical=False):
    require(request, stage_roles(target))
    validate_step(job, target, day)
    verify_day(job, day, target)
    if target == Stage.CANCELLED:
        cancel_related(request, job, evidence)
    return write_stage(request, job, target, day, evidence, historical=historical)


def write_stage(request, job, target, day, evidence, *, historical=False):
    """Persist a transition after the normal or exceptional path has cleared all its guards."""
    event = Milestone.objects.create(
        workspace=request.workspace,
        shipment=job,
        stage=target,
        actor=request.member,
        evidence=evidence,
        occurred_on=day,
    )
    revise(job, stage=target)
    if target == Stage.DELIVERED:
        outturn.signed(request, job, event)
    optional.milestone(request, job, target, day, evidence)
    space.milestone(request, job, target, day, evidence)
    ocean_progress(request, job, target)
    from .brokerage.service import milestone as broker_milestone

    broker_milestone(request, job)
    notices.job_changed(request, job)
    if not historical:
        trigger(request, job, day)
    record_event(
        request,
        job,
        "advance",
        stage=target,
        evidence=evidence,
        date=day,
        **({"historical": True} if historical else {}),
    )
    return event


def cancel_related(request, job, evidence):
    for charge in job.charges.filter(state="estimated"):
        revise(charge, state="void", void_reason=evidence)
        record_event(request, charge, "void", reason=evidence)
    for box in job.containers.filter(returned=False):
        revise(box, returned=True)
        record_event(request, box, "release", box.code, reason=evidence)
    for task in job.tasks.filter(completed_at=None):
        revise(task, completed_at=timezone.now(), resolution=evidence)
        record_event(request, task, "cancel", reason=evidence)


def shipment_evidence(query):
    return query.prefetch_related(
        Prefetch("milestones", Milestone.objects.select_related("actor__user").order_by("id")),
        Prefetch("documents", Document.objects.defer("data", "text").order_by("id")),
        "charges__payments",
        "legs",
        "cargo_lines",
        "tasks",
    )


class Shipments(EditRecords):
    write_roles = OPERATIONS
    action_roles = {
        "create": DESK,
        "change_term": DESK,
        "effort": STAFF,
        "void_effort": STAFF,
        "advance": (*OPERATIONS, Role.WAREHOUSE, Role.CUSTOMS, Role.DISPATCH),
    }
    prefix = "S"
    queryset = Shipment.objects.select_related("customer", "consol").prefetch_related("containers")
    serializer_class = ShipmentSerializer
    search_fields = (
        "number",
        "hbl",
        "reference",
        "booking",
        "goods",
        "customer_name",
        "origin",
        "destination",
        "consol__vessel",
        "consol__mbl",
        "consol__voyage",
        "containers__code",
    )
    filters = {
        "customer": "customer_id",
        "consol": "consol_id",
        "stage": "stage",
        "owner": "owner_id",
        "mode": "mode",
        "direction": "direction",
        "category": "category",
        "equipment": "equipment",
        "origin": "origin",
        "destination": "destination",
    }
    order = ("-updated_at", "-id")

    def get_serializer_class(self):
        return ShipmentDetail if self.action in ("retrieve", "advance") else ShipmentSerializer

    def get_queryset(self):
        query = super().get_queryset()
        if self.detail:
            return shipment_evidence(
                query.select_related("continuation__batch").defer(
                    "continuation__batch__data",
                    "continuation__batch__rows",
                    "continuation__batch__summary",
                    "continuation__batch__controls",
                )
            )
        if self.action == "list":
            return query.prefetch_related(
                Prefetch(
                    "milestones",
                    Milestone.objects.filter(shipment__stage=Stage.UNDELIVERED).only(
                        "shipment_id", "stage"
                    ),
                    to_attr="closure_history",
                )
            )
        return query

    def filter_queryset(self, query):
        if self.request.member.role in (*OPERATIONS, Role.AUDITOR):
            self.search_fields = (*type(self).search_fields, "continuation__external")
        query = super().filter_queryset(query)
        if not self.detail:
            if self.request.query_params.get("q"):
                query = query.distinct()
            if self.request.query_params.get("open") == "1":
                query = query.exclude(stage__in=FINAL)
        return query

    @action(detail=True, methods=["get"], url_path="arrival-term")
    @consistent_read
    def arrival_term(self, request, pk=None):
        from rest_framework.response import Response

        from .arrival import details

        require(request, (*DESK, Role.AUDITOR))
        return Response(details(request, self.get_object()))

    @action(detail=True, methods=["post"], url_path="arrival-term/change")
    def change_term(self, request, pk=None):
        from rest_framework.response import Response

        from .arrival import amend, details

        job = self.get_object()
        amend(request, job)
        return Response(details(request, job))

    @action(detail=True, methods=["get", "post"])
    def effort(self, request, pk=None):
        from rest_framework.response import Response

        job = self.get_object()
        return Response(
            inputs.read(request, job) if request.method == "GET" else inputs.log(request, job)
        )

    @action(detail=True, methods=["post"], url_path="effort/void")
    def void_effort(self, request, pk=None):
        from rest_framework.response import Response

        return Response(inputs.void(request, self.get_object()))

    @action(detail=True, methods=["get"], url_path="air-trace")
    @consistent_read
    def air_trace(self, request, pk=None):
        from rest_framework.response import Response

        from .air.trace import trace
        from .boards.base import INTERNAL

        require(request, INTERNAL)
        return Response(trace(self.get_object()))

    @action(detail=True, methods=["get"])
    @consistent_read
    def closeout(self, request, pk=None):
        from rest_framework.response import Response

        from .closeout import inspect

        require(request, LEADS)
        return Response(inspect(request, self.get_object()))

    @action(detail=True, methods=["get"])
    @consistent_read
    def readiness(self, request, pk=None):
        from rest_framework.response import Response

        from .readiness import inspect

        on = request.query_params.get("on")
        day = serializers.DateField().run_validation(on) if on is not None else timezone.localdate()
        return Response(inspect(request, self.get_object(), day))

    @action(detail=True, methods=["get"])
    @consistent_read
    def outcome(self, request, pk=None):
        from rest_framework.response import Response

        from .metrics.outcome import outcome

        return Response(outcome(request, pk))

    @action(detail=True, methods=["get"])
    def credit(self, request, pk=None):
        from rest_framework.response import Response

        from .billing.exposure import GATES, evaluate, stopped

        job = self.get_object()
        gates = evaluate(request.workspace, [job])[job.pk]
        return Response(
            dict(
                controlled=bool(gates["booking"]),
                blocked=[g for g in GATES if stopped(gates, g)],
                details=gates if request.commercial else None,
            )
        )

    def perform_update(self, serializer):
        from .brokerage.service import on_job

        super().perform_update(serializer)
        on_job(self.request, serializer.instance)
        from .dossiers.declaration import on_job as declaration_change

        declaration_change(self.request, serializer.instance)
        notices.job_changed(self.request, serializer.instance)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        trigger(self.request, serializer.instance, timezone.localdate())

    @action(detail=True, methods=["post"])
    def advance(self, request, pk=None):
        job = self.get_object()
        target = serializers.ChoiceField(choices=Stage.choices).run_validation(
            request.data.get("stage")
        )
        require(request, stage_roles(target))
        day = serializers.DateField().run_validation(request.data.get("occurred_on"))
        evidence = text_input(request, "evidence", 300)
        record_stage(request, job, target, day, evidence)
        return self.saved(job)
