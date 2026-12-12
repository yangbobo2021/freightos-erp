# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Decision support and business records shared by the proposal, review and history views."""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from ..boards.base import cell, external, group, label, link, note, page, stamp, state, table
from ..boards.forms import pair
from .forecast import METHODS, basis, fresh, stock
from .service import KIND
from .service import STATUS as ORDER_STATES

STATES = {
    "collect": "待评估|Collecting",
    "proposed": "协商中|Negotiating",
    "conflict": "有分歧|Disagreement",
    "changed": "待重算|Recalculate",
    "review": "待签发|Pending approval",
    "approved": "已签发|Approved",
    "released": "已生成采购|Released",
    "closed": "已结束|Closed",
    "superseded": "已替代|Superseded",
}
SIDES = {"channel": "渠道|Channel", "seller": "供应方|Supplier"}
REPLIES = {
    "agree": "确认|Confirmed",
    "counter": "提出调整|Counterproposal",
    "decline": "拒绝|Declined",
}


def periods(rows, title="逐期库存推演|Projected inventory"):
    return table(
        title,
        [
            "周末|Week ending",
            "期初可用|Opening",
            "已订到货|Inbound",
            "销售订单|Open sales",
            "需求预测|Demand",
            "预计消耗|Usage",
            "建议补货|Suggested",
            "协商补货|Supply",
            "期末|Closing",
            "距下限|Shortfall",
            "超上限|Excess",
        ],
        [
            [
                s[k]
                for k in (
                    "due",
                    "opening",
                    "incoming",
                    "orders",
                    "demand",
                    "used",
                    "suggested",
                    "supply",
                    "ending",
                    "gap",
                    "excess",
                )
            ]
            for s in rows
        ],
    )


def rationale(b):
    model = b["estimate"]
    return group(
        "预测依据|Forecast basis",
        [
            ("渠道库存截至|Stock through", b["asof"]),
            (
                "账面 / 冻结 / 外部占用|Stock / held / other holds",
                f"{b['stock']} / {b['held']} / {b['external']}",
            ),
            ("期初可用|Opening", b["available"]),
            ("计划期销售承诺|Committed sales", b["promised"]),
            ("现货可承诺|Available to promise", b["atp"]),
            ("有报告周数|Reported weeks", f"{model['n']} / 16"),
            ("估计方法|Baseline", label(METHODS[model["model"]])),
            ("基线周需求|Baseline / week", model["forecast"]),
            *[
                ([zh + " · 平均绝对误差", en + " · MAE"], model["mae"][k])
                for k in model["mae"]
                for zh, en in [pair(METHODS[k])]
            ],
            ("库存来源|Stock evidence", b["source"]),
        ],
    )


def atp_copy(r, b):
    return dict(
        code=r.number + "-" + b["asof"],
        title=pair("渠道现货可承诺量|Channel availability"),
        sections=[
            group(
                "库存确认|Availability",
                [
                    ("货主|Owner", r.product.owner.name),
                    ("渠道|Channel", r.channel),
                    ("SKU", r.product.sku),
                    ("品名|Product", r.product.name),
                    ("库存截至|Inventory through", b["asof"]),
                    ("可承诺数量|Available to promise", b["atp"] + " " + r.product.uom),
                    ("覆盖周数|Horizon in weeks", r.horizon),
                ],
            )
        ],
        footer=pair(
            "扣除冻结、外部占用、周期内销售订单与库存下限，未计未来收货。实际预留以订单确认为准。|Excludes held stock, other reservations, committed sales and buffer. No future receipts included. Subject to reservation."
        ),
    )


