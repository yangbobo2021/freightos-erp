# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Aggregate enforcing quantities. SQL NUMERIC is exact on PostgreSQL.

For a local SQLite ledger read each model field at its stored business scale
before addition. A floating point SUM can leave residual exposure after a full
reversal. Presentation-only charts still round at their display boundary.
"""

from django.db import connections
from django.db.models import Sum


def fixed_totals(source, key, *fields):
    q = source.order_by()
    if connections[q.db].vendor == "postgresql":
        sums = {f"total_{i}": Sum(field, default=0) for i, field in enumerate(fields)}
        grouped = q.values(key).annotate(**sums).values_list(key, *sums)
        return {x[0]: x[1:] for x in grouped}
    result = {}
    empty = (0,) * len(fields)
    for group, *values in q.values_list(key, *fields).iterator():
        result[group] = tuple(
            v + (amount or 0) for v, amount in zip(result.get(group, empty), values, strict=True)
        )
    return result
