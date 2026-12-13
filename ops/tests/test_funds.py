# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from ops.billing.models import FundsOrder
from ops.models import Charge, Membership, Payment, Remittance

from .test_billing import BillCase


class FundsCase(BillCase):
    def date(self, n=0):
        return str(self.today + timedelta(days=n))

    def order(self, o):
        return self.call("get", "funds/" + str(o["id"]))

    def data(self, amount="150", **fields):
        return dict(
            amount=amount,
            planned_on=self.date(),
            evidence="Carrier request 321",
            reason="Release documents",
            **fields,
        )

    def advance(self, **kw):
        return self.create(
            "funds",
            dict(
                dict(
                    self.data(),
                    kind="advance",
                    shipment=self.jobs[0]["id"],
                    party=self.party,
                    currency="USD",
                    direction="AP",
                ),
                **kw,
            ),
        )

    def post(self, o, name, status=200, **fields):
        return self.call("post", f"funds/{o['id']}/{name}", fields, status, o["version"])

    def approve(self, o):
        self.use(self.peer, self.workspace)
        accepted = self.post(o, "decide", approve=True, opinion="Documents checked")
        self.use(self.owner, self.workspace)
        return accepted

    def record(self, o, reference="WIRE-A", day=None, status=200, amount=None):
        return self.post(
            o,
            "record",
            status,
            amount=amount or o["amount"],
            reference=reference,
            paid_on=day or self.date(),
            evidence="Bank statement",
        )

    def invoice(self, index=0, ref="INV1", direction="AP", **kw):
        fee = self.charge(index, direction=direction, **kw)
        row = self.call(
            "post",
            f"charges/{fee['charge']}/invoice",
            dict(invoice=ref, due_on=self.date(12), issue_on=self.date(-3)),
            version=1,
        )
        return dict(charge=row["id"], version=row["version"], amount=row["amount"])

    def payout(self, fee, amount="50.00"):
        return self.data(amount, kind="payment", items=[dict(fee, amount=amount)])

    def offset(self, o, *items, status=200, n=0):
        return self.post(
            o, "offset", status, items=list(items), applied_on=self.date(n), evidence="Terms agreed"
        )

    def remittance(self, o, i=0):
        return self.call("get", "remittances/" + str(o["moves"][i]["remittance"]))


