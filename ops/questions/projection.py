# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explain the same comparison the reviewer sees without sending amounts to a model."""

import re
from decimal import ROUND_HALF_UP, Decimal

from ..metrics.valuation import REVIEW

INTENT = re.compile(
    r"毛利|盈亏|亏损|转亏|转负|少赚|利润|赚多少|赚了多少|未税差额|净额差异|"
    r"\b(?:gross profit|profit(?:ability|s)?|margin|loss(?:es)?|worse off|net variance)\b",
    re.I,
)
FOLLOW = re.compile(
    r"哪票|哪一票|下降最多|少了多少|降幅|变差|入账时|当时的测算|再算一次|刷新测算|"
    r"\b(?:largest drop|worst hit|at posting|recalculate|which job)\b",
    re.I,
)


def interested(q):
    return INTENT.search(q.text) or q.prior.get("comparison") and FOLLOW.search(q.text)


def suggestion(q):
    return q.t("这张账单对毛利有什么影响？", "How does this bill affect gross profit?")


def prompt(q, b):
    return (
        [suggestion(q)]
        if q.req.member.role in REVIEW and b.state not in ("cancelled", "void")
        else []
    )


def margin(row):
    revenue = Decimal(row["revenue"])
    if not revenue:
        return "—"
    value = (Decimal(row["after"]) * 100 / revenue).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return f"{value}%"


def answer(q, b):
    from ..billing.impact import assess

    result = assess(q.req, b)
    t = q.t
    jobs = result["jobs"]
    totals = result["totals"]
    code = b.currency
    direction = t("收入", "revenue") if b.direction == "AR" else t("成本", "cost")
    status = t("当前有效", "Current") if result["posted"] else t("入账前测算", "Before posting")
    decline = result["declines"]
    amount = totals["impact"]
    rate = margin(totals)
    text = [
        f"{b.number} · {status} · {code}",
        t(
            f"{len(jobs)} 票预计毛利 {totals['baseline']} → {totals['after']}，变化 {amount}，毛利率 {rate}。其中 {decline} 票下降。",
            f"Projected gross profit for {len(jobs)} job(s) {totals['baseline']} → {totals['after']}, change {amount}, margin {rate}. Down on {decline} job(s).",
        ),
        t(
            f"本单预估 {totals['estimate']}，含税额 {totals['gross']}，内含税 {totals['tax']}。未税{direction} {totals['net']}，比预估相差 {totals['net_delta']}。",
            f"Estimate {totals['estimate']}, gross {totals['gross']} including {totals['tax']} tax. Net {direction} {totals['net']}, variance {totals['net_delta']}.",
        ),
    ]
    if Decimal(totals["credit"]):
        text.append(
            t(
                f"原额 {totals['original_gross']}，已扣除生效更正 {totals['credit']}。",
                f"Original {totals['original_gross']}, less posted credits {totals['credit']}.",
            )
        )
    if result["pending_credit"]:
        text.append(t("待审更正尚未计入。", "Pending credits are excluded."))
    if decline:
        job = jobs[0]
        driver = min(job["lines"], key=lambda x: Decimal(x["impact"]))
        text.append(
            t(
                f"{job['number']} 降幅最大，毛利减少 {abs(Decimal(job['impact']))}。先核对 {driver['number']} · {driver['item']}，该项影响 {driver['impact']}。",
                f"{job['number']} has the largest drop, down {abs(Decimal(job['impact']))}. Check {driver['number']} · {driver['item']} first, impact {driver['impact']}.",
            )
        )
    if result["turns_negative"]:
        text.append(
            t(
                f"其中 {result['turns_negative']} 票预计毛利转负。",
                f"Projected profit turns negative on {result['turns_negative']} job(s).",
            )
        )
    if currencies := ", ".join(result["other_currencies"]):
        text.append(
            t(
                f"另有 {currencies}，未做折算。以上仅反映 {code} 部分。",
                f"The jobs also use {currencies}. Only the {code} portion is shown, without conversion.",
            )
        )
    if original := result["original"]:
        saved = original["totals"]
        text.append(
            t(
                f"入账时测算 {saved['baseline']} → {saved['after']}。",
                f"At posting {saved['baseline']} → {saved['after']}.",
            )
        )
    elif result["posted"]:
        text.append(t("未留存入账时测算。", "No comparison was captured at posting."))
    notes = [
        t(
            "仅替换本单预估，其他有效费用按当前值固定。含未开账预估，扣除登记税额，剔除代收代付。收入为零时不计算毛利率。",
            "Only this bill's estimates change. Other charges are held at current values. Includes unbilled estimates, less recorded tax, excluding pass-throughs. No margin percentage without revenue.",
        )
    ]
    if not result["posted"]:
        notes.insert(
            0,
            t(
                "关联报表仍按预估，复核入账后更新。",
                "Linked reports still use estimates until the bill is posted.",
            ),
        )
    if len(jobs) > 12:
        notes.append(
            t(
                "仅列变化最不利的前 12 票，完整结果见账单。",
                "First 12 jobs by least favourable change. Open the bill for all jobs.",
            )
        )
    rows = []
    for j in jobs[:12]:
        note = [j["customer"], t("毛利率 ", "Margin ") + margin(j)]
        if j["turns_negative"]:
            note.append(t("转负", "Turns negative"))
        if j["other_currencies"]:
            note.append(t("未计入 ", "Excluded ") + ", ".join(j["other_currencies"]))
        rows.append(
            dict(
                label=j["number"] + " · " + code + " " + j["impact"],
                value=f"{j['baseline']} → {j['after']}",
                note=" · ".join(note),
                to=j["report"] or f"/shipments/{j['id']}?tab=charges",
            )
        )
    return q.result(
        "\n".join(text),
        b.number,
        scope=dict(bill=b.pk, comparison=True),
        to=f"/bills/{b.pk}",
        notes=notes,
        rows=rows,
        options=[
            t("核对账单余额", "Check the bill balance"),
            t("刷新毛利测算", "Recalculate gross profit"),
        ],
    )
