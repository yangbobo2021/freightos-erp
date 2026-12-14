# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use the original opening day on operational reports. Keep database timestamps intact."""

from django.db.models.functions import Coalesce, TruncDate


def opened(prefix=""):
    return Coalesce(prefix + "continuation__opened_on", TruncDate(prefix + "created_at"))
