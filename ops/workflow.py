# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.db.models import OuterRef, Subquery
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import product
from .access import LEADS, STAFF, next_number, record_event, revise
from .followups import resolve
from .models import Rule, Task
from .records import EditRecords, RecordSerializer, ensure_open, text_input
from .teamwork.access import in_scope, requirements
from .teamwork.models import TaskAllocation
from .teamwork.planner import route_rule


def task_owner(member):
    if member and (member.role not in STAFF or not member.user.is_active):
        raise ValidationError("请选择可办理任务的在岗成员。")
    return member


def trigger(request, job, day):
    for rule in Rule.objects.filter(
        workspace=job.workspace, active=True, stage=job.stage
    ).select_related("owner__user", "team"):
        team = rule.team
        if team and not in_scope(team, Task(shipment=job, source=f"rule-{rule.pk}")):
            continue
        member = rule.owner or job.owner
        try:
            due_on = day + timedelta(days=rule.offset_days)
        except OverflowError as error:
            raise ValidationError("自动任务日期超出范围。") from error
        task = Task.objects.create(
            workspace=request.workspace,
            shipment=job,
            number=next_number(request.workspace, "T"),
            title=rule.title,
            team=team,
            owner=member
            if not team
            and member
            and member.active
            and member.user.is_active
            and member.role in STAFF
            else None,
            due_on=due_on,
            source=f"rule-{rule.pk}",
        )
        record_event(request, task, "auto_task", shipment=job.number, rule=rule.pk)
        if team:
            route_rule(request, task, rule)


class RuleSerializer(RecordSerializer):
    validate_owner = staticmethod(task_owner)
    team_name = serializers.CharField(source="team.name", read_only=True, default="")

    class Meta(RecordSerializer.Meta):
        model = Rule

    def validate(self, attrs):
        team = self.value(attrs, "team")
        if team:
            if self.value(attrs, "owner"):
                raise ValidationError("请从团队与固定负责人中任选一种分派方式。")
            if self.value(attrs, "active") and (
                not team.active or team.types and "event" not in team.types
            ):
                raise ValidationError("请选择已启用且可承接节点任务的团队。")
        elif self.value(attrs, "auto_assign"):
            raise ValidationError("自动分派需要先选择团队。")
        return attrs


class Rules(EditRecords):
    queryset = Rule.objects.select_related("team")
    filters = {"active": "active"}
    serializer_class = RuleSerializer
    write_roles = LEADS
    search_fields = ("title",)


class TaskSerializer(RecordSerializer):
    concept = serializers.DictField(write_only=True, required=False)
    validate_owner = staticmethod(task_owner)
    team_name = serializers.CharField(source="team.name", read_only=True, default="")
    accepted_at = serializers.DateTimeField(read_only=True, default=None)
    shipment_number = serializers.CharField(source="shipment.number", read_only=True, default="")

    class Meta(RecordSerializer.Meta):
        model = Task
        read_only_fields = RecordSerializer.Meta.read_only_fields + (
            "completed_at",
            "resolution",
            "source",
            "customer_draft",
            "managed",
            "work_link",
            "team",
            "target_at",
        )

    def validate(self, attrs):
        job = self.value(attrs, "shipment")
        if self.instance:
            if self.instance.completed_at:
                raise ValidationError("已完成的任务不能修改。")
            if self.instance.team_id or self.instance.managed:
                if any(
                    key in attrs and attrs[key] != getattr(self.instance, key)
                    for key in ("owner", "priority", "due_on", "title")
                ):
                    raise ValidationError("受控或已分派的任务请通过源业务或团队分派处理。")
            if self.instance.shipment_id != getattr(job, "pk", None):
                raise ValidationError("无法更改所属业务。")
        if job:
            ensure_open(job)
        key = self.initial_data.get("followup")
        checkpoint = self.initial_data.get("checkpoint")
        if "concept" in attrs:
            from .explore.publication import review_assignment

            if not job or self.instance or key is not None or checkpoint is not None:
                raise ValidationError("请从企业口径中的单票交办。")
            attrs["source"], self.concept_ref = review_assignment(
                self.context["request"], job, attrs.pop("concept")
            )
        if checkpoint is not None:
            from .readiness import verify_assignment

            if not job or self.instance or key is not None:
                raise ValidationError("请从单票重新核对节点后交办。")
            attrs["source"] = verify_assignment(
                self.context["request"], job, checkpoint, attrs.get("owner")
            )
        if key is not None:
            if not job or self.instance:
                raise ValidationError("建议仅用于建立单票任务。")
            item = resolve(job, key, self.context["request"].commercial)
            attrs["source"] = "issue-" + item["code"]
        return attrs


class Tasks(EditRecords):
    def get_queryset(self):
        live = TaskAllocation.objects.filter(
            workspace=self.request.workspace, task_id=OuterRef("pk"), replaced_at=None
        )
        return product.tasks(self.request.workspace, super().get_queryset()).annotate(
            accepted_at=Subquery(live.values("accepted_at")[:1])
        )

    prefix = "T"
    queryset = Task.objects.select_related("shipment", "team")
    serializer_class = TaskSerializer
    write_roles = STAFF
    filters = {
        "owner": "owner_id",
        "team": "team_id",
        "shipment": "shipment_id",
        "open": "completed_at__isnull",
        "priority": "priority",
    }
    search_fields = ("title", "number", "shipment__number", "notes")
    order = ("due_on", "priority", "-id")

    def perform_create(self, serializer):
        super().perform_create(serializer)
        task = serializer.instance
        if task.source.startswith("concept-"):
            record_event(
                self.request,
                task,
                "concept_review",
                shipment=task.shipment_id,
                concept=serializer.concept_ref,
                owner=task.owner_id,
            )
        if task.source.startswith("issue-"):
            record_event(
                self.request,
                task.shipment,
                "assign",
                task=task.number,
                source=task.source,
                owner=task.owner_id,
                due=task.due_on,
            )
            record_event(
                self.request,
                task,
                "suggestion",
                evidence=self.request.data.get("checkpoint") or self.request.data.get("followup"),
                source=task.source,
                shipment=task.shipment.number,
            )

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        task = self.get_object()
        allocation = TaskAllocation.objects.filter(
            workspace=request.workspace, task=task, member=request.member, replaced_at=None
        ).first()
        if (
            not allocation
            or task.owner_id != request.member.pk
            or requirements(task).exclusion(request.member)
        ):
            raise PermissionDenied("请由仍可办理该任务的当前负责人接手。")
        if task.completed_at or allocation.accepted_at:
            raise ValidationError("仅可接手尚未接手的在办任务。")
        revise(allocation, accepted_at=timezone.now())
        revise(task)
        record_event(
            request,
            task,
            "accept_task",
            allocation=allocation.pk,
            member=request.member.pk,
            at=allocation.accepted_at,
        )
        return self.saved(task)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        task = self.get_object()
        if task.completed_at:
            raise ValidationError("任务已完成。")
        if task.managed or task.source.startswith(("flight-", "air-incident-")):
            raise ValidationError("请在关联的业务记录中完成核对。")
        if task.team_id and task.owner_id != request.member.pk and request.member.role not in LEADS:
            raise PermissionDenied("已进入团队队列，请由经办人或主管完结。")
        revise(task, completed_at=timezone.now(), resolution=text_input(request, "resolution"))
        record_event(request, task, "complete", resolution=task.resolution)
        return self.saved(task)
