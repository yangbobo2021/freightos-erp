# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Materialize multi-query reports against one consistent set of posted records."""

from functools import wraps

from django.db import connection, transaction


def consistent_read(fn):
    @wraps(fn)
    def wrap(*args, **kwargs):
        if connection.in_atomic_block:
            return fn(*args, **kwargs)
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return fn(*args, **kwargs)

    return wrap
