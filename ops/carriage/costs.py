# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Independent price approvals and reconciliation to the original accounts-payable line."""

from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from ..access import Conflict, record_event, revise
from ..billing.identity import key
from ..boards.base import cell, group, option, route, suggestions, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import validate
from ..boards.freight import canonical_digest, ensure
from ..charge_sources import origin, with_sources
from ..models import Charge
from ..money import formatted
from ..planning import seal, unseal
from ..records import ensure_open
from . import comparison, service
from .models import PRICE_OPEN, CarrierPrice

SOURCE = "carrier-price"
COST_KEY = "carrier-charge"
ACCEPTED = ("accepted", "hold", "moving", "done")
PRICES = {
    "review": "待核价|Price review",
    "approved": "已核价|Approved",
    "rejected": "退回|Rejected",
    "posted": "已关联应付|Payable linked",
    "withdrawn": "撤回|Withdrawn",
}


def current(r):
    return r.prices.filter(state__in=PRICE_OPEN).first()


def follow(board, r, p):
    path = route(service.SLUG, r.pk)
    resolve_action(board.req, path, SOURCE, "承运费用核对已更新")
    if p.state == "review":
        subject = "独立复核承运报价"
    elif p.state == "approved" and r.state in ACCEPTED:
        subject = "核实本票承运成本"
    else:
        return
    request_action(
        board.req,
        path,
        SOURCE,
        f"{r.number} · {subject}",
        r.shipment.number,
        shipment=r.shipment,
        due=min(timezone.localdate(), timezone.localdate(r.collect_by))
        if p.state == "review"
        else timezone.localdate(),
        urgent=p.state == "review",
    )


def propose(board, r, d):
    raw, sig, position = unseal(board, r, comparison.PURPOSE, d["snapshot"])
    params = validate(comparison.fields(r), board.req, r, raw)
    result = comparison.compute(r, params)
    if canonical_digest(result) != sig:
        raise Conflict("履约、汇率或单票资料已变化，请重新比价。")
    selected = next(q for q in result["rows"] if q["position"] == position)
    latest = r.prices.first()
    p = board.add(
        CarrierPrice,
        order=r,
        revision=latest.revision + 1 if latest else 1,
        original=dict(carrier=r.carrier, service=r.service),
        author=board.req.member,
        selection=selected,
        comparison=result,
        rationale=d["rationale"],
    )
    follow(board, r, p)


def review(board, r, d):
    p = current(r)
    ensure_open(r.shipment)
    if p.author == board.req.member:
        raise PermissionDenied("请由另一位财务、会计或负责人复核。")
    approve = d["decision"] == "approve"
    if approve:
        q = p.selection
        effective = timezone.localdate(comparison.moment(r))
        ensure(effective <= date.fromisoformat(q["expires"]), "承运报价已过期，请退回。")
        ensure(
            not comparison.fixed(r) or key(q["carrier"]) == key(r.carrier),
            "承运人已确定，请退回重新核对。",
        )
        sheet = p.comparison["sheet"]
        if sheet:
            from ..exchange.models import RateSheet

            ensure(
                RateSheet.objects.filter(
                    workspace=board.ws,
                    number=sheet["number"],
                    version=sheet["version"],
                    state="active",
                    start__lte=effective,
                    end__gte=effective,
                    checksum=sheet["sha256"],
                ).exists(),
                "汇率已不适用，请退回重新比价。",
            )
        if r.state == "ready":
            revise(
                r, carrier=r.carrier if comparison.fixed(r) else q["carrier"], service=q["service"]
            )
            service.follow(board, r, "已核对承运约定")
    revise(
        p,
        reviewer=board.req.member,
        reviewed=timezone.now(),
        decision=d["decision_note"],
        state="approved" if approve else "rejected",
    )
    follow(board, r, p)


def retire(board, r, p, reason):
    revise(p, state="withdrawn", closed=timezone.now(), closed_by=board.req.member, reason=reason)
    follow(board, r, p)


def transition(board, r, d, action):
    if action not in ("send", "accept", "void", "decline"):
        return
    p = current(r)
    if not p:
        return
    if action in ("void", "decline"):
        ensure(p.state != "posted", "已关联应付，请先核清承运成本。")
        retire(board, r, p, "委托终止")
    elif action == "send":
        ensure(p.state == "approved", "请先完成承运报价复核。")
        ensure(
            timezone.localdate(d["at"]) <= date.fromisoformat(p.selection["expires"]),
            "交单时报价已过期，请重新比价。",
        )
    elif action == "accept":
        ensure(p.state == "approved", "请先完成承运报价复核。")
        follow(board, r, p)


def release(board, r, d):
    p = current(r)
    ensure_open(r.shipment)
    if p.state == "review":
        ensure(p.author == board.req.member, "请由原提交人撤回报价，复核人可退回。")
    if p.state == "posted":
        c = p.charge
        if c.state != "void":
            ensure(
                c.state == "estimated"
                and not origin(c)
                and not c.accruals.filter(state="open").exists()
                and not c.funds_lines.filter(active=True).exists(),
                "请先处理账单、预提、付款或其他已占用的费用。",
            )
            if p.new_estimate:
                revise(c, state="void", void_reason=d["explanation"])
            record_event(board.req, c, "unlink_carriage", order=r.number, created=p.new_estimate)
    retire(board, r, p, d["explanation"])
    if r.state == "ready" and p.reviewed:
        revise(r, **p.original)
        service.follow(board, r, "重新核实承运约定")


