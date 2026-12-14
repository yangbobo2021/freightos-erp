# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Observe SQL across a whole business workflow, including long multi-office jobs."""

from django.db import connection

from portfold.forwarding_checks import operator_tables, table_names


def watch_operations(case):
    tables = operator_tables()
    case.assertTrue({"ops_fleet", "ops_entry", "ops_returnrequest"} <= tables)
    touched = set()

    def observe(execute, sql, params, many, context):
        touched.update(table_names(sql))
        return execute(sql, params, many, context)

    # Store names only. The database connection's debug log may evict earlier requests.
    case.enterContext(connection.execute_wrapper(observe))
    return touched, tables
