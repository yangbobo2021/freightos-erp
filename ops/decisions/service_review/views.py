# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preview is read-only. A confirmation replays the report and every selected job under one lock."""

from django.utils.crypto import constant_time_compare
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ...access import DESK, Conflict, Scoped, record_event, require
from ...report_read import consistent_read
from .. import actions
from .analysis import analyze
from .selection import PAGE_SIZE


class Request(serializers.Serializer):
    scope = serializers.DictField(
        child=serializers.CharField(max_length=320, allow_blank=True, trim_whitespace=False)
    )
    digest = serializers.RegexField("^[a-f0-9]{64}$")
    lang = serializers.ChoiceField(choices=("zh", "en"))
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)


class Item(serializers.Serializer):
    shipment = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    choice = serializers.RegexField("^[a-f0-9]{64}$")


class Approval(Request):
    ticket = serializers.CharField(max_length=128)
    items = Item(many=True, allow_empty=False, max_length=PAGE_SIZE)
    reason = serializers.CharField(max_length=400)
    checked = serializers.BooleanField()

    def validate(self, attrs):
        jobs = [i["shipment"] for i in attrs["items"]]
        if not attrs["checked"] or len(set(jobs)) != len(jobs):
            raise ValidationError("请逐票核实负责人和跟进事项，同一张单票只能选择一次。")
        return attrs


class Review(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        require(request, DESK)
        form = Request(data=request.data)
        form.is_valid(raise_exception=True)
        preview, _ = analyze(request, form.validated_data)
        return Response(preview)


class Confirm(Scoped, APIView):
    write_roles = DESK

    def post(self, request):
        form = Approval(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        preview, proposals = analyze(request, data)
        if not preview["ticket"] or not constant_time_compare(preview["ticket"], data["ticket"]):
            raise Conflict("跟进依据或负责人已变化，请重新核对报表和建议。")
        actions_requested = []
        for chosen in data["items"]:
            proposal = proposals.get(chosen["shipment"])
            if not proposal or chosen["choice"] != proposal["key"]:
                raise Conflict("跟进依据或负责人已变化，请重新核对报表和建议。")
            actions_requested.append(proposal)
        created = []
        for p in actions_requested:
            plan = actions.persist(request, p["plan"])
            actions.execute(request, plan, p["key"], data["reason"])
            task = plan.task
            if task.owner_id != p["owner"] or task.shipment_id != plan.shipment_id:
                raise Conflict("跟进依据或负责人已变化，请重新核对报表和建议。")
            record_event(
                request,
                plan,
                "report_followup",
                report=data["scope"]["report"],
                metric=data["scope"]["metric"],
                report_digest=data["digest"],
                ticket=preview["ticket"],
                task=task.number,
                shipment=plan.shipment.number,
            )
            created.append(
                dict(
                    shipment=plan.shipment_id,
                    number=plan.shipment.number,
                    plan=plan.pk,
                    reference=plan.number,
                    task=task.pk,
                    task_number=task.number,
                    owner=task.owner.user.get_username(),
                    due_on=task.due_on,
                )
            )
        return Response(dict(created=created), status=201)
