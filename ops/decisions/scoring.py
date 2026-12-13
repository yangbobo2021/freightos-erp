# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local intent retrieval, ETA risk and cost-time comparisons with inspectable evidence."""

import math
import re
import unicodedata
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from ..air.timetable import plan_day
from ..models import Brief, Milestone, Stage

# Short, deliberately bilingual seed utterances. User corrections remain inside the account.
EXAMPLES = {
    "speed": [
        "时效优先 最快到达 急件 最早 最快一班 时间紧 加急 必须赶上 截止日前 赶时间 要求提速 赶交期",
        "fastest fast earliest priority urgent speed express expedite critical urgent delivery soonest short transit",
    ],
    "cost": [
        "成本优先 最便宜 省钱 最低买价 价格优先 控制成本 低价 经济型 运费最低 尽量节省 预算有限 报个底价",
        "cheapest lowest cost price first minimize costs save money economical budget economy cheap",
    ],
    "reliability": [
        "准点率 可靠 稳定性 少延误 按时交货 不能晚到 不能迟到 保守 降低风险 准时",
        "punctual dependable reliable lowest risk avoid delays punctual reliability",
    ],
}
POLICIES = (*EXAMPLES, "balanced")


def tokenize(text):
    words = []
    for word in re.findall(
        r"[a-z]{2,}|[\u3400-\u9fff]{2,}", unicodedata.normalize("NFKC", text.lower())
    ):
        if word.isascii():
            words.append(word)
        else:
            words.extend(word[i : i + 2] for i in range(len(word) - 1))
    return Counter(words)


def recognize(text):
    return classify(text, EXAMPLES, "balanced")


def classify(text, examples, fallback):
    """Compare the user's instruction to example utterances using TF-IDF cosine similarity."""
    supported = []
    query = tokenize(text[:4096])
    corpus = [(strategy, tokenize(doc)) for strategy, docs in examples.items() for doc in docs]
    count = Counter(token for _, bag in corpus for token in bag)

    def vector(bag):
        raw = {
            k: math.log(1 + n) * math.log(1 + len(corpus) / count[k])
            for k, n in bag.items()
            if k in count
        }
        norm = math.sqrt(sum(v * v for v in raw.values())) or 1
        return {k: v / norm for k, v in raw.items()}

    target = vector(query)
    for key, bag in corpus:
        v = vector(bag)
        score = sum(w * target.get(k, 0) for k, w in v.items())
        if score:
            supported.append((round(score, 4), key, sorted(v.keys() & target.keys())))
    supported.sort(reverse=True)
    if not supported or supported[0][0] < 0.11:
        return fallback, []
    if (
        len(supported) > 1
        and supported[0][1] != supported[1][1]
        and supported[0][0] - supported[1][0] < 0.06
    ):
        return fallback, sorted(set(supported[0][2] + supported[1][2]))
    return supported[0][1], supported[0][2]


def preference(customer, fields):
    if not customer or not fields.get("mode"):
        return None
    samples = (
        Brief.objects.filter(
            workspace=customer.workspace,
            customer=customer,
            kind="quote",
            state="done",
            outcome="useful",
            quote__isnull=False,
            quote__mode=fields["mode"],
            quote__origin=fields.get("origin", ""),
            quote__destination=fields.get("destination", ""),
            quote__direction=fields.get("direction", ""),
            quote__category=fields.get("category", ""),
            selected_at__gte=timezone.now() - timedelta(days=180),
        )
        .exclude(quote__state__in=["void", "rejected"])
        .order_by("-selected_at", "-id")
    )
    explicit = [
        (number, inputs["strategy"])
        for number, inputs in samples.values_list("number", "inputs")[:20]
        if inputs.get("strategy") in POLICIES
    ]
    if len(explicit) < 2:
        return None
    choice, frequency = Counter(v for _, v in explicit).most_common(1)[0]
    if frequency / len(explicit) < 0.7:
        return None
    return {
        "strategy": choice,
        "examples": [n for n, v in explicit if v == choice],
        "samples": len(explicit),
    }


