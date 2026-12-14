# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review single-currency working values. Never turn a waybill into an invoice or a payment."""

from decimal import Decimal

from rest_framework import serializers as s

from .. import pricing
from ..boards.base import group, table
from ..boards.forms import pair
from ..boards.freight import amount_text
from ..models import CURRENCIES
from ..money import digits, formatted, require_amount, unit_text
from .common import demand

PAYMENT = {"prepaid": "预付|Prepaid", "collect": "到付|Collect"}
PAYEE = {"carrier": "承运人|Carrier", "agent": "代理|Agent"}
PARTS = {
    "freight": "运费|Weight charge",
    "valuation": "声明价值附加费|Valuation charge",
    "tax": "税额|Tax",
    "carrier": "其他费用归承运人|Other due carrier",
    "agent": "其他费用归代理|Other due agent",
}


class OtherCharge(s.Serializer):
    item = s.CharField(max_length=100)
    payee = s.ChoiceField(choices=list(PAYEE))
    amount = s.DecimalField(17, 3, min_value=Decimal("0.001"))


class Terms(s.Serializer):
    currency = s.ChoiceField(choices=CURRENCIES)
    kg = s.DecimalField(13, 3, min_value=Decimal("0.001"))
    method = s.ChoiceField(choices=["weight", "flat"])
    rate = s.DecimalField(13, 3, min_value=Decimal(0), default=Decimal(0))
    minimum = s.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    flat = s.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    valuation = s.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    tax = s.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    payment = s.ChoiceField(choices=list(PAYMENT))
    tax_payment = s.ChoiceField(choices=list(PAYMENT), allow_blank=True, default="")
    others_payment = s.ChoiceField(choices=list(PAYMENT), allow_blank=True, default="")
    others = OtherCharge(many=True, default=list, max_length=40)
    charges = s.ListField(
        child=s.IntegerField(min_value=1, max_value=2**63 - 1), default=list, max_length=3000
    )


def terms(raw):
    fields = Terms(data=raw)
    fields.is_valid(raise_exception=True)
    t = fields.validated_data
    code = t["currency"]
    for k in ("minimum", "flat", "valuation", "tax"):
        t[k] = formatted(require_amount(t[k], code, positive=False), code)
    for row in t["others"]:
        row["amount"] = formatted(require_amount(row["amount"], code), code)
    if t["method"] == "weight":
        demand(t["rate"] and not Decimal(t["flat"]), "请按公斤填写单价，总额栏留空。")
    else:
        demand(
            Decimal(t["flat"]) and not t["rate"] and not Decimal(t["minimum"]),
            "请填写约定总额，按公斤单价与最低收费留空。",
        )
    demand(not Decimal(t["tax"]) or t["tax_payment"], "请选择税额的预付或到付方式。")
    demand(not t["others"] or t["others_payment"], "请选择其他费用的预付或到付方式。")
    if not Decimal(t["tax"]):
        t["tax_payment"] = ""
    if not t["others"]:
        t["others_payment"] = ""
    t["kg"] = amount_text(t["kg"])
    t["rate"] = unit_text(t["rate"])
    t["charges"].sort()
    demand(len(set(t["charges"])) == len(t["charges"]), "请勿重复选择同一笔运单费用。")
    return t


def total(rows, key):
    return sum((Decimal(row[key]) for row in rows), Decimal(0))


def amounts(t):
    code = t["currency"]
    by_weight = t["method"] == "weight"
    weight = Decimal(t["kg"])
    rate = Decimal(t["rate"])
    minimum = Decimal(t["minimum"])
    freight = (
        pricing.extended(rate, weight, minimum, digits(code)) if by_weight else Decimal(t["flat"])
    )
    demand(freight > 0, "运费按币种精度计算后须大于零。")
    split = {key: dict.fromkeys(PARTS, Decimal(0)) for key in PAYMENT}
    main = split[t["payment"]]
    main.update(freight=freight, valuation=Decimal(t["valuation"]))
    if t["tax_payment"]:
        split[t["tax_payment"]]["tax"] = Decimal(t["tax"])
    for item in t["others"]:
        split[t["others_payment"]][item["payee"]] += Decimal(item["amount"])
    for k, row in split.items():
        row["total"] = sum(row.values())
        split[k] = {p: formatted(v, code) for p, v in row.items()}
    due = sum(Decimal(row["total"]) for row in split.values())
    return dict(
        freight=formatted(freight, code),
        total=formatted(due, code),
        floor=by_weight and rate * weight < minimum,
        split=split,
    )


