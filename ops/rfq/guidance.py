# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Drafts use checked facts only for vendors. Neither draft sends a message."""

import re

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from ..application.clarify import REQUIRED, questions
from ..documents import conflicts

CHECK = (*REQUIRED, "weight", "volume", "ready_on", "deliver_by", "incoterm")
VENDOR_FIELDS = {
    "mode": ("方式", "Mode"),
    "direction": ("方向", "Direction"),
    "origin": ("起点", "Origin"),
    "destination": ("终点", "Destination"),
    "category": ("货类", "Category"),
    "equipment": ("装载单元", "Unit"),
    "quantity": ("数量", "Quantity"),
    "weight": ("毛重 kg", "Gross kg"),
    "volume": ("体积 m³", "Volume m³"),
    "ready_on": ("备货日期", "Ready"),
    "deliver_by": ("交付期限", "Deliver by"),
    "incoterm": ("贸易术语", "Incoterm"),
}


def intake(source, en):
    """Preserve the entire paste. Use explicit headers and the same parser as a saved request."""
    from ..correspondence import collect_fields

    lines = source.splitlines()
    sender = ""
    headers = {}
    for line in lines[:3]:
        match = re.fullmatch(r"(发件人|from|主题|subject)\s*[：:]\s*(.+)", line, re.I)
        if not match:
            break
        kind = "subject" if match[1].lower() in ("主题", "subject") else "sender"
        headers.setdefault(kind, []).append(match[2].strip())
    if len(headers.get("sender", [])) == 1:
        value = headers["sender"][0]
        try:
            validate_email(value)
            if len(value) <= 254:
                sender = value
        except ValidationError:
            pass
    fields, variants = collect_fields("", source, [])
    lane = " → ".join([fields.get(k) or "?" for k in ("origin", "destination")])
    default = ("Freight enquiry" if en else "货运询价") + (
        " · " + lane if "?" not in lane else " · " + lines[0][:80]
    )
    name = headers["subject"][0] if len(headers.get("subject", [])) == 1 else default
    hints = []
    if "?" not in lane:
        hints.append(("Route to verify · " if en else "待核对路线 · ") + lane)
    if any(len({v["value"] for v in options}) > 1 for options in variants.values()):
        hints.append(
            "Multiple values detected. Check the original."
            if en
            else "资料中有多种取值，请回查原文。"
        )
    return dict(subject=name[:250], body=source, sender=sender), hints


def clarify(item):
    issues = conflicts(item) if not item.reviewed_by_id else []
    facts = {k: v for k, v in item.fields.items() if k not in issues}
    missing = [
        k for k in CHECK if not facts.get(k) or k in ("weight", "volume") and float(facts[k]) == 0
    ]
    return dict(
        missing=missing,
        conflicts=issues,
        draft=questions(dict(block="missing", facts=facts, missing=missing)),
    )


def vendor(item):
    if (
        not item.reviewed_by_id
        or not item.customer_id
        or not all(item.fields.get(k) for k in REQUIRED)
    ):
        return {}
    # Omit customer identity, free-text cargo description and contact information.
    result = {}
    for i, lang in enumerate(("zh", "en")):
        lines = [
            f"{pair[i]} · {item.fields[k]}"
            for k, pair in VENDOR_FIELDS.items()
            if item.fields.get(k)
        ]
        if lang == "en":
            result[lang] = (
                "Please offer a rate for the following shipment.\n"
                + "\n".join(lines)
                + "\nPlease specify service scope, carrier, currency, rate basis, surcharges, minimum, transit time, validity and exclusions. Thank you."
            )
        else:
            result[lang] = (
                "您好，请协助核价。\n"
                + "\n".join(lines)
                + "\n请注明服务范围、承运人、币种、计费口径、附加费、最低收费、运输天数、有效期及除外条件。谢谢！"
            )
    return result
