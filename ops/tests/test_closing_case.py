# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Match the subledger, bills, statements and a saved close without a reporting rate."""

from collections import Counter
from decimal import Decimal

from .test_crosspay import Foreign
from .test_journal import JournalCase, assert_voucher
from .test_sharedcost import CostCase


class NativeBalance(Foreign, JournalCase):
    def balanced(self, ledger):
        for row in ledger["results"]:
            dr = sum(Decimal(line["debit"]) for line in row["lines"])
            cr = sum(Decimal(line["credit"]) for line in row["lines"])
            self.assertGreater(dr, 0)
            self.assertEqual(dr, cr, row["id"])

    def share(self, fee, amount):
        current = self.call("get", f"charges/{fee['charge']}")
        return dict(charge=fee["charge"], version=current["version"], amount=amount)

    def wire_postings(self, ledger, direction, bill, transfer, fees, *, reversal=False):
        for i, (fee, applied, bank) in enumerate(fees):
            inbound = direction == "AR"
            source = dict(
                direction=direction,
                shipment=self.jobs[i]["id"],
                charge=fee["charge"],
                bill=bill["id"],
                remittance=transfer["id"],
            )
            side = "receivable" if inbound else "payable"
            sign = 1 if inbound != reversal else -1
            net = sign * Decimal(applied)
            cash = sign * Decimal(bank)
            assert_voucher(
                self,
                ledger,
                "fx_reversal" if reversal else "fx_payment",
                {side: -net, "exchange": net},
                **source,
                currency="KWD" if inbound else "USD",
            )
            assert_voucher(
                self,
                ledger,
                "fx_return" if reversal else "fx_cash",
                dict(cash=cash, exchange=-cash),
                **source,
                currency="USD" if inbound else "CNY",
            )

    def statement(self, n):
        return self.call(
            "get",
            "statements/period",
            dict(
                from_on=self.date(-14),
                as_of=self.date(n),
                direction="AR",
                currency="KWD",
                party=self.party,
            ),
        )["summary"]


class CollectionClose(NativeBalance):
    def test_tax_credit_then_returned_wire_after_a_multi_job_cutoff(self):
        a, b = [
            dict(self.charge(i, currency="KWD", amount=gross), tax=tax)
            for i, (gross, tax) in enumerate([("225.491", "11.270"), ("74.509", "3.730")])
        ]
        pending = self.create("bills", self.draft(a, b, issue_on=self.date(-7), submit=True))
        self.use(self.peer, self.workspace)
        original = self.act(pending, "approve")
        self.use(self.owner, self.workspace)
        self.assertEqual((original["amount"], original["tax"]), ("300.000", "15.000"))
        transfer = self.receipt(
            self.share(b, "40.004"),
            self.share(a, "160.001"),
            currency="KWD",
            bank_currency="USD",
            bank_amount="652.19",
            paid_on=self.date(-3),
        )
        plan = self.fx_preview(transfer)
        self.assertEqual(
            [(x["charge"], x["bank_amount"]) for x in plan["items"]],
            [(a["charge"], "521.74"), (b["charge"], "130.45")],
        )
        paid = self.apply(transfer, plan)
        locked = self.freeze(-2)
        saved = self.copy(locked)
        self.balanced(saved)
        self.assertEqual(
            self.accounts(saved, "KWD"),
            dict(receivable="99.995", sale="-285.000", sales_tax="-15.000", exchange="200.005"),
        )
        self.assertEqual(self.accounts(saved, "USD"), dict(cash="652.19", exchange="-652.19"))
        self.assertEqual(
            Counter(x["event"] for x in saved["results"]),
            Counter(invoice=2, fx_payment=2, fx_cash=2),
        )
        self.wire_postings(
            saved, "AR", original, paid, [(a, "160.001", "521.74"), (b, "40.004", "130.45")]
        )
        for i, (fee, amount, net, tax) in enumerate(
            [(a, "225.491", "-214.221", "-11.270"), (b, "74.509", "-70.779", "-3.730")]
        ):
            assert_voucher(
                self,
                saved,
                "invoice",
                dict(receivable=amount, sale=net, sales_tax=tax),
                charge=fee["charge"],
                shipment=self.jobs[i]["id"],
                bill=original["id"],
                currency="KWD",
                direction="AR",
            )
        self.assertEqual(self.statement(-2)["closing"], "99.995")

        def adjust(n, value, status=200):
            bill = self.call("get", f"bills/{original['id']}")
            return self.act(
                bill,
                "credit",
                status,
                kind="reduce",
                issued_on=self.date(n),
                reference="CN-84",
                reason="Freight allowance",
                evidence="Settlement letter",
                items=[dict(charge=a["charge"], amount=value, tax="1.270")],
            )

        self.assertIn("锁", str(adjust(-2, "25.491", 400)))
        self.assertIn("未结", str(adjust(-1, "65.491", 400)))
        self.assertEqual(self.balance("KWD"), "99.995")
        note = adjust(-1, "25.491")
        self.act(note, "decide", 403, decision="approve", reason="Self")
        self.use(self.peer, self.workspace)
        reduced = self.act(note, "decide", decision="approve", reason="Checked")
        self.use(self.owner, self.workspace)
        self.assertEqual(
            (reduced["amount"], reduced["credit"], reduced["paid"], reduced["balance"]),
            ("300.000", "25.491", "200.005", "74.504"),
        )
        self.reverse(paid)
        self.reverse(paid, 409)
        current = self.journal()
        self.balanced(current)
        self.assertEqual(
            Counter(x["event"] for x in current["results"]),
            Counter(credit=1, fx_reversal=2, fx_return=2),
        )
        self.wire_postings(
            current,
            "AR",
            original,
            paid,
            [(a, "160.001", "521.74"), (b, "40.004", "130.45")],
            reversal=True,
        )
        assert_voucher(
            self,
            current,
            "credit",
            dict(receivable="-25.491", sales_tax="1.270", sale="24.221"),
            charge=a["charge"],
            bill=original["id"],
            shipment=self.jobs[0]["id"],
            direction="AR",
            currency="KWD",
            reference="CN-84",
        )
        self.assertEqual(self.accounts(current, "KWD", "opening"), self.accounts(saved, "KWD"))
        self.assertEqual(self.accounts(current, "USD", "opening"), self.accounts(saved, "USD"))
        self.assertEqual(
            self.accounts(current, "KWD"),
            dict(receivable="274.509", sale="-260.779", sales_tax="-13.730", exchange="0.000"),
        )
        self.assertEqual(self.accounts(current, "USD"), dict(cash="0.00", exchange="0.00"))
        self.assertEqual(self.balance("KWD"), "274.509")
        self.assertEqual(
            [self.statement(d)["closing"] for d in (-2, -1, 0)], ["99.995", "74.504", "274.509"]
        )
        self.assertEqual(self.statement(0)["tax"], "13.730")
        history = self.copy(locked)
        self.assertEqual(history["summary"], saved["summary"])
        self.assertEqual(history["results"], saved["results"])


