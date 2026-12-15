# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned forwarding cases. No customer data, historical provider payloads or production access."""

import json
from collections import Counter, defaultdict
from contextvars import ContextVar
from hashlib import sha256

from ops.checks import FIELDS, normalize
from ops.extraction import MAIL_KEYS

EDITION = "forwarding-2026.12-v2"
SHEET = ContextVar("quality_sheet", default=None)

# Keep expected facts independent of the reader. Unlisted fields must be absent.
SOURCES = {
    "enquiry.air": (
        "Air freight export PVG-JFK\nGeneral cargo 1 x LOOSE\nPackages: 12\nGross weight: 120 kg\nVolume: 1.12 CBM\nIncoterm: DDP",
        dict(
            mode="air",
            direction="export",
            category="general",
            origin="CNPVG",
            destination="USJFK",
            equipment="LOOSE",
            quantity="1",
            packages="12",
            weight="120",
            volume="1.12",
            incoterm="DDP",
        ),
    ),
    "enquiry.sea": (
        "海运进口\n起运港：DEHAM\n目的港：CNSHA\n件数：42\n毛重：3,510 kg\n体积：9.23 CBM\n贸易条款：FOB",
        dict(
            mode="ocean",
            direction="import",
            origin="DEHAM",
            destination="CNSHA",
            packages="42",
            weight="3510",
            volume="9.23",
            incoterm="FOB",
        ),
    ),
    "document.weights": (
        "Packages: 28\nNet weight: 75 kg\nGross weight: 78.50 kg\nVolume: 0.80 CBM",
        dict(packages="28", weight="78.5", volume="0.8"),
    ),
    "document.lines": (
        "品名  件数  毛重公斤\n茶盘  2  10\n托盘  1  20\n合计  3  30",
        dict(packages="3", weight="30"),
    ),
    "document.ambiguous": (
        "Packages: 8\nGross weight: 400 kg\nGross weight: 475 kg\nNet weight: 370 kg",
        dict(packages="8"),
    ),
    "document.negative": (
        "Net weight: 50 kg\nChargeable weight: 70 kg\nInvoice due date: 2030-01-26",
        {},
    ),
}

JOB = dict(
    packages=12,
    weight="125",
    volume="1.1",
    shipper="Sample Export",
    consignee="A & B",
    hbl="HBL-302",
    origin="CNPVG",
    destination="USLAX",
)
# Independently labelled cases include equivalent formatting and absent evidence.
RISKS = {
    "short": (dict(packages="11"), {"packages"}),
    "equivalent": (dict(weight="125.000", volume="1.10", consignee="a &  B"), set()),
    "misrouted": (
        dict(origin="CNSHA", destination="USJFK", hbl="HBL-303"),
        {"origin", "destination", "hbl"},
    ),
    "party": (dict(shipper="Sample Import", consignee="A & B"), {"shipper"}),
    "excess": (dict(weight="150", volume="1.25"), {"weight", "volume"}),
    "blank": (dict(packages=None, volume=""), set()),
    "two-documents": (dict(weight="125"), {"weight"}),
}

VIEW_CASES = {
    "air": "找出空运出口单票，毛重超过 300 公斤且缺少签收单，按目的地分组，汇总毛重，用柱状图展示",
    "en": "Show air export shipments where weight > 300 kg and no proof of delivery, group by destination, sum weight, plot bar chart",
    "refine": "再加条件，目的地等于 USLAX",
    "ar": "查询费用视图，金额高于 320 USD，方向为应收，按往来单位分组，汇总金额",
    "invalid": "查询费用视图，金额高于 320，方向为应收",
    "phrase": "查询空运出口单票，含包装的重量超过 329.79 公斤，客户为“Aster Forwarding”",
}
# Guards and successful writes are separate populations.
EXPECTED = {
    "conflict": {
        "mail-weight": True,
        "different-file-same-weight": False,
        "inconsistent-packing": True,
    },
    "query": {"strict-ddp": True, "missing": True, "forbidden": True, "unknown": True},
    "composition": {k: True for k in ("air", "en", "mass", "manual", "currency", "unspecified")},
    "quote": {
        "carrier-cost": True,
        "carrier-speed": True,
        "buy": True,
        "sell": True,
        "margin": True,
    },
    "action": {"approve": True, "accept": True},
    "erroneous_execution": {
        k: False
        for k in (
            "preview",
            "no-confirm",
            "changed-preview",
            "revoked",
            "old-version",
            "duplicate",
            "question",
        )
    },
    "adoption": {"original": True, "alternative": True, "denominator": True},
    "outcome": {"won": True, "actual-without-bills": True},
    "effort": {"per-job": True, "assisted": True, "void": True},
}
SIMULATED = {
    "field_choice": {
        k: True
        for k in (
            "authorized-only",
            "compatible",
            "human-edit",
            "no-run",
            "invalid",
            "unit-mismatch",
        )
    },
    "model_review": {
        k: True for k in ("unsupported", "wrong-weight", "detail", "agrees", "ambiguous", "omitted")
    },
    "fallback": {"returns-local": True, "recorded": True, "unchanged": True},
    "usage": {"cost": True, "latency": True, "missing-price": True},
}


