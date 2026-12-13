# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local intent retrieval, ETA risk and cost-time comparisons with inspectable evidence."""

import math
import re
import unicodedata
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from ..air.timetable import plan_day
from ..models import Milestone, Stage
from ..reading.labels import DATE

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


NEGATIVE = re.compile(
    r"不(?:考[虑慮]|要|求|必|急|需|用|选|赶|以|優先|优先|追求|喜[欢歡]|再|是)|无需|不宜|别选|避免|放弃"
    r"|\b(?:no|not|avoid|never|without|don't|isn't)\b",
    re.I,
)


def recognize(text):
    # Keep an explicit negative or contradictory request out of the preference fallback.
    # Date labels such as 最晚到达 and Delivery by constrain eligibility.
    # Their n-grams alone do not express a preference for speed or reliability.
    text = DATE.sub(" ", text[:4096])
    positive, uncertain = {}, set()
    for part in re.split(
        r"[。！？,，；;\n]|(?:但是|而是|改为|改用)|\b(?:but|instead)\b", text[:4096], flags=re.I
    ):
        option, tokens = classify(part, EXAMPLES, "balanced")
        if not tokens:
            if caution := re.search(r"不急|非急|不赶|无需加急|\bno (?:rush|urgency)\b", part, re.I):
                uncertain.add(caution.group().lower())
            continue
        if NEGATIVE.search(part) or option == "balanced":
            uncertain.update(tokens)
        else:
            positive.setdefault(option, set()).update(tokens)
    if len(positive) == 1:
        key = next(iter(positive))
        return key, sorted(positive[key])
    return "balanced", sorted(uncertain.union(*positive.values()))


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


def identify(text, strategy, customer, fields, *, actor, subject, use_history, latest=""):
    from .learning import preference

    recognized, signals = recognize(latest) if latest else ("balanced", [])
    if not signals:
        recognized, signals = recognize(text)
    learning = (
        preference(customer, fields, POLICIES, actor, subject)
        if use_history and not signals and not strategy
        else None
    )
    history = None
    if learning and learning["strategy"]:
        history = {
            "strategy": learning["strategy"],
            "examples": [item["number"] for item in learning["references"]],
            "samples": learning["samples"],
        }
    source = "default"
    if strategy:
        source = "user"
    elif recognized != "balanced":
        source = "instruction"
        strategy = recognized
    elif signals:
        source = "ambiguous"
    elif history:
        source = "history"
        strategy = history["strategy"]
    return {
        "strategy": strategy or "balanced",
        "source": source,
        "signals": signals,
        "history": history,
        "learning": learning,
    }


def departure(mode, etd, vessel, voyage):
    """One scheduled service may carry multiple masters and many houses."""

    def normalized(value):
        return "".join(unicodedata.normalize("NFKC", value).casefold().split())

    return (etd, normalized(voyage), "" if mode == "air" else normalized(vessel))


def reliability(workspace, fields, carriers, *, current=None):
    """Equal weight per scheduled service, not per event, house or master."""
    today = timezone.localdate()
    mode = fields["mode"]
    skip = departure(mode, current.etd, current.vessel, current.voyage) if current else None
    # Match the service report's first actual arrival per job, including the date
    # boundary. A later duplicate may not bring an old arrival back into scope.
    first = Milestone.objects.filter(
        workspace=workspace, stage=Stage.ARRIVED, shipment_id=OuterRef("shipment_id")
    ).order_by("occurred_on", "pk")
    reports = (
        Milestone.objects.filter(
            workspace=workspace,
            pk=Subquery(first.values("pk")[:1]),
            stage=Stage.ARRIVED,
            occurred_on__range=(today - timedelta(days=364), today),
            shipment__mode=mode,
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
            "shipment__consol__etd",
            "shipment__consol__vessel",
            "shipment__consol__voyage",
            "effective_eta",
            "occurred_on",
        )
    )
    trips = {name: {} for name in carriers}
    for r in reports.iterator():
        if r["effective_eta"] is None:
            continue
        key = departure(
            mode,
            r["shipment__consol__etd"],
            r["shipment__consol__vessel"],
            r["shipment__consol__voyage"],
        )
        if key == skip:
            continue
        grouped = trips[r["shipment__consol__carrier"]]
        trip = grouped.setdefault(key, {"n": 0, "late": 0})
        gap = (r["occurred_on"] - r["effective_eta"]).days
        trip["n"] += 1
        trip["late"] += int(gap > 0)
        # Link to the largest delay in each recent service, keeping the counts visible.
        if "days" not in trip or gap > trip["days"]:
            trip.update(id=r["shipment_id"], number=r["shipment__number"], days=gap)
    samples = {}
    for name, grouped in trips.items():
        groups = list(grouped.values())
        runs = len(groups)
        weighted = sum(Decimal(g["late"]) / g["n"] for g in groups)
        samples[name] = dict(
            n=sum(g["n"] for g in groups),
            late=sum(g["late"] for g in groups),
            runs=runs,
            weighted_late=float(round(weighted, 6)),
            risk=float(round(100 * (weighted + 1) / (runs + 2), 1)) if runs >= 5 else None,
            examples=groups[:4],
        )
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
