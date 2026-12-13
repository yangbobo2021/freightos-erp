# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.carriage.models import CarrierOrder, CarrierPrice
from ops.models import Charge, Role, Task

from .test_carriage import SLUG, CarriageCase


class CarrierCostCase(CarriageCase):
    def setUp(self):
        super().setUp()
        self.other = self.member(Role.FINANCE)
        self.pricer = self.member(Role.PRICING)
        self.clerk = self.member(Role.DISPATCH)
        self.today = timezone.localdate()

    def quote(self, carrier="Arrow", amount="27.20", eta=14, **extra):
        return dict(
            dict(
                quote="Offer " + carrier,
                service="Express",
                carrier=carrier,
                amount=amount,
                currency="USD",
                eta=self.at(eta),
                expires=str(self.today + timedelta(days=7)),
            ),
            **extra,
        )

    def choose(self, r, *quotes, code=200, **opts):
        d = dict(quotes=quotes or [self.quote()], **opts)
        resp = self.act(r, "compare", d, code)
        if code == 200:
            return resp["preview"]["options"]

    def propose_cost(self, r, choice=None, code=200):
        choice = choice or self.choose(r)[0]
        return self.act(
            r, "propose-cost", dict(choice["values"], rationale="Confidential agreement"), code
        )

    def decision(self, r, code=200, decision="approve"):
        return self.act(
            r, "review-cost", dict(decision=decision, decision_note="Authority note"), code
        )

    def verify(self, r):
        self.propose_cost(r)
        self.use(self.other, self.workspace)
        self.decision(r)
        self.use(self.owner, self.workspace)

    def options(self, r):
        return self.act(r, "check-cost")["preview"]["options"]

    def post(self, r, choice=None, code=200, **kw):
        choice = choice or self.options(r)[0]
        return self.act(r, "post-cost", dict(choice["values"], basis="Agreed line"), code, **kw)

    def unlink(self, r, code=200):
        return self.act(r, "unlink-cost", dict(explanation="Reconcile instead"), code)

    def payable(self, **kw):
        return self.create(
            "charges",
            dict(
                dict(
                    shipment=self.j,
                    direction="AP",
                    currency="USD",
                    amount="27.20",
                    party="Arrow",
                    item="Express",
                ),
                **kw,
            ),
        )

    def step(self, b, action, **d):
        return self.call("post", f"bills/{b['id']}/{action}", d, 200, b["version"])


