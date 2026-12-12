# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed
from ..entries.models import EntryRevision
from ..exchange.models import RateSheet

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
