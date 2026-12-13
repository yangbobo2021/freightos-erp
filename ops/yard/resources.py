# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import record_event, revise
from ..boards.freight import ensure
from ..road import common as truck
from . import common as c
from .models import Yard, YardBlock, YardGrant, YardPoint


def create(board, d):
    p = d["site"]
    ensure(not hasattr(p, "yard"), "该取送场所已有场站。")
    ensure(not p.warehouse_id or p.warehouse.state == "open", "关联仓库未启用。")
    services = truck.unique(d.pop("services"), "service")
    ensure(d["kind"] != "warehouse" or p.warehouse_id, "仓库场区需关联已登记仓库的取送场所。")
    return board.add(Yard, "YD", services=services, **d)


def grant(board, r, d):
    ensure(not r.grants.filter(clerk=d["clerk"], ended=None).exists(), "该门岗已有场站分派。")
    board.add(YardGrant, yard=r, actor=board.req.member, **d)
    record_event(board.req, r, "assign_gate", clerk=d["clerk"].pk)


def release(board, r, d):
    g = d["grant"]
    revise(g, ended=timezone.now(), ended_by=board.req.member, reason=d["evidence"])
    record_event(board.req, r, "unassign_gate", clerk=g.clerk_id)


def resources(board, d):
    yard = d["yard"]
    c.usable(yard)
    site = yard.site
    kind = d["kind"]
    dims = [d[k] for k in ("bay", "row", "tier")]
    stack = kind == "stack"
    vehicle = kind not in c.CELLS
    if stack:
        ensure(all(dims), "堆位须给出贝、排、层。")
    else:
        ensure(not any(dims), "仅堆位填写贝、排、层。")
    if d["direction"] != "both":
        ensure(kind in ("gate", "dock", "scale", "pad"), "仅闸口、月台、地磅和交接位区分方向。")
    classes = truck.unique(d["classes"], "kind")
    sizes = truck.unique(d["equipment"], "equipment")
    if vehicle:
        ensure(set(classes) <= set(site.classes), "场内车型不得超出场所范围。")
        ensure(not site.gross or d["gross"] <= site.gross, "车辆总重不得超出场所上限。")
        ensure(
            not d["height"] or not site.clearance or d["height"] <= site.clearance,
            "限高超过场所上限。",
        )
    else:
        ensure(not classes and not d["height"], "堆位和理货区不限定动力车型或车辆外高。")
    ensure(not stack or sizes, "堆位请设置允许的箱型。")
    ensure(kind != "floor" or not sizes, "理货区按货批入位。")
    ensure(
        not d["plugged"]
        or (
            kind not in ("gate", "scale", "floor")
            and (not sizes or any(k.endswith("RF") for k in sizes))
        ),
        "供电位须兼容冷箱。",
    )
    if stack and d["tier"] > 1:
        lower = yard.points.filter(
            kind="stack", area=d["area"], bay=d["bay"], row=d["row"], tier=d["tier"] - 1
        ).first()
        ensure(lower and lower.state == "active", "请从下往上登记连续堆位。")
        ensure(
            {k[:2] for k in sizes} <= {k[:2] for k in lower.equipment},
            "上一层允许的箱长超出下层支持范围。",
        )
    d.update(
        categories=truck.unique(d["categories"], "category"),
        classes=(classes or site.classes) if vehicle else [],
        equipment=sizes,
    )
    point = board.add(YardPoint, "YP", **d)
    revise(yard)
    record_event(board.req, yard, "point_added", point=point.code, area=point.area)
    return point


def close(board, p, d):
    ensure(d["start"] < d["end"], "请核实停用时段。")
    ensure(
        not p.blocks.filter(revoked=None, start__lt=d["end"], end__gt=d["start"]).exists(),
        "停用时段重叠。",
    )
    board.add(YardBlock, point=p, actor=board.req.member, **d)
    revise(p.yard)


def reopen(board, p, d):
    revise(d["block"], revoked=timezone.now(), revoked_by=board.req.member, reason=d["evidence"])
    revise(p.yard)


def end_assignments(req, member):
    for grant in YardGrant.objects.filter(
        workspace=req.workspace, clerk=member, ended=None
    ).select_related("yard"):
        revise(grant, ended=timezone.now(), ended_by=req.member, reason="账号停用或岗位调整")
        revise(grant.yard)
        record_event(req, grant.yard, "unassign_gate", clerk=member.pk)
