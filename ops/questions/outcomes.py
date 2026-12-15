# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explain the figures on one selected job, with the same sources as its results tab."""

import hashlib
import json
import re

from django.core.serializers.json import DjangoJSONEncoder

from ..access import COMMERCIAL, require
from ..metrics.drivers import ranked
from ..metrics.outcome import outcome
from ..models import Stage
from .journey import joined

PROFIT = re.compile(
    r"毛利|利润|盈利|盈亏|含税收支差额|净收入|净成本|赚(?:了|多少|钱|没)|亏(?:了|多少|损)|较报价|比报价"
    r"|\b(?:profit(?:able|ability)?|gross margin|margin|net revenue|net cost|losing money|make money|vs quote)\b",
    re.I,
)
SERVICE = re.compile(
    r"(?:核对|检查|本票|这票|单票|实际|运输|到达|签收)时效|准时吗|准点吗|晚了几天|比原计划|晚到几天"
    r"|\b(?:check timing|on time|service performance|schedule variance|days late|how late)\b",
    re.I,
)


def wanted(text):
    if PROFIT.search(text):
        return "profit"
    if SERVICE.search(text):
        return "timing"
    return ""


def profit_changes(t, code, currency, quote, lines, rows):
    info = currency["explanation"]
    if not info:
        return
    quoted = info["quoted"]
    if not quoted:
        lines.append(
            t(
                "本币无成交报价，按现有费用列出主要构成。",
                "No accepted quote in this currency. Showing current contributions.",
            )
        )
    for direction, v in ranked(info):
        down = direction == "negative"
        if quoted:
            label = t("毛利减少最多", "Largest drag") if down else t("毛利增加最多", "Largest gain")
            value = v["change"]
            note = t(
                "基数较报价 {basis}，开立 {issue}，后续更正 {revision}，税额 {tax}。",
                "Basis vs quote {basis}, billing {issue}, revisions {revision}, tax effect {tax}.",
            ).format(**v["impact"])
        else:
            label = (
                t("最大净成本项", "Largest net cost")
                if down
                else t("最大净收入项", "Largest net revenue")
            )
            value = v["contribution"]
            note = t("按有效费用净额列示对毛利的影响。", "Contribution from current net charges.")
        side = t("应收", "AR") if v["side"] == "AR" else t("应付", "AP")
        lines.append(joined(label, side, v["item"], code, value))
        fees = v["fees"]
        if len(fees) == 1:
            link = "/charges/" + str(fees[0]["id"])
        elif not fees and quote:
            link = "/quotes/" + str(quote["id"])
        else:
            link = currency["profit_report"]
        examples = ", ".join(c["number"] for c in fees[:4])
        if len(fees) > 4:
            examples += t(f" 等 {len(fees)} 笔", f" and {len(fees) - 4} more")
        rows.append(
            dict(
                label=joined(label, side, v["item"]),
                value=joined(code, value),
                note=joined(note, examples),
                to=link,
            )
        )


def revenue(q, data, notes, rows):
    t = q.t
    lines = []
    sales = data["financial"]
    for code, currency in sales["currencies"].items():
        p = currency["profit"]
        bridge = currency["bridge"]
        if p:
            if currency["actual_reason"]:
                detail = t(
                    "净收入 {revenue}，净成本 {cost}，预计业务毛利 {profit}。整票实际毛利待核，{reason}。",
                    "Net revenue {revenue}, net costs {cost}, projected gross profit {profit}. Actual job profit unavailable. {reason}.",
                ).format(**p, reason=t(*currency["actual_reason"]))
            else:
                detail = t(
                    "净收入 {billed_revenue}，净成本 {billed_cost}，实际业务毛利 {actual_profit}，实际毛利率 {actual_margin_pct}%。",
                    "Net revenue {billed_revenue}, net costs {billed_cost}, actual gross profit {actual_profit}, actual gross margin {actual_margin_pct}%.",
                ).format(**p)
            lines.append(code + " · " + detail)
            rows.append(
                dict(
                    label=joined(code, t("已开账毛利", "Billed profit")),
                    value=p["billed_profit"],
                    note=t(
                        "未开净收入 {estimated_revenue}，未开净成本 {estimated_cost}。",
                        "Unbilled revenue {estimated_revenue}, unbilled costs {estimated_cost}.",
                    ).format(**p),
                    to=currency["profit_report"],
                )
            )
            if p["profit_delta"] is not None:
                lines.append(
                    t(
                        "较报价毛利差额 {profit_delta}。",
                        "Change from quoted profit {profit_delta}.",
                    ).format(**p)
                )
                rows.append(
                    dict(
                        label=joined(code, t("报价毛利", "Quoted profit")),
                        value=p["quoted_profit"],
                        note=t(
                            "收入差额 {revenue_delta}，成本差额 {cost_delta}。",
                            "Revenue change {revenue_delta}, cost change {cost_delta}.",
                        ).format(**p),
                        to="/quotes/" + str(sales["quote"]["id"]),
                    )
                )
            profit_changes(t, code, currency, sales["quote"], lines, rows)
        else:
            lines.append(
                code + " · " + t("没有可计入业务毛利的项目。", "No eligible revenue or costs.")
            )
        lines.append(
            t(
                "含税收支差额 {gross}，其中业务销项减进项税额 {tax}，代收减代付 {passed}。",
                "Gross AR less AP {gross}, including net business tax {tax} and net pass-throughs {passed}.",
            ).format(**bridge)
        )
    notes.append(
        t(
            "各原币分列。预计毛利含预估，已扣业务登记税额并排除代收代付。已开账毛利只计已开立的有效费用。实际毛利要求应收、应付均已开齐，不以核销为准。",
            "Each currency stands alone. Projected profit includes estimates, net of recorded taxes and excluding pass-throughs. Billed profit uses active billed lines only. Actual profit requires fully billed AR and AP, irrespective of settlement.",
        )
    )
    notes.append(
        t(
            "同一原币内按收付方向和费用名称合计，不能据同名推断某笔费用源自某条报价。",
            "Grouped by currency, side and item. Matching names alone do not link a charge to a specific quote line.",
        )
    )
    return lines or [t("尚无有效费用或成交报价。", "No active charges or accepted quote.")]


