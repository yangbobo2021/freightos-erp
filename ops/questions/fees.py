# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Investigate one shipment using the same evidence as the billing desk."""

import re

from rest_framework.exceptions import ValidationError

from ..access import FINANCE, require
from ..billing import clues, feecheck
from ..boards.forms import pair
from ..metrics.feecheck import SIDES
from ..models import Role

INTENT = re.compile(
    r"计费核对|计费依据|计费缺项|漏录费用|缺费|漏了什么费|少了哪些费|漏了哪些费|漏记了?哪些费|费用有无漏项|费用齐不齐|漏收|漏付"
    r"|(?:没录|漏录|缺少|缺)(?:应收|应付)|\b(?:billing (?:basis|check|gaps?)|missing (?:charges?|fees?|AR|AP)|check (?:the )?(?:billing|charges|fees))\b",
    re.I,
)


def answer(q, job):
    t = q.t
    require(q.req, (*FINANCE, Role.AUDITOR))
    if job.stage not in feecheck.SIGNED:
        raise ValidationError("仅可核对已签收或已结案的单票。")
    sides = feecheck.status(q.ws, job)
    observations = clues.inspect(q.ws, job, sides)
    path = f"/shipments/{job.pk}?tab=charges"
    labels = {"AR": t("应收", "AR"), "AP": t("应付", "AP")}
    rows = []
    notes = []

    def event(label, value, note, to=path):
        rows.append(dict(label=label, value=value, note=note, to=to))

    text = [job.number]
    for d, s in sides.items():
        value = pair(SIDES[s.state])[int(q.en)]
        text.append(labels[d] + " · " + value)
        event(
            labels[d],
            value,
            s.basis.number if s.basis else t(f"{s.count} 笔费用", f"{s.count} charges"),
        )
    diff = observations["differences"]
    orders = observations["orders"]
    patterns = observations["history"]
    if diff:
        quote = observations["quote"]
        text.append(
            t(
                f"成交报价中有 {len(diff)} 组费用需比对。",
                f"Compare {len(diff)} items against the accepted quote.",
            )
        )
        for row in diff[:6]:
            code = row["currency"] + " "
            expected = code + row["quoted"]
            actual = (
                code + row["recorded"]
                if row["recorded"]
                else t("未见同名同币费用", "No matching charge in this currency")
            )
            event(
                labels[row["direction"]] + " · " + row["item"],
                actual,
                quote["name"] + " · " + t("报价 ", "Quoted ") + expected,
                quote["to"],
            )
    purchases = observations["purchases"]
    if purchases:
        text.append(
            t(
                f"合同采购有 {len(purchases)} 组待核对。",
                f"Check {len(purchases)} contract purchases.",
            )
        )
    for group in purchases[:6]:
        unit = group["currency"] + " "
        value = t(*group["label"])
        detail = [group["name"], t("采购估算 ", "Est. buy ") + unit + group["expected"]]
        if group["actual"] is not None:
            detail.append(t("已开账 ", "Billed ") + unit + group["actual"])
        if group["variance"] is not None:
            detail.append(t("差额 ", "Variance ") + unit + group["variance"])
        if group["changed"]:
            detail.append(t("货量有变化", "Cargo changed"))
        event(group["party"], value, " · ".join(detail), group["to"])
    for order in orders[:3]:
        event(
            order["name"],
            t("待关联成本", "Check payable"),
            t("核对承运委托，避免重复录入。", "Verify the carrier order before adding a cost."),
            order["to"],
        )
    if patterns["total"]:
        text.append(
            t(
                f"另有 {patterns['total']} 个历史常见项目待核实。",
                f"Check {patterns['total']} frequent items from comparable jobs.",
            )
        )
        for row in patterns["patterns"][:4]:
            event(
                labels[row["direction"]] + " · " + row["item"],
                f"{row['matches']} / {row['sample']}",
                t(
                    "同类已结案票出现次数，仅作线索。",
                    "Occurrences on comparable closed jobs. A clue only.",
                ),
                row["examples"][0]["to"],
            )
        notes.append(
            t(
                "参考近 180 天同客户、同线路及相同业务条件的已结案票，按每侧已核准账单逐票去重。",
                "Prior 180 days, same customer, lane and service. Closed jobs counted once per side using reviewed bills.",
            )
        )
    notes.append(
        t(
            "只读。先核实约定、并票、项目别名和原币，不能把差异视为应收应付或据此直接收费。",
            "Read only. Verify terms, shared bills, aliases and currencies. Differences alone establish no charge.",
        )
    )
    return q.result(
        "\n".join(text),
        t("签收后计费核对", "Billing after delivery"),
        scope=dict(job=job.pk),
        to=path,
        rows=rows,
        notes=notes,
        options=[t("核对本票收付", "Show all payments")],
    )
