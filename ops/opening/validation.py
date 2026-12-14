# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate the original documents without creating a shadow shipment."""

from datetime import date, datetime
from decimal import Decimal

from django.db.models import Model
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..billing.exposure import guard as credit_guard
from ..freight import CargoSerializer, LegSerializer, verify_cargo, verify_legs
from ..models import Stage
from ..movement import CONTAINERS, Direction, itinerary
from ..transport import ContainerSerializer
from .sheets import STAGES


class Linked:
    requires_context = True

    def __call__(self, field):
        return field.context["planned"]


class Box(ContainerSerializer):
    shipment = serializers.HiddenField(default=Linked())


class Cargo(CargoSerializer):
    shipment = serializers.HiddenField(default=Linked())


class Segment(LegSerializer):
    shipment = serializers.HiddenField(default=Linked())


class MasterKey(serializers.Serializer):
    master = serializers.CharField(max_length=120)


class JobInfo(serializers.Serializer):
    external = serializers.CharField(max_length=120)
    party_number = serializers.CharField(max_length=22)
    party = serializers.CharField(max_length=160)
    opened_on = serializers.DateField()
    stage = serializers.ChoiceField(choices=STAGES)
    direct = serializers.ChoiceField(choices=("true", "false"))
    master = serializers.CharField(max_length=120, required=False)
    consol = serializers.CharField(max_length=22, required=False)
    owner = serializers.CharField(max_length=150, required=False)
    followup = serializers.CharField(max_length=150, required=False)
    due_on = serializers.DateField(required=False)

    def validate(self, d):
        if not 1900 <= d["opened_on"].year or d["opened_on"] > self.context["cutoff"]:
            raise ValidationError("原建单日须为不晚于交接日的有效日期。")
        if "followup" in d and "due_on" not in d or "due_on" in d and "followup" not in d:
            raise ValidationError("请同时填写交接待办和到期日。")
        if "due_on" in d and d["due_on"] < d["opened_on"]:
            raise ValidationError("待办到期日不得早于原建单日。")
        if "master" in d and "consol" in d:
            raise ValidationError("原主单记录号和已有港序集运编号只能选一项。")
        if d["stage"] != Stage.DRAFT and not ("master" in d or "consol" in d):
            raise ValidationError("请先关联集运主单并登记订舱或预报凭据。")
        return d


class Milestone(serializers.Serializer):
    stage = serializers.ChoiceField(choices=STAGES)
    occurred_on = serializers.DateField()
    evidence = serializers.CharField(max_length=300)

    def validate(self, d):
        if (
            d["stage"] == Stage.DRAFT
            or d["occurred_on"].year < 1900
            or d["occurred_on"] > self.context["cutoff"]
        ):
            raise ValidationError("只可交接已发生的有效运输节点，节点日不能晚于交接日。")
        return d


ACTUALS = ("departed_at", "arrived_at", "dispatch_evidence", "arrival_evidence")


class Handoffs(serializers.Serializer):
    departed_at = serializers.DateTimeField(required=False)
    arrived_at = serializers.DateTimeField(required=False)
    dispatch_evidence = serializers.CharField(max_length=300, required=False)
    arrival_evidence = serializers.CharField(max_length=300, required=False)

    def validate(self, d):
        for when, proof in (
            ("departed_at", "dispatch_evidence"),
            ("arrived_at", "arrival_evidence"),
        ):
            if (when in d) != (proof in d):
                raise ValidationError("分段实际时刻和交接凭据须同时填写。")
            if when in d and (
                d[when] > timezone.now() or timezone.localdate(d[when]) > self.context["cutoff"]
            ):
                raise ValidationError("实际交接时刻不能晚于当前或交接日。")
        if "arrived_at" in d and ("departed_at" not in d or d["arrived_at"] < d["departed_at"]):
            raise ValidationError("请按实际启运、到达的时间顺序登记一次。")
        return d


def times(row):
    for k in ("depart_at", "arrive_at", "departed_at", "arrived_at"):
        if k in row:
            try:
                dt = parse_datetime(row[k])
                if not dt or not timezone.is_aware(dt) or dt.year < 1900:
                    raise ValueError
            except (OverflowError, ValueError) as exc:
                raise ValidationError(
                    {k: "请用带时区的完整时刻，例如 2025-05-10T15:30:00+08:00。"}
                ) from exc


def read(form):
    form.is_valid(raise_exception=True)
    return form.validated_data


def flat(data, skip=()):
    """Keep full precision, including fractional seconds, in the review and digest."""

    def show(value):
        if isinstance(value, Model):
            return value.pk
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value, "f")
        return value

    return {k: show(v) for k, v in data.items() if k not in skip and k != "directory"}


def as_line(item, serializer, row, fields, measured=()):
    result = flat(fields, ("shipment",))
    item.append(dict(row=row, **result, **flat(dict(measured))))
    return serializer.Meta.model(**fields, **dict(measured))


def aligned(job, stage, events, master, boxes, lines, legs):
    steps = itinerary(job.direction)
    if stage not in steps or [r["stage"] for r in events] != steps[1 : steps.index(stage) + 1]:
        raise ValidationError(
            "当前节点与该方向的已完成节点不符，请从订舱或预报起逐项提供日期和凭据。"
        )
    days = {r["stage"]: date.fromisoformat(r["occurred_on"]) for r in events}
    loaded = Stage.LOADED in days or (job.direction == Direction.IMPORT and Stage.DEPARTED in days)
    if days:
        if not master or not job.booking:
            raise ValidationError("请先关联集运主单并登记订舱或预报凭据。")
        credit_guard(job.workspace, [job], "booking")
    if len(boxes) > job.quantity:
        raise ValidationError("在用货柜数量已达计划箱量。")
    if loaded:
        if job.equipment in CONTAINERS and len(boxes) != job.quantity:
            raise ValidationError("在用货柜数量须与计划箱量一致。")
        if not job.packages or not job.weight or not job.goods:
            raise ValidationError("请先补齐品名、件数和毛重。")
    if loaded or lines:
        verify_cargo(job, lines)
    if days or legs:
        verify_legs(job, legs)
    if Stage.DEPARTED in days and not ((job.direct or job.hbl) and master and master.mbl):
        raise ValidationError("启运前请补齐主单号和适用的分单号。")
    if days:
        from ..advance.guards import STAGE, reporting_requirements
        from ..controls.service import GATES, scope

        if set(days).intersection(GATES) and scope(job, proposed_cargo=lines)[0]:
            raise ValidationError("该单票需要关务完成贸易核验。")
        for milestone, when in days.items():
            if milestone in STAGE and reporting_requirements(master, STAGE[milestone], when)[1]:
                raise ValidationError(
                    "该阶段需要预报回执，请先按最后可核实的节点交接，再由关务核对。"
                )
    if Stage.DELIVERED in days:
        credit_guard(job.workspace, [job], "release")
    previous = None
    for leg in legs:
        if leg.departed_at:
            if (
                Stage.DEPARTED not in days
                or timezone.localdate(leg.departed_at) < days[Stage.DEPARTED]
            ):
                raise ValidationError("实际时间不能在将来或早于全程启运日期。")
            if previous and (not previous.arrived_at or previous.arrived_at > leg.departed_at):
                raise ValidationError("本段已启运或上一段尚未完成交接。")
        if Stage.ARRIVED in days and (
            not leg.arrived_at or timezone.localdate(leg.arrived_at) > days[Stage.ARRIVED]
        ):
            raise ValidationError("请完成各运输段交接再登记全程到达。")
        previous = leg