class Payments(FundsCase):
    def test_apply_for_selected_bills_review_settle_then_partially_reverse(self):
        bills = []
        for i in range(2):
            line = self.charge(i, direction="AP")
            pending = self.create(
                "bills", self.draft(line, reference=f"V-{i}", submit=True, evidence="Supplier copy")
            )
            self.use(self.peer, self.workspace)
            bill = self.act(pending, "approve")
            bills.append(dict(id=bill["id"], version=bill["version"]))
            self.use(self.owner, self.workspace)
        plan = self.call("post", "remittances/suggest", dict(bills=bills, amount="247"))
        items = [
            dict(charge=x["charge"], version=x["version"], amount=x["amount"])
            for x in plan["items"]
        ]
        data = self.data("247", kind="payment", bills=bills, items=items)
        self.call("post", "funds", dict(data, items=items[::-1]), 409)
        key = str(uuid4())
        req = self.create("funds", data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.create("funds", data, HTTP_IDEMPOTENCY_KEY=key), req)
        self.assertEqual(req["lines"][1]["amount"], "81.22")
        scope = dict(party=self.party, direction="AP", currency="USD")
        receipt = self.call("get", "aging", dict(scope, view="reserved"))
        self.assertEqual(receipt["matched"]["count"], 2)
        self.assertTrue(all(r["reserved"] for r in receipt["lines"]))
        self.assertEqual(self.call("get", "aging", dict(scope, view="free"))["matched"]["count"], 0)
        self.assertEqual(self.call("get", "funds", dict(bill=bill["id"]))["count"], 1)
        self.assertEqual(self.call("get", "funds", dict(pending=1))["count"], 0)
        self.call("post", "funds", data, 409)
        self.post(req, "decide", 403, approve=True, opinion="Self")
        self.record(req, status=409)
        self.call(
            "post",
            "remittances",
            dict(items=items, amount="247", reference="WIRE", paid_on=self.date()),
            409,
        )
        self.act(bill, "credit", 400)
        approved = self.approve(req)
        self.record(approved, status=400, amount="246.90")
        self.record(approved, status=400, day=self.date(1))
        self.assertFalse(Payment.objects.exists())
        posted = self.record(approved)
        self.assertEqual(posted["state"], "posted")
        self.record(approved, status=409)
        r = self.remittance(posted)
        self.assertEqual(r["funds"], req["id"])
        self.assertEqual(r["source"], "payment")
        self.assertEqual(r["cash"], "247.00")
        c = r["allocations"][0]
        self.call(
            "post",
            f"charges/{c['charge']}/reverse",
            dict(payment=c["id"], reason="Check stop"),
            version=3,
        )
        self.assertEqual(self.order(req)["state"], "partial")
        self.call(
            "post",
            "remittances/" + str(r["id"]) + "/reverse",
            dict(reason="Bank correction"),
            version=2,
        )
        self.assertEqual(self.order(req)["state"], "reversed")
        self.assertEqual(self.order(req)["moves"][0]["reversed"], "247.00")

    def test_dispute_invalidates_prior_review_cancel_and_reapply(self):
        line = self.charge(direction="AP")
        draft = self.create("bills", self.draft(line, submit=True, evidence="Paper", reference="V"))
        self.use(self.peer, self.workspace)
        bill = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        data = self.payout(dict(line, version=2))
        o = self.approve(self.create("funds", data))
        handover = dict(
            channel="phone",
            party=self.party,
            occurred_on=self.date(),
            reason="POD outstanding",
            evidence="Call log",
        )
        held = self.act(
            bill,
            "contact",
            event="disputed",
            owner=Membership.objects.get(user=self.peer).pk,
            due_on=self.date(1),
            **handover,
        )
        self.record(o, status=409)
        self.assertTrue(self.order(o)["lines"][0]["changed"])
        self.use(self.peer, self.workspace)
        self.post(o, "cancel", 403, reason="Wrong")
        self.use(self.owner, self.workspace)
        self.post(o, "cancel", reason="Dispute")
        self.call("post", "funds", data, 400)
        self.act(held, "contact", event="resolved", **handover)
        new = self.create("funds", data)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", "funds", dict(pending=1))["count"], 1)
        rejected = self.post(new, "decide", approve=False, opinion="Incomplete")
        self.assertEqual(rejected["state"], "rejected")
        self.assertEqual(self.call("get", "charges", dict(payable=1))["count"], 1)

    def test_company_policy_for_all_payment_routes_but_not_receipts(self):
        debit = self.invoice()
        credit = self.invoice(direction="AR")
        control = dict(action="payment_review", active=True, reason="Dual review")
        self.use(self.peer, self.workspace)
        self.call("post", "team", control, 403)
        self.use(self.owner, self.workspace)
        self.call("post", "team", control)
        bank = dict(reference="WIRE", paid_on=self.date(), amount="100")
        self.call("post", f"charges/{debit['charge']}/pay", bank, 400, 2)
        self.call("post", "remittances", dict(bank, items=[dict(debit, amount="100")]), 400)
        self.call("post", f"charges/{credit['charge']}/pay", bank, version=2)
        o = self.approve(self.create("funds", self.payout(debit)))
        self.record(o)
        self.assertEqual(self.remittance(self.order(o))["effective"], "50.00")
        self.call("post", "funds", self.payout(credit), 409)

    def test_advance_available_after_bank_proof_and_refund_in_opposite_direction(self):
        req = self.advance()
        self.assertEqual(req["remaining"], "0.00")
        self.assertFalse(Charge.objects.exists())
        cancel = f"shipments/{self.jobs[0]['id']}/advance"
        change = dict(stage="cancelled", evidence="No load", occurred_on=self.date())
        self.call("post", cancel, change, 400, 1)
        approved = self.approve(req)
        self.assertFalse(Remittance.objects.exists())
        paid = self.record(approved, day=self.date(-5))
        self.assertEqual(paid["remaining"], "150.00")
        cash = self.remittance(paid)
        self.assertEqual((cash["cash"], cash["effective"]), ("150.00", "0.00"))
        self.assertEqual(self.call("get", "aging", dict(direction="AP"))["count"], 0)
        self.call("post", cancel, change, 400, 1)
        self.post(paid, "refund", 400, **self.data("151"))
        refund = self.post(paid, "refund", 201, **self.data())
        self.assertEqual(refund["direction"], "AR")
        self.post(self.order(paid), "refund", 409, **self.data())
        self.post(refund, "decide", 403, approve=True, opinion="Myself")
        approved = self.approve(refund)
        self.record(approved, day=self.date(-6), status=400, reference="BACK")
        returned = self.record(approved, reference="BACK")
        self.assertEqual(self.remittance(returned)["source"], "refund")
        self.assertEqual(self.order(paid)["remaining"], "0.00")
        self.call("post", cancel, change, version=1)
        self.call(
            "post",
            "funds",
            self.data(
                kind="advance",
                direction="AP",
                party=self.party,
                currency="USD",
                shipment=self.jobs[0]["id"],
            ),
            400,
        )

    def test_customer_deposit_offsets_across_lines_and_reversal_restores_funds(self):
        saved = self.record(self.approve(self.advance(direction="AR")), day=self.date(-5))
        f1, f2 = self.invoice(direction="AR"), self.invoice(direction="AR", ref="B")
        self.offset(saved, f1, status=400)
        first = dict(f1, amount="90")
        second = dict(f2, amount="60")
        self.offset(saved, first, n=-4, status=400)
        used = self.offset(saved, first, second)
        self.assertEqual(used["remaining"], "0.00")
        self.assertEqual(used["state"], "used")
        movement = self.remittance(used, 1)
        self.assertEqual(
            (movement["source"], movement["cash"], movement["effective"]),
            ("offset", "0.00", "150.00"),
        )
        self.assertEqual(self.call("get", "aging")["totals"]["USD"]["balance"], "181.56")
        self.call(
            "post",
            f"charges/{f1['charge']}/reverse",
            dict(payment=movement["allocations"][0]["id"], reason="Wrong fee"),
            version=3,
        )
        partial = self.order(saved)
        self.assertEqual(partial["remaining"], "90.00")
        r = self.post(partial, "refund", 201, **self.data("40"))
        self.offset(self.order(saved), dict(first, version=4), status=409)
        self.call("post", f"remittances/{movement['id']}/reverse", dict(reason="Blocked"), 409, 2)
        self.assertEqual(self.order(saved)["remaining"], "90.00")
        self.record(self.approve(r), reference="RETURN")
        self.call(
            "post", f"remittances/{movement['id']}/reverse", dict(reason="Reverse"), version=2
        )
        self.assertEqual(self.order(saved)["remaining"], "110.00")
        self.offset(self.order(saved), dict(first, version=4), n=-1, status=400)
        self.assertEqual(
            self.offset(self.order(saved), dict(first, version=4))["remaining"], "20.00"
        )

    def test_advance_identity_precision_and_reference_cannot_be_reused(self):
        paid = self.record(self.approve(self.advance()))
        for kw in [
            dict(index=1),
            dict(party="Elsewhere"),
            dict(currency="CNY"),
            dict(direction="AR"),
        ]:
            line = self.invoice(**kw)
            self.offset(paid, dict(line, amount="10"), status=400)
        line = self.invoice()
        data = dict(paid_on=self.date(), reference="Wire-A", amount="5")
        self.call("post", f"charges/{line['charge']}/pay", data, 409, 2)
        self.call(
            "post", f"charges/{line['charge']}/pay", dict(data, reference="PF-OFFSET/20"), 400, 2
        )
        self.assertEqual(self.order(paid)["remaining"], "150.00")
        self.assertEqual(Remittance.objects.count(), 1)
        self.assertEqual(self.offset(paid, dict(line, amount="50"))["remaining"], "100.00")
        self.call(
            "post",
            "funds",
            self.data(
                amount="1.32",
                kind="advance",
                direction="AP",
                party=self.party,
                currency="JPY",
                shipment=self.jobs[0]["id"],
            ),
            400,
        )

    def test_finance_read_roles_and_other_companies(self):
        row = self.advance()
        path = f"funds/{row['id']}"
        for role in ("sales", "ops", "service"):
            self.use(self.member(role), self.workspace)
            self.call("get", "funds", status=403)
            self.call("get", path, status=403)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.order(row)["applicant"], self.owner.username)
        self.post(row, "decide", 403, approve=False, opinion="Not authorized")
        self.use(self.owner, self.remote)
        self.call("get", path, status=404)
        self.call(
            "post",
            "funds",
            self.data(
                kind="advance",
                direction="AP",
                party=self.party,
                currency="USD",
                shipment=self.jobs[0]["id"],
            ),
            400,
        )
        self.assertEqual(FundsOrder.objects.count(), 1)
