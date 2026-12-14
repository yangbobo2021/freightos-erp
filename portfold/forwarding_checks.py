# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Test-only SQL observations for the forwarding product's single application database."""

import re
from functools import cache

from django.apps import apps
from django.db import connection

TABLES = re.compile(r"\bops_[a-z0-9_]+\b", re.IGNORECASE)


@cache
def operator_tables():
    from ops import product
    from ops.boards.views import BOARDS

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
    return frozenset(tables)


def table_names(sql):
    # Never inspect parameters or retain statement text in verification records.
    return {name.lower() for name in TABLES.findall(sql)}


class ExtensionQuery(AssertionError):
    pass


def require_independent(access):
    if access:
        raise ExtensionQuery(
            "Forwarding request used operator tables: " + ", ".join(sorted(access))
        )


def prohibit_operator_sql(read):
    accessed = set()
    prohibited = operator_tables()

    def verify(execute, sql, params, many, context):
        accessed.update(prohibited.intersection(table_names(sql)))
        require_independent(accessed)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(verify):
        value = read()
    # A domain-specific handler may have intercepted the first error.
    require_independent(accessed)
    return value


def guarded_stream(chunks):
    # Suspend the wrapper at each yield. A response can be iterated much later,
    # after another request or a maintenance operation on this same connection.
    iterator = iter(chunks)
    end = object()
    while (v := prohibit_operator_sql(lambda: next(iterator, end))) is not end:
        yield v


def check_requests(get_response):
    """Installed only by the synchronous Django and WSGI browser test hosts."""

    def dispatch(request):
        response = prohibit_operator_sql(lambda: get_response(request))
        if response.streaming:
            if response.is_async:
                raise AssertionError(
                    "The synchronous test host cannot verify asynchronous streams."
                )
            response.streaming_content = guarded_stream(response.streaming_content)
        return response

    return dispatch
