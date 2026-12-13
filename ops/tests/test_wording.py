# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Synthetic business questions through the same read path as an office member."""

import json
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from django.utils import timezone

from ops.models import Membership

from .test_billing import BillCase

CASES = [
    json.loads(line)
    for line in (Path(__file__).parent / "data/questions.jsonl").read_text().splitlines()
]


def dates(day):
    first = day.replace(day=1)
    one = timedelta(days=1)
    last = first - one
    week = day - one * day.weekday()
    quarter = first.replace(month=1 + 3 * ((day.month - 1) // 3))
    before = quarter - one
    return {
        "mtd": (first, day),
        "lastyear": (first.replace(year=day.year - 1, month=1), first.replace(month=1) - one),
        "last": (last.replace(day=1), last),
        "qtd": (quarter, day),
        "quarter": (before.replace(day=1, month=before.month - 2), before),
        "week": (week, day),
        "prevweek": (week - 7 * one, week - one),
        "yesterday": (day - one, day - one),
        "d7": (day - 6 * one, day),
        "d30": (day - 29 * one, day),
    }


class Expectations:
    def setUp(self):
        super().setUp()
        self.owner_id = Membership.objects.get(user=self.owner, workspace=self.workspace).pk

    def inspect(self, case, previous=None):
        text = case["text"]
        language = "zh" if any("\u3400" <= c <= "\u9fff" for c in text) else "en"
        payload = dict(question=text, lang=language)
        if previous and previous.get("context"):
            payload["context"] = previous["context"]
        if previous and (
            job := previous.get("shipment") or (previous.get("plan") or {}).get("shipment")
        ):
            payload["shipment"] = job
        self.latest = previous
        response = self.client.post("/api/assist/", payload)
        expected = case["target"]
        if response.status_code != 200:
            if expected == "clarify" and response.status_code == 400:
                return
            return "status-" + str(response.status_code)
        data = response.json()
        proof = data.get("proof", {})
        self.latest = proof
        report = proof.get("report")
        if expected == "clarify":
            if (
                not report
                and not proof.get("rows")
                and proof.get("options")
                and not data["sources"]
            ):
                return
            return "unexpected-answer"
        if expected in ("account", "cost", "bill", "tracking"):
            return self.reference(expected, data, proof)
        if not report:
            return "other-response"
        actual = report["scope"]
        if actual["report"] + "." + actual["metric"] != expected:
            return "different-measure"
        if dict(parse_qsl(urlsplit(proof["to"]).query, keep_blank_values=True)) != actual:
            return "different-link"
        expected_scope = case.get("scope", {}).copy()
        for name, key in (("val", "value"), ("expanded", "expanded"), ("comparison", "comparison")):
            if name in expected_scope and report.get(key) != expected_scope.pop(name):
                return "different-" + key
        if period := expected_scope.pop("period", ""):
            first, last = dates(timezone.localdate())[period]
            expected_scope.update(from_on=str(first), through=str(last))
        keys = {"@customer": str(self.customer["id"]), "@owner": str(self.owner_id)}
        if any(actual.get(k) != keys.get(v, v) for k, v in expected_scope.items()):
            return "different-scope"
        if any(k.startswith("f_") and k not in expected_scope for k in actual):
            return "extra-filter"
        output = self.call("get", "performance", actual)
        item = output["current"]["measures"][actual["metric"]]
        if (report["value"], report["sample"], report["digest"]) != (
            item["value"],
            item["n"],
            output["digest"],
        ):
            return "different-report"


class Wording(Expectations, BillCase):
    def setUp(self):
        super().setUp()
        self.charge()

    def group(self, name):
        group = [case for case in CASES if case["id"].startswith(name + "-")]
        self.assertEqual(len(group), 14)
        self.assertEqual(len({c["id"] for c in CASES}), 84)
        for case in group:
            with self.subTest(scenario=case["id"]):
                issue = self.inspect(case)
                self.assertIsNone(issue, f"{case['id']} / {issue}")

    def test_freight(self):
        self.group("freight")

    def test_operations(self):
        self.group("operations")

    def test_finance(self):
        self.group("finance")

    def test_selection(self):
        self.group("selection")

    def test_guard(self):
        self.group("guard")

    def test_uncertain(self):
        self.group("uncertain")
