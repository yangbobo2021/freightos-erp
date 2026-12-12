# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import defaultdict
from decimal import Decimal

from ..boards.base import external, group, label, link, page, stamp, state, table
from ..boards.forms import pair
from ..liner.capacity import PORTS, ROUTE
from ..money import distribute, formatted
from . import learn
from .ledger import (
    DECISIONS,
    PHASES,
    SIDES,
    STATEMENTS,
    TOTALS,
    TYPES,
    actual,
    budget,
    revision,
    total,
)


def warn_delta(row, key):
    return Decimal(row["totals"][key]) - Decimal(row["estimate"][key])


def amounts(x):
    c = x["currency"]
    if "estimate" not in x:
        return group(
            "预计收支|Expected flows",
            [
                (v, x["totals"][k] + " " + c)
                for k, v in TOTALS.items()
                if k not in ("advance", "refund")
            ],
        )
    return table(
        "预算与实际|Budget vs actual",
        ["类别|Flow", "预计|Estimate", "实际|Actual", "差额|Change", "币种|CCY"],
        [
            [label(v), x["estimate"][k], x["totals"][k], formatted(warn_delta(x, k), c), c]
            for k, v in TOTALS.items()
        ],
    )


def breakdown(x):
    return table(
        "凭证与汇率|Receipts and exchange",
        [
            "日期|Date",
            "凭单|Voucher",
            "项目|Item",
            "类型|Type",
            "付收方|Party",
            "提单|Bill",
            "服务|Service",
            "费用|Charge",
            "原币|CCY",
            "金额|Amount",
            "汇率|Rate",
            "结算值|Converted",
            "依据|FX source",
            "凭据|Evidence",
        ],
        [
            [
                r["date"],
                r["reference"],
                r["label"],
                label(SIDES[r["side"]]),
                r["party"],
                r["bill"],
                r["service"],
                r["charge"],
                r["currency"],
                r["original"],
                r["fx"],
                r["value"],
                r["source"],
                r["evidence"],
            ]
            for r in x["rows"]
        ],
    )


def planned(x):
    by_line = defaultdict(Decimal)
    if "planned" in x:
        for row in x["rows"]:
            by_line[row["key"]] += Decimal(row["value"])
    c = x["currency"]
    return table(
        "费用预算明细|Budget items",
        [
            "编号|Code",
            "类型|Type",
            "项目|Name",
            "原币|CCY",
            "金额|Amount",
            "汇率|Rate",
            "依据|Rate source",
            "结算额|Converted",
            "已匹配|Matched",
            "差额|Change",
        ],
        [
            [
                r["key"],
                label(SIDES[r["side"]]),
                r["label"],
                r["currency"],
                r["original"],
                r["fx"],
                r["source"],
                r["value"],
                formatted(by_line[r["key"]], c) if "planned" in x else "",
                formatted(by_line[r["key"]] - Decimal(r["value"]), c) if "planned" in x else "",
            ]
            for r in x.get("planned", x["rows"])
        ],
    )


def bill_totals(x):
    rows = defaultdict(list)
    for e in x["rows"]:
        rows[e["bill"]].append(e)
    c = x["currency"]
    subtotals = {k: total(v, c, Decimal(0)) for k, v in sorted(rows.items())}
    weights = [Decimal(v["freight"]) for v in subtotals.values()]
    shares = (
        distribute(x["totals"]["commission"], weights, c)
        if sum(weights)
        else [Decimal(0)] * len(weights)
    )
    return [
        dict(
            part,
            bill=bill,
            commission=formatted(fee, c),
            balance=formatted(Decimal(part["balance"]) + fee, c),
        )
        for (bill, part), fee in zip(subtotals.items(), shares, strict=True)
    ]


def bills(x):
    return table(
        "按提单核对|Reconciliation by bill",
        ["提单号|Bill", *TOTALS.values()],
        [
            [r["bill"] or label("未分票|Unassigned"), *[r[k] for k in TOTALS]]
            for r in bill_totals(x)
        ],
    )


