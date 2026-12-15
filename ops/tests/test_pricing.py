# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.utils import timezone

from ops.models import Audit, Charge, Shipment

from .base import BusinessCase


class PricingTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create(
            "customers", {"name": "North Star", "email": "test@example.org"}
        )
        self.today = timezone.localdate()
        self.price = {
            "equipment": "40HQ",
            "origin": "cnsha",
            "destination": "DEHAM",
            "carrier": "On Ocean",
            "buy": "2400.01",
            "sell": "2890.02",
            "valid_until": str(self.today + timedelta(days=7)),
            "currency": "USD",
        }
        self.rate = self.create(
            "rates", dict(self.price, valid_from=str(self.today), transit_days=26)
        )
        self.data = dict(self.price, customer=self.customer["id"], rate=self.rate["id"], quantity=2)

    def test_approval_snapshot_duplicate_requests_and_conversion(self):
        sales = self.member("sales")
        self.use(sales, self.workspace)
        key = str(uuid4())
        quote = self.create("quotes", self.data, HTTP_IDEMPOTENCY_KEY=key)
        again = self.create("quotes", self.data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(quote, again)
        self.call(
            "post", "quotes", dict(self.data, quantity=3), status=409, HTTP_IDEMPOTENCY_KEY=key
        )
        endpoint = f"quotes/{quote['id']}"
        self.call("post", endpoint + "/review", {"decision": "approved"}, 403, 1)
        self.call("post", endpoint + "/accept", {"evidence": "mail"}, 400, 1)
        self.use(self.owner, self.workspace)
        approved = self.call("post", endpoint + "/review", {"decision": "approved"}, version=1)
        self.assertEqual(approved["version"], 2)
        self.call("patch", endpoint, {"buy": "1"}, 409, 1)
        self.call("patch", endpoint, {"buy": "1"}, 400, 2)
        self.call("patch", f"customers/{self.customer['id']}", {"name": "South Star"}, version=1)
        self.call("patch", f"rates/{self.rate['id']}", {"buy": "1"}, version=1)
        self.call("post", endpoint + "/accept", {"evidence": ""}, 400, 2)
        payment_key = str(uuid4())
        for _ in range(2):
            job = self.create(
                endpoint + "/accept",
                {"evidence": "Customer email approved"},
                version=2,
                HTTP_IDEMPOTENCY_KEY=payment_key,
            )
        self.call("post", endpoint + "/accept", {"evidence": "retry"}, 409, 2)
        self.assertEqual(Shipment.objects.get().customer_name, "North Star")
        self.assertEqual(Charge.objects.get(direction="AP").amount, Decimal("4800.02"))
        self.assertEqual(Charge.objects.get(direction="AR").amount, Decimal("5780.04"))
        self.assertEqual(Audit.objects.filter(action="conversion", target=job["id"]).count(), 1)

    def test_isolation_stale_and_invalid_rates(self):
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "customers")["count"], 0)
        self.call("post", "quotes", self.data, 400)
        self.call("get", f"rates/{self.rate['id']}", status=404)
        self.use(self.owner, self.workspace)
        self.call("post", "quotes", dict(self.data, buy="199.99"), 400)
        self.call("post", "quotes", dict(self.data, destination="CNSHA"), 400)
        self.call("post", "quotes", dict(self.data, quantity=-1), 400)
        self.call("post", "quotes", dict(self.data, valid_until="2020-01-01"), 400)
        self.call("post", "customers", {"name": "north star"}, 409)
        self.assertEqual(self.call("get", "customers")["count"], 1)

    def test_loss_requires_approval_note(self):
        q = self.create("quotes", dict(self.data, sell="100"))
        url = f"quotes/{q['id']}/review"
        self.call("post", url, {"decision": "approved"}, 400, 1)
        self.call("post", url, {"decision": "rejected", "note": "please reprice"}, 200, 1)
        correction = self.call("patch", f"quotes/{q['id']}", {"sell": "2500"}, version=2)
        self.assertEqual(correction["state"], "draft")

    def test_multi_currency_extras_and_per_job_costs(self):
        handling = {
            "item": "Handling",
            "party": "Terminal",
            "currency": "CNY",
            "basis": "unit",
            "buy": "23.10",
            "sell": "31.25",
        }
        files = {
            "item": "Documentation",
            "currency": "CNY",
            "basis": "job",
            "buy": "0",
            "sell": "100",
        }
        inspection = {
            "item": "Internal QA",
            "currency": "EUR",
            "basis": "job",
            "party": "Inspector",
            "buy": "85.30",
            "sell": "0",
        }
        for invalid in [
            {**handling, "buy": "-1"},
            {**handling, "sell": "123.455"},
            {**files, "sell": 0},
            {**inspection, "party": ""},
            {**files, "basis": "whatever"},
        ]:
            self.call("post", "quotes", dict(self.data, surcharges=[invalid]), 400)
        quote = self.create("quotes", dict(self.data, surcharges=[handling, files, inspection]))
        self.assertEqual(
            quote["totals"],
            {
                "USD": {"buy": "4800.02", "sell": "5780.04", "margin": "980.02"},
                "CNY": {"buy": "46.20", "sell": "162.50", "margin": "116.30"},
                "EUR": {"buy": "85.30", "sell": "0.00", "margin": "-85.30"},
            },
        )
        self.assertCountEqual(
            [
                (
                    line["item"],
                    line["currency"],
                    Decimal(line["units"]),
                    Decimal(line["buy"]),
                    Decimal(line["sell"]),
                )
                for line in quote["breakdown"]
            ],
            [
                ("Ocean freight", "USD", 2, Decimal("4800.02"), Decimal("5780.04")),
                ("Handling", "CNY", 2, Decimal("46.20"), Decimal("62.50")),
                ("Documentation", "CNY", 1, 0, 100),
                ("Internal QA", "EUR", 1, Decimal("85.30"), 0),
            ],
        )
        endpoint = f"quotes/{quote['id']}"
        self.use(self.member("manager"), self.workspace)
        self.call("post", endpoint + "/review", {"decision": "approved"}, 400, 1)
        self.assertEqual(self.call("get", endpoint)["state"], "draft")
        self.assertFalse(Charge.objects.exists())
        approved = self.call(
            "post", endpoint + "/review", {"decision": "approved", "note": "Absorb QA cost"}, 200, 1
        )
        self.assertEqual(approved["state"], "approved")
        version = self.call("get", endpoint)
        issued = self.call(
            "post",
            endpoint + "/issue",
            dict(
                recipient="Purchasing",
                channel="email",
                evidence="Buyer acknowledged version two",
                event_on=str(self.today),
                follow_on=str(self.today + timedelta(days=1)),
                digest=version["exchange"]["digest"],
            ),
            version=approved["version"],
        )
        document = self.client.get("/api/" + endpoint + "/released_copy/")
        self.assertEqual(document.status_code, 200)
        release = json.loads(document.content)
        self.assertEqual(release["totals"], {"USD": "5780.04", "CNY": "162.50"})
        self.assertCountEqual(
            [
                (
                    line["item"],
                    line["currency"],
                    line["basis"],
                    Decimal(line["units"]),
                    Decimal(line["price"]),
                    Decimal(line["total"]),
                )
                for line in release["lines"]
            ],
            [
                ("Ocean freight", "USD", "unit", 2, Decimal("2890.02"), Decimal("5780.04")),
                ("Handling", "CNY", "unit", 2, Decimal("31.25"), Decimal("62.50")),
                ("Documentation", "CNY", "job", 1, 100, 100),
            ],
        )
        for token in (
            "Internal QA",
            "Terminal",
            "Inspector",
            "Absorb QA cost",
            "buy",
            "margin",
            "party",
            "85.30",
            "23.10",
            "2400.01",
            "EUR",
        ):
            self.assertNotIn(token, str(release))
        job = self.create(
            endpoint + "/accept", {"evidence": "Client PO"}, version=issued["version"]
        )
        self.assertCountEqual(
            Charge.objects.values_list(
                "shipment_id", "state", "currency", "item", "direction", "party", "amount"
            ),
            [
                (job["id"], "estimated", code, item, side, party, Decimal(amount))
                for code, item, side, party, amount in [
                    ("USD", "Ocean freight", "AR", "North Star", "5780.04"),
                    ("USD", "Ocean freight", "AP", "On Ocean", "4800.02"),
                    ("CNY", "Handling", "AP", "Terminal", "46.20"),
                    ("CNY", "Handling", "AR", "North Star", "62.50"),
                    ("CNY", "Documentation", "AR", "North Star", "100"),
                    ("EUR", "Internal QA", "AP", "Inspector", "85.30"),
                ]
            ],
        )
        result = self.call("get", f"shipments/{job['id']}")
        self.assertEqual(result["quantity"], 2)
        for code, amount in [("USD", "980.02"), ("CNY", "116.30"), ("EUR", "-85.30")]:
            self.assertEqual(result["totals"][code]["margin"], amount)
