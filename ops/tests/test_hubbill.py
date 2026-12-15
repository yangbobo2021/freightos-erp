# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Gateways bill from the same posting without publishing the allocation working papers."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from ops.billing.models import AccountEntry, BillCredit, BillLine, FreightBill
from ops.hubs.models import HubPosting, ProfitChange
from ops.models import Charge, Customer, Membership, Role

from .test_sharing import SharingCase


class GatewayBills(SharingCase):
    def submit(self):
        job, plan = self.finish()
        t = self.activate()
        src = self.form_data(t, plan)
        return job, self.add("hub-clearing", dict(src, bill_on=self.day))

    def bills(self):
        return list(FreightBill.objects.order_by("pk"))

    def bcall(self, b, command, code=200, **data):
        b.refresh_from_db()
        return self.call("post", f"bills/{b.pk}/{command}", data, code, b.version)

    def adjustment(self, case, **kw):
        targets = [dict(agent=self.a, amount="41.10"), dict(agent=self.b, amount="28")]
        payload = self.act(case, "preview", dict(targets=targets))["preview"]["options"][0][
            "values"
        ]
        data = {**self.operating, **payload, "reference": "ADJ-10", "bill_on": self.day, **kw}
        self.act(case, "adjust", data)

    def test_each_party_has_one_bill_one_charge_and_one_balance_entry(self):
        job, case = self.submit()
        self.assertEqual(self.bills(), [])
        self.verify(case)
        self.assertEqual(Charge.objects.count(), 3)
        self.assertEqual(HubPosting.objects.count(), 3)
        self.assertEqual(BillLine.objects.count(), 3)
        self.assertEqual(AccountEntry.objects.count(), 3)
        self.assertEqual(len(self.bills()), 3)
        expected = [
            ("Vertex fabrics", "AR", "200.01"),
            ("Canyon", "AP", "80.00"),
            ("Kerry", "AP", "46.00"),
        ]
        for b, (name, side, amt) in zip(self.bills(), expected, strict=True):
            self.assertEqual(
                (b.direction, b.party, b.state, b.reference), (side, name, "issued", "CL1")
            )
            self.assertEqual(str(b.issue_on), self.day)
            self.assertNotEqual(b.preparer_id, b.reviewer_id)
            c = b.gateway_posting.charge
            self.assertEqual(c.amount, Decimal(amt))
            posting = c.postings.get()
            self.assertEqual(posting.delta, Decimal(amt))
            self.assertFalse(posting.inferred)
            self.assertEqual(posting.effective_on, b.issue_on)
            self.assertEqual(b.lines.get().charge_id, c.pk)
            data = self.call("get", f"bills/{b.pk}")
            self.assertEqual(data["balance"], amt)
            self.assertNotIn(self.operating["evidence"], str(data))
            self.assertEqual(data["lines"][0]["shipment"]["reference"], "")
            self.assertEqual(data["lines"][0]["shipment"]["house"], "")
            self.assertEqual(data["lines"][0]["shipment"]["master"], "")
            self.assertEqual(data["gateway"]["number"], case["number"])
            self.assertEqual(data["gateway"]["link"], case["link"])
            self.assertIn(f"/bills/{b.pk}", str(self.view(case)))
            self.assertEqual(self.call("get", f"charges/{c.pk}")["origin"]["number"], b.number)
            self.assertEqual(b.projection.compared["jobs"][0]["after"], "74.01")
            self.assertFalse(b.projection.confirmed)
        self.assertEqual(job["id"], c.shipment_id)
        self.use(self.member(Role.SALES), self.workspace)
        summary = self.call("get", f"bills/{b.pk}")["gateway"]
        self.assertEqual(summary, dict(adjustment=False))
        self.call("get", case["link"][1:], status=403)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", case["link"][1:], status=403)
        self.call("get", f"bills/{b.pk}", status=403)

    def test_delta_batch_rejected_withdrawn_and_approved_without_partial_credit(self):
        _, case = self.submit()
        self.verify(case)
        self.adjustment(case)
        self.verify(case, "decide")
        delta = self.bills()[3:]
        self.assertEqual(
            [(b.direction, b.party, b.lines.get().amount) for b in delta],
            [("AP", "Canyon", Decimal("1.10")), ("AR", "Kerry", Decimal("4"))],
        )
        self.assertEqual(AccountEntry.objects.count(), 5)
        one = delta[0]
        self.bcall(
            one,
            "credit",
            400,
            kind="reverse",
            reference="bypass",
            reason="agent",
            evidence="claim",
            issued_on=self.day,
        )
        for option in ("reject", "withdraw", "approve"):
            self.act(case, "reverse", dict(evidence="Reverse one allocation"))
            self.assertEqual(FreightBill.objects.filter(state="adjusting").count(), 2)
            self.assertEqual(BillCredit.objects.filter(state="pending").count(), 2)
            self.assertIn("Reverse one allocation", str(self.view(case)))
            found = self.call("get", "work/hub-clearing", dict(q=one.number))
            self.assertIn("冲销待复核", str(found))
            self.bcall(one, "decide", 400, decision="withdraw", reason="Just this one")
            self.act(case, "resolve", self.review, 403)
            self.act(case, "preview", {}, 400)
            if option != "withdraw":
                self.use(self.manager, self.workspace)
            self.act(case, "resolve", dict(decision=option, evidence="Verified"))
            self.use(self.owner, self.workspace)
            if option != "approve":
                self.assertEqual(FreightBill.objects.filter(state="issued").count(), 5)
                self.assertEqual(AccountEntry.objects.count(), 5)
        self.assertEqual(AccountEntry.objects.filter(event="credit").count(), 2)
        self.assertEqual(self.extra(case)["current"]["retained"], "74.01")
        self.assertEqual(FreightBill.objects.filter(state="void").count(), 2)
        self.act(case, "void", dict(evidence="Entire order"))
        self.verify(case, "resolve")
        self.assertEqual(self.extra(case)["state"], "void")
        self.assertEqual(Charge.objects.filter(state="void").count(), 5)
        self.assertEqual(FreightBill.objects.filter(state="void").count(), 5)
        self.assertEqual(AccountEntry.objects.count(), 10)
        self.assertEqual(sum(e.delta for e in AccountEntry.objects.all()), 0)

    def test_shared_reference_and_changed_headers_are_checked_before_posting(self):
        _, case = self.submit()
        Customer.objects.filter(pk=self.b).update(address="New office")
        self.verify(case, code=409)
        self.assertFalse(Charge.objects.exists())
        Customer.objects.filter(pk=self.b).update(address="")
        job = self.extra(case)
        self.assertEqual(job["state"], "review")
        clash = self.create(
            "charges",
            dict(
                shipment=job["billing"]["shipment"]["id"],
                party="Kerry",
                item="Existing",
                direction="AP",
                amount="23",
                currency="USD",
            ),
        )
        self.call(
            "post",
            f"charges/{clash['id']}/invoice",
            dict(invoice="cl1", due_on=self.day),
            version=clash["version"],
        )
        self.verify(case, code=409)
        self.assertEqual(Charge.objects.count(), 1)
        self.assertEqual(AccountEntry.objects.count(), 1)
        self.assertEqual(self.bills(), [])

    def test_dispute_restricts_only_its_own_party_and_cash_blocks_the_whole_reversal(self):
        _, case = self.submit()
        self.verify(case)
        _, second, third = self.bills()
        owner = Membership.objects.get(workspace=self.workspace, user=self.manager)
        evidence = dict(channel="email", party="Kerry", occurred_on=self.day, evidence="Case K")
        self.bcall(
            third,
            "contact",
            event="disputed",
            reason="Receipt",
            owner=owner.pk,
            due_on=self.day,
            **evidence,
        )
        for b, code in ((third, 400), (second, 200)):
            c = b.gateway_posting.charge
            self.call(
                "post",
                f"charges/{c.pk}/pay",
                dict(amount="13.77", paid_on=self.day, reference="Test"),
                code,
                c.version,
            )
        self.assertEqual(self.call("get", f"bills/{second.pk}")["balance"], "66.23")
        self.assertEqual(self.call("get", f"bills/{third.pk}")["balance"], "46.00")
        self.bcall(third, "contact", event="resolved", reason="Receipt found", **evidence)
        self.act(case, "void", dict(evidence="All"), 400)
        self.assertEqual(FreightBill.objects.filter(state="issued").count(), 3)
        self.assertEqual(BillCredit.objects.count(), 0)
        self.assertEqual(AccountEntry.objects.count(), 4)

    def test_borrowed_customer_charge_is_never_reissued_or_reversed(self):
        job, plan = self.finish()
        old = self.create(
            "charges",
            dict(
                shipment=job["id"],
                currency="USD",
                direction="AR",
                amount="200.01",
                item="Existing revenue",
                party=self.customer["name"],
            ),
        )
        self.call(
            "post",
            f"charges/{old['id']}/invoice",
            dict(invoice="AR1", due_on=self.day),
            version=old["version"],
        )
        t = self.activate()
        src = self.form_data(t, plan, income=old["id"])
        self.add("hub-clearing", dict(src, bill_on=str(timezone.localdate())), 400)
        case = self.add("hub-clearing", dict(src, bill_on=self.day))
        self.verify(case)
        self.assertEqual([b.direction for b in self.bills()], ["AP", "AP"])
        self.act(case, "void", dict(evidence="Full allocation error"))
        self.verify(case, "resolve")
        self.assertEqual(Charge.objects.get(pk=old["id"]).state, "invoiced")
        self.assertEqual(sum(e.delta for e in AccountEntry.objects.all()), Decimal("200.01"))

    def test_review_windows_block_closure_and_frozen_period_blocks_new_adjustment(self):
        def journal(end):
            return self.call("get", "periods/current", dict(through=end))

        def submit():
            current = journal(self.day)
            self.assertEqual(current["blockers"]["count"], len(current["blockers"]["items"]))
            s = current["summary"]
            return dict(
                operation="close", through=s["through"], digest=s["digest"], reason="Month end"
            )

        def attempt(close):
            self.use(self.manager, self.workspace)
            vote = dict(decision="approve", digest=close["digest"], comment="Independent")
            self.call("post", f"periods/{close['id']}/decide", vote, 409, close["version"])
            self.use(self.owner, self.workspace)
            state = journal(self.day)
            self.assertEqual(state["pending"]["id"], close["id"])
            self.assertFalse(state["active"])
            self.call(
                "post",
                f"periods/{close['id']}/decide",
                dict(vote, decision="withdraw"),
                200,
                close["version"],
            )
            self.assertFalse(journal(self.day)["pending"])

        def blocked(case, number):
            blockers = journal(self.day)["blockers"]
            self.assertEqual(blockers["count"], 1)
            (entry,) = blockers["items"]
            self.assertEqual(
                (entry["event"], entry["number"], entry["gateway"], entry["day"], entry["to"]),
                ("gateway", number, case["id"], self.day, case["link"]),
            )
            self.assertEqual(
                journal(str(self.clock.date() - timedelta(days=1)))["blockers"]["count"], 0
            )
            self.call("post", "periods", submit(), 409)
            self.assertFalse(journal(self.day)["pending"])
            self.assertFalse(journal(self.day)["active"])

        first = self.create("periods", submit())
        _, case = self.submit()
        attempt(first)
        blocked(case, case["number"])
        result = self.call("post", "assist", dict(question=f"可以锁账到 {self.day} 吗"))
        self.assertIn("暂不能锁账", result["answer"])
        self.assertIn(case["link"], [x["to"] for x in result["proof"]["rows"]])
        self.assertIn("待核分方账单", str(self.view(case)))
        self.verify(case)
        self.assertEqual(journal(self.day)["blockers"]["count"], 0)
        second = self.create("periods", submit())
        self.adjustment(case)
        change = ProfitChange.objects.get(clearing_id=case["id"], state="review")
        attempt(second)
        blocked(case, change.number)
        self.use(self.manager, self.workspace)
        self.act(case, "decide", dict(decision="reject", evidence="Amounts need verification"))
        self.use(self.owner, self.workspace)
        self.assertEqual(journal(self.day)["blockers"]["count"], 0)
        close = self.create("periods", submit())
        self.adjustment(case, reference="ADJ-11")
        current = ProfitChange.objects.get(clearing_id=case["id"], state="review")
        self.assertNotEqual(current.number, change.number)
        self.assertEqual(
            [i["number"] for i in journal(self.day)["blockers"]["items"]], [current.number]
        )
        self.use(self.manager, self.workspace)
        vote = dict(decision="approve", digest=close["digest"], comment="Independent")
        self.call("post", f"periods/{close['id']}/decide", vote, 409, close["version"])
        self.act(case, "decide", dict(decision="reject", evidence="Amounts need verification"))
        self.call("post", f"periods/{close['id']}/decide", vote, 200, close["version"])
        self.use(self.owner, self.workspace)
        self.assertEqual(journal(self.day)["active"]["id"], close["id"])

        def preserved():
            bills = self.bills()
            self.assertEqual(len(bills), 3)
            rows = []
            for bill, party, side, value in zip(
                bills,
                ("Vertex fabrics", "Canyon", "Kerry"),
                ("AR", "AP", "AP"),
                ("200.01", "80.00", "46.00"),
                strict=True,
            ):
                posting = bill.gateway_posting
                charge = posting.charge
                entry = charge.postings.get()
                self.assertEqual((posting.clearing_id, posting.change_id), (case["id"], None))
                self.assertEqual(
                    (bill.party, bill.direction, bill.reference, bill.state),
                    (party, side, "CL1", "issued"),
                )
                self.assertEqual(
                    (charge.party, charge.direction, charge.amount), (party, side, Decimal(value))
                )
                self.assertEqual(
                    (bill.lines.get().charge_id, entry.event, entry.delta),
                    (charge.pk, "invoice", Decimal(value)),
                )
                rows.append((bill.pk, posting.pk, charge.pk, entry.pk))
            archive = self.call("get", f"periods/{close['id']}")
            self.assertEqual(len(archive["results"]), 3)
            return (
                rows,
                list(AccountEntry.objects.order_by("pk").values()),
                archive["summary"],
                archive["results"],
            )

        original = preserved()
        proposal = self.act(case, "preview", {"targets": [dict(agent=self.a, amount="61")]})[
            "preview"
        ]["options"][0]["values"]
        self.act(
            case,
            "adjust",
            {**proposal, **self.operating, "reference": "Late", "bill_on": self.day},
            400,
        )
        self.assertEqual(AccountEntry.objects.count(), 3)
        self.assertEqual(preserved(), original)
