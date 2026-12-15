# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read a single stated bank movement into an editable draft, never a payment."""

import re
from datetime import date, timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..application.subjects import current
from ..money import formatted, require_amount

LEAD = re.compile(
    r"(?:(?:(?:为|给)?(?:所选|这笔|本笔)(?:费用|应收|应付)?\s*)?(?:准备(?:登记)?|登记|录入|起草)(?:一笔|部分)?(?:收款|付款|到账|核销)|"
    r"(?:record|prepare|draft)\s+(?:a\s+|an\s+)?(?:partial\s+)?(?:receipt|payment|allocation)\b)",
    re.I,
)
SEPARATOR = r"(?:\s*[,，;；]\s*|\s+)"
WORDS = re.compile(
    r"(?:(?:为|给)?(?:所选|这笔|本笔)(?:费用|(?P<side>应收|应付))?\s*)?"
    r"(?:(?:准备(?:登记)?|登记|录入|起草)(?:一笔|部分)?|(?:record|prepare|draft)\s+(?:a\s+|an\s+)?(?:partial\s+)?)"
    r"(?P<flow>收款|付款|到账|核销|receipt|payment|allocation)(?:并核销|核销| of)?\s*[:：]?\s*"
    r"(?:(?P<before>[A-Za-z]{3})\s*)?(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,14})(?:\.[0-9]{1,3})?)"
    r"(?:\s*(?P<after>[A-Za-z]{3}))?"
    + SEPARATOR
    + r"(?:(?P<day_name>到账日|收款日|付款日|资金日|日期|on)(?:期)?\s*[:：]?\s*)?"
    r"(?P<day>今天|昨天|today|yesterday|[0-9]{4}-[0-9]{2}-[0-9]{2})"
    + SEPARATOR
    + r"(?:银行流水(?:号)?|流水(?:号)?|凭据号|参考号|(?:bank )?ref(?:erence)?)\s*[:：#]?\s*(?P<ref>[A-Za-z0-9][A-Za-z0-9._:/-]{0,99})",
    re.I,
)
RECEIPT = {"收款", "到账", "receipt"}
PAYMENT = {"付款", "payment"}


def movement(request, words, view):
    if not LEAD.match(words):
        return
    selected = view.get("selected", [])
    if len(selected) != 1 or selected[0]["kind"] != "charges":
        raise ValidationError("请先选中一笔已开账的费用，再准备收付款。")
    ref = selected[0]
    record = current(request, "charges", ref["id"])
    if ref.get("version") is not None and ref["version"] != record["version"]:
        raise Conflict()
    facts = record["values"]
    if facts["state"] != "invoiced":
        raise ValidationError("请先登记尚未结清的账单。")
    match = WORDS.fullmatch(words)
    if not match or bool(match["before"]) == bool(match["after"]):
        raise ValidationError(
            "请写明收款或付款、币种、金额、日期和流水号，例如「登记收款 USD 120，今天，流水号 R-1」。"
        )
    side = facts["direction"]
    flow = match["flow"].casefold()
    if (
        (match["side"] and match["side"] != ("应收" if side == "AR" else "应付"))
        or (flow in RECEIPT or match["day_name"] in ("到账日", "收款日"))
        and side != "AR"
        or (flow in PAYMENT or match["day_name"] == "付款日")
        and side != "AP"
    ):
        raise ValidationError("收付款方向与所选费用不一致，请核对本次银行流水。")
    code = (match["before"] or match["after"]).upper()
    if code != facts["currency"]:
        raise ValidationError("请从异币收付核对两端金额和银行凭据。")
    amount = require_amount(match["amount"].replace(",", ""), code)
    base = timezone.localdate()
    token = match["day"].casefold()
    try:
        if token in ("today", "今天", "yesterday", "昨天"):
            paid_on = base - timedelta(days=int(token in ("yesterday", "昨天")))
        else:
            paid_on = date.fromisoformat(token)
    except ValueError as exc:
        raise ValidationError("请核对收付款日期。") from exc
    if paid_on > base:
        raise ValidationError("收付款日期不能晚于今天。")
    return dict(
        op="fill",
        action="charges.pay",
        target=ref["id"],
        version=record["version"],
        arguments={
            "amount": formatted(amount, code),
            "paid_on": str(paid_on),
            "reference": match["ref"],
        },
    )
