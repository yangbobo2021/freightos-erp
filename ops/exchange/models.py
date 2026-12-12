# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models as m

from ..controls.models import Reviewed


class RateSheet(Reviewed):
    series = m.CharField(max_length=40)
    edition = m.CharField(max_length=80)
    kind = m.CharField(max_length=12)
    base = m.CharField(max_length=3)
    jurisdiction = m.CharField(max_length=2, blank=True)
    start = m.DateField()
    end = m.DateField()
    source = m.CharField(max_length=300)
    format = m.CharField(max_length=12)
    original = m.TextField()
    checksum = m.CharField(max_length=64)
    rates = m.JSONField()
    checks = m.JSONField(default=dict)

    class Meta(Reviewed.Meta):
        constraints = [
            *Reviewed.Meta.constraints,
            m.UniqueConstraint(
                fields=["workspace", "series", "edition"], name="unique_rate_publication"
            ),
            m.CheckConstraint(condition=m.Q(start__lte=m.F("end")), name="valid_rate_period"),
        ]
        indexes = [m.Index(fields=["workspace", "kind", "state", "start", "end"])]
