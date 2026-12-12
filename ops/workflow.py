# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError

from .access import LEADS, STAFF, next_number, record_event, revise
from .models import Rule, Task
from .records import EditRecords, RecordSerializer, ensure_open, text_input


def trigger(request, job, day):
    for rule in Rule.objects.filter(
        workspace=job.workspace, active=True, stage=job.stage
    ).select_related("owner"):
        member = rule.owner or job.owner
        task = Task.objects.create(
            workspace=request.workspace,
            shipment=job,
            number=next_number(request.workspace, "T"),
            title=rule.title,
            owner=member if member and member.active else None,
            due_on=day + timedelta(days=rule.offset_days),
            source=f"rule-{rule.pk}",
        )
        record_event(request, task, "auto_task", shipment=job.number, rule=rule.pk)


class RuleSerializer(RecordSerializer):
    class Meta(RecordSerializer.Meta):
        model = Rule


class Rules(EditRecords):
    queryset = Rule.objects.all()
    filters = {"active": "active"}
    serializer_class = RuleSerializer
    write_roles = LEADS
    search_fields = ("title",)


class TaskSerializer(RecordSerializer):
    shipment_number = serializers.CharField(source="shipment.number", read_only=True, default="")

    class Meta(RecordSerializer.Meta):
        model = Task
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "completed_at",
            "resolution",
            "source",
        )

    def validate(self, attrs):
        job = self.value(attrs, "shipment")
        if self.instance:
            if self.instance.completed_at:
                raise ValidationError("已完成的任务不能修改。")
            if self.instance.shipment_id != getattr(job, "pk", None):
                raise ValidationError("无法更改所属业务。")
        if job:
            ensure_open(job)
        return attrs


class Tasks(EditRecords):
    prefix = "T"
    queryset = Task.objects.select_related("shipment")
    serializer_class = TaskSerializer
    write_roles = STAFF
    filters = {
        "owner": "owner_id",
        "shipment": "shipment_id",
        "open": "completed_at__isnull",
        "priority": "priority",
    }
    search_fields = ("title", "number", "shipment__number", "notes")
    order = ("due_on", "priority", "-id")

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        task = self.get_object()
        if task.completed_at:
            raise ValidationError("任务已完成。")
        revise(task, completed_at=timezone.now(), resolution=text_input(request, "resolution"))
        record_event(request, task, "complete", resolution=task.resolution)
        return self.saved(task)
