# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Agency funds remain attributable to a single mandate and settlement currency."""

from decimal import Decimal, localcontext

from django.utils import timezone

from ..access import Conflict
from ..boards.freight import amount_text as plain
from ..boards.freight import ensure
from ..money import cash, formatted, require_amount
from .models import AgencyMovement

ACCOUNTS = "agency-accounts"
STATEMENTS = "principal-statements"
TYPES = {
    "call": "港使费|Port disbursement",
    "voyage": "航次收支|Voyage",
    "misc": "非船舶杂收支|Sundry",
}
STATES = {
    "draft": "待编制|Draft",
    "review": "预算待核|PDA review",
    "active": "归集中|Open",
    "checking": "决算待核|FDA review",
    "approved": "待委托人确认|Awaiting principal",
    "final": "待结算|Final",
    "allocated": "清算中|In statement",
    "settled": "已结清|Settled",
    "void": "已撤销|Void",
}
ACCOUNTING = {
    "cost": "代付费用|Expense",
    "income": "代收款|Collection",
    "freight": "代收运费|Freight collected",
    "fee": "固定代理费|Fixed agency fee",
}
SIDES = {**ACCOUNTING, "advance": "收到预拨|Funds received", "refund": "退回预拨|Advance returned"}
TOTALS = {
    **SIDES,
    "commission": "运费佣金|Commission",
    "balance": "委托人应付净额|Due from principal",
}
FUNDS = ("advance", "refund")
PHASES = {"budget": "预算|Pro forma", "actual": "决算|Final"}
DECISIONS = {
    "open": "待核|Open",
    "accepted": "已核准|Approved",
    "returned": "退回|Returned",
    "withdrawn": "已撤回|Withdrawn",
}


def convert(value, fx, original, target, source):
    require_amount(value, original)
    if original == target:
        ensure(fx == 1, "同币种换算率应为 1。")
    else:
        ensure(source, "不同币种必须附换算口径、日期和来源。")
    with localcontext() as ctx:
        ctx.prec = 50
        return require_amount(cash(value * fx, target), target)


def prepare_budget(rows, currency):
    seen = set()
    out = []
    for row in rows:
        ensure(row["key"] not in seen, "同一预算内编号重复。")
        seen.add(row["key"])
        value = convert(row["original"], row["fx"], row["currency"], currency, row["source"])
        out.append(
            dict(
                row,
                value=formatted(value, currency),
                original=formatted(row["original"], row["currency"]),
                fx=plain(row["fx"]),
            )
        )
    return out


def total(rows, code, rate):
    data = {k: Decimal(0) for k in TOTALS}
    for x in rows:
        data[x["side"]] += Decimal(x["value"])
    data["commission"] = cash(data["freight"] * rate / 100, code)
    data["balance"] = (
        data["cost"]
        + data["commission"]
        + data["fee"]
        + data["refund"]
        - data["income"]
        - data["freight"]
        - data["advance"]
    )
    return {k: formatted(require_amount(v, code, positive=False), code) for k, v in data.items()}


def budget(a):
    return dict(
        reference=a.reference,
        principal=a.principal.name,
        account=a.number,
        currency=a.currency,
        kind=a.kind,
        authority=a.authority,
        voyage_id=a.voyage_id,
        voyage=a.voyage.voyage if a.voyage_id else "",
        vessel=a.voyage.vessel if a.voyage_id else "",
        port=a.call.port if a.call_id else "",
        commission=plain(a.commission),
        requested=formatted(a.requested, a.currency),
        rows=a.budget,
        totals=total(a.budget, a.currency, a.commission),
    )


def entries(a):
    return a.entries.select_related(
        "party", "service__call", "lot", "charge", "actor__user"
    ).filter(voided="")


def describe(x, a):
    return dict(
        number=x.number,
        side=x.side,
        label=x.label,
        party=x.party.name,
        bill=x.bill,
        reference=x.reference,
        service=x.service.reference if x.service_id else "",
        charge=x.charge.number if x.charge_id else "",
        lot=x.lot.number if x.lot_id else "",
        date=str(x.occurred),
        key=x.budget_line,
        currency=x.currency,
        original=formatted(x.original, x.currency),
        fx=plain(x.fx),
        source=x.source,
        value=formatted(x.value, a.currency),
        evidence=x.evidence,
        by=x.actor.user.username,
    )


