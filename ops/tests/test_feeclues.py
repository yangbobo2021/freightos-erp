# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.billing.models import FreightBill
from ops.models import Audit, Charge, Shipment, Stage, Task

from .base import BusinessCase
from .test_carriercost import CarrierCostCase
from .test_feecheck import FeeCase
from .test_offers import QuoteTools
from .test_questions import Ask


class QuoteProof(Ask, QuoteTools, BusinessCase):
    def test_signed_air_quote_items_remain_separate_across_currencies_and_compare_to_live_totals(
        self,
    ):
        def line(name, currency, value):
            return dict(item=name, party="", basis="job", currency=currency, buy="0", sell=value)

        q = self.approved(
            surcharges=[
                line("Cartage", "EUR", "57"),
                line("CARTAGE", "EUR", "13"),
                line("Cartage", "JPY", "4400"),
            ]
        )
        job = self.act(self.issue(q), "accept", dict(evidence="Priced work"), 201)
        Shipment.objects.filter(pk=job["id"]).update(stage=Stage.DELIVERED)
        path = f"fee-checks/{job['id']}"
        self.assertFalse(self.call("get", path)["clues"]["differences"])
        for c in Charge.objects.filter(shipment_id=job["id"], item="Cartage"):
            self.call(
                "post",
                f"charges/{c.pk}/void",
                dict(reason="Reconcile invoicing"),
                version=c.version,
            )
        before = (Charge.objects.count(), Task.objects.count(), Audit.objects.count())
        check = self.call("get", path)
        self.assertEqual(check["missing"], [])
        diff = check["clues"]["differences"]
        self.assertEqual(
            {(r["currency"], r["quoted"], r["recorded"]) for r in diff},
            {("EUR", "70.00", "13.00"), ("JPY", "4400", None)},
        )
        self.assertEqual(check["clues"]["quote"]["name"], q["number"])
        for lang, txt in [("zh", "这票漏了哪些费"), ("en", "Check billing gaps")]:
            answer = self.ask(job["number"] + " " + txt, lang=lang)
            self.assertIn("仅有预估" if lang == "zh" else "Estimated only", answer["answer"])
            self.assertIn(q["number"], str(answer["proof"]))
            self.assertIn("EUR 70.00", str(answer["proof"]))
            self.assertIn("JPY 4400", str(answer["proof"]))
        self.assertEqual(
            before, (Charge.objects.count(), Task.objects.count(), Audit.objects.count())
        )
        self.use(self.member("sales"), self.workspace)
        self.ask(job["number"] + " 计费核对", status=403)
        self.use(self.owner, self.remote)
        self.call("get", path, status=404)


class Comparable(FeeCase):
    def source(self, index, item, *, change=None):
        if index >= len(self.jobs):
            self.jobs.append(
                self.create(
                    "shipments",
                    dict(
                        origin="CNSHA",
                        destination="NLRTM",
                        customer=self.customer["id"],
                        reference=f"PO-{index}",
                        equipment="20GP",
                        quantity=1,
                    ),
                )
            )
        self.mark(index, -14)
        a = self.charge(index, item=item)
        repeat = self.charge(index, item=item + " ", amount="13")
        b = self.approve(a, repeat, issue_on=self.date(-17))
        for j, c in enumerate((a, repeat)):
            self.bank(c["charge"], c["amount"], f"TT-{index}-{j}", -12)
        self.mark(index, -9 if change != "old" else -181, Stage.CLOSED)
        if change == "trade":
            Shipment.objects.filter(pk=self.jobs[index]["id"]).update(incoterm="FOB")
        return b

    def history(self):
        return self.read()["clues"]["history"]

    def test_history_requires_independently_posted_comparables_and_never_copies_prices(self):
        rows = [self.source(i, "Cartage" if i < 4 else "Handling") for i in range(1, 5)]
        self.source(5, "Cartage", change="trade")
        self.source(6, "Cartage", change="old")
        self.assertEqual(self.history()["samples"]["AR"], 4)
        self.assertFalse(self.history()["patterns"])
        self.source(7, "CARTAGE")
        history = self.history()
        (pattern,) = history["patterns"]
        self.assertEqual((pattern["matches"], pattern["sample"], pattern["bills"]), (4, 5, 4))
        self.assertEqual(len(pattern["examples"]), 3)
        self.assertNotIn("165.78", str(pattern))
        reply = self.ask(self.jobs[0]["number"] + " 核对计费缺项")
        self.assertIn("4 / 5", str(reply["proof"]))
        self.assertNotIn("165.78", str(reply))
        self.assertIn("没有", self.ask("核对本票收付", reply)["answer"])
        FreightBill.objects.filter(pk=rows[0]["id"]).update(state="held")
        self.assertFalse(self.history()["patterns"])
        FreightBill.objects.filter(pk=rows[0]["id"]).update(state="issued")
        self.assertTrue(self.history()["patterns"])
        self.charge(item=" ＣＡＲＴＡＧＥ ", currency="EUR")
        self.assertFalse(self.history()["patterns"])

    def test_approved_waiver_suppresses_history_while_pending_still_requires_review(self):
        for i in range(1, 6):
            self.source(i, "Freight")
        declaration = self.apply()
        self.assertTrue(self.history()["patterns"])
        self.review(declaration)
        self.assertFalse(self.history()["patterns"])
        reply = self.ask("Check the billing basis", lang="en", shipment=self.job)
        self.assertIn("Fee waived", reply["answer"])
        self.assertIn(declaration["number"], str(reply["proof"]))


class Orders(CarrierCostCase):
    def test_carrier_commitment_points_back_to_cost_source_without_duplicating_a_payable(self):
        self.job()
        r = self.add("carrier-orders", self.data())
        self.verify(r)
        Shipment.objects.filter(pk=self.j).update(stage=Stage.DELIVERED)
        (clue,) = self.call("get", f"fee-checks/{self.j}")["clues"]["orders"]
        self.assertEqual(clue["state"], "approved")
        self.assertEqual(clue["to"], "/work/carrier-orders/" + str(r["id"]))
        self.assertFalse(Charge.objects.exists())
