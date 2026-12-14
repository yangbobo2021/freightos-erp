# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare one container charge to the values actually observed on a US port invoice.

Structural assistance for selected invoices under 46 CFR 541.6–8. Staff supply
scope, issuer status, original documents and evidence. No liability determination.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..billing.identity import key
from ..contracts.calendar import offset
from ..money import formatted


@dataclass(frozen=True)
class Verdict:
    checks: list
    issue_by: date | None
    file_by: date | None

    @property
    def held(self):
        return any(not item["ok"] for item in self.checks)


def identifiers(value):
    return [key(s) for s in re.split(r"[,，;；\n]", value) if key(s)]


def plausible_url(raw):
    # This validates syntax only. Never fetch an address supplied on an invoice.
    try:
        url = serializers.URLField().run_validation(raw)
    except ValidationError:
        return False
    return url.lower().startswith(("http://", "https://"))


def check_days(x, lines, put):
    """Intervals are inclusive and may not overlap even when rates are the same."""
    expected = {row["date"]: Decimal(row["rate"]) for row in x["days"] if row["status"] == "charge"}
    found = {}
    total = Decimal(0)
    size = 0
    valid = bool(lines)
    for row in lines:
        start = row["first"]
        end = row["last"] or start
        rate = row["rate"]
        if not start or end < start or rate is None:
            valid = False
            continue
        count = (end - start).days + 1
        size += count
        if size > 36501:
            valid = False
            break
        for i in range(count):
            stamp = str(start + timedelta(days=i))
            if stamp in found:
                valid = False
            found[stamp] = rate
            total += rate
    put("periods", valid and len(found) == len(expected), len(found), len(expected))

    def preview(keys):
        return ", ".join(sorted(keys)[:5])

    missing = expected.keys() - found.keys()
    extra = found.keys() - expected.keys()
    if missing:
        put("missing", False, "", preview(missing))
    if extra:
        put("outside", False, preview(extra), "")
    rates = sorted(d for d in found.keys() & expected.keys() if found[d] != expected[d])

    def show(values):
        return ", ".join(
            f"{d} · {formatted(values[d], x['currency'])}" for d in (rates or sorted(values))[:4]
        )

    # Show a bounded difference here. The complete source and day sheet stay on file.
    put("rates", not rates and valid and not extra and not missing, show(found), show(expected))
    put(
        "gross", valid and total == Decimal(x["total"]), formatted(total, x["currency"]), x["total"]
    )


def inspect(x, d, local_day, *, vendor, authority):
    rows = []

    def put(code, ok, actual=None, expected=None):
        rows.append(
            dict(
                code=code,
                ok=bool(ok),
                actual=str(actual) if actual is not None else "",
                expected=str(expected) if expected is not None else "",
            )
        )

    def same(field, reference):
        raw = d[field]
        put(field, raw is not None and key(str(raw)) == key(str(reference)), raw, reference)

    def present(name):
        put(name, bool(d.get(name)), d.get(name))

    issue = d["issued"]
    end = date.fromisoformat(x["last_charge"])
    put("received", d["received"] <= local_day, d["received"], local_day)
    present("invoice")
    same("party", vendor)
    same("unit", x["unit"])
    master = key(x["mbl"])
    houses = [key(j["hbl"]) for j in x["jobs"]]
    got = identifiers(d["bills"])
    allowed = {master, *houses} - {""}
    identified = bool(master and master in got) or bool(
        houses and all(houses) and set(houses) <= set(got)
    )
    put(
        "bills",
        identified and set(got) <= allowed,
        d["bills"],
        ", ".join(filter(None, [x["mbl"], *(j["hbl"] for j in x["jobs"])])),
    )
    if x["flow"] == "import":
        same("port", x["location"])
    put("liability", bool(d["liability"]), d["liability"], x["responsibility"])
    same("currency", x["currency"])
    put("net", d["net"] == Decimal(x["net"]), d["net"], x["net"])
    reduction = Decimal(x["reduction"])
    put("relief", (d["relief"] or Decimal(0)) == reduction, d["relief"] or 0, x["reduction"])
    same("agreement", x["agreement"])
    same("rule", x["rule"])
    same("free", x["free"])
    if x["free"]:
        same("free_start", x["free_start"])
        same("free_end", x["free_end"])
    else:
        put("no_free", bool(d["no_free"]) and not (d["free_start"] or d["free_end"]), d["no_free"])
    check_days(x, d["bands"], put)
    put(
        "issued",
        issue and end <= issue <= d["received"] and issue <= local_day,
        issue,
        f"{end} – {d['received']}",
    )
    put("due", issue and d["due"] and d["due"] >= issue, d["due"], issue)
    start = d["earliest"]
    put(
        "earliest",
        start and issue and start <= issue and (not authority or str(start) == x["start"]),
        start,
        x["start"] if authority else issue,
    )
    present("date_source")
    anchor = end
    if x["regime"] == "nvocc":
        upstream = d.get("original")
        known = bool(upstream and issue and end <= upstream <= issue)
        put("original", known, upstream, end)
        present("upstream")
        if not d.get("party_correction"):
            anchor = upstream if known else None
    deadline = offset(anchor, 30) if anchor else None
    put("issue_by", deadline and issue and issue <= deadline, issue, deadline)
    present("contact")
    put("procedure", plausible_url(d["procedure"]), d["procedure"])
    days = d.get("window")
    put("window", days is not None and days >= 30, days, 30)
    for name in ("reply", "conformity", "contribution"):
        present(name)
    return Verdict(rows, deadline, offset(issue, days) if issue and days is not None else None)