def movements(a, check=False):
    out = []
    for e in entries(a):
        if check:
            if e.lot_id:
                loaded = e.lot.state in ("unloaded", "delivered") or (
                    e.lot.state == "loaded" and e.lot.origin_id == a.call_id
                )
                ensure(
                    loaded and e.bill == e.lot.bill, "关联委托作业未完或提单已变更，请核对原凭证。"
                )
            ensure(not e.service_id or e.service.state == "finished", "请确认关联服务已完成。")
            ensure(
                not e.charge_id
                or (
                    e.charge.state == "paid"
                    and e.charge.amount == e.original
                    and e.charge.currency == e.currency
                ),
                "关联费用核销有变化。",
            )
        out.append(describe(e, a))
    return out


def actual(a, check=True):
    if check:
        ensure(not a.call_id or a.call.state in ("sailed", "omitted"), "请确认离港或跳港凭证。")
        ensure(a.kind != "voyage" or a.voyage.state == "complete", "航次尚未完成。")
        ensure(a.principal.active, "委托人已停用。")
    rows = movements(a, check)
    if check:
        ensure(rows, "请先归集实际凭证。")
    source = budget(a)
    source["estimate"] = source["totals"]
    source["planned"] = source["rows"]
    source["rows"] = rows
    source["totals"] = total(rows, a.currency, a.commission)
    return source


def revision(a):
    return a.reviews.get(revision=a.revision)


def verify(a, record):
    data = actual(a) if record.kind == "actual" else budget(a)
    if {k: v for k, v in record.snapshot.items() if k != "suggestion"} != data:
        raise Conflict("委托人、航次或凭单内容已变，请退回核对原始凭证。")


def capture(board, a, d):
    side = d["side"]
    customer = d["party"]
    advance = side in FUNDS
    lot = d["lot"]
    service = d["service"]
    charge = d["charge"]
    ensure(d["occurred"] <= timezone.localdate(), "请核实已经发生的收付日期。")
    if advance or side == "fee":
        ensure(
            customer.pk == a.principal_id and not (advance and (lot or service or charge)),
            "预拨收退和代理费需核对委托人，预拨不挂服务或提单。",
        )
    if lot:
        ensure(
            lot.voyage_id == a.voyage_id and lot.principal_id == a.principal_id and lot.bill,
            "请核对委托人、航次与提单号。",
        )
        if a.call_id:
            ensure(a.call_id in (lot.origin_id, lot.destination_id), "提单不在当前装卸港。")
    if service:
        ensure(
            service.call.voyage_id == a.voyage_id
            and (not a.call_id or a.call_id == service.call_id),
            "港口服务与本次委托不符。",
        )
        ensure(side == "cost" and customer.pk == service.vendor_id, "服务费请按服务商登记代付。")
    if charge:
        ensure(
            lot
            and lot.booking_id
            and lot.booking.parts.filter(active=True, shipment_id=charge.shipment_id).exists(),
            "费用与承运委托对应的货代单票不符。",
        )
        ensure(
            charge.state == "paid"
            and not charge.pass_through
            and charge.party == customer.name
            and charge.amount == d["original"]
            and charge.currency == d["currency"],
            "请核对已核销费用的单位及原币金额。",
        )
        ensure(
            (charge.direction == "AR" and side in ("income", "freight"))
            or (charge.direction == "AP" and side == "cost"),
            "费用收付方向不符。",
        )
        ensure(
            not charge.payments.filter(paid_on__gt=d["occurred"], reversed_reason="").exists(),
            "归集日期早于货代核销日。",
        )
        ensure(not charge.agency_movements.filter(voided="").exists(), "该费用已归集。")
    ensure(
        not AgencyMovement.objects.filter(
            workspace=board.ws, party=customer, reference=d["reference"], side=side, voided=""
        ).exists(),
        "该单位同类凭单已归集。",
    )
    if d["budget_line"]:
        ensure(
            any(r["key"] == d["budget_line"] and r["side"] == side for r in a.budget),
            "预算行与实际类别不符。",
        )
    value = convert(d["original"], d["fx"], d["currency"], a.currency, d["source"])
    item = board.add(
        AgencyMovement,
        "EX",
        account=a,
        actor=board.req.member,
        bill=lot.bill if lot else "",
        value=value,
        **d,
    )
    check_funds(a)
    return item


def check_funds(a):
    balance = Decimal(0)
    for x in a.entries.filter(voided="", side__in=FUNDS):
        balance += x.value if x.side == "advance" else -x.value
        ensure(balance >= 0, "按实际收付顺序核查，退回预拨超过可用余额。")
