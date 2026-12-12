# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Event ordering, physical quantities and authority decisions for controlled movements."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import F
from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, ensure
from ..controls.service import guard as trade_check
from ..dossiers.common import cargo, chronological, shipment_facts
from ..models import Stage
from ..money import formatted, require_amount
from ..records import ensure_open
from .models import ExciseEvent, ExciseItem, ExciseMove

SLUG = "excise-moves"
KINDS = {
    "suspended": "暂缓征税 · e-AD|Suspension · e-AD",
    "paid": "已税运输 · e-SAD|Duty-paid · e-SAD",
    "local": "本地程序|Local procedure",
}
GATES = {"departure": "启运前|Prior to departure", "delivery": "末端交接前|Before delivery"}
STATES = {
    "draft": "待复核|Review",
    "ready": "可递交|Ready",
    "submitted": "等监管验证|Submitted",
    "validated": "待发运|Validated",
    "moving": "在途|Moving",
    "arrived": "待交收货报告|Report required",
    "reported": "等结论|Reported",
    "done": "已核销|Discharged",
    "rejected": "已退回|Returned",
    "void": "已撤销|Void",
}
ACTIONS = {
    "create": "建立|Prepared",
    "review": "复核|Reviewed",
    "submit": "递交|Filed",
    "validate": "验证答复|Response",
    "dispatch": "启运|Dispatch",
    "amend": "改送|Redirect",
    "receive": "收货|Receipt",
    "report": "收货报告|Report",
    "return": "退补报告|Return report",
    "finish": "核销|Discharge",
    "void": "撤销|Cancel",
}
TERMINAL = ("void", "rejected", "done")


def history(board, r, kind, state, d, **updates):
    at = d.get("at")
    if at:
        chronological(at, r.last_at)
        updates["last_at"] = at
    revise(r, state=state, **updates)
    board.add(
        ExciseEvent,
        move=r,
        actor=board.req.member,
        kind=kind,
        at=at or timezone.now(),
        state=state,
        reference=d.get("reference", ""),
        evidence=d["evidence"],
        data=d.get("facts", {}),
    )
    path = route(SLUG, r.pk)
    resolve_action(board.req, path, "excise", d["evidence"])
    if state not in TERMINAL:
        request_action(
            board.req,
            path,
            "excise",
            r.shipment.number + " · 消费税运输" + STATES[state].split("|")[0],
            "核对监管流程、收货数量与实际回执。",
            shipment=r.shipment,
            due=r.deadline,
            urgent=state in ("reported", "arrived") or r.deadline <= timezone.localdate(),
        )


def paid_values(notice, shipment, ccy):
    if not notice:
        return None
    ensure(
        notice.state == "issued"
        and not notice.disputed
        and notice.currency == ccy
        and notice.run.revision.entry.shipment_id == shipment.pk,
        "请选择同票同币种已办理且无争议的税单。",
    )
    if notice.payable_id:
        ensure(notice.payable.state == "paid", "请核实已缴税款的付款流水。")
    cargo_ids = {x["item"]: x["cargo"] for x in notice.run.result["items"]}
    amounts = defaultdict(Decimal)
    for x in notice.result["items"]:
        for tax in x["taxes"]:
            if tax["kind"] == "excise":
                amounts[cargo_ids[x["item"]]] += Decimal(tax["amount"])
    ensure(sum(amounts.values()) > 0, "所选税单无已核实的消费税额。")
    return dict(amounts)


def create(board, d):
    job = d["shipment"]
    ensure_open(job)
    at = timezone.localdate(d["planned"])
    ensure(
        d["valid_from"] <= at <= d["valid_until"] and d["deadline"] >= at,
        "计划时间不在资质期限内或晚于报告期限。",
    )
    lines = d.pop("items")
    ids = [x["cargo"].pk for x in lines]
    ensure(len(set(ids)) == len(ids), "同一货项请合并登记。")
    ensure(
        not ExciseItem.objects.filter(cargo_id__in=ids).exclude(move__state__in=TERMINAL).exists(),
        "同一货项仍有未完成的监管运输。",
    )
    expected = paid_values(d["notice"], job, d["currency"])
    if d["kind"] == "suspended":
        ensure(
            expected is None and not any(x["credit"] for x in lines), "暂缓征税不能登记已缴抵扣。"
        )
    credits = {}
    goods = {}
    for x in lines:
        item = x["cargo"]
        ensure(item.shipment_id == job.pk and not item.void_reason, "申报货项须来自本票。")
        goods[str(item.pk)] = cargo(item)
        value = require_amount(x["credit"], d["currency"], positive=False)
        if value:
            credits[item.pk] = value
    if expected is not None:
        ensure(
            {k: v for k, v in expected.items() if v} == credits, "关联税单消费税与逐行已缴额不符。"
        )
    if d["kind"] == "paid":
        ensure(d["notice"] or d["paid_proof"], "已税运输须有税单或核实过的外部完税凭据。")
    if credits and not expected:
        ensure(d["paid_proof"], "请核实可抵扣税款的原始依据。")
    evidence = d.pop("paid_proof")
    facts = dict(
        shipment=shipment_facts(job),
        goods=goods,
        credit=evidence,
        receiver=d["receiver"],
        destination=d["destination"],
    )
    r = board.add(ExciseMove, "EM", author=board.req.member, facts=facts, **d)
    ExciseItem.objects.bulk_create(
        [ExciseItem(workspace=board.ws, move=r, position=i, **x) for i, x in enumerate(lines, 1)]
    )
    history(board, r, "create", "draft", dict(evidence=d["evidence"]))
    return r


