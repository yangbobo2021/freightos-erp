# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.billing.models import CollectionAction, FundsOrder, ReservedPayment
from ops.models import Brief, Membership, Payment, Role

from . import test_settlement as settlement
from .test_collection import FollowCase


class BillDecisions(FollowCase):
    approved = settlement.Settlement.approved

    def plan(self, b):
        return self.create("briefs", dict(bill=b["id"]))

    def route(self, p, action, code=200, key=None, **kw):
        return self.call(
            "post",
            f"briefs/{p['id']}/{action}",
            kw,
            code,
            p["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def inspect(self, p, view="changes", code=200):
        return self.call("get", f"briefs/{p['id']}/{view}", status=code)

    def open_ar(self, **kw):
        return self.approved(issue_on=self.date(-15), due_on=self.date(-8), **kw)

    def payable_bill(self):
        first = self.charge(direction="AP")
        second = self.charge(1, direction="AP")
        return self.approved(
            [first, dict(second, amount="180", reason="Extra mile")],
            reference="INV-A17",
            evidence="Carrier invoice mailed",
            issue_on=self.date(-10),
            due_on=self.date(-1),
        )

    def execute(self, p, choice="payment", code=200, key=None, **kw):
        return self.route(
            p,
            "execute",
            code,
            key,
            **(
                dict(
                    choice=choice,
                    verified=True,
                    owner=self.staff.pk,
                    next_on=self.date(1),
                    reason="Checked difference and agreed adjustment",
                    evidence="Signed schedule",
                )
                | kw
            ),
        )

    def hold(self, b):
        return self.act(
            b,
            "contact",
            event="disputed",
            owner=self.staff.pk,
            due_on=self.date(1),
            channel="phone",
            party=self.party,
            occurred_on=self.date(),
            reason="Waiting for POD",
            evidence="Called",
        )

    def test_supplier_variance_partial_payment_and_pending_approval_are_separate(self):
        bill = self.payable_bill()
        self.bank(bill["lines"][0]["charge"], "15.78")
        p = self.plan(bill)
        data = p["brief"]
        self.assertEqual(data["bill"]["variance"], "14.22")
        self.assertEqual(data["block"], "variance")
        self.assertEqual([x["amount"] for x in data["allocation"]["items"]], ["150.00", "180.00"])
        self.assertFalse(FundsOrder.objects.exists())
        self.assertEqual(self.inspect(p)["status"], "current")
        self.execute(p, code=400, verified=False)
        token = str(uuid4())
        done = self.execute(p, key=token, amount="5000", items=[])
        self.assertEqual(done, self.execute(p, key=token, amount="5000", items=[]))
        self.assertEqual(FundsOrder.objects.count(), 1)
        self.assertEqual(ReservedPayment.objects.filter(active=True).count(), 2)
        self.assertEqual(Payment.objects.count(), 1)
        o = self.call("get", f"funds/{done['payout']}")
        self.assertEqual((o["state"], o["amount"]), ("review", "330.00"))
        self.post(o, "decide", 403, approve=True, opinion="Not independent")
        self.route(done, "withdraw", 400, reason="Cannot undo")
        check = self.plan(bill)
        self.assertEqual(check["brief"]["block"], "reserved")
        self.assertEqual(check["brief"]["actions"], [])
        self.execute(check, code=400)
        self.assertEqual(
            self.inspect(done, "results")["evidence"]["bill"]["output"]["state"], "review"
        )
        self.record(self.approve(o))
        current = self.inspect(done, "results")["evidence"]["bill"]
        self.assertTrue(current["settled"])
        self.assertEqual(current["balance"], "0.00")
        self.assertEqual(current["original"], "330.00")
        self.assertEqual(self.plan(bill)["brief"]["block"], "settled")

    def test_supplier_reservations_dispute_advance_and_roles_block_repeated_payment(self):
        b = self.payable_bill()
        p = self.plan(b)
        competing = self.plan(b)
        self.execute(p)
        self.execute(competing, code=409)
        self.assertEqual(self.inspect(competing)["status"], "expired")
        current = self.inspect(competing)
        updated = self.route(
            competing, "follow", 201, token=current["token"], reason="Reservation seen"
        )
        self.assertEqual(updated["brief"]["actions"], [])
        self.hold(b)
        self.assertEqual(self.plan(b)["brief"]["block"], "held")
        self.use(self.member(Role.PRICING), self.workspace)
        self.inspect(p, code=404)
        self.call("post", "briefs", dict(bill=b["id"]), 403)
        self.use(self.owner, self.remote)
        self.call("post", "briefs", dict(bill=b["id"]), 404)
        self.inspect(p, code=404)

    def test_matching_advance_requires_an_offset_check(self):
        b = self.payable_bill()
        p = self.plan(b)
        advance = self.record(self.approve(self.advance()))
        self.execute(p, code=409)
        checked = self.plan(b)
        self.assertEqual(checked["brief"]["advances"][0]["id"], advance["id"])
        self.assertEqual(checked["brief"]["block"], "advance")
        self.assertFalse(checked["brief"]["actions"])

    def test_live_promises_recalculate_only_on_real_payments_and_reversals(self):
        b = self.open_ar()
        other = self.open_ar()
        hold = self.open_ar()
        self.hold(hold)
        p = self.plan(b)
        self.assertEqual(p["brief"]["bill"]["balance"], "165.78")
        a = p["brief"]["account"]
        self.assertEqual(
            (a["balance"], a["collectible"], a["held"]), ("497.34", "331.56", "165.78")
        )
        self.assertIn(other["reference"], a["draft"]["en"])
        self.assertNotIn(hold["reference"], a["draft"]["en"])
        self.assertEqual(p["brief"]["actions"][0]["key"], "contact")
        self.execute(p, "contact", 400, channel="phone")
        self.execute(
            p, "promise", 400, channel="phone", contacted=True, promised="350", pay_by=self.date(2)
        )
        self.assertFalse(CollectionAction.objects.exists())
        done = self.execute(
            p, "promise", channel="phone", contacted=True, promised="130", pay_by=self.date(2)
        )
        self.assertTrue(done["collection"])
        self.assertEqual(self.plan(b)["brief"]["actions"][0]["key"], "wait")
        self.assertFalse(Payment.objects.exists())
        self.bank(b["lines"][0]["charge"], "70")
        wire = self.bank(other["lines"][0]["charge"], "60", "WIRE2")
        proof = self.inspect(done, "results")["evidence"]["bill"]
        self.assertEqual(proof["promise"]["state"], "kept")
        self.assertNotEqual(proof["balance"], "0.00")
        self.back(wire)
        latest = self.inspect(done, "results")["evidence"]["bill"]
        self.assertEqual(latest["promise"]["state"], "part")
        self.assertEqual(latest["promise"]["remaining"], "60.00")
        change = self.inspect(done)
        next_plan = self.route(done, "follow", 201, reason="Bank returned", token=change["token"])
        self.assertEqual(next_plan["brief"]["account"]["promise"]["state"], "part")
        self.assertFalse(next_plan["brief"]["account"]["draft"])
        self.assertEqual(CollectionAction.objects.count(), 1)

    def test_named_financial_handoff_and_last_moment_balance_check(self):
        b = self.open_ar()
        p = self.plan(b)
        invalid = Membership.objects.get(user=self.member(Role.SALES))
        for m, code in ((invalid.pk, 400), (self.staff.pk, 200)):
            referred = self.route(
                p,
                "refer",
                code,
                recipient=m,
                purpose="review",
                due_on=self.date(2),
                note="Check proof",
            )
        self.execute(referred, "contact", 409, contacted=True, channel="email")
        self.bank(b["lines"][0]["charge"], "120")
        self.use(self.peer, self.workspace)
        self.execute(referred, "contact", 409, contacted=True, channel="email")
        self.assertFalse(CollectionAction.objects.exists())
        self.route(referred, "release", decision="returned", reason="Bank proof available")
        self.use(self.owner, self.workspace)
        stale = self.call("get", f"briefs/{p['id']}")
        fresh = self.route(
            stale, "follow", 201, token=self.inspect(stale)["token"], reason="Reconciled"
        )
        self.assertEqual(fresh["brief"]["bill"]["balance"], "45.78")
        self.assertEqual(Brief.objects.get(pk=p["id"]).state, "superseded")
        self.execute(fresh, "contact", contacted=True, channel="email")
        self.assertEqual(CollectionAction.objects.get().owner_id, self.staff.pk)

        # A separate, unchanged balance distinguishes authorization from staleness.
        other = self.open_ar(lines=[self.charge(1, currency="EUR")])
        plan = self.plan(other)
        alternate = self.member(Role.ACCOUNTANT, "other_accountant")
        assigned_to = Membership.objects.get(user=alternate)
        self.assertNotEqual(assigned_to.pk, self.staff.pk)
        transferred = self.route(
            plan,
            "refer",
            recipient=assigned_to.pk,
            purpose="review",
            due_on=self.date(2),
            note="Verify second account",
        )
        self.assertEqual(plan["brief"]["bill"]["balance"], "165.78")
        self.use(self.peer, self.workspace)
        self.execute(
            transferred, "contact", 404, contacted=True, channel="email", owner=assigned_to.pk
        )
        self.use(alternate, self.workspace)
        assigned_to.role = Role.FINANCE
        assigned_to.save(update_fields=["role"])
        self.execute(
            transferred, "contact", 404, contacted=True, channel="email", owner=assigned_to.pk
        )
        self.assertFalse(CollectionAction.objects.filter(currency="EUR").exists())
        self.assertEqual(Brief.objects.get(pk=plan["id"]).state, "review")
        assigned_to.role = Role.ACCOUNTANT
        assigned_to.save(update_fields=["role"])
        accepted = self.execute(
            transferred, "contact", contacted=True, channel="email", owner=assigned_to.pk
        )
        assigned = Brief.objects.get(pk=plan["id"])
        follow = CollectionAction.objects.get(currency="EUR")
        self.assertEqual(
            (assigned.state, assigned.bill_id, assigned.collection_id, accepted["collection"]),
            ("done", other["id"], follow.pk, follow.pk),
        )
        self.assertEqual(
            (follow.actor_id, follow.owner_id, assigned.selected_by_id), (assigned_to.pk,) * 3
        )
        audit = assigned.assignments.get()
        self.assertEqual(
            (audit.state, audit.recipient_id, audit.responder_id),
            ("executed", assigned_to.pk, assigned_to.pk),
        )
        self.assertEqual(CollectionAction.objects.count(), 2)

    def test_on_time_history_counts_open_bills_excludes_disputes_offsets_and_rechecks_returns(self):
        current = self.open_ar()
        receipts = []
        for n in range(5):
            old = self.open_ar()
            if n < 4:
                receipts.append(self.bank(old["lines"][0]["charge"], "165.78", f"BANK-{n}", -9))
        self.hold(self.open_ar())
        offset = self.open_ar()
        order = self.record(self.approve(self.advance(direction="AR")))
        self.offset(
            order,
            dict(
                charge=offset["lines"][0]["charge"],
                version=offset["lines"][0]["version"],
                amount="150",
            ),
        )
        self.open_ar(lines=[self.charge(currency="EUR")])
        p = self.plan(current)
        self.assertEqual(p["brief"]["history"]["metric"], "80.0")
        self.assertEqual(p["brief"]["history"]["count"], 5)
        self.back(receipts[-1])
        self.assertEqual(self.inspect(p)["status"], "expired")
        self.assertEqual(self.plan(current)["brief"]["history"]["metric"], "60.0")

    def test_supplier_comparison_uses_equal_item_group_and_never_preapproves(self):
        for n in [0, 1, 4, 5, 9]:
            item = self.charge(direction="AP", amount="100")
            self.approved(
                [dict(item, amount=str(100 + n), reason="Signed adjustment")],
                issue_on=self.date(-5),
                due_on=self.date(-1),
                reference=f"V{n}",
                evidence="Bank",
            )
        self.approved(
            [self.charge(direction="AP", item="Different")],
            issue_on=self.date(-5),
            due_on=self.date(-1),
            reference="V42",
            evidence="Delivery",
        )
        b = self.approved(
            [self.charge(direction="AP", amount="145")], reference="VNEW", evidence="New invoice"
        )
        p = self.plan(b)
        self.assertEqual(p["brief"]["history"]["metric"], "4.0")
        self.assertEqual(p["brief"]["history"]["current"], "0.0")
        self.assertEqual(p["brief"]["history"]["count"], 5)
        self.assertFalse(FundsOrder.objects.exists())

    def test_finance_desk_reuses_pending_bill_plan_without_exposing_it_to_sales(self):
        b = self.payable_bill()

        def entries():
            return self.call("get", "decisions", dict(group="money"))["results"]

        item = next(x for x in entries() if x["kind"] == "overdue")
        self.assertEqual(item["proposal"], dict(bill=b["id"]))
        p = self.plan(b)
        updated = next(x for x in entries() if x["kind"] == "overdue")
        self.assertEqual(updated["plan"]["id"], p["id"])
        self.assertNotIn("proposal", updated)
        ar = self.open_ar()
        collect = next(x for x in entries() if x["kind"] == "collection")
        self.assertEqual(collect["proposal"]["bill"], ar["id"])
        self.use(self.member(Role.SALES), self.workspace)
        self.assertFalse(entries())

    def test_decision_report_separates_approvals_from_execution_and_reversal(self):
        p = self.plan(self.payable_bill())

        def measures():
            m = self.call("get", "performance", dict(report="advice", f_kind="bill"))["current"][
                "measures"
            ]
            return [
                m[k]["value"]
                for k in ("finance_reviews", "payouts", "cleared", "disbursed", "returned")
            ]

        self.assertEqual(measures(), ["1", "0", "0", "0", "0"])
        done = self.execute(p)
        o = self.call("get", f"funds/{done['payout']}")
        self.assertEqual(measures(), ["1", "1", "0", "0", "0"])
        ready = self.approve(o)
        self.assertEqual(measures(), ["1", "1", "1", "0", "0"])
        paid = self.record(ready)
        self.assertEqual(measures(), ["1", "1", "1", "1", "0"])
        self.back(self.remittance(paid))
        self.assertEqual(measures(), ["1", "1", "1", "0", "1"])
        result = self.inspect(done, "results")["evidence"]["bill"]
        self.assertEqual(result["output"]["state"], "reversed")
        self.assertFalse(result["settled"])

    def test_link_bill_and_payment_request_to_exact_financial_decision(self):
        bill = self.payable_bill()
        p = self.plan(bill)
        done = self.execute(p)
        next_plan = self.plan(bill)

        def related(kind, pk, status=200):
            return self.call("get", "briefs/related", dict(kind=kind, target=pk), status)

        output = related("funds", done["payout"])
        self.assertEqual([r["id"] for r in output["entries"]], [p["id"]])
        row = output["entries"][0]
        self.assertEqual((row["relation"], row["edition"]), ("created", bill["edition"]))
        plans = related("bills", bill["id"])
        self.assertEqual([r["id"] for r in plans["entries"]], [next_plan["id"], p["id"]])
        self.assertTrue(all(r["relation"] == "source" for r in plans["entries"]))
        self.use(self.member("pricing"), self.workspace)
        related("funds", done["payout"], 403)
        self.assertFalse(related("bills", bill["id"])["entries"])
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(related("funds", done["payout"]), output)
