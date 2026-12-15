# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..foundation.models import Membership, Record


class JobEffort(Record):
    shipment = m.ForeignKey("ops.Shipment", on_delete=m.PROTECT, related_name="effort")
    actor = m.ForeignKey(Membership, on_delete=m.PROTECT)
    worked_on = m.DateField()
    process = m.CharField(max_length=20)
    assisted = m.BooleanField()
    minutes = m.PositiveSmallIntegerField()
    basis = m.CharField(max_length=240)
    reference = m.UUIDField()
    void_reason = m.CharField(max_length=240, blank=True)
    voided_by = m.ForeignKey(Membership, on_delete=m.PROTECT, related_name="+", null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["workspace", "actor", "reference"], name="effort_once_per_actor"
            ),
            m.CheckConstraint(
                condition=m.Q(minutes__gte=1, minutes__lte=1440), name="valid_effort_minutes"
            ),
        ]
        indexes = [m.Index(fields=["workspace", "worked_on", "shipment"])]
