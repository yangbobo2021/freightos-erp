# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compute by item and retain the exact currency allocation and tax bases."""

from collections import defaultdict
from decimal import Decimal, localcontext

from ..access import Conflict
from ..boards.freight import amount_text, canonical_digest, ensure
from ..entries import impact
from ..entries.validation import fresh
from ..exchange import service as fx
from ..money import distribute, formatted, require_amount, rounded
from ..records import ensure_open
from . import rules

SCOPES = {
    "both": "增加完税价格及成本|Add to customs value and cost",
    "valuation": "仅增加完税价格|Increase customs value only",
    "deduction": "仅扣减完税价格|Reduce customs value only",
    "destination": "增值税调整和成本|VAT adjustment and cost",
    "vat": "仅增值税调整|VAT basis adjustment only",
    "cost": "仅增到岸成本|Increase landed cost only",
    "credit": "扣减到岸成本|Reduce landed cost only",
    "replacement": "指定行替代估值|Substitute value of one item",
}
BASIS = {
    "billed": "发票金额|Invoice value",
    "gross": "毛重|Gross mass",
    "net": "净重|Net mass",
    "quantity": "数量|Quantity",
    "packages": "包装件数|Packages",
    "even": "均分|Equal shares",
}
STAGES = ("approved", "sent", "query", "held", "accepted", "released")
TOTALS = ("billed", "customs", "inland", "tax", "credit", "cash", "landed")


def validated(entry, plan, sheet):
    ensure_open(entry.shipment)
    ensure(
        entry.state in STAGES and not impact.outstanding(entry), "请核对已复核的现行申报及其资料。"
    )
    v = entry.versions.first()
    ensure(
        v
        and v.revision == entry.revision
        and v.status in STAGES
        and v.reviewer_id
        and canonical_digest(v.payload) == v.digest,
        "申报底稿失效。",
    )
    if entry.state == "approved":
        fresh(entry, v)
    ensure(
        plan.state == "active"
        and plan.jurisdiction == entry.jurisdiction
        and plan.flow == entry.flow
        and plan.start <= entry.applicable_on <= plan.end,
        "方案与申报方向、法域或适用日期不符。",
    )
    ensure(plan.digest == rules.digest(plan), "请核对税费方案原始版本。")
    if sheet:
        fx.verify(sheet, entry.applicable_on, "customs", entry.jurisdiction)
    return v


