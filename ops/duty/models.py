# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..entries.models import EntryRevision
from ..exchange.models import RateSheet
from ..models import Record

P = m.PROTECT


class DutyPlan(Reviewed):
    code = m.CharField(max_length=40)
    jurisdiction = m.CharField(max_length=2)
    flow = m.CharField(max_length=12)
    name = m.CharField(max_length=120)
    edition = m.CharField(max_length=80)
    currency = m.CharField(max_length=3)
    start = m.DateField()
    end = m.DateField()
    source = m.CharField(max_length=300)
    measures = m.JSONField()
    digest = m.CharField(max_length=64)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "code", "edition"], name="one_duty_plan_edition"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "jurisdiction", "flow", "state", "start"])]


class DutyRun(Reviewed):
    revision = m.ForeignKey(EntryRevision, on_delete=P, related_name="assessments")
    plan = m.ForeignKey(DutyPlan, on_delete=P, related_name="assessments")
    exchange = m.ForeignKey(RateSheet, on_delete=P, related_name="assessments", null=True)
    currency = m.CharField(max_length=3)
    inputs = m.JSONField()
    result = m.JSONField()
    digest = m.CharField(max_length=64)
    duty = m.DecimalField(max_digits=17, decimal_places=3)
    total = m.DecimalField(max_digits=17, decimal_places=3)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["revision"], condition=m.Q(state="active"), name="current_entry_assessment"
            ),
        ]


class DutyNotice(Reviewed):
    run = m.ForeignKey(DutyRun, on_delete=P, related_name="notices")
    document = m.ForeignKey("ops.Document", on_delete=P, related_name="duty_notices")
    file_version = m.PositiveIntegerField()
    authority = m.CharField(max_length=160)
    reference = m.CharField(max_length=100)
    entry_ref = m.CharField(max_length=120)
    issued = m.DateField()
    due = m.DateField()
    method = m.CharField(max_length=16)
    account = m.CharField(max_length=120, blank=True)
    currency = m.CharField(max_length=3)
    total = m.DecimalField(max_digits=17, decimal_places=3)
    result = m.JSONField()
    comparison = m.JSONField()
    variance = m.CharField(max_length=300, blank=True)
    difference = m.DecimalField(max_digits=17, decimal_places=3)
    fingerprint = m.CharField(max_length=64)
    received_at = m.DateTimeField(null=True)
    payer_proof = m.CharField(max_length=300, blank=True)
    posted_by = m.ForeignKey("ops.Membership", null=True, on_delete=P, related_name="+")
    recovery = m.OneToOneField("ops.Charge", null=True, on_delete=P, related_name="duty_recovery")
    payable = m.OneToOneField("ops.Charge", null=True, on_delete=P, related_name="duty_payable")
    disputed = m.BooleanField(default=False)
    dispute = m.CharField(max_length=300, blank=True)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "authority", "reference"],
                condition=m.Q(state__in=["draft", "active", "issued"]),
                name="recognized_duty_reference",
            ),
            m.UniqueConstraint(
                fields=["run"],
                condition=m.Q(state__in=["draft", "active", "issued"]),
                name="one_current_assessment_notice",
            ),
        ]
        indexes = [m.Index(fields=["workspace", "state", "due"])]


class NoticeEvent(Record):
    notice = m.ForeignKey(DutyNotice, on_delete=P, related_name="events")
    actor = m.ForeignKey("ops.Membership", on_delete=P, related_name="+")
    kind = m.CharField(max_length=20)
    time = m.DateTimeField(auto_now_add=True)
    evidence = m.CharField(max_length=300)
    state = m.CharField(max_length=16)

    class Meta:
        ordering = ["-pk"]