def review(basis, t):
    rated = amounts(t)
    code = t["currency"]
    fees = {c["id"]: c for c in basis["charges"]}
    demand(
        all(key in fees and fees[key]["currency"] == code for key in t["charges"]),
        "有费用不属于当前运单、收付方向或币种，请刷新核对。",
    )
    picked = [fees[i] for i in t["charges"]]
    per_job = {r["job"] for r in picked}
    jobs = basis["jobs"]
    unlinked = [j["number"] for j in jobs if j["id"] not in per_job]
    quotes = [j["quote"] for j in jobs if j["quote"] and j["quote"]["currency"] == code]
    flags = []
    notes = []
    result = dict(
        **rated,
        flags=flags,
        notes=notes,
        unlinked=unlinked,
        quoted=None,
        quoted_difference=None,
        recorded=None,
        recorded_difference=None,
        draft=None,
        draft_difference=None,
        quoted_kg=None,
    )
    if len(quotes) == len(jobs):
        reference = total(quotes, "freight")
        result["quoted"] = formatted(reference, code)
        diff = Decimal(rated["freight"]) - reference
        result["quoted_difference"] = formatted(diff, code)
        if diff:
            flags.append("price")
        if len(quotes) == 1 and quotes[0].get("kg"):
            result["quoted_kg"] = quotes[0]["kg"]
            if Decimal(t["kg"]) != Decimal(result["quoted_kg"]):
                flags.append("weight")
    else:
        notes.append("unquoted")
    if len(jobs) > 1:
        notes.append("consolidated")
    if Decimal(t["kg"]) < Decimal(basis["cargo"]["weight"]):
        flags.append("light")
    if picked:
        value = total(picked, "amount")
        diff = Decimal(rated["total"]) - value
        result.update(recorded=formatted(value, code), recorded_difference=formatted(diff, code))
        if diff:
            flags.append("recorded")
        drafts = [r for r in picked if r.get("bill") and r["state"] == "estimated"]
        if drafts:
            projected = (
                value + total([r["bill"] for r in drafts], "amount") - total(drafts, "amount")
            )
            diff = Decimal(rated["total"]) - projected
            result.update(draft=formatted(projected, code), draft_difference=formatted(diff, code))
            if diff:
                flags.append("draft")
        if any(r["state"] == "estimated" for r in picked):
            notes.append("estimated")
        if any(r.get("bill", {}).get("state") in {"adjusting", "held"} for r in picked):
            flags.append("held")
    if unlinked:
        flags.append("missing")
    if basis["schedule_review"]:
        flags.append("schedule")
    return result


def paper(basis, t, result):
    transport = basis["transport"]
    split = result["split"]
    parts = table(
        "运单金额 · " + t["currency"] + "|Waybill amounts · " + t["currency"],
        ["计费项目|Component", "预付|Prepaid", "到付|Collect"],
        [
            [pair(title), split["prepaid"][key], split["collect"][key]]
            for key, title in {**PARTS, "total": "合计|Total"}.items()
        ],
    )
    facts = [
        ("计费重量 kg|Chargeable kg", t["kg"]),
        ("币种|Currency", t["currency"]),
        ("运费与声明价值附加费|Weight and valuation", pair(PAYMENT[t["payment"]])),
    ]
    if t["method"] == "weight":
        facts.extend(
            [
                ("每公斤单价|Rate per kg", t["rate"]),
                ("最低收费|Minimum", t["minimum"]),
                ("适用最低收费|Minimum applied", result["floor"]),
            ]
        )
    else:
        facts.append(("约定运费总额|Agreed freight", result["freight"]))
    facts.append(("预付与到付总额|Total charges", result["total"]))
    sections = [*transport["sections"], group("计费依据|Rating", facts)]
    if t["others"]:
        sections.append(
            table(
                "其他费用|Other charges",
                ["项目|Item", "归属|Due to", "方式|Payment", "金额|Amount"],
                [
                    [
                        r["item"],
                        pair(PAYEE[r["payee"]]),
                        pair(PAYMENT[t["others_payment"]]),
                        r["amount"],
                    ]
                    for r in t["others"]
                ],
            )
        )
    sections.append(parts)
    return {**transport, "sections": sections}
