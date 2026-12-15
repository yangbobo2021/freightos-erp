# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.conf import settings
from django.db import models

from .tracking import TrackedRows


class Workspace(models.Model):
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="units"
    )
    entity_type = models.CharField(max_length=12, default="company")
    code = models.CharField(max_length=24, blank=True)
    country = models.CharField(max_length=2, default="CN")
    time_zone = models.CharField(max_length=64, default="Asia/Shanghai")
    base_currency = models.CharField(max_length=3, default="CNY")
    language = models.CharField(
        max_length=2, choices=[("zh", "简体中文"), ("en", "English")], blank=True
    )
    tax_number = models.CharField(max_length=90, blank=True)
    address = models.CharField(max_length=400, blank=True)
    version = models.PositiveIntegerField(default=1)
    training = models.BooleanField(default=False)
    ai_enabled = models.BooleanField(default=False)
    ai_provider = models.CharField(max_length=24, default="openai")
    payment_review = models.BooleanField(default=False)
    fee_policy = models.CharField(
        max_length=5,
        default="warn",
        choices=[("warn", "提醒"), ("ar", "核对应收"), ("both", "核对收付")],
    )
    extensions = models.JSONField(default=list, blank=True)
    retained_extensions = models.JSONField(default=list, blank=True)
    sequence = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["parent", "code"], condition=~models.Q(code=""), name="office_unique_code"
            )
        ]


class Role(models.TextChoices):
    ADMIN = "admin", "管理员"
    MANAGER = "manager", "主管"
    OPS = "ops", "操作"
    SALES = "sales", "销售"
    FINANCE = "finance", "财务"
    VIEWER = "viewer", "只读"
    PRICING = "pricing", "定价"
    SERVICE = "service", "客服"
    CUSTOMS = "customs", "关务"
    WAREHOUSE = "warehouse", "仓储"
    COUNTER = "counter", "盘点员"
    HANDLER = "handler", "搬运员"
    GATE = "gate", "门岗"
    DRIVER = "driver", "司机"
    DISPATCH = "dispatch", "运输调度"
    ACCOUNTANT = "accountant", "会计"
    AUDITOR = "auditor", "审计"
    HR = "hr", "人事"


class Membership(models.Model):
    version = models.PositiveIntegerField(default=1)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "user"], name="workspace_user")]


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class Audit(models.Model):
    objects = TrackedRows.as_manager()
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    resource = models.CharField(max_length=40)
    target = models.PositiveBigIntegerField()
    label = models.CharField(max_length=240)
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["workspace", "-id"]),
            models.Index(fields=["workspace", "resource", "target"]),
            models.Index(fields=["workspace", "action", "created_at"], name="audit_action_date"),
        ]


class Receipt(models.Model):
    """One response per user-supplied request key. Scope includes the workspace."""

    membership = models.ForeignKey(Membership, on_delete=models.CASCADE)
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    response = models.JSONField()
    status = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["membership", "key"], name="once_per_key")]


class Record(models.Model):
    objects = TrackedRows.as_manager()
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Numbered(Record):
    number = models.CharField(max_length=22, editable=False)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["workspace", "number"], name="%(class)s_number")
        ]


class Invitation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role)
    digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)


class InstanceEvent(models.Model):
    """Deployment-wide service transitions. Never part of a single office export."""

    state = models.CharField(max_length=12)
    ticket = models.UUIDField()
    evidence = models.CharField(max_length=300)
    basis = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=("paused", "sealed", "active")),
                name="instance_known_state",
            )
        ]