def details(x):
    return group(
        "委托资料|Mandate",
        [
            ("委托号|Reference", x["reference"]),
            ("委托人|Principal", x["principal"]),
            ("结算币种|Currency", x["currency"]),
            ("范围|Type", label(TYPES[x["kind"]])),
            ("船名|Vessel", x["vessel"]),
            ("航次|Voyage", x["voyage"]),
            ("港口|Port", x["port"]),
            ("运费佣金 %|Freight commission %", x["commission"]),
            ("申请预拨|Advance request", x["requested"]),
            ("委托依据|Authority", x["authority"]),
        ],
    )


def package(x):
    return [details(x), amounts(x), planned(x)] + (
        [bills(x), breakdown(x)] if "planned" in x else []
    )


def render(a):
    live = a.state in ("active", "checking", "approved", "final", "allocated", "settled")
    frozen = a.state in ("review", "checking", "approved", "final", "allocated", "settled")
    x = revision(a).snapshot if frozen else (actual(a, False) if live else budget(a))
    prior = a.settlements.filter(released=False).select_related("statement").first()
    connection = group(
        "来源与结算|Links",
        [
            ("委托人|Principal", external(a.principal, "customers", "name")),
            ("航次|Voyage", link(a.voyage, ROUTE, "voyage") if a.voyage_id else ""),
            ("挂靠|Call", link(a.call, PORTS, "port", a.call.terminal) if a.call_id else ""),
            ("结算单|Principal statement", link(prior.statement, STATEMENTS) if prior else ""),
            ("确认凭证号|Principal receipt", a.final_ref),
            ("确认日期|Confirmed on", a.finalized),
            ("回执|Confirmation", a.confirmation),
        ],
    )
    history = table(
        "送审历史|Reviews",
        [
            "版本|Revision",
            "类型|Type",
            "净额|Net",
            "经办|Requested by",
            "依据|Request",
            "结论|Decision",
            "复核人|Reviewer",
            "意见|Review",
            "时间|Reviewed",
        ],
        [
            [
                r.revision,
                label(PHASES[r.kind]),
                r.snapshot["totals"]["balance"],
                r.author.user.username,
                r.request,
                state(r.decision, DECISIONS),
                r.reviewer.user.username if r.reviewer_id else "",
                r.review,
                stamp(r.reviewed_at),
            ]
            for r in a.reviews.select_related("author__user", "reviewer__user")
        ],
    )
    cancelled = table(
        "撤销归集记录|Reversals",
        ["凭单|Reference", "项目|Item", "金额|Converted", "原因|Evidence"],
        [
            [y.reference, y.label, formatted(y.value, a.currency), y.voided]
            for y in a.entries.exclude(voided="")
        ],
    )
    docs = []
    if a.state not in ("void", "draft", "review"):
        for rv in a.reviews.filter(decision="accepted"):
            before = rv.kind == "budget"
            docs.append(
                dict(
                    title=pair(
                        "预估港使费及收支|Pro forma disbursements"
                        if before
                        else "委托收支决算|Final disbursements"
                    ),
                    code=f"{a.number} · {rv.revision}",
                    sections=package(rv.snapshot),
                    footer=pair(
                        "净额为正由委托人支付，为负退还委托人。请核对确认凭据。|Positive due from principal. Negative due to principal. Check receipt."
                    ),
                )
            )
    return page(
        connection,
        *package(x),
        learn.show(x.get("suggestion"), x["rows"]) if x.get("suggestion") else None,
        history,
        cancelled if cancelled["rows"] else None,
        metrics=[
            ("计价币种|CCY", a.currency),
            ("预拨需求|Funding request", x["requested"]),
            ("代付|Expenses", x["totals"]["cost"]),
            ("委托人应付净额|Due from principal", x["totals"]["balance"]),
        ],
        prints=docs,
        extra=dict(
            state=a.state, revision=a.revision, current=x, bills=bill_totals(x) if live else []
        ),
    )
