# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One customer requirement is one observation, however many offers were made."""

from collections import Counter, defaultdict
from datetime import UTC
from decimal import Decimal

from django.utils import timezone

from ..localization import english
from ..sales.models import LOST
from ..semantics.rfq import WIN_RATE

# UN Statistics Division, Standard country or area codes for statistical use (M49).
# https://unstats.un.org/unsd/methodology/m49/overview/ · ISO alpha-2, accessed 2026-12-16.
REGIONS = {
    "asia": frozenset(
        "AE AF AM AZ BD BH BN BT CN CY GE HK ID IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK MM MN MO MV MY NP OM PH PK PS QA SA SG SY TH TJ TL TM TR UZ VN YE".split()
    ),
    "europe": frozenset(
        "AD AL AT AX BA BE BG BY CH CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS IT JE LI LT LU LV MC MD ME MK MT NL NO PL PT RO RS RU SE SI SJ SK SM UA VA".split()
    ),
    "oceania": frozenset(
        "AS AU CC CK CX FJ FM GU HM KI MH MP NC NF NR NU NZ PF PG PN PW SB TK TO TV UM VU WF WS".split()
    ),
    "africa": frozenset(
        "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG EH ER ET GA GH GM GN GQ GW IO KE KM LR LS LY MA MG ML MR MU MW MZ NA NE NG RE RW SC SD SH SL SN SO SS ST SZ TD TF TG TN TZ UG YT ZA ZM ZW".split()
    ),
    "americas": frozenset(
        "AG AI AR AW BB BL BM BO BQ BR BS BV BZ CA CL CO CR CU CW DM DO EC FK GD GF GL GP GS GT GY HN HT JM KN KY LC MF MQ MS MX NI PA PE PM PR PY SR SV SX TC TT US UY VC VE VG VI".split()
    ),
}

REASONS = {
    "price": "价格|Price",
    "capacity": "运力|Capacity",
    "timing": "运输时效|Transit time",
    "scope": "服务范围|Scope",
    "credit": "信用条件|Credit",
    "postponed": "计划搁置|Postponed",
    "response": "回复过慢|Slow response",
    "other": "其他|Other",
}
GROUPS = ("customer", "owner", "lane", "mode", "channel", "week", "loss")


def ratio(top, total):
    return round(top * 100 / total, 1) if total else None


def dimensions(row, by):
    if by == "customer":
        return str(row["customer"] or 0), row["customer_name"]
    if by == "owner":
        if info := row.get("responsibility"):
            return str(info["member"]), info["name"]
        return str(row["owner"] or 0), row["owner_name"]
    if by == "lane":
        key = "/".join(row[k] or "-" for k in ("mode", "origin", "destination"))
        return key, " → ".join(row[k] or "—" for k in ("origin", "destination"))
    if by == "week":
        week = timezone.localdate(row["received_at"]).strftime("%G-W%V")
        return week, week
    if by == "loss":
        loss = row.get("loss")
        return loss or "-", REASONS[loss].split("|")[english()] if loss in LOST else ""
    return row[by] or "-", row[by]


class Sample:
    def __init__(self):
        self.tally = Counter()
        self.losses = Counter()
        self.exposure = Counter()

    def observe(self, row, now, last):
        c = self.tally
        c["total"] += 1
        c[row["stage"]] += 1
        if row["active"]:
            c["open"] += 1
            c["unowned"] += int(not row["owner"])
            c["overdue"] += int(row["urgency"] == "late")
        if row.get("loss"):
            self.losses[row["loss"]] += 1
            if last:
                c["lost_with_quote"] += 1
                for currency, amount in last.items():
                    self.exposure[currency] += Decimal(str(amount))
        if row["first_at"]:
            elapsed = (row["first_at"] - row["received_at"]).total_seconds()
            c["seconds"] += max(0, elapsed)
        for label, at, due in (
            ("reply", row["first_at"], row["reply_due"]),
            ("quote", row["issued_at"], row["initial_due"]),
            ("promise", row["issued_at"], row["price_due"]),
        ):
            if at:
                c[label] += 1
            if not due:
                c[label + "_unknown"] += 1
            elif at:
                c[label + ("_met" if at <= due else "_late")] += 1
            elif row["active"]:
                c[label + ("_missed" if now > due else "_pending")] += 1
            else:
                c[label + "_unrecorded"] += 1

    def totals(self):
        c = self.tally
        result = {
            k: c[k]
            for k in (
                "total",
                "open",
                "unowned",
                "overdue",
                "won",
                "contract",
                "lost_with_quote",
                "lost",
                "archived",
                "feedback",
                "accepted",
            )
        }
        result.update(
            win_rate=ratio(c["won"], c["won"] + c["lost"]),
            avg_minutes=round(c["seconds"] / 60 / c["reply"], 1) if c["reply"] else None,
            losses=dict(self.losses),
            quoted={k: format(v, "f") for k, v in self.exposure.items()},
        )
        for kind in ("reply", "quote", "promise"):
            counters = {
                k: c[kind + "_" + k]
                for k in ("met", "late", "missed", "pending", "unknown", "unrecorded")
            }
            n = counters["met"] + counters["late"] + counters["missed"]
            result[kind] = dict(
                recorded=c[kind], eligible=n, on_time=ratio(counters["met"], n), **counters
            )
        return result


def repeat_low(c):
    decisions = c["won"] + c["lost"]
    return c["total"] >= 3 and decisions >= 2 and c["won"] * 3 < decisions


class Review:
    def __init__(self, now, by):
        self.now = now.astimezone(UTC)
        self.by = by
        self.sample = Sample()
        self.values = defaultdict(Sample)
        self.names = {}

    def observe(self, row, item):
        last = {}
        if row.get("loss"):
            # A single customer's alternatives and revisions are not additive.
            sent = [q.publication for q in item.alternatives if hasattr(q, "publication")]
            if sent:
                last = max(sent, key=lambda r: (r.created_at, r.pk)).presentation.get("totals", {})
        self.sample.observe(row, self.now, last)
        key, title = dimensions(row, self.by)
        self.values[key].observe(row, self.now, last)
        self.names[key] = title

    def result(self, page=1, pattern=""):
        size = 12
        index = (page - 1) * size
        groups = sorted(self.values, key=lambda k: (-self.values[k].tally["total"], k))
        all_groups = len(groups)
        if pattern == "repeat":
            groups = [k for k in groups if k != "0" and repeat_low(self.values[k].tally)]
        return dict(
            pattern=pattern,
            win_rate_basis=WIN_RATE.split("|"),
            all_groups=all_groups,
            totals=self.sample.totals(),
            by=self.by,
            group_count=len(groups),
            groups=[
                dict(key=k, title=self.names[k], **self.values[k].totals())
                for k in groups[index : index + size]
            ],
            group_page=page,
            group_size=size,
        )
