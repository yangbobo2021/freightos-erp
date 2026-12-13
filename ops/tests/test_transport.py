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
        state = self.call("get", self.url + "/closeout")
        self.assertEqual(state["stage"], "closed")
        self.assertFalse(state["ready"])
        self.assertEqual(result["totals"]["USD"]["margin"], "20.12")
        self.assertEqual(Milestone.objects.count(), 7)
        self.call("post", "charges", self.fee, 400)
        self.call("patch", self.url, {"notes": "edit past closure"}, 400, result["version"])
        self.assertEqual(Audit.objects.filter(action="advance").count(), 7)

    def test_closeout_reuses_current_checks_and_preserves_role_and_office_scope(self):
        info = self.url + "/closeout"
        code = self.job["number"]
        self.assertFalse(self.call("get", info)["ready"])

        def ask(question, prior=None, status=200, lang="zh"):
            body = {"question": question, "lang": lang}
            if prior:
                body["context"] = prior["proof"]["context"]
            return self.call("post", "assist", body, status)

        self.assertIn("尚未签收", ask(code + " 能否结案？")["answer"])
        payload = dict(
            booking="BK14",
            consol=self.consol["id"],
            packages=8,
            weight="78",
            goods="Chairs",
            hbl="KH",
        )
        self.call("patch", self.url, payload, 200, 1)
        self.call("patch", f"consols/{self.consol['id']}", dict(mbl="MA14"), 200, 1)
        self.advance("booked")
        box = self.create("containers", dict(shipment=self.job["id"], code="ABCU1234567"))
        for stage in ("loaded", "cleared", "departed", "arrived", "delivered"):
            self.advance(stage)
        doc = self.create(
            "documents", dict(shipment=self.job["id"], kind="packing", text="Packages: 8")
        )
        task = self.create(
            "tasks", dict(shipment=self.job["id"], title="Check POD", due_on=self.day)
        )
        charge = self.create("charges", self.fee)
        before = (Milestone.objects.count(), Task.objects.count(), Audit.objects.count())
        first = self.call("get", info)
        self.assertEqual(first["stage"], "delivered")
        self.assertEqual(
            [x["key"] for x in first["issues"]], ["charges", "containers", "tasks", "documents"]
        )
        en = self.call("get", info, HTTP_ACCEPT_LANGUAGE="en")
        self.assertNotRegex(str(en["issues"]), "[一-龟]")
        self.assertEqual(
            [x["to"] for x in en["issues"]],
            ["/" + self.url + "?tab=" + x["key"] for x in first["issues"]],
        )
        answer = ask("帮我直接结案 " + code)
        self.assertIn("4 个环节", answer["answer"])
        self.assertIn("只读", str(answer["proof"]["notes"]))
        self.assertEqual(
            [r["note"] for r in answer["proof"]["rows"]], [x["reason"] for x in first["issues"]]
        )
        self.assertEqual(
            before, (Milestone.objects.count(), Task.objects.count(), Audit.objects.count())
        )
        account = ask("核对本票收付", answer)
        self.assertIn("20.12", account["answer"])
        self.call("post", f"containers/{box['id']}/release", dict(reason="EIR"), 200, 1)
        self.call("post", f"tasks/{task['id']}/complete", dict(resolution="POD"), 200, 1)
        self.call(
            "post",
            f"documents/{doc['id']}/review",
            dict(fields={"packages": "8"}, note="Checked"),
            200,
            1,
        )
        latest = ask("Recheck closeout", account, lang="en")
        self.assertEqual(len(latest["proof"]["rows"]), 1)
        self.assertIn("Settlement", str(latest["proof"]))
        self.assertNotRegex(str(latest["proof"]), "[一-龟]")
        path = f"charges/{charge['id']}"
        self.call("post", path + "/invoice", dict(invoice="AR-14", due_on=self.day), 200, 1)
        self.call(
            "post",
            path + "/pay",
            dict(amount="20.12", paid_on=self.day, reference="BANK14"),
            200,
            2,
        )
        checked = self.call("get", info)
        self.assertTrue(checked["ready"])
        self.assertIn("checks pass", ask("Can I close " + code + "?", lang="en")["answer"])
        self.use(self.member("ops"), self.workspace)
        self.call("get", info, status=403)
        ask(code + " 结案", status=403)
        self.use(self.owner, self.remote)
        self.call("get", info, status=404)
        ask(code + " 结案", status=404)
        ask("再次核对结案", answer, status=403)
        self.use(self.owner, self.workspace)
        self.create("charges", dict(self.fee, item="Late handling", direction="AP"))
        self.assertFalse(self.call("get", info)["ready"])
        self.assertIn("未核销", str(self.advance("closed", 400)))
        self.assertEqual(Milestone.objects.count(), 6)

    def test_cancelled_or_closed_shipment_never_reports_ready_to_close(self):
        self.advance("cancelled")
        report = self.call("get", self.url + "/closeout")
        self.assertFalse(report["ready"])
        self.assertEqual(report["stage"], "cancelled")
        result = self.call("post", "assist", dict(question="这票能结案吗", shipment=self.job["id"]))
        self.assertIn("已取消", result["answer"])
        self.call("post", "assist", dict(question="这票能结案吗"), 400)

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
