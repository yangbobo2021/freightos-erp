# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import models

from ..models import Membership, Record, Role


class AnalysisView(Record):
    author = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    owner_role = models.CharField(max_length=12, choices=Role)
    audience = models.CharField(max_length=12, choices=Role, blank=True)
    title = models.CharField(max_length=80)
    title_key = models.CharField(max_length=255)
    window = models.CharField(max_length=16)
    params = models.JSONField()
    archived = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("author", "owner_role", "title_key"),
                condition=models.Q(archived=False, audience=""),
                name="private_report_name",
            ),
            models.UniqueConstraint(
                fields=("workspace", "audience", "title_key"),
                condition=models.Q(archived=False) & ~models.Q(audience=""),
                name="role_report_name",
            ),
        ]
        indexes = [models.Index(fields=("workspace", "archived", "audience"))]