def warnings(b, rows=None):
    messages = []
    if b["estimate"]["n"] < 4:
        messages.append(
            note(
                "实销历史不足四周，无法比较滚动误差。请人工核对需求。|Under four observations. No error comparison. Review demand manually.",
                "warning",
            )
        )
    if b["pending"]:
        numbers = " · ".join(b["pending"][:5])
        messages.append(
            note(
                [
                    "待确认或修订的订单阻止签发 · " + numbers,
                    "Pending orders block release · " + numbers,
                ],
                "warning",
            )
        )
    if rows and any(Decimal(p["gap"]) for p in rows):
        messages.append(
            note(
                "存在库存低于下限的周次，请核对交付提前期、供货能力或需求。|Some periods fall below the minimum. Review lead time, supply capacity and demand.",
                "warning",
            )
        )
    if rows and any(Decimal(p["excess"]) for p in rows):
        messages.append(
            note(
                "有周次预计超过库存上限。请复核整包装及已有在途货。|Some periods exceed maximum stock. Check packaging and inbound commitments.",
                "warning",
            )
        )
    return messages


def signed(reply):
    if not reply:
        return ""
    return cell(reply["evidence"], hint=reply["by"])


def compare(v, previous):
    older = {x["due"]: x for x in previous.periods} if previous else {}
    values = []
    for entry in v.periods:
        date = entry["due"]
        before = older.get(date, {})
        values.append(
            [
                date,
                before.get("demand", ""),
                entry["demand"],
                v.channel_ack.get("counter", {}).get(date, ""),
                before.get("supply", ""),
                entry["supply"],
                v.seller_ack.get("counter", {}).get(date, ""),
            ]
        )
    return table(
        "逐期协商差异|Negotiated changes",
        [
            "周末|Through",
            "上版需求|Previous demand",
            "本版|Demand",
            "渠道建议|Channel request",
            "上版补货|Previous supply",
            "本版|Supply",
            "供应方建议|Supplier response",
        ],
        values,
    )


