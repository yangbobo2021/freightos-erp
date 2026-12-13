# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from django.utils import timezone
from openpyxl import load_workbook

from ops.models import Charge, Payment, Remittance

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

    def test_large_account_line_filters_export_and_stale_print(self):
        params = dict(party="Client A", currency="USD", direction="AR")
        query = dict(**params, limit=50)
        primary = self.billed(9)
        self.billed(9, party="Client B")
        self.billed(9, currency="JPY", amount="200")
        self.billed(2, direction="AP")
        Charge.objects.bulk_create(
            [
                Charge(
                    workspace=self.workspace,
                    shipment_id=self.job["id"],
                    number=f"X{i:06}",
                    **params,
                    amount=Decimal("1.02"),
                    item="Origin",
                    state="invoiced",
                    invoice=f"=REF{i:05}",
                    due_on=self.today,
                )
                for i in range(3001)
            ]
        )
        first = self.call("get", "aging", query)
        self.assertEqual(first["matched"]["count"], 3002)
        self.assertEqual(first["matched"]["balance"], "3161.14")
        self.assertEqual(first["lines"][0]["id"], primary["charge"])
        last = self.call("get", "aging", dict(query, page=61))
        self.assertEqual([r["number"] for r in last["lines"]], ["X002999", "X003000"])
        self.assertEqual(last["digest"], first["digest"])
        hit = self.call("get", "aging", dict(query, q="REF03000 origin"))
        self.assertEqual(hit["matched"]["balance"], "1.02")
        self.assertEqual(hit["totals"]["USD"]["balance"], "3161.14")
        self.assertEqual(hit["digest"], first["digest"])
        self.assertEqual(self.call("get", "aging", dict(query, view="late"))["matched"]["count"], 1)
        args = dict(query, digest=hit["digest"], q="REF03000", page=61, view="late")
        printable = self.call("get", "aging", dict(args, output="print"))
        self.assertEqual(len(printable["lines"]), 3002)
        self.assertEqual(len({r["id"] for r in printable["lines"]}), 3002)
        file = self.client.get("/api/aging/", dict(args, output="xlsx", lang="en"))
        self.assertEqual(file.status_code, 200)
        book = load_workbook(BytesIO(b"".join(file.streaming_content)), read_only=True)
        self.assertEqual(book["Aging"]["G3"].value, 3161.14)
        rows = list(book["Open items"].rows)
        self.assertEqual(len(rows), 3004)
        self.assertEqual(rows[-1][0].value, "=REF03000")
        self.assertEqual(rows[-1][0].data_type, "s")
        book.close()
        self.call(
            "post",
            f"charges/{primary['charge']}/pay",
            dict(amount="20.14", reference="Received", paid_on=str(self.today)),
            version=2,
        )
        for output in ("print", "xlsx"):
            self.call("get", "aging", dict(args, output=output), 409)
        fresh = self.call("get", "aging", query)
        self.assertNotEqual(fresh["digest"], first["digest"])
        self.assertEqual(fresh["matched"]["balance"], "3141.00")
        self.call("get", "aging", dict(output="xlsx"), 400)
        self.use(self.owner, self.remote)
        self.call("get", "aging", dict(args, output="print"), 409)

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