def row(c):
    return dict(
        id=c.pk,
        version=c.version,
        number=c.number,
        item=c.item,
        state=c.state,
        amount=formatted(c.amount, c.currency),
        party=c.party,
        currency=c.currency,
        invoice=c.invoice,
    )


def matches(r, p):
    ensure_open(r.shipment)
    q = p.selection
    party = key(r.carrier)
    ensure(key(q["carrier"]) == party, "承运人与已核定的报价不符。")
    pool = with_sources(
        r.shipment.charges.filter(direction="AP", pass_through=False)
        .exclude(state="void")
        .exclude(carrier_prices__state="posted"),
        r.workspace,
    )
    found = []
    others = []
    for c in pool.order_by("pk"):
        if key(c.party) != party or c.currency != q["currency"]:
            others.append(row(c))
            continue
        src = origin(c)
        v = row(c)
        v["available"] = not src or (
            c.state in ("paid", "invoiced")
            and src["link"].startswith("/bills/")
            and not src.get("held")
        )
        found.append(v)
    found.sort(
        key=lambda x: (
            not x["available"],
            abs(Decimal(x["amount"]) - Decimal(q["amount"])),
            x["id"],
        )
    )
    duplicate = any(Decimal(v["amount"]) == Decimal(q["amount"]) for v in found)
    return found, duplicate, others


def proposal(board, r):
    p = current(r)
    records, duplicate, others = matches(r, p)
    sig = canonical_digest(p.pk, p.version, records, others)
    choices = []
    for v in records:
        if not v["available"]:
            continue
        same = Decimal(v["amount"]) == Decimal(p.selection["amount"])
        description = v["party"] + " · " + v["currency"] + " " + v["amount"]
        choices.append(
            option(
                "关联已有应付 · " + v["number"] + "|Use existing payable · " + v["number"],
                [description, description],
                dict(snapshot=seal(board, r, COST_KEY, [sig, v["id"]])),
                [
                    group(
                        "已记成本|Existing cost",
                        [
                            ("项目|Item", v["item"]),
                            ("账单号|Invoice", v["invoice"]),
                            ("核定价|Approved price", v["currency"] + " " + p.selection["amount"]),
                            (
                                "差额|Difference",
                                formatted(
                                    Decimal(v["amount"]) - Decimal(p.selection["amount"]),
                                    v["currency"],
                                ),
                            ),
                        ],
                    )
                ],
                "金额相符|Amount matches" if same else "有差额|Variance",
            )
        )
    if not duplicate:
        q = p.selection
        description = q["carrier"] + " · " + q["currency"] + " " + q["amount"]
        choices.append(
            option(
                "登记新增应付预估|Create payable estimate",
                [description, description],
                dict(snapshot=seal(board, r, COST_KEY, [sig, None])),
                [
                    table(
                        [
                            "本票尚未关联至委托的其他费用 · "
                            + str(len(records + others))
                            + " 笔，最多显示 20 笔",
                            "Unlinked costs on this job · up to 20 of "
                            + str(len(records + others)),
                        ],
                        [
                            "应付|Payable",
                            "往来方|Party",
                            "项目|Item",
                            "金额|Amount",
                            "账单|Invoice",
                        ],
                        [
                            [
                                cell(v["number"], f"/charges/{v['id']}"),
                                v["party"],
                                v["item"],
                                v["currency"] + " " + v["amount"],
                                v["invoice"],
                            ]
                            for v in (records + others)[:20]
                        ],
                    )
                ]
                if records or others
                else [],
                target="separate-cost" if records or others else "",
            )
        )
    return suggestions(
        "post-cost",
        choices,
        [
            f"同票、同承运人及币种有 {len(records)} 笔尚未关联的费用。先核对原有项目。制单或专项结算占用的费用不可选，有同额未关联费用时不再新增。",
            f"{len(records)} unlinked costs for this job, provider and currency. Check existing items first. Reserved lines cannot be selected. An equal amount blocks new estimates.",
        ],
    )


def post(board, r, d):
    p = current(r)
    expected, pk = unseal(board, r, COST_KEY, d["snapshot"])
    records, duplicate, others = matches(r, p)
    if canonical_digest(p.pk, p.version, records, others) != expected:
        raise Conflict("应付原始费用或报价已变化，请重新核对。")
    q = p.selection
    if pk:
        ensure(any(x["available"] and x["id"] == pk for x in records), "请选择未被占用的应付。")
        c = r.shipment.charges.get(pk=pk)
    else:
        ensure(not duplicate, "已有同额应付，请先核实。")
        ensure(
            not (records or others) or d.get("checked"),
            "请核实原报价、供应商和币种变更，确认本项尚未计入。",
        )
        c = board.add(
            Charge,
            "AP",
            shipment=r.shipment,
            party=r.carrier,
            direction="AP",
            currency=q["currency"],
            amount=Decimal(q["amount"]),
            item=("承运费 · " + r.service)[:100],
        )
    revise(
        p,
        charge=c,
        new_estimate=not pk,
        booked=row(c),
        poster=board.req.member,
        posted=timezone.now(),
        evidence=d["basis"],
        state="posted",
    )
    record_event(board.req, c, "carrier_cost", order=r.number, revision=p.revision, created=not pk)
    follow(board, r, p)