class SupplierClose(CostCase, NativeBalance):
    def test_shared_supplier_tax_and_foreign_payment_reconcile_to_the_same_jobs(self):
        self.group()
        self.prepare()
        proposal = self.ask(basis="weight")
        draft = self.send(self.decision(basis="weight"))
        self.assertEqual(self.journal()["count"], 0)
        approved = self.approve(draft)
        self.assertEqual(approved["amount"], "120.01")
        lines = [self.share(x, v) for x, v in zip(self.targets, ("30.00", "90.01"), strict=True)]
        data = self.receipt(*reversed(lines), bank_amount="900.08", paid_on=self.date())
        transaction = self.apply(data)
        self.assertEqual(
            [(x["amount"], x["bank_amount"]) for x in transaction["allocations"]],
            [("30.00", "225.00"), ("90.01", "675.08")],
        )
        closed = self.freeze()
        original = self.copy(closed)
        self.balanced(original)
        self.assertEqual(
            self.accounts(original),
            dict(cost="109.70", cost_tax="10.31", payable="0.00", exchange="-120.01"),
        )
        self.assertEqual(self.accounts(original, "CNY"), dict(cash="-900.08", exchange="900.08"))
        self.assertEqual(
            Counter(v["event"] for v in original["results"]),
            Counter(invoice=2, fx_payment=2, fx_cash=2),
        )
        for i, fee in enumerate(self.targets):
            postings = [v for v in original["results"] if v["charge"] == fee["charge"]]
            self.assertEqual({v["shipment"] for v in postings}, {self.jobs[i]["id"]})
            net, tax, credit = [("27.42", "2.58", "-30.00"), ("82.28", "7.73", "-90.01")][i]
            assert_voucher(
                self,
                original,
                "invoice",
                dict(cost=net, cost_tax=tax, payable=credit),
                bill=approved["id"],
                charge=fee["charge"],
                shipment=self.jobs[i]["id"],
                direction="AP",
                currency="USD",
            )
            self.assertEqual(tax, proposal["parts"][i]["tax"])
        self.wire_postings(
            original,
            "AP",
            approved,
            transaction,
            [(self.targets[0], "30.00", "225.00"), (self.targets[1], "90.01", "675.08")],
        )
        self.reverse(transaction, 400)
        self.assertEqual(self.balance("USD", "AP"), "0")
        self.assertEqual(self.copy(closed)["results"], original["results"])
