# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Follow material from reservation through issue, quality checks and disposition."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..dossiers.common import chronological
from . import common as c
from . import ledger, lineage
from .identifiers import scan_stock
from .kit_plan import SLUG, flows
from .models import KitOutput


def tasks(board, r):
    path = route(SLUG, r.pk)
    resolve_action(board.req, path, "kit-order", r.state)
    action = dict(reserved="领料", running="核实产出", check="核实损耗、质量和入库").get(r.state)
    if action:
        request_action(
            board.req, path, "kit-order", r.number + " · " + action, due=r.due, urgent=bool(r.loss)
        )


def materials(r):
    return r.materials.select_related(
        "position__lot__product",
        "position__lot__contract__warehouse",
        "position__bin__warehouse",
        "work__lot__product",
        "work__bin",
    ).order_by("pk")


def outputs(r):
    return r.results.select_related(
        "position__bin", "position__lot__product", "lot__product", "target__bin__warehouse"
    ).order_by("pk")


def cancel(board, r, d):
    event = ledger.begin(board, r.contract, "unreserve", timezone.now(), d["evidence"], SLUG, r)
    for x in materials(r):
        ledger.commit(board, event, x.position, -x.quantity)
    revise(r, state="void", reason=d["evidence"])
    tasks(board, r)


def checked(rows, items):
    scans = {x["item"].pk: x for x in items}
    ensure(len(scans) == len(items) and set(scans) == {x.pk for x in rows}, "请逐行扫描所有物料。")
    for line in rows:
        row = scans[line.pk]
        ensure(row["quantity"] == line.quantity, "请核对数量。")
        yield line, row


def issue(board, r, d, *, reverse=False):
    at = d["at"]
    chronological(at, r.started)
    ensure(d["station"] == r.station.code, "加工位实扫有误。")
    if not reverse:
        c.applicable(r.contract, at)
        ensure(
            r.recipe.state == "active" and r.recipe.product.state == "active", "清单或产品已失效。"
        )
    event = ledger.begin(
        board, r.contract, "return-kit" if reverse else "issue-kit", at, d["evidence"], SLUG, r
    )
    for item, row in checked(list(materials(r)), d["items"]):
        pos = item.position
        ensure(pos.bin.code == row["bin"], "请核对原货位。")
        if reverse:
            scan_stock(item.work, row["scan"])
            ledger.relocate(
                board,
                event,
                item.work,
                pos.bin,
                item.quantity,
                condition=pos.condition,
                plate=pos.plate,
            )
        else:
            scan_stock(pos, row["scan"])
            ensure(c.usable(pos, at, allow_reserved=True), "物料已不可领用。")
            work = ledger.relocate(
                board,
                event,
                pos,
                r.station,
                item.quantity,
                condition="work",
                plate=r.number,
                consume=True,
            )
            revise(item, work=work, scan=row["scan"])
    if reverse:
        revise(r, state="void", reason=d["evidence"])
    else:
        revise(r, state="running", started=at, operator=board.req.member)
    tasks(board, r)


def finish(board, r, d):
    at = d["at"]
    chronological(at, r.started)
    c.applicable(r.contract, at)
    ensure(d["station"] == r.station.code and r.recipe.state == "active", "请核对工位与清单。")
    inputs = list(materials(r))
    expected = {p.pk: n * r.runs for p, n in flows(r.recipe, r.operation)[1]}
    totals = defaultdict(Decimal)
    expiry = min((x.position.lot.expiry for x in inputs if x.position.lot.expiry), default=None)
    ensure(
        not expiry or expiry >= c.today(r.contract.warehouse, at), "有物料已过期，请先核实并处置。"
    )
    for line in d["results"]:
        p = line["product"]
        ensure(p.pk in expected and p.state == "active", "产出与清单不符。")
        ensure(
            not expiry or (line["expiry"] and line["expiry"] <= expiry),
            "产物效期不可超过最早到期物料。",
        )
        totals[p.pk] += line["quantity"]
        ensure(totals[p.pk] <= expected[p.pk], "产量超出清单约定。")
    ensure(expected == totals or d["loss"], "未足量产出，须注明损耗和处置。")
    event = ledger.begin(board, r.contract, r.operation, at, d["evidence"], SLUG, r)
    for x in inputs:
        ledger.withdraw(board, event, x.work, x.quantity)
    results = []
    for line in d["results"]:
        pos = ledger.accept(
            board, event, r.contract, line["product"], r.station, line["quantity"], line
        )
        board.add(KitOutput, order=r, lot=pos.lot, position=pos, quantity=line["quantity"])
        results.append(pos.lot)
    lineage.connect(board, SLUG, r, [x.position.lot for x in inputs], results)
    revise(
        r,
        state="check",
        completed=at,
        minutes=d["minutes"],
        notes=d["evidence"],
        loss=d["loss"],
        finisher=board.req.member,
    )
    tasks(board, r)


def disposition(board, r, d):
    at = d["at"]
    chronological(at, r.completed)
    ensure(
        board.req.member.pk not in (r.author_id, r.operator_id, r.finisher_id),
        "请交由未参与排单、领料及完工的主管独立核验。",
    )
    c.applicable(r.contract, at)
    event = ledger.begin(board, r.contract, "inspect", at, d["evidence"], SLUG, r)
    for result, row in checked(list(outputs(r)), d["items"]):
        b = row["bin"]
        lot = result.lot
        scan_stock(result.position, row["scan"])
        ensure(row["target"] == b.code, "目标货位实扫不符。")
        if row["outcome"] == "free":
            ensure(
                lot.state == "active"
                and lot.product.state == "active"
                and b.usage in ("reserve", "pick")
                and (not lot.expiry or lot.expiry >= c.today(r.contract.warehouse, at)),
                "冻结、停用或过期货物不可转为可用库存，请核对目标位。",
            )
        else:
            ensure(b.usage == "hold", "不合格品请转入隔离位。")
        target = ledger.relocate(
            board,
            event,
            result.position,
            b,
            result.quantity,
            condition=row["outcome"],
            plate=row["plate"],
        )
        revise(result, target=target, outcome=row["outcome"])
    revise(r, state="done", reviewer=board.req.member, decision=d["evidence"], released=at)
    tasks(board, r)