def service(q, data, notes, rows):
    t = q.t
    dates, stats = data["timing"], data["service"]
    lines = []
    for key, event, label in (
        ("etd", "departed", t("启运", "Departure")),
        ("eta", "arrived", t("到达", "Arrival")),
    ):
        initial, latest, actual = dates["initial_" + key], dates[key], dates[event]
        result = t("未有实际回执", "Actual pending")
        if actual:
            if not initial:
                result = t("缺少原计划", "No initial plan")
            elif actual > initial:
                n = (actual - initial).days
                result = t(
                    f"较原计划晚 {n} 天",
                    f"{n} days after initial plan" if n != 1 else "1 day after initial plan",
                )
            else:
                result = t("未晚于原计划", "On or before initial plan")
        lines.append(joined(label, result))
        rows.append(
            dict(
                label=label,
                value=str(actual or "—"),
                note=joined(
                    t("原计划", "Initial"), initial or "—", t("最新", "Latest"), latest or "—"
                ),
            )
        )
    if stats["dwell"] is not None:
        lines.append(
            t("到达至签收 {dwell} 天。", "Days from arrival to delivery · {dwell}").format(**stats)
        )
    elif stats["open_dwell"] is not None:
        lines.append(
            t(
                "到达后 {open_dwell} 天，签收待核。",
                "Days since arrival · {open_dwell}. Delivery pending.",
            ).format(**stats)
        )
    rows.append(
        dict(
            label=t("同线路时效", "Lane performance"),
            value=data["period"]["start"].isoformat(),
            note=t("按建单月、方向与运输方式核对", "By opening month, direction and mode"),
            to=data["reports"]["lane"],
        )
    )
    notes.append(
        t(
            "按机构营业日比较，计划不代表实际到达。",
            "Office dates. A plan is not evidence of arrival.",
        )
    )
    return lines


def answer(q, job, ref, kind):
    if kind == "profit":
        require(q.req, COMMERCIAL)
    t = q.t
    data = outcome(q.req, job.pk, financials=kind == "profit")
    signature = [data["stage"], data.get("financial" if kind == "profit" else "timing")]
    if kind == "timing":
        signature.append(data.get("service"))
    digest = hashlib.sha256(
        json.dumps(signature, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    prior = q.prior.get("transport", {})
    changed = bool(
        q.prior.get("job") == job.pk
        and prior.get("topic") == kind
        and prior.get("snapshot") != digest
    )
    scope = dict(
        job=job.pk, transport=dict(ref=ref.public() if ref else None, topic=kind, snapshot=digest)
    )
    notes, rows = [], []
    if changed:
        notes.append(
            t(
                "本票结果已变化，请重新核实依据。",
                "The shipment result has changed. Recheck the evidence.",
            )
        )
    if job.stage == Stage.CANCELLED:
        lines = [t("已撤销的票不计入经营统计。", "Cancelled shipments are excluded from results.")]
    else:
        lines = (revenue if kind == "profit" else service)(q, data, notes, rows)
    options = [t("核对本票时效", "Check timing"), t("运输进度", "Shipment status")]
    if q.req.commercial:
        options.extend(
            [t("核对本票毛利", "Check job profit"), t("查看本票收付", "Show all payments")]
        )
    if ref:
        options.append(t("同号其他单票", "Other matches"))
    title = t("单票毛利", "Job profit") if kind == "profit" else t("单票时效", "Job timing")
    return q.result(
        "\n".join([joined(job.number, job.customer_name), *lines]),
        joined(job.number, title),
        scope=scope,
        to=f"/shipments/{job.pk}?tab=results",
        rows=rows[:12],
        records=rows[12:],
        notes=notes,
        options=options,
        shipment=job.pk,
        changed=changed,
    )
