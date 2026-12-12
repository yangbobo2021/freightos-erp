# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only comparison of live lane offers. Keep currencies independent."""

import re
import unicodedata
from itertools import groupby

from django.utils import timezone

from .extraction import MAIL_KEYS, extract
from .models import CURRENCIES, EQUIPMENT, Rate
from .money import cash, unit_text

RATE_INTENT = re.compile(
    r"运价|比价|快船|低价|便宜|询价|运费|最快|报价方案|\b(?:rates?|freight costs?|fastest|cheapest|compare prices?)\b",
    re.I,
)
BOX_PATTERN = re.compile(
    r"(?<!\d)(?:(\d+)\s*(?:x|\*|×|个|台)\s*)?(20|40|45)\s*['’]?\s*(gp|dc|hc|hq|rf)(?![a-zA-Z])",
    re.I,
)
CURRENCY_PATTERN = re.compile(r"(?<![a-z])(" + "|".join(dict(CURRENCIES)) + r")(?![a-z])", re.I)


def compare(workspace, question, en):
    text = unicodedata.normalize("NFKC", question)
    fields = extract(text, MAIL_KEYS)
    boxes = BOX_PATTERN.findall(text)
    incomplete = (
        "Include one lane and one box type, e.g. compare Shanghai to Hamburg 2 × 40HQ."
        if en
        else "请提供单一航线和箱型，例如「上海到汉堡 2 × 40HQ 运价对比」。"
    )
    if not fields.get("origin") or not fields.get("destination") or len(boxes) != 1:
        return incomplete, [], []
    qty, feet, suffix = boxes[0]
    equipment = feet + {"DC": "GP", "HC": "HQ"}.get(suffix.upper(), suffix.upper())
    units = int(qty or "1")
    origin, destination = fields["origin"], fields["destination"]
    if origin == destination or equipment not in dict(EQUIPMENT) or not 1 <= units <= 999:
        return incomplete, [], []
    today = timezone.localdate()
    rates = Rate.objects.filter(
        agreement__isnull=True,
        workspace=workspace,
        active=True,
        valid_from__lte=today,
        valid_until__gte=today,
        origin=origin,
        destination=destination,
        equipment=equipment,
        mode="ocean",
        direction="export",
        basis="unit",
        category="general",
        minimum_buy=0,
        minimum_sell=0,
        buy__gt=0,
        sell__gt=0,
    )
    codes = {s.upper() for s in CURRENCY_PATTERN.findall(text)}
    if codes:
        rates = rates.filter(currency__in=codes)
    offers = []
    total = 0
    by_time = bool(re.search(r"快船|最快|fastest|quickest", text, re.I))
    for currency, group in groupby(
        rates.defer("notes").order_by("currency", "buy", "transit_days", "id").iterator(),
        lambda r: r.currency,
    ):
        cheap = fast = None
        for rate in group:
            total += 1
            if not cheap:
                cheap = rate
            if not fast or rate.transit_days < fast.transit_days:
                fast = rate
        order = [fast, cheap] if by_time else [cheap, fast]
        for chosen in dict.fromkeys(order):
            offers.append(
                {
                    "id": chosen.pk,
                    "version": chosen.version,
                    "number": chosen.number,
                    "origin": origin,
                    "destination": destination,
                    "equipment": equipment,
                    "carrier": chosen.carrier,
                    "transit_days": chosen.transit_days,
                    "valid_until": chosen.valid_until.isoformat(),
                    "currency": currency,
                    "buy": unit_text(chosen.buy),
                    "sell": unit_text(chosen.sell),
                    "quantity": units,
                    "known_quantity": bool(qty),
                    "buy_total": str(cash(chosen.buy * units, currency)),
                    "sell_total": str(cash(chosen.sell * units, currency)),
                    "savings": str(
                        cash(fast.buy * units, currency) - cash(cheap.buy * units, currency)
                    ),
                    "days_saved": cheap.transit_days - fast.transit_days,
                    "cheapest": chosen.buy == cheap.buy,
                    "fastest": chosen.transit_days == fast.transit_days,
                }
            )
    basis = f"{origin} → {destination} · {units} × {equipment}"
    if not qty:
        basis += " · " + ("Per box, quantity unspecified" if en else "未指定箱量，按单柜展示")
    if not offers:
        return (
            basis
            + "\n"
            + (
                "No valid, priced offers for this lane today."
                if en
                else "今天没有匹配的有效运价，请先维护运价再报价。"
            ),
            [],
            [],
        )
    description = (
        f"{total} valid offers. Lowest buy and fastest transit by currency. Base freight only, space unconfirmed."
        if en
        else f"找到 {total} 条有效运价，分币种列出最低买价和最短航程。仅含基础海运费，舱位待确认。"
    )
    sources = [{"kind": "rates", "id": r["id"], "number": r["number"]} for r in offers]
    return basis + "\n" + description, offers, sources