def identify(text, strategy, customer, fields):
    recognized, signals = recognize(text)
    history = preference(customer, fields)
    source = "default"
    if strategy:
        source = "user"
    elif recognized != "balanced":
        source = "instruction"
        strategy = recognized
    elif history and not signals:
        source = "history"
        strategy = history["strategy"]
    return {
        "strategy": strategy or "balanced",
        "source": source,
        "signals": signals,
        "history": history,
    }


def reliability(workspace, fields, carriers):
    """Beta(1,1) posterior mean by carrier and lane. Compare with the last recorded ETA."""
    today = timezone.localdate()
    reports = (
        Milestone.objects.filter(
            workspace=workspace,
            stage=Stage.ARRIVED,
            occurred_on__range=(today - timedelta(days=365), today),
            shipment__mode=fields["mode"],
            shipment__origin=fields["origin"],
            shipment__destination=fields["destination"],
            shipment__consol__carrier__in=carriers,
        )
        .exclude(shipment__stage=Stage.CANCELLED)
        .annotate(effective_eta=plan_day("eta", "shipment__"))
        .order_by("-occurred_on", "-id")
        .values(
            "shipment_id",
            "shipment__number",
            "shipment__consol__carrier",
            "effective_eta",
            "occurred_on",
        )
    )
    samples = {name: {"n": 0, "late": 0, "examples": [], "risk": None} for name in carriers}
    for r in reports.iterator():
        if r["effective_eta"] is None:
            continue
        result = samples[r["shipment__consol__carrier"]]
        result["n"] += 1
        gap = (r["occurred_on"] - r["effective_eta"]).days
        result["late"] += int(gap > 0)
        if len(result["examples"]) < 4:
            result["examples"].append(
                {"id": r["shipment_id"], "number": r["shipment__number"], "days": gap}
            )
    for result in samples.values():
        if result["n"] >= 5:
            result["risk"] = round(100 * (result["late"] + 1) / (result["n"] + 2), 1)
    return samples


def rank(options, strategy):
    """No implicit FX or hidden weighted score. Non-dominated options get an explicit flag."""
    currencies = sorted({r["currency"] for r in options})
    result = []
    for currency in currencies:
        rows = [r for r in options if r["currency"] == currency]

        def key(r):
            price = Decimal(r["buy"])
            days = r["days"]
            late = r["performance"]["risk"]
            if strategy == "speed":
                order = (days, price)
            elif strategy == "reliability":
                order = (late is None, late or 0, days, price)
            elif strategy == "cost":
                order = (price, days)
            else:
                order = (not r["frontier"], days, price)
            # When price and time match, prefer verified availability to an unconfirmed spot price.
            contract = r.get("contract")
            scarcity = (
                not contract,
                Decimal(contract["amount"]) / Decimal(contract["remaining"])
                if contract and Decimal(contract["remaining"])
                else 1,
            )
            return (not r["eligible"], *order, *scarcity, r["rate_id"])

        for r in rows:
            r["frontier"] = r["eligible"] and not any(
                x["eligible"]
                and Decimal(x["buy"]) <= Decimal(r["buy"])
                and x["days"] <= r["days"]
                and (Decimal(x["buy"]) < Decimal(r["buy"]) or x["days"] < r["days"])
                for x in rows
            )
        rows.sort(key=key)
        eligible = [r for r in rows if r["eligible"]]
        if eligible:
            lowest = min(Decimal(r["buy"]) for r in eligible)
            quickest = min(r["days"] for r in eligible)
            for r in eligible:
                r["extra_cost"] = str(Decimal(r["buy"]) - lowest)
                r["extra_days"] = r["days"] - quickest
            if strategy == "balanced":
                # Recommend the frontier point nearest to the normalized ideal on both axes.
                cost_span = max(Decimal(r["buy"]) for r in eligible) - lowest or 1
                day_span = max(r["days"] for r in eligible) - quickest or 1

                def distance(r):
                    return (Decimal(r["extra_cost"]) / cost_span) ** 2 + (
                        Decimal(r["extra_days"]) / day_span
                    ) ** 2

                best = min(eligible, key=distance)
                rows.insert(0, rows.pop(rows.index(best)))
            rows[0]["recommended"] = True
        result.extend(rows)
    return result
