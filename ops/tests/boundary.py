# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Observe live SQL across a whole forwarding workflow, including long multi-office jobs."""

import re

from django.apps import apps
from django.db import connection

from ops import product
from ops.boards.views import BOARDS


def watch_operations(case):
    domains = {
        "supply",
        "road",
        "rail",
        "railnet",
        "river",
        "warehouse",
        "fulfilment",
        "liner",
        "agency",
        "yard",
        "entries",
        "excise",
        "bonded",
        "borders",
        "cds",
        "transit",
        "ncts",
        "duty",
        "lowvalue",
        "tariff",
    }
    # Catch new business modules even if nobody adds their names above.
    domains.update(
        board.model.__module__.split(".")[1]
        for board in BOARDS.values()
        if product.option(board) and board.model is not None
    )
    tables = {
        model._meta.db_table
        for model in apps.get_app_config("ops").get_models(include_auto_created=True)
        if model.__module__.split(".")[1] in domains
    }
    case.assertTrue({"ops_fleet", "ops_entry", "ops_returnrequest"} <= tables)
    identifiers = re.compile(r"\bops_[a-z0-9_]+\b", re.IGNORECASE)
    touched = set()

    def observe(execute, sql, params, many, context):
        touched.update(name.lower() for name in identifiers.findall(sql))
        return execute(sql, params, many, context)

    # Store names only. The database connection's debug log may evict earlier requests.
    case.enterContext(connection.execute_wrapper(observe))
    return touched, tables
