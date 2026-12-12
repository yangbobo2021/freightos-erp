# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.models import Payment, Remittance

from .base import BusinessCase


class LedgerTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        customer = self.create("customers", {"name": "Client A"})
        self.job = self.create(
            "shipments",
            {
                "origin": "CNTAO",
                "destination": "DEHAM",
                "equipment": "20GP",
                "quantity": 1,
                "customer": customer["id"],
            },
        )

    def billed(self, age=1, **kwargs):
        spec = {
            "shipment": self.job["id"],
            "direction": "AR",
            "party": "Client A",
            "item": "Security fee",
            "currency": "USD",
            "amount": "100.12",
            **kwargs,
        }
        charge = self.create("charges", spec)
        obj = self.call(
            "post",
            f"charges/{charge['id']}/invoice",
            {"invoice": charge["number"] + "-B", "due_on": str(self.today - timedelta(days=age))},
            200,
            1,
        )
        return {"charge": obj["id"], "version": obj["version"], "amount": "50.11"}

    def test_batch_requires_same_scope_and_total(self):
        first = self.billed()
        second = self.billed()
        other = self.billed(party="Client B")
        euro = self.billed(currency="EUR")
        payable = self.billed(direction="AP")
        payload = {
            "amount": "100.22",
            "items": [first, second],
            "paid_on": str(self.today),
            "reference": "BANK-REF-123",
        }
        for item in (first, other, euro, payable):
            self.call("post", "remittances", dict(payload, items=[first, item]), 400)
        self.call("post", "remittances", dict(payload, amount="101.00"), 400)
        self.call("post", "remittances", dict(payload, items=[first, dict(second, version=1)]), 409)
        self.assertFalse(Remittance.objects.exists())
        self.assertFalse(Payment.objects.exists())
        key = str(uuid4())
        for _ in range(2):
            group = self.create("remittances", payload, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(len(group["allocations"]), 2)
        self.assertEqual(group["effective"], "100.22")
        self.assertEqual(Payment.objects.count(), 2)
        self.call("post", "remittances", payload, 409)
        self.call(
            "post",
            "remittances",
            dict(
                payload,
                amount="20",
                items=[dict(item, version=3, amount="10") for item in (first, second)],
            ),
            409,
        )
        line = group["allocations"][0]
        self.call(
            "post",
            f"charges/{line['charge']}/reverse",
            {"payment": line["id"], "reason": "Correct allocation"},
            200,
            3,
        )
        result = self.call("get", f"remittances/{group['id']}")
        self.assertEqual(result["amount"], "100.22")
        self.assertEqual(result["effective"], "50.11")
        self.use(self.owner, self.remote)
        self.call("get", f"remittances/{group['id']}", status=404)
        self.assertEqual(self.call("get", "aging")["count"], 0)

    def test_due_bands_are_disjoint_and_use_the_open_amount(self):
        for days in [-3, 0, 1, 30, 31, 60, 61, 90, 91]:
            last = self.billed(days)
        self.billed(1, party="Client B")
        self.billed(1, currency="EUR")
        self.billed(1, direction="AP")
        self.call(
            "post",
            f"charges/{last['charge']}/pay",
            {"amount": "20.11", "reference": "REF", "paid_on": str(self.today)},
            200,
            2,
        )
        result = self.call(
            "get", "aging", {"party": "Client A", "direction": "AR", "currency": "USD"}
        )
        self.assertEqual(result["count"], 1)
        self.assertEqual(len(result["lines"]), 9)
        summary = result["totals"]["USD"]
        for band in ("current", "late30", "late60", "late90"):
            self.assertEqual(summary[band], "200.24")
        self.assertEqual(summary["older"], "80.01")
        self.assertEqual(summary["balance"], "880.97")
        self.assertEqual(result["lines"][0]["balance"], "80.01")
        self.assertEqual(self.call("get", "aging")["count"], 3)
        self.assertEqual(self.call("get", "aging", {"direction": "AP"})["count"], 1)
