# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ops.models import Audit, Charge, Milestone, Stage, Task

from .base import BusinessCase


class OperationsTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.day = str(timezone.localdate())
        self.customer = self.create("customers", {"name": "A&B"})
        self.lane = {"origin": "CNSHA", "destination": "DEHAM"}
        self.consol_data = dict(
            self.lane, carrier="Q", vessel="Wave", voyage="001", etd=self.day, eta=self.day
        )
        self.consol = self.create("consols", self.consol_data)
        self.job_data = dict(self.lane, quantity=1, equipment="40HQ", customer=self.customer["id"])
        self.job = self.create("shipments", self.job_data)
        self.url = f"shipments/{self.job['id']}"
        self.fee = {
            "shipment": self.job["id"],
            "direction": "AR",
            "currency": "USD",
            "amount": "20.12",
            "party": "A&B",
            "item": "Documentation",
        }

    def advance(self, stage, status=200):
        v = self.call("get", self.url)["version"]
        return self.call(
            "post",
            self.url + "/advance",
            {"stage": stage, "evidence": "REF-1", "occurred_on": self.day},
            status,
            v,
        )

    def test_booking_to_closure(self):
        self.create(
            "rules", {"stage": "booked", "title": "Request booking confirmation", "offset_days": -1}
        )
        self.advance("loaded", 400)
        self.advance("booked", 400)
        wrong = self.create("consols", dict(self.consol_data, destination="NLRTM"))
        self.call("patch", self.url, {"consol": wrong["id"]}, 400, 1)
        self.call("patch", self.url, {"consol": self.consol["id"], "booking": "B123"}, 200, 1)
        self.advance("booked")
        self.assertEqual(Task.objects.get().shipment_id, self.job["id"])
        self.advance("loaded", 400)
        box = self.create("containers", {"shipment": self.job["id"], "code": "ABCU1234567"})
        self.call("post", "containers", {"shipment": self.job["id"], "code": "ABCU1234568"}, 400)
        self.call(
            "patch", self.url, {"packages": 12, "weight": "1100.1", "goods": "Chairs"}, 200, 3
        )
        self.advance("loaded")
        self.advance("cleared")
        self.advance("departed", 400)
        self.call("patch", self.url, {"hbl": "H123"}, 200, 6)
        self.call("patch", f"consols/{self.consol['id']}", {"mbl": "M123"}, 200, 1)
        self.advance("departed")
        self.advance("arrived")
        self.advance("delivered")
        self.advance("closed", 400)
        self.call("post", f"containers/{box['id']}/release", {"reason": "EIR-31"}, 200, 1)
        self.advance("closed", 400)
        self.call(
            "post", f"tasks/{Task.objects.get().pk}/complete", {"resolution": "Got it"}, 200, 1
        )
        charge = self.create("charges", self.fee)
        self.advance("closed", 400)
        url = f"charges/{charge['id']}"
        self.call("post", url + "/invoice", {"invoice": "A123", "due_on": self.day}, 200, 1)
        self.call(
            "post",
            url + "/pay",
            {"reference": "Bank A", "paid_on": self.day, "amount": "20.12"},
            200,
            2,
        )
        result = self.advance("closed")
        self.assertEqual(result["totals"]["USD"]["margin"], "20.12")
        self.assertEqual(Milestone.objects.count(), 7)
        self.call("post", "charges", self.fee, 400)
        self.call("patch", self.url, {"notes": "edit past closure"}, 400, result["version"])
        self.assertEqual(Audit.objects.filter(action="advance").count(), 7)

    def test_partial_settlement_reversal_and_separate_currencies(self):
        fee = self.create("charges", self.fee)
        self.create("charges", dict(self.fee, direction="AP", amount="100", currency="CNY"))
        url = f"charges/{fee['id']}"
        self.call("post", url + "/invoice", {"invoice": "INV-3", "due_on": self.day}, 200, 1)
        data = {"amount": "10.01", "reference": "TX-1", "paid_on": self.day}
        result = self.call("post", url + "/pay", data, 200, 2)
        self.assertEqual(result["outstanding"], "10.11")
        self.call("post", url + "/void", {"reason": "duplicate"}, 400, 3)
        self.call("post", url + "/pay", dict(data, amount="10.12"), 400, 3)
        self.call("post", url + "/pay", data, 409, 3)
        self.call("post", url + "/pay", dict(data, amount="10.11", reference="TX-2"), 200, 3)
        reversed_fee = self.call(
            "post",
            url + "/reverse",
            {"reason": "Bank returned", "payment": result["payments"][0]["id"]},
            200,
            4,
        )
        self.assertEqual(reversed_fee["outstanding"], "10.01")
        totals = self.call("get", self.url)["totals"]
        self.assertEqual(totals["CNY"]["margin"], "-100.00")
        self.assertEqual(totals["USD"]["paid_ar"], "10.11")
        self.use(self.member("ops"), self.workspace)
        self.call("post", "charges", self.fee, 403)
        self.call("post", url + "/pay", data, 403, 5)
        self.advance("cancelled", 403)

    def test_cancellation_and_data_boundaries(self):
        self.create("charges", self.fee)
        self.create(
            "tasks", {"shipment": self.job["id"], "title": "Record cargo", "due_on": self.day}
        )
        self.advance(Stage.CANCELLED)
        self.assertEqual(Charge.objects.get().state, "void")
        self.assertTrue(Task.objects.get().completed_at)
        self.use(self.owner, self.remote)
        self.call("get", self.url, status=404)
        self.call("post", "charges", self.fee, 400)