def proposal(entry, plan, sheet, costs):
    v = validated(entry, plan, sheet)
    ccy = plan.currency
    at = entry.applicable_on
    items = []
    for invoice in v.payload["invoices"]:
        goods = invoice["items"]
        converted = fx.split(
            sheet,
            [g["price"] for g in goods],
            invoice["currency"],
            ccy,
            at,
            "customs",
            entry.jurisdiction,
        )
        for g, amt in zip(goods, converted, strict=True):
            items.append(
                dict(
                    item=g,
                    invoice=invoice["reference"],
                    currency=invoice["currency"],
                    billed=amt,
                    valuation=None,
                    inland=Decimal(0),
                    vat=Decimal(0),
                    plus=Decimal(0),
                    allocations=[],
                )
            )
    ensure(items, "没有可计价的行。")
    seen = set()
    changes = []
    for n, x in enumerate(costs, 1):
        reference = x["reference"].strip().casefold()
        ensure(reference not in seen, "费用引用号重复，请注明不同明细行。")
        seen.add(reference)
        src = x["currency"]
        total = fx.convert(sheet, x["amount"], src, ccy, at, "customs", entry.jurisdiction)
        ensure(total > 0, "调整金额折算为零或负数。")
        pos = x["position"]
        match = x["invoice"]
        ensure(not pos or match, "指定发票行号时须注明发票号。")
        group = [
            r
            for r in items
            if (not match or r["invoice"] == match) and (not pos or r["item"]["position"] == pos)
        ]
        ensure(group, "没有对应的发票或行号。")
        basis = x["basis"]
        if basis == "quantity":
            ensure(len({r["item"]["unit"] for r in group}) == 1, "不同成交单位不能按数量分摊。")
        weights = [
            r["billed"]
            if basis == "billed"
            else 1
            if basis == "even"
            else Decimal(r["item"][basis])
            for r in group
        ]
        sc = x["scope"]
        if sc == "replacement":
            ensure(
                pos and len(group) == 1 and group[0]["valuation"] is None,
                "请为替代估值指定唯一发票行。",
            )
            weights = [1]
        values = distribute(total, weights, ccy)
        for row, value in zip(group, values, strict=True):
            if sc == "replacement":
                row["valuation"] = value
            if sc in ("both", "valuation", "deduction"):
                row["plus"] += -value if sc == "deduction" else value
            if sc in ("both", "destination", "cost", "credit"):
                row["inland"] += -value if sc == "credit" else value
            if sc in ("destination", "vat"):
                row["vat"] += value
            row["allocations"].append(dict(line=n, scope=sc, value=formatted(value, ccy)))
        changes.append(
            {
                **x,
                "line": n,
                "amount": formatted(x["amount"], src),
                "converted": formatted(total, ccy),
            }
        )
    totals = defaultdict(Decimal)
    outputs = []
    groups = defaultdict(Decimal)
    matched = set()
    for sequence, r in enumerate(items, 1):
        x = r["item"]
        substitute = r["valuation"]
        if x["method"] not in ("transaction", "export"):
            ensure(substitute is not None, "使用替代估价方法时请按发票行指定核定估值及依据。")
        r["customs"] = (substitute if substitute is not None else r["billed"]) + r["plus"]
        ensure(r["customs"] >= 0, "完税价格为负数，请核对扣减依据。")
        r["tax"] = r["credit"] = Decimal(0)
        taxes = []
        for measure in rules.resolve(plan.measures, x, entry.procedure):
            result = rules.assess(measure, x, r, r["tax"], ccy)
            matched.add(result["rule"])
            r["tax"] += Decimal(result["amount"])
            groups[result["key"]] += Decimal(result["amount"])
            r["credit"] += Decimal(result["recoverable"])
            taxes.append(result)
        r["cash"] = r["billed"] + r["inland"] + r["tax"]
        r["landed"] = r["cash"] - r["credit"]
        ensure(r["landed"] >= 0, "到岸成本为负数，请核实冲减项。")
        for k in TOTALS:
            totals[k] += r[k]
        outputs.append(
            dict(
                seq=sequence,
                invoice=r["invoice"],
                position=x["position"],
                item=x["id"],
                cargo=x["cargo_id"],
                sku=x["sku"],
                description=x["description"],
                code=x["code"],
                origin=x["origin"],
                quantity=x["quantity"],
                net=x["net"],
                gross=x["gross"],
                packages=x["packages"],
                unit=x["unit"],
                original_currency=r["currency"],
                original=x["price"],
                method=x["method"],
                valuation=x["valuation"],
                substitute=formatted(substitute, ccy) if substitute is not None else "",
                preference=x["preference"],
                allocations=r["allocations"],
                taxes=taxes,
                vat=formatted(r["vat"], ccy),
                landed_unit=amount_text(rounded(r["landed"] / Decimal(x["quantity"]), 8)),
                **{k: formatted(r[k], ccy) for k in TOTALS},
            )
        )
    summary = {k: formatted(require_amount(totals[k], ccy, positive=False), ccy) for k in TOTALS}
    result = dict(
        format="portfold.valuation.v1",
        entry=entry.number,
        revision=v.revision,
        entry_hash=v.digest,
        plan=plan.number,
        plan_hash=plan.digest,
        plan_version=plan.version,
        measures=[x for x in plan.measures if x["line"] in matched],
        applicable=str(at),
        currency=ccy,
        exchange=fx.source(sheet),
        adjustments=changes,
        items=outputs,
        totals=summary,
        levies={k: formatted(v, ccy) for k, v in groups.items()},
    )
    return v, result, canonical_digest(result)


def calculate(entry, plan, sheet, costs):
    with localcontext() as ctx:
        ctx.prec = 60
        return proposal(entry, plan, sheet, costs)


def recheck(run):
    v, result, digest = calculate(run.revision.entry, run.plan, run.exchange, run.inputs)
    if v.pk != run.revision_id or digest != run.digest or canonical_digest(run.result) != digest:
        raise Conflict("核定申报、估价方案或换算依据已变，请重新计算。")
    return result