def show(r):
    terms = group(
        "补货协议|Supply agreement",
        [
            ("货主|Owner", external(r.product.owner, "customers", "name")),
            ("商品|Product", link(r.product, "products", "sku", r.product.name)),
            ("渠道|Channel", r.channel),
            ("供应方|Supplier", external(r.seller, "customers", "name")),
            ("线路|Lane", r.origin + " → " + r.destination),
            ("最短提前期 · 天|Lead days", r.lead),
            ("周期 · 周|Horizon in weeks", r.horizon),
            ("库存下限|Minimum", str(r.minimum)),
            ("库存上限|Maximum", str(r.maximum)),
            ("每期供应上限|Weekly capacity", str(r.capacity)),
            ("包装倍数|Pack size", f"{r.product.multiple} {r.product.uom}"),
            ("协议依据|Evidence", r.terms),
        ],
    )
    b = basis(r) if stock(r) else None
    sections = [terms]
    notes = []
    prints = []
    if b:
        sections.extend(
            [
                rationale(b),
                table(
                    "未履行承诺|Open commitments",
                    [
                        "订单|Order",
                        "行|Line",
                        "类型|Kind",
                        "交付|Due",
                        "未交|Open",
                        "已分配|Reserved",
                        "已发|In transit",
                    ],
                    [
                        [
                            cell(c["number"], f"/work/orders/{c['pk']}"),
                            c["line"],
                            label(KIND[c["kind"]]),
                            c["due"],
                            c["remaining"],
                            c["reserved"],
                            c["loaded"],
                        ]
                        for c in b["commitments"]
                    ],
                ),
            ]
        )
        notes.extend(warnings(b))
        if (timezone.localdate() - date.fromisoformat(b["asof"])).days >= 7:
            notes.append(
                note(
                    "库存报告已过期，更新后再提供可承诺量。|Refresh stale inventory before sharing availability.",
                    "warning",
                )
            )
        elif not b["pending"] and r.state != "closed":
            prints.append(atp_copy(r, b))
    versions = list(
        r.forecasts.order_by("-seq")
        .select_related("by__user", "signed__user")
        .prefetch_related("releases__order")
    )
    last = versions[0] if versions else None
    changed = bool(last and r.state not in ("closed", "released") and not fresh(r, last, b))
    if changed:
        notes.append(
            note(
                "预测依据已改变或过期，请重新评估。旧版留作对照。|Forecast inputs changed or expired. Replan before continuing.",
                "warning",
            )
        )
    if last:
        summary = periods(
            last.periods, f"第 {last.seq} 版 · 库存推演|Revision {last.seq} · Inventory projection"
        )
        sections.insert(1, summary)
        sections.insert(2, compare(last, versions[1] if len(versions) > 1 else None))
        notes.extend(warnings({"estimate": {"n": 16}, "pending": []}, last.periods))
        if r.state in ("approved", "released") and not changed:
            prints.append(
                dict(
                    title=pair("分期供需计划|Agreed supply plan"),
                    code=f"{r.number}-{r.revision}",
                    sections=[terms, summary],
                    footer=pair(
                        "内部签发 · 采购订单另行确认|Internally approved. Individual orders require confirmation."
                    ),
                )
            )
    if versions:
        sections += [
            table(
                "计划版本与回执|Versions and receipts",
                [
                    "版次|Revision",
                    "状态|Status",
                    "提交|Submitted",
                    "库存日|As of",
                    "经办人|Prepared by",
                    "修订依据|Evidence",
                    "渠道|Channel",
                    "凭据|Receipt",
                    "供应方|Seller",
                    "凭据|Receipt",
                    "审批依据|Decision",
                ],
                [
                    [
                        v.seq,
                        state(v.state, STATES),
                        stamp(v.created_at),
                        v.basis["asof"],
                        v.by.user.username,
                        v.reason,
                        label(REPLIES[v.channel_ack["decision"]]) if v.channel_ack else "",
                        signed(v.channel_ack),
                        label(REPLIES[v.seller_ack["decision"]]) if v.seller_ack else "",
                        signed(v.seller_ack),
                        signed(v.approval),
                    ]
                    for v in versions
                ],
            ),
            table(
                "分期采购订单|Purchase releases",
                [
                    "版次|Revision",
                    "订单|Order",
                    "交付|Due",
                    "签发数量|Released",
                    "当前交付|Current due",
                    "状态|State",
                ],
                [
                    [
                        v.seq,
                        link(e.order, "orders"),
                        e.due,
                        str(e.quantity),
                        e.order.due,
                        state(e.order.state, ORDER_STATES),
                    ]
                    for v in versions
                    for e in v.releases.all()
                ],
            ),
        ]
    sections += [
        table(
            "实销周报|Channel sales",
            [
                "截止|Week ending",
                "实销|Sales",
                "当前|Current",
                "来源|Source",
                "录入人|Recorded by",
                "录入时间|Recorded",
            ],
            [
                [
                    x.end,
                    str(x.sold),
                    "✓" if x.current else "",
                    x.source,
                    x.actor.user.username,
                    stamp(x.created_at),
                ]
                for x in r.signals.select_related("actor__user").order_by("-end", "-id")[:96]
            ],
        ),
        table(
            "库存历史|Inventory receipts",
            [
                "日期|As of",
                "现货|Stock",
                "冻结|Held",
                "外部占用|External",
                "来源|Evidence",
                "录入人|Recorded by",
            ],
            [
                [x.day, str(x.stock), str(x.held), str(x.external), x.source, x.actor.user.username]
                for x in r.readings.select_related("actor__user").order_by("-day", "-pk")[:32]
            ],
        ),
    ]
    for v in versions[1:]:
        sections.append(periods(v.periods, f"历史版本 {v.seq}|Prior revision {v.seq}"))
        if v.channel_ack.get("counter") or v.seller_ack.get("counter"):
            sections.append(compare(v, None))
    return page(
        *sections,
        metrics=[
            ("现货可承诺|ATP", b["atp"] if b else "—"),
            ("基线周需求|Baseline / week", b["estimate"]["forecast"] if b else "—"),
            ("计划版次|Revision", r.revision),
            (
                "预计不足周数|Weeks below minimum",
                sum(bool(Decimal(p["gap"])) for p in last.periods) if last else "—",
            ),
        ],
        notes=notes,
        prints=prints,
        extra={
            "basis": b,
            "changed": changed,
            "revision": r.revision,
            "periods": last.periods if last else [],
            "state": r.state,
            "orders": [e.order_id for v in versions for e in v.releases.all()],
        },
    )