class CarrierCosts(CarrierCostCase):
    def test_deadline_and_multi_currency_ranking_keep_review_separate_from_handover(self):
        self.job()
        r = self.add(SLUG, self.data())
        a = self.quote()
        b = self.quote("Leaf", "2500", 13, currency="JPY")
        c = self.quote("Garden", "2.00", 16)
        self.choose(r, a, b, c, code=400)
        sheet = self.add(
            "exchange-rates",
            dict(
                series="OFFER",
                edition="1",
                kind="planning",
                base="USD",
                source="Approved budget",
                start=str(self.day),
                end=str(self.today + timedelta(days=10)),
                evidence="Rates",
                rows=[dict(currency="JPY", rate="100")],
            ),
        )
        self.use(self.member(Role.MANAGER), self.workspace)
        self.act(sheet, "review", dict(decision="accept", evidence="Correct"))
        self.use(self.pricer, self.workspace)
        self.choose(r, a, dict(b, amount="1.11"), sheet=sheet["id"], code=400)
        self.choose(r, dict(a, expires=str(self.day)), code=400)
        ranked = self.choose(r, a, b, c, sheet=sheet["id"])
        self.assertIn("Leaf", ranked[0]["title"][0])
        self.assertIn("Garden", ranked[-1]["title"][0])
        self.assertIn("No completed orders", str(ranked[0]))
        self.propose_cost(r, ranked[0])
        self.assertEqual(self.extra(r)["price"]["offer"]["value"], "25.00")
        self.use(self.clerk, self.workspace)
        self.move(r, "send", 2, 400, person="Clerk")
        self.choose(r, a, code=403)
        self.assertNotIn("price", self.extra(r))
        self.assertNotIn("Confidential", str(self.view(r)))
        self.assertNotIn("2500", str(self.view(r)["content"]["prints"]))
        self.use(self.other, self.workspace)
        self.decision(r)
        self.assertEqual(CarrierOrder.objects.get().carrier, "Leaf")
        self.use(self.clerk, self.workspace)
        self.move(r, "send", 2, person="Rep")
        self.move(r, "accept", 3, tracking="Fee")
        self.act(r, "check-cost", code=403)
        self.use(self.other, self.workspace)
        self.post(r)
        c = Charge.objects.get()
        self.assertEqual((c.party, c.currency, c.amount), ("Leaf", "JPY", 2500))
        self.assertEqual(self.report(sheet=sheet["id"], currency="USD")["approved"], "25.00")
        self.assertEqual(self.report(currency="JPY")["approved"], "2500")
        self.assertFalse(Task.objects.filter(source="carrier-price", completed_at=None).exists())
        self.unlink(r)
        self.assertEqual(Charge.objects.get().state, "void")
        self.assertEqual(CarrierOrder.objects.get().carrier, "Leaf")

    def report(self, **options):
        result = self.call("get", "performance", dict(report="carriercost", **options))
        self.assertEqual(result["current"]["count"], 1)
        return {k: row["value"] for k, row in result["current"]["measures"].items()}

    def test_matched_estimate_bill_variance_and_supplier_reversal_keep_both_amounts(self):
        self.job()
        r = self.setup_order()
        c = self.payable()
        self.verify(r)
        choices = self.options(r)
        self.assertEqual(len(choices), 1)
        self.assertIn(c["number"], str(choices))
        self.post(r)
        self.assertEqual(Charge.objects.count(), 1)
        before = self.report(currency="USD")
        self.assertEqual(before["waiting"], "27.20")
        self.assertIsNone(before["actual"])
        self.assertIsNone(before["delta"])
        self.assertEqual(
            self.call("get", "charges/" + str(c["id"]))["carrier_order"]["link"], r["link"]
        )
        self.call("post", f"charges/{c['id']}/void", dict(reason="Direct"), 400, c["version"])
        line = dict(
            charge=c["id"], version=c["version"], amount="28.05", reason="Weight correction"
        )
        b = self.create(
            "bills",
            dict(
                issue_on=str(self.today),
                due_on=str(self.today),
                lines=[line],
                reference="SUP-1",
                evidence="Invoice",
                submit=True,
            ),
        )
        self.unlink(r, 400)
        self.use(self.other, self.workspace)
        b = self.step(b, "approve")
        self.assertEqual(b["variance"], "0.85")
        self.assertEqual(self.extra(r)["price"]["booked"]["amount"], "27.20")
        self.assertIn("USD 28.05", str(self.view(r)))
        billed = self.report(q="SUP-1", group="service")
        self.assertEqual(
            (billed["actual"], billed["delta"], billed["outstanding"]), ("28.05", "0.85", "28.05")
        )
        self.use(self.clerk, self.workspace)
        self.call("get", "performance", dict(report="carriercost"), 400)
        view = self.call("get", "performance", dict(report="carriage", f_mode="parcel"))
        self.assertNotIn("SUP-1", str(view))
        self.assertNotIn("28.05", str(view))
        self.use(self.other, self.workspace)
        self.unlink(r, 400)
        credit = self.step(
            b,
            "credit",
            issued_on=str(self.today),
            kind="reverse",
            reference="OVER",
            reason="Withdraw invoice",
            evidence="Supplier notice",
        )
        self.use(self.owner, self.workspace)
        self.step(credit, "decide", decision="approve", reason="Reviewed")
        self.assertEqual(Charge.objects.get().state, "void")
        reversed_report = self.report(group="customer")
        self.assertEqual(reversed_report["void"], "1")
        self.assertEqual(reversed_report["linked"], "27.20")
        self.assertIsNone(reversed_report["delta"])
        self.assertIsNone(reversed_report["actual"])
        self.unlink(r)
        self.assertIn(c["number"], str(self.view(r)))
        self.assertEqual(CarrierPrice.objects.get().state, "withdrawn")

    def test_recheck_signed_price_and_matching_choices_when_source_changes(self):
        self.job()
        r = self.setup_order()
        self.choose(r, self.quote("Unknown"), code=400)
        picked = self.choose(r)[0]
        self.use(self.other, self.workspace)
        self.propose_cost(r, picked, 400)
        self.use(self.owner, self.workspace)
        self.call("patch", self.path, dict(reference="New"), 200, self.current()["version"])
        self.propose_cost(r, picked, 409)
        self.propose_cost(r)
        self.decision(r, 403)
        self.use(self.other, self.workspace)
        self.decision(r)
        proposal = self.options(r)[0]
        self.payable()
        self.post(r, proposal, 409)
        key = dict(version=self.view(r)["version"], HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        matched = self.options(r)[0]
        self.assertEqual(self.post(r, matched, **key), self.post(r, matched, **key))
        self.assertEqual(Charge.objects.count(), 1)
        self.move(r, "void", 4, 403)
        self.unlink(r)
        self.assertEqual(Charge.objects.get().state, "estimated")

    def test_observed_results_rank_carriers_and_rejected_offers_never_change_instructions(self):
        for name, end in (("On Time", 9), ("Late", 19)):
            self.job()
            past = self.setup_order("Collection", carrier=name)
            self.pickup(past)
            self.pod(past, end)
        self.job()
        r = self.add(SLUG, self.data("Collection"))
        quotes = [self.quote("Late", "25"), self.quote("On Time", "35")]
        cheap = self.choose(r, *quotes)
        self.assertIn("Late", cheap[0]["title"][1])
        best = self.choose(r, *quotes, objective="reliability")
        self.assertIn("On Time", best[0]["title"][1])
        self.propose_cost(r, best[0])
        self.assertEqual(self.extra(r)["price"]["offer"]["observed"]["n"], 1)
        self.assertEqual(
            [q["observed"]["predicted"] for q in self.extra(r)["price"]["comparison"]["rows"]],
            ["60.0", "40.0"],
        )
        self.use(self.other, self.workspace)
        self.decision(r, decision="reject")
        self.assertEqual(CarrierOrder.objects.get(pk=r["id"]).carrier, "Arrow")
        self.assertFalse(Charge.objects.exists())

    def test_other_vendor_and_currency_remain_visible_before_creating_additional_cost(self):
        self.job()
        r = self.setup_order()
        self.verify(r)
        old = self.payable(currency="EUR", party="Old provider")
        choice = self.options(r)[0]
        self.assertIn(old["number"], str(choice))
        self.assertEqual(choice["target"], "separate-cost")
        self.post(r, choice, 400)
        data = dict(choice["values"], basis="Different scope")
        self.act(r, "separate-cost", data, 400)
        self.act(r, "separate-cost", dict(data, checked=True))
        self.assertEqual(Charge.objects.count(), 2)
        self.unlink(r)
        self.assertEqual(Charge.objects.exclude(state="void").get().pk, old["id"])
