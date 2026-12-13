# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authorised contract capacity, never a navigation or engineering clearance."""

import re
from datetime import timedelta

from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from .models import CURRENT, RiverCraft, RiverMember, RiverSet, RiverTerminal


def extract(d):
    d["services"] = c.picked(d["services"], "service")
    d["categories"] = c.picked(d["categories"], "category")


def register_site(board, d):
    extract(d)
    ensure(set(d["services"]) & c.CARRIAGE.keys(), "至少选择一种实际装卸业务。")
    return board.add(RiverTerminal, "IWT", author=board.req.member, **d)


def limits(d):
    ensure(d["teu"] * 4 % 1 == 0, "箱位按四分之一 TEU 登记。")
    ensure(d["plugs"] <= d["teu"], "插座数不能超过已登记的可用箱位。")
    ensure(d["payload"] and (d["volume"] or d["teu"]), "请填写货载总重和可售箱位或容积。")


def register_craft(board, d):
    extract(d)
    ensure(d["start"] <= min(d["end"], d["inspection"]), "请核对授权期与检验日期。")
    serial = d["serial"]
    if d["scheme"] == "eni":
        ensure(re.fullmatch("[0-9]{8}", serial) and int(serial), "ENI 应为 8 位数字，保留前导零。")
        ident = "ENI:" + serial
    else:
        authority = d["authority"]
        ident = f"LOCAL:{len(authority)}:{authority}{serial}"
    if d["kind"] in c.MOTORS:
        ensure(
            not d["services"] and not d["categories"] and not any(d[k] for k in c.MEASURES),
            "专用拖推船不得单独设置货运能力或货类。",
        )
    else:
        limits(d)
        services = set(d["services"])
        ensure(d["categories"] and services, "请登记核准货类和业务。")
        ensure(bool(d["teu"]) == ("box" in services), "箱位和集装箱业务应同时登记。")
        ensure(bool(d["volume"]) == bool(services - {"box"}), "非箱货业务与容积不符。")
    return board.add(RiverCraft, "IWB", author=board.req.member, identity=ident, **d)


def usable(v, first, last):
    ensure(c.accepted(v) and v.owner.active and not v.held, f"{v.serial} · 船舶或所有人未启用。")
    ensure(
        v.start <= first <= last <= min(v.end, v.inspection), f"{v.serial} · 超出使用或核准期限。"
    )


def composition(board, d):
    lead = d["lead"]
    barges = c.picked(d.pop("barges"), "vessel")
    if lead.kind == "self":
        ensure(not barges, "独立自航合同不能附加驳船。")
    else:
        ensure(
            lead.kind in c.MOTORS and barges and all(x.kind == "lighter" for x in barges),
            "请选择拖推船和至少一艘非自航驳船。",
        )
    units = [lead, *barges]
    for v in units:
        usable(v, d["start"], d["end"])
    limits(d)
    for f in c.LIMITS:
        ensure(
            d[f.key] <= sum(getattr(v, f.key) for v in units),
            f.label.split("|")[0] + "超出逐船核准汇总。",
        )
    r = board.add(RiverSet, "IWS", author=board.req.member, **d)
    for i, v in enumerate(units, 1):
        board.add(RiverMember, formation=r, vessel=v, position=i)
    return r


def members(r):
    return [x.vessel for x in r.members.select_related("vessel__owner").order_by("position")]


def usable_set(r, first, last, *, pending=False):
    ensure((pending or c.accepted(r)) and r.operator.active, "船组或承运人未启用。")
    ensure(r.start <= first <= last <= r.end, "超出船组合同使用期。")
    boats = members(r)
    for v in boats:
        usable(v, first, last)
    return boats


def deadlines(board, r):
    boat = isinstance(r, RiverCraft)
    path = route(c.CRAFTS if boat else c.SETS, r.pk)
    resolve_action(board.req, path, "river-due", "期限已重新核对")
    if not c.accepted(r):
        return
    due = (min(r.end, r.inspection) if boat else r.end) - timedelta(days=7)
    request_action(
        board.req,
        path,
        "river-due",
        r.name + " · 复核内河运力授权与有效期",
        due=due,
        urgent=due <= timezone.localdate(),
    )


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        if isinstance(r, RiverTerminal):
            ensure(r.operator.active, "经营方已停用。")
        elif isinstance(r, RiverCraft):
            ensure(
                r.owner.active and min(r.end, r.inspection) >= timezone.localdate(),
                "船舶所有人停用或可用期已过。",
            )
        else:
            usable_set(r, r.start, r.end, pending=True)
            ensure(r.end >= timezone.localdate(), "合同已到期。")
    revise(
        r, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    if not isinstance(r, RiverTerminal):
        deadlines(board, r)


def retire(board, r, d):
    if isinstance(r, RiverTerminal):
        ensure(not r.windows.filter(CURRENT).exists(), "请先撤销码头窗口。")
        ensure(
            not any(
                q.exclude(state__in=("void", "done")).exists() for q in (r.arrivals, r.departures)
            ),
            "仍有在用内河委托。",
        )
    if isinstance(r, RiverSet):
        ensure(not r.voyages.exclude(state__in=("void", "done")).exists(), "仍有未关闭航次。")
    if isinstance(r, RiverCraft):
        ensure(
            not RiverSet.objects.filter(CURRENT, members__vessel=r).exists(),
            "请先处理仍在引用该船舶的组合。",
        )
        resolve_action(board.req, route(c.CRAFTS, r.pk), "river-held", "船舶注销")
    revise(r, state="withdrawn", reason=d["evidence"])
    if not isinstance(r, RiverTerminal):
        deadlines(board, r)


def hold(board, r, d):
    path = route(c.CRAFTS, r.pk)
    if r.held:
        ensure(
            r.owner.active and min(r.end, r.inspection) >= timezone.localdate(),
            "使用期已过或所有人已停用。",
        )
        resolve_action(board.req, path, "river-held", d["evidence"])
    else:
        request_action(
            board.req,
            path,
            "river-held",
            r.serial + " · 内河船舶暂停，请复核航次",
            notes=d["evidence"],
        )
    revise(r, held=not r.held)
