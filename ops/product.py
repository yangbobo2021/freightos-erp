# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Freight forwarding stands alone. Optional operator workflows need an explicit grant."""

from functools import lru_cache

from django.core.checks import Error, Tags, register
from django.db.models import Q
from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from .foundation.models import Role

# A new board must be assigned to one scope before it is exposed.
BASE = frozenset(
    """
    calendars allotments quotas draws capacity-plans service-cases carrier-orders delivery-variances broker-cases dispatch-notices client-papers client-bookings packing-plans
    time-tariffs container-fees ocean-bills sea-claims sea-units ocean-bookings
    hub-terms hub-clearing hub-stations hub-runs hub-plans
    exchange-rates advance-policies advance-reports
    screening-lists cargo-editions trade-controls screenings certificates dossiers
    waybills air-credentials air-files air-declarations flights air-incidents air-units air-bookings
""".split()
)
OPTIONS = {
    "supply": "采购与渠道履约",
    "customs": "专业报关与监管",
    "stock": "合同仓与配送",
    "road": "车辆和司机运营",
    "yard": "自营场站",
    "rail": "铁路运营",
    "river": "内河运营",
    "liner": "班轮和船代",
}
REQUIRES = {"yard": ("road",), "stock": ("supply",)}
OVERRIDES = {"return-refunds": "stock", "storage-bills": "stock", "storage-prices": "stock"}
FIELD = {Role.DRIVER: "road", Role.COUNTER: "stock", Role.HANDLER: "stock", Role.GATE: "yard"}


def option(board):
    if board.slug in BASE:
        return ""
    return OVERRIDES.get(board.slug, board.module)


def tracked(workspace, key):
    """Keep controls in force after disabling an operation which wrote durable facts."""
    return key in workspace.extensions or key in workspace.retained_extensions


def permitted(workspace, board):
    key = option(board)
    return not key or key in OPTIONS and key in workspace.extensions


def available(workspace, slug):
    from .boards.base import BOARDS

    board = BOARDS.get(slug)
    return bool(board and permitted(workspace, board))


def roles(workspace):
    return [r for r in Role.values if r not in FIELD or FIELD[r] in workspace.extensions]


def check_role(workspace, role):
    if role in FIELD and FIELD[role] not in workspace.extensions:
        raise PermissionDenied("此岗位所属的扩展未开通。")


def check_access(workspace, view, slug):
    feature = getattr(view, "extension", None)
    if feature and feature not in workspace.extensions:
        raise Http404
    if slug and not available(workspace, slug):
        raise Http404


def validate(keys):
    if len(keys) != len(set(keys)) or not set(keys) <= OPTIONS.keys():
        raise ValueError("扩展名称未知或重复。可选 " + ", ".join(OPTIONS))
    for k in keys:
        missing = set(REQUIRES.get(k, ())) - set(keys)
        if missing:
            raise ValueError(f"{k} 依赖 {', '.join(sorted(missing))}，请显式列出。")
    return sorted(keys)


@lru_cache(maxsize=256)
def disabled(keys):
    from .boards.base import BOARDS

    return tuple(sorted(slug for slug, b in BOARDS.items() if option(b) and option(b) not in keys))


def tasks(workspace, query):
    # Choose the smaller side where possible. Regular user tasks have no work link.
    from .boards.base import BOARDS

    denied = disabled(tuple(sorted(workspace.extensions)))
    if not denied:
        return query
    if len(denied) * 2 > len(BOARDS):
        expr = Q(work_link="") | ~Q(work_link__startswith="/work/")
        for slug in BOARDS.keys() - set(denied):
            expr |= Q(work_link__startswith=f"/work/{slug}/")
        return query.filter(expr)
    expr = Q()
    for slug in denied:
        expr |= Q(work_link__startswith=f"/work/{slug}/")
    return query.exclude(expr)


def has_access(workspace, link):
    if not link or not link.startswith("/work/"):
        return True
    return available(workspace, link.split("/")[2].split("?")[0])


@register(Tags.models)
def coverage(app_configs, **kwargs):
    from .boards.views import BOARDS

    stale = (BASE | OVERRIDES.keys()) - BOARDS.keys()
    missing = {b.slug for b in BOARDS.values() if option(b) and option(b) not in OPTIONS}
    if stale or missing:
        return [
            Error("Update product scope for " + ", ".join(sorted(stale | missing)), id="ops.E011")
        ]
    return []
