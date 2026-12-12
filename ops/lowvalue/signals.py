# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prioritize manual checks using only previous verified outcomes in the same workspace."""

from collections import defaultdict
from decimal import Decimal
from statistics import median

from django.db.models import Exists, OuterRef

from ..boards.base import label, table
from ..boards.freight import amount_text, canonical_digest, rounded
from .models import ParcelItem, ParcelResponse

TYPES = {
    "lower": "单价偏低|Lower unit value",
    "higher": "单价偏高|Higher unit value",
    "exceptions": "历史需跟进|Past interventions",
}
POLICY = "参考本公司同法域、币种、商品编码前六位和原产地的已核放包裹。仅决定复核顺序。|Based on verified parcels in this jurisdiction, currency, six-digit subheading and origin. Review priority only."


def feature(x):
    return x["origin"], x["hs"][:6]


def price(x):
    return Decimal(x["converted"]) / Decimal(x["units"])


def learn(ws, p, day, keys):
    issues = ParcelResponse.objects.filter(
        parcel_id=OuterRef("pk"), kind__in=("query", "refused", "diverted", "held")
    )
    sample = (
        ParcelItem.objects.filter(
            workspace=ws,
            jurisdiction=p.jurisdiction,
            entered=True,
            batch__program__currency=p.currency,
            batch__state="verified",
            applicable_on__lte=day,
        )
        .annotate(exception=Exists(issues))
        .order_by("-pk")
        .values_list("id", "details", "exception")[:12000]
    )
    series = defaultdict(list)
    for pk, detail, bad in sample.iterator(chunk_size=400):
        groups = defaultdict(list)
        for item in detail["items"]:
            k = feature(item)
            if k in keys and price(item) > 0:
                groups[k].append(price(item))
        for k, prices in groups.items():
            series[k].append((pk, median(prices), bad))
    models = {}
    for k, rows in series.items():
        if len(rows) < 5:
            continue
        values = [v for _, v, _ in rows]
        center = median(values)
        spread = max(
            median(abs(x - center) for x in values) * Decimal("1.4826"),
            center / 5,
            Decimal("0.000001"),
        )
        models[k] = (
            center,
            spread,
            len(rows),
            sum(1 for _, _, bad in rows if bad),
            canonical_digest(rows),
        )
    return models


def analyze(ws, p, on, info):
    keys = {feature(x) for v in info.values() for x in v["details"]["items"] if len(x["hs"]) >= 6}
    if not keys:
        return
    models = learn(ws, p, on, keys)
    for row in info.values():
        hints = []
        for item in row["details"]["items"]:
            key = feature(item)
            if key not in models:
                continue
            center, spread, n, bad, sha = models[key]
            value = price(item)
            dist = abs(value - center) / spread
            reasons = []
            if dist >= 3:
                reasons.append("lower" if value < center else "higher")
            # Smoothed historical share. It isn't a prediction of eligibility.
            share = Decimal(bad + 1) / (n + 5)
            if bad >= 3 and share >= Decimal("0.35"):
                reasons.append("exceptions")
            if not reasons:
                continue
            priority = min(100, round(min(6, dist) * 10 + share * 40))
            hints.append(
                dict(
                    priority=priority,
                    origin=key[0],
                    code=key[1],
                    item=item["item"],
                    n=n,
                    bad=bad,
                    price=amount_text(rounded(value, 6)),
                    median=amount_text(rounded(center, 6)),
                    reasons=reasons,
                    basis=sha,
                )
            )
        if hints:
            row["details"]["review"] = dict(priority=max(x["priority"] for x in hints), hints=hints)


def panel(rows):
    examples = []
    for record, v in rows:
        for x in v.get("review", {}).get("hints", []):
            causes = label(
                [" / ".join(TYPES[k].split("|")[i] for k in x["reasons"]) for i in (0, 1)]
            )
            examples.append(
                [
                    record,
                    x["item"],
                    x["origin"] + " · " + x["code"],
                    x["price"],
                    x["median"],
                    f"{x['bad']} / {x['n']}",
                    causes,
                ]
            )
            if len(examples) == 60:
                break
        if len(examples) == 60:
            break
    if examples:
        return table(
            "优先核查 · 最多 60 项|Suggested checks · up to 60 items",
            [
                "追踪号|Tracking",
                "项|Item",
                "历史分组|Group",
                "本次单价|Unit value",
                "中位数|Median",
                "需介入 / 样本|Interventions / sample",
                "原因|Why",
            ],
            examples,
        )
