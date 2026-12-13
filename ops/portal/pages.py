# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared validation and bounded list responses for external accounts."""

from django.db.models import Count
from rest_framework import serializers as s


def read(params, key, choices=None, default=""):
    value = params.get(key) or default
    if choices:
        return s.ChoiceField(choices=choices, allow_blank=not default).run_validation(value)
    return s.CharField(max_length=120, allow_blank=True).run_validation(value)


def page(params, query, project, groups=None, default="all", size=20):
    current = s.IntegerField(min_value=1, max_value=1000000).run_validation(params.get("page", 1))
    if groups:
        key = read(params, "view", ["all", *groups], default)
        counts = query.aggregate(
            total=Count("pk"), **{k: Count("pk", filter=p) for k, p in groups.items()}
        )
        counts["all"] = counts.pop("total")
        count = counts[key]
        if key != "all":
            query = query.filter(groups[key])
    else:
        counts = {}
        count = query.count()
    start = (current - 1) * size
    return dict(
        count=count,
        counts=counts,
        page=current,
        pages=(count + size - 1) // size,
        results=[project(v) for v in query[start : start + size]],
    )