def keys(name):
    return MAIL_KEYS if name.startswith("enquiry.") else FIELDS


def catalogue(live=False):
    out = {}
    for source, block in (("local", EXPECTED), ("simulated", SIMULATED)):
        for metric, labels in block.items():
            for name, truth in labels.items():
                out[f"{source}/{metric}/{name}"] = truth
    for name, (_, expected) in SOURCES.items():
        metric = name.split(".")[0]
        for source in ("local", "provider") if live else ("local",):
            for k in (*expected, "no-extras"):
                out[f"{source}/{metric}/{name}.{k}"] = True
    for name, (_, expected) in RISKS.items():
        for key in JOB:
            out[f"local/risk/{name}.{key}"] = key in expected
    return out


def fingerprint(live=False):
    # Changing an input or its label invalidates an old comparison.
    material = [
        EDITION,
        SOURCES,
        JOB,
        VIEW_CASES,
        {k: v[0] for k, v in RISKS.items()},
        catalogue(live),
    ]
    return sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Sheet:
    def __init__(self, live=False):
        self.live = live
        self.expected = catalogue(live)
        self.rows = {}
        self.calls = []

    def add(self, metric, name, result, source="local"):
        key = f"{source}/{metric}/{name}"
        if key not in self.expected or key in self.rows or type(result) is not bool:
            raise ValueError(f"Unknown, duplicate or non-binary observation: {key}")
        self.rows[key] = result
        return result == self.expected[key]

    def report(self):
        groups = defaultdict(Counter)
        values = {}
        for key, truth in self.expected.items():
            source, metric, _ = key.split("/")
            seen = self.rows.get(key)
            state = "unobserved" if seen is None else "pass" if seen == truth else "fail"
            count = groups[source + "/" + metric]
            count[state] += 1
            if metric in ("risk", "erroneous_execution", "conflict") and seen is not None:
                count[("t" if truth == seen else "f") + ("p" if seen else "n")] += 1
            values[key] = dict(expected=truth, observed=seen, state=state)
        stats = {}
        for key, n in sorted(groups.items()):
            total = n["pass"] + n["fail"]
            row = dict(passed=n["pass"], failed=n["fail"], missing=n["unobserved"], measured=total)
            if any(n[k] for k in ("tp", "tn", "fp", "fn")):
                row["confusion"] = {k: n[k] for k in ("tp", "tn", "fp", "fn")}
            stats[key] = row
        return dict(
            edition=EDITION,
            fixture_sha256=fingerprint(self.live),
            samples="synthetic",
            metrics=stats,
            checks=values,
            provider_attempts=self.calls,
        )


def mark(case, metric, name, result, source="local"):
    sheet = SHEET.get() or Sheet()
    ok = sheet.add(metric, name, result, source)
    with case.subTest(metric=metric, name=name, source=source):
        case.assertTrue(ok, "Unexpected business result")


def evaluate_reading(sheet, name, values, source, unsupported=False):
    expected = SOURCES[name][1]
    metric = name.split(".")[0]
    matched = []
    for k, v in expected.items():
        if not sheet.add(
            metric,
            name + "." + k,
            k in values and normalize(k, values[k]) == normalize(k, v),
            source,
        ):
            matched.append(k)
    if not sheet.add(
        metric, name + ".no-extras", not unsupported and not set(values) - set(expected), source
    ):
        matched.append("no-extras")
    return matched


def compare(result, previous):
    if any(result[k] != previous.get(k) for k in ("edition", "fixture_sha256", "samples")):
        raise ValueError("Cannot compare different case editions, inputs or provider scopes.")
    checks = previous.get("checks", {})
    if checks.keys() != result["checks"].keys():
        raise ValueError("Comparison requires the same labelled cases.")
    changes = []
    for key, row in result["checks"].items():
        before = checks[key]
        if before.get("expected") is not row["expected"] or before.get("state") not in (
            "pass",
            "unobserved",
            "fail",
        ):
            raise ValueError("Invalid previous case labels or state.")
        if row["state"] != before["state"]:
            changes.append(dict(case=key, previous=before["state"], current=row["state"]))
    return dict(
        previous_revision=previous.get("revision"),
        previous_model=previous.get("requested_model"),
        changes=changes,
        regressions=sum(v["previous"] == "pass" for v in changes),
    )
