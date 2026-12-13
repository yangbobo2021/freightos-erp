# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Three-turn office conversations with the context behavior of the browser."""

import json
from pathlib import Path

from ops.billing.models import FreightBill
from ops.models import Brief, Payment

from . import test_settlement as settlement
from .test_collection import FollowCase
from .test_wording import Expectations

SCENARIOS = [
    json.loads(line)
    for line in (Path(__file__).parent / "data/turns.jsonl").read_text().splitlines()
]


class Conversation(Expectations, FollowCase):
    approved = settlement.Settlement.approved

    def setUp(self):
        super().setUp()
        peer = self.create("customers", dict(name="Port Road"))
        self.create(
            "shipments",
            dict(
                customer=peer["id"],
                origin="CNPVG",
                destination="USLAX",
                equipment="LOOSE",
                quantity=1,
                direction="import",
                category="food",
                mode="air",
                weight="200",
                packages=9,
            ),
        )
        self.bill = self.approved(issue_on=self.date(-10), due_on=self.date(-3))
        self.bank(self.bill["lines"][0]["charge"], "40.20", n=-2)
        self.charge(direction="AP", amount="49.23")
        self.job = self.jobs[0]

    def reference(self, expected, data, proof):
        answer = data["answer"]
        target = proof.get("to")
        if expected == "tracking":
            ok = proof.get("tracking") and proof.get("shipment") == self.job["id"]
        elif expected == "bill":
            ok = target == f"/bills/{self.bill['id']}" and "125.58" in answer
        elif expected == "account":
            ok = target == f"/shipments/{self.job['id']}?tab=charges" and "125.58" in answer
        elif expected == "cost":
            ok = (
                target == f"/shipments/{self.job['id']}?tab=charges"
                and "49.23" in answer
                and "125.58" not in answer
            )
        if not ok:
            return "different-reference"

    def run_group(self, name):
        group = [c for c in SCENARIOS if c["id"].startswith(name + "-")]
        self.assertEqual(len(group), 6)
        self.assertEqual(len({c["id"] for c in SCENARIOS}), 24)
        for c in group:
            self.assertEqual(len(c["turns"]), 3)
            prior = None
            for n, probe in enumerate(c["turns"], 1):
                label = f"{c['id']}-{n}"
                with self.subTest(scenario=label):
                    text = probe["text"].format(job=self.job["number"], bill=self.bill["number"])
                    issue = self.inspect(dict(probe, text=text), prior)
                    prior = self.latest
                    self.assertIsNone(issue, f"{label} / {issue}")
        self.assertEqual(FreightBill.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertFalse(Brief.objects.exists())

    def test_scope(self):
        self.run_group("scope")

    def test_calendar(self):
        self.run_group("calendar")

    def test_money(self):
        self.run_group("money")

    def test_boundary(self):
        self.run_group("boundary")