def verify(r, at=None):
    ensure_open(r.shipment)
    ensure(r.facts["shipment"] == shipment_facts(r.shipment), "票面资料已有变化，请核实监管申报。")
    if r.notice_id:
        paid_values(r.notice, r.shipment, r.currency)
    for x in r.lines.select_related("cargo"):
        ensure(
            not x.cargo.void_reason and cargo(x.cargo) == r.facts["goods"][str(x.cargo_id)],
            "货项已有变化，请核实监管申报。",
        )
    if at:
        ensure(r.valid_from <= timezone.localdate(at) <= r.valid_until, "超出发运许可有效期。")


def send(board, r, d):
    verify(r, d["at"])
    ensure(r.arc and d["at"] >= r.planned, "请核对监管引用及计划发运时间。")
    trade_check(r.shipment, day=timezone.localdate(d["at"]))
    history(board, r, "dispatch", "moving", d)


def redirect(board, r, d):
    verify(r)
    ensure(
        (d["receiver"], d["destination"]) != (r.receiver, r.destination), "请核对新的收货人或场所。"
    )
    ensure(r.lines.filter(accepted__lt=F("quantity")).exists(), "已全部接收，无剩余数量。")
    ensure(d["deadline"] >= timezone.localdate(d["at"]), "请核对新的报告期限。")
    d["facts"] = {k: d[k] for k in ("receiver", "destination")}
    history(
        board,
        r,
        "amend",
        "validated" if r.state == "validated" else "moving",
        d,
        receiver=d["receiver"],
        destination=d["destination"],
        deadline=d["deadline"],
    )


def rows(r, data):
    lines = {str(x.pk): x for x in r.lines.all()}
    for item in data:
        x = lines.pop(item["line"], None)
        ensure(x, "不能重复登记或越范围登记监管货项。")
        yield x, item
    ensure(not lines, "请逐项报告，零数量也须保留。")


def receive(board, r, d):
    verify(r)
    report = []
    for x, item in rows(r, d["items"]):
        remaining = max(Decimal(0), x.quantity - x.accepted)
        ensure(item["accepted"] <= item["received"], "接受数量超过实收。")
        if item["received"] != remaining or item["accepted"] != item["received"]:
            ensure(item["difference"], "数量有差异或存在拒收，请提供逐项依据。")
        report.append(
            dict(
                position=x.position,
                remaining=amount_text(remaining),
                received=amount_text(item["received"]),
                accepted=amount_text(item["accepted"]),
                difference=item["difference"],
                receiver=r.receiver,
            )
        )
        revise(x, accepted=x.accepted + item["accepted"])
    d["facts"] = {"items": report}
    history(board, r, "receive", "arrived", d)


def finish(board, r, d):
    verify(r)
    ensure(d["duty_date"] <= timezone.localdate(d["at"]), "确认日期早于计税日期。")
    dispatch = r.events.get(kind="dispatch")
    ensure(d["duty_date"] >= timezone.localdate(dispatch.at), "计税日期早于发运。")
    facts = []
    for x, item in rows(r, d["items"]):
        require_amount(item["levy"], r.currency, positive=False)
        ensure(item["taxable"] <= max(x.quantity, x.accepted), "计税数量超出发运及实际收货记录。")
        if item["levy"]:
            ensure(item["taxable"], "有税额时须核对计税数量。")
        revise(x, taxable=item["taxable"], levy=item["levy"], basis=item["basis"])
        facts.append(
            dict(
                position=x.position,
                taxable=amount_text(x.taxable),
                levy=formatted(x.levy, r.currency),
                difference=amount_text(x.accepted - x.quantity),
                basis=x.basis,
            )
        )
    d["facts"] = {"items": facts}
    history(board, r, "finish", "done", d, duty_date=d["duty_date"], discharged_at=d["at"])


def guard_step(job, target, day=None):
    q = job.excise_moves.exclude(state__in=("void", "rejected"))
    if target == Stage.CANCELLED:
        ensure(not q.exists(), "请先核对消费税监管运输的撤销及回执。")
    if target == Stage.DEPARTED:
        ensure(
            not q.filter(gate="departure")
            .exclude(state__in=("moving", "arrived", "reported", "done"))
            .exists(),
            "请先核实消费税发运及监管编号。",
        )
    if target in (Stage.DELIVERED, Stage.CLOSED):
        for r in q:
            ensure(
                r.state == "done" and (not day or timezone.localdate(r.discharged_at) <= day),
                "请核对监管运输和核销日期。",
            )
