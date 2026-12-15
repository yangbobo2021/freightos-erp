# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Automatic shares must be bookable in the currency of the source."""

from decimal import Decimal

from ops.billing.models import AccountEntry, BillLine, FreightBill
from ops.models import Charge
from ops.payables.models import SupplierLink

from .test_sharedcost import CostCase


class SmallAllocations(CostCase):
    def test_no_house_may_receive_a_subunit_gross_amount(self):
        self.group()
        self.prepare(code="JPY", price="1", tax="0", ref="FLOOR-A", estimates=("4", "6"))
        denied = self.ask(400, basis="equal")
        self.assertIn("最小货币单位", str(denied))
        self.assertFalse(FreightBill.objects.exists())
        self.assertFalse(SupplierLink.objects.exists())
        self.assertFalse(AccountEntry.objects.exists())
        expected = [
            (j["id"], fee["charge"]) for j, fee in zip(self.jobs, self.targets, strict=True)
        ]
        self.assertCountEqual(
            Charge.objects.values_list("shipment_id", "id", "state", "amount"),
            [
                (*key, "estimated", Decimal(amount))
                for key, amount in zip(expected, ("4", "6"), strict=True)
            ],
        )
        text = self.source(ref="FLOOR-B", job=self.main, item="Handling", total="2").replace(
            "USD", "JPY"
        )
        self.packet = self.create("payables", dict(text=text))
        self.proposal = self.match(self.packet)
        self.scope = self.read()
        allowed = self.ask(basis="equal")
        self.assertCountEqual(
            [
                (v["shipment"], v["charge"], v["amount"], v["tax"], v["net"])
                for v in allowed["parts"]
            ],
            [(*key, "1", "0", "1") for key in expected],
        )
        self.assertFalse(FreightBill.objects.exists())
        request = self.send(self.decision(basis="equal"))
        self.assertEqual(request["state"], "review")
        self.assertFalse(AccountEntry.objects.exists())
        posted = self.approve(request)
        self.assertEqual((posted["currency"], posted["amount"], posted["tax"]), ("JPY", "2", "0"))
        self.assertEqual(FreightBill.objects.count(), 1)
        self.assertTrue(
            SupplierLink.objects.filter(source_id=self.packet["id"], bill_id=posted["id"]).exists()
        )
        self.assertCountEqual(
            BillLine.objects.filter(reserved=True, bill_id=posted["id"]).values_list(
                "charge__shipment_id", "charge_id", "amount", "tax"
            ),
            [(*key, 1, 0) for key in expected],
        )
        self.assertCountEqual(
            AccountEntry.objects.values_list(
                "charge__shipment_id", "charge_id", "event", "delta", "tax_delta"
            ),
            [(*key, "invoice", 1, 0) for key in expected],
        )
