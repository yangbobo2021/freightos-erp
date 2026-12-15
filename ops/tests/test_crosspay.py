# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from uuid import uuid4

from ops.billing.models import AccountEntry, BankShare, Conversion
from ops.models import Charge, Payment, Remittance, Shipment, Stage

from . import test_clientstatements as client
from . import test_postings as performance
from . import test_statements as statements
from .test_clientbills import BillingClient
from .test_collection import FollowCase
from .test_journal import JournalCase, assert_voucher
from .test_profit import values
from .test_questions import Ask


class Foreign:
    def receipt(self, *items, **params):
        values = dict(
            paid_on=self.date(-1),
            reference="Foreign wire 014",
            terms="Client confirmation 04",
            evidence="Bank transfer slip",
            amount=str(sum(Decimal(x["amount"]) for x in items)),
            currency="USD",
            bank_currency="CNY",
            bank_amount="765.43",
        )
        if items:
            values["items"] = list(items)
        return dict(values, **params)

    def fx_preview(self, d, status=200):
        return self.call("post", "remittances/exchange-preview", d, status)

    def apply(self, form, proposal=None, status=201, key=None, checked=True):
        proposal = proposal or self.fx_preview(form)
        return self.call(
            "post",
            "remittances/exchange",
            dict(form, digest=proposal["digest"], checked=checked),
            status,
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def reverse(self, r, status=200):
        return self.call(
            "post",
            f"remittances/{r['id']}/reverse",
            dict(reason="Returned in full"),
            status,
            r["version"],
        )

    def balance(self, code="USD", side="AR"):
        info = self.call("get", "aging", dict(direction=side, currency=code))
        return info["totals"].get(code, {}).get("balance", "0")


class Posting(Foreign, Ask, JournalCase):
    def test_same_remainder_uses_stable_charge_numbers_and_conserves_both_totals(self):
        items = [self.invoice(n % 2, f"IN{n}", "AR", amount="1") for n in range(3)]
        d = self.receipt(*reversed(items), bank_amount="101", bank_currency="JPY")
        confirmed = self.fx_preview(d)
        self.assertEqual([x["charge"] for x in confirmed["items"]], [x["charge"] for x in items])
        self.assertEqual([x["bank_amount"] for x in confirmed["items"]], ["34", "34", "33"])
        self.assertEqual(self.fx_preview(dict(d, items=items))["digest"], confirmed["digest"])
        self.assertFalse(Remittance.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(AccountEntry.objects.count(), 3)
        self.apply(d, confirmed, 409, checked=False)
        self.apply(dict(d, bank_amount="102"), confirmed, 409)
        self.apply(dict(d, terms="different terms"), confirmed, 409)
        ref = str(uuid4())
        group = self.apply(d, confirmed, key=ref)
        self.assertEqual(group, self.apply(d, confirmed, key=ref))
        self.assertEqual((group["currency"], group["amount"], group["cash"]), ("JPY", "101", "101"))
        self.assertEqual((group["applied_currency"], group["effective"]), ("USD", "3.00"))
        self.assertEqual(group["exchange"]["terms"], d["terms"])
        self.assertEqual({x["currency"] for x in group["allocations"]}, {"USD"})
        self.assertEqual(sum(Decimal(x["bank_amount"]) for x in group["allocations"]), 101)
        expected = [(row["charge"], share) for row, share in zip(items, (34, 34, 33), strict=True)]
        self.assertCountEqual(
            [(r["charge"], Decimal(r["bank_amount"])) for r in group["allocations"]], expected
        )
        self.assertCountEqual(
            BankShare.objects.values_list("payment__charge_id", "bank_amount"), expected
        )
        ledger = self.journal()
        for i, (charge, share) in enumerate(expected):
            assert_voucher(
                self,
                ledger,
                "fx_cash",
                dict(cash=share, exchange=-share),
                charge=charge,
                remittance=group["id"],
                currency="JPY",
                direction="AR",
                shipment=self.jobs[i % 2]["id"],
            )
        self.assertEqual(Charge.objects.filter(state="paid").count(), 3)
        self.assertEqual(BankShare.objects.count(), 3)
        self.assertEqual(Conversion.objects.count(), 1)
        c = group["allocations"][0]
        self.call(
            "post",
            f"charges/{c['charge']}/reverse",
            dict(payment=c["id"], reason="Return just one"),
            400,
            3,
        )
        self.assertFalse(Payment.objects.exclude(reversed_reason="").exists())
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(stage=Stage.CLOSED)
        self.reverse(group, 400)
        self.assertEqual(AccountEntry.objects.count(), 6)
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(stage=Stage.DELIVERED)
        undo = self.reverse(group)
        self.assertEqual((undo["effective"], undo["cash"]), ("0.00", "0"))
        self.assertEqual(self.balance(), "3.00")
        self.reverse(group, 409)
        self.assertEqual(AccountEntry.objects.count(), 9)

    def test_both_precisions_exact_apportionment_and_no_guessing_or_reused_reference(self):
        a = self.invoice(0, "X001", "AR", currency="KWD", amount="10.001")
        b = self.invoice(1, "X002", "AR", currency="KWD", amount="41.999")
        d = self.receipt(
            a, dict(b, amount="0.001"), currency="KWD", bank_currency="JPY", bank_amount="1"
        )
        for patch in [
            dict(bank_amount="1.100"),
            dict(paid_on=self.date(-4)),
            dict(bank_currency="KWD"),
            dict(terms="   "),
            dict(amount="9"),
            dict(bank_amount="0"),
            dict(evidence=""),
            dict(reference="PF-OFFSET/1"),
            dict(paid_on=self.date(2)),
            dict(currency="USD"),
        ]:
            self.fx_preview(dict(d, **patch), 400)
        self.fx_preview(self.receipt(a, a, currency="KWD"), 400)
        res = self.apply(d)
        self.assertEqual([x["bank_amount"] for x in res["allocations"]], ["1", "0"])
        self.assertEqual(res["effective"], "10.002")
        self.assertEqual(self.balance("KWD"), "41.998")
        source = dict(remittance=res["id"], direction="AR")

        def evidence(reversed):
            ledger = self.journal()
            self.assertEqual(ledger["count"], 8 if reversed else 5)
            self.assertEqual(len(ledger["results"]), 8 if reversed else 5)
            for i, fee, original in [(0, a, Decimal("10.001")), (1, b, Decimal("41.999"))]:
                assert_voucher(
                    self,
                    ledger,
                    "invoice",
                    dict(receivable=original, sale=-original),
                    direction="AR",
                    currency="KWD",
                    charge=fee["charge"],
                    shipment=self.jobs[i]["id"],
                )
            selected = [v for v in ledger["results"] if v["remittance"] == res["id"]]
            self.assertEqual(len(selected), 6 if reversed else 3)
            for n, fee, amount in [(0, a, "10.001"), (1, b, "0.001")]:
                detail = dict(**source, shipment=self.jobs[n]["id"], charge=fee["charge"])
                value = Decimal(amount)
                assert_voucher(
                    self,
                    ledger,
                    "fx_payment",
                    dict(receivable=-value, exchange=value),
                    currency="KWD",
                    **detail,
                )
                if reversed:
                    assert_voucher(
                        self,
                        ledger,
                        "fx_reversal",
                        dict(receivable=value, exchange=-value),
                        currency="KWD",
                        **detail,
                    )
                if not n:
                    assert_voucher(
                        self, ledger, "fx_cash", dict(cash=1, exchange=-1), currency="JPY", **detail
                    )
                    if reversed:
                        assert_voucher(
                            self,
                            ledger,
                            "fx_return",
                            dict(cash=-1, exchange=1),
                            currency="JPY",
                            **detail,
                        )
                else:
                    self.assertFalse(
                        [
                            v
                            for v in selected
                            if v["charge"] == b["charge"] and v["currency"] == "JPY"
                        ]
                    )

        evidence(False)
        self.reverse(res)
        evidence(True)
        self.assertEqual(self.balance("KWD"), "52.000")
        c = self.invoice(0, "X003", "AR")
        self.fx_preview(
            self.receipt(c, bank_currency="JPY", bank_amount="1", reference=d["reference"].upper()),
            409,
        )
        self.fx_preview(self.receipt(dict(c, amount="40.123"), reference="Unique"), 400)
        self.assertEqual(Remittance.objects.count(), 1)

    def test_mixed_accounts_stale_versions_approval_and_internal_evidence_permissions(self):
        one = self.invoice(0, "AR1", "AR")
        other = self.invoice(1, "AP", "AP")
        third = self.invoice(1, "AR2", "AR", party="Different billing customer")
        multi = self.invoice(0, "AR3", "AR", currency="EUR")
        for row in [other, third, multi]:
            self.fx_preview(self.receipt(one, row), 400)
        d = self.receipt(dict(one, amount="105"))
        v = self.fx_preview(d)
        self.use(self.member("sales"), self.workspace)
        self.fx_preview(d, 403)
        self.use(self.owner, self.remote)
        self.fx_preview(d, 409)
        self.use(self.peer, self.workspace)
        self.apply(d, v, 409)
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            f"charges/{one['charge']}/pay",
            dict(paid_on=self.date(), reference="TT", amount="4"),
            version=2,
        )
        self.apply(d, v, 409)
        row = self.apply(self.receipt(dict(one, version=3, amount="70")))
        self.use(self.member("pricing"), self.workspace)
        public = self.call("get", f"remittances/{row['id']}")
        self.assertNotIn("terms", public["exchange"])
        self.assertNotIn("evidence", public["exchange"])
        self.assertEqual(public["exchange"]["amount"], "70.00")
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(
            self.call("get", f"remittances/{row['id']}")["exchange"]["evidence"], d["evidence"]
        )
        self.reverse(row, 403)
        self.use(self.owner, self.remote)
        self.call("get", f"remittances/{row['id']}", status=404)

    def test_policy_uses_original_approved_payable_and_restores_payable_without_releasing_again(
        self,
    ):
        fee = self.invoice()
        self.call(
            "post", "team", dict(action="payment_review", active=True, reason="Two approvals")
        )
        self.fx_preview(self.receipt(fee), 400)
        order = self.create("funds", self.payout(fee))

        def link(o):
            return self.receipt(
                order=dict(id=o["id"], version=o["version"]),
                amount="50",
                bank_amount="6.827",
                bank_currency="KWD",
                paid_on=self.date(),
            )

        self.fx_preview(link(order), 409)
        first = self.approve(order)
        stale = link(first)
        prior = self.fx_preview(stale)
        self.post(first, "cancel", reason="Authority withdrawn")
        self.apply(stale, prior, status=409)
        self.assertEqual(self.order(first)["state"], "cancelled")
        self.assertFalse(Remittance.objects.exists())
        self.assertFalse(Payment.objects.exists())
        approved = self.approve(self.create("funds", self.payout(fee)))
        self.assertNotEqual(first["id"], approved["id"])
        self.fx_preview(self.receipt(fee), 409)
        d = link(approved)
        self.fx_preview(dict(d, amount="49"), 400)
        self.fx_preview(dict(d, items=[fee]), 400)
        consent = self.fx_preview(d)
        self.apply(dict(d, amount="49"), consent, status=400)
        self.assertFalse(Remittance.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.order(approved)["state"], "approved")
        tx = self.apply(d, consent)
        self.assertEqual(tx["source"], "payment")
        self.assertEqual(tx["exchange"]["bank_amount"], "6.827")
        actual = self.order(approved)
        self.assertEqual(actual["state"], "posted")
        self.assertEqual(actual["moves"][0]["amount"], "50.00")
        self.assertEqual(actual["moves"][0]["bank_amount"], "6.827")
        self.assertEqual(self.balance(side="AP"), "115.78")
        self.fx_preview(d, 409)
        self.apply(d, consent, status=409)
        self.assertEqual(self.order(approved), actual)
        self.assertEqual((Remittance.objects.count(), Payment.objects.count()), (1, 1))
        self.assertEqual(self.balance(side="AP"), "115.78")
        self.reverse(tx)
        self.apply(d, consent, status=409)
        self.assertEqual((Remittance.objects.count(), Payment.objects.count()), (1, 1))
        self.assertEqual(self.order(approved)["state"], "reversed")
        self.assertEqual(self.balance(side="AP"), "165.78")
        self.assertEqual(self.order(first)["moves"], [])
        self.assertEqual([m["remittance"] for m in actual["moves"]], [tx["id"]])
        source = dict(
            remittance=tx["id"],
            funds=approved["id"],
            charge=fee["charge"],
            direction="AP",
            shipment=self.jobs[0]["id"],
        )
        ledger = self.journal()
        self.assertEqual(ledger["count"], 5)
        assert_voucher(
            self, ledger, "fx_payment", dict(payable=50, exchange=-50), currency="USD", **source
        )
        assert_voucher(
            self, ledger, "fx_cash", dict(cash="-6.827", exchange="6.827"), currency="KWD", **source
        )
        assert_voucher(
            self, ledger, "fx_reversal", dict(payable=-50, exchange=50), currency="USD", **source
        )
        assert_voucher(
            self,
            ledger,
            "fx_return",
            dict(cash="6.827", exchange="-6.827"),
            currency="KWD",
            **source,
        )

    def test_same_currency_entry_points_cannot_silently_discard_the_real_bank_amount(self):
        fee = self.invoice()
        d = self.receipt(fee)
        self.call("post", "remittances", d, 400)
        self.call("post", f"charges/{fee['charge']}/pay", d, 400, fee["version"])
        self.call(
            "post",
            "remittances",
            {k: v for k, v in dict(d, currency="JPY").items() if not k.startswith("bank_")},
            400,
        )
        o = self.approve(self.create("funds", self.payout(fee)))
        self.post(o, "record", 400, **dict(d, amount="50"))
        self.assertFalse(Remittance.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_lock_between_checks_and_full_reversal_after_close(self):
        main = self.invoice(direction="AR")
        d = self.receipt(dict(main, amount="75"))
        first = self.fx_preview(d)
        self.freeze(-1)
        self.apply(d, first, 400)
        self.assertFalse(Remittance.objects.exists())
        tx = self.apply(dict(d, paid_on=self.date()))
        self.freeze()
        self.reverse(tx, 400)
        self.assertEqual(self.balance(), "90.78")
        self.assertFalse(Payment.objects.exclude(reversed_reason="").exists())


class Movement(Foreign, Ask, JournalCase):
    report = statements.PeriodTests.report
    sheet = statements.PeriodTests.sheet
    activity = performance.Activity.activity

    def test_statement_cash_belongs_only_to_bank_currency_even_for_late_reversals(self):
        a = self.invoice(0, "A1", "AR", amount="180")
        b = self.invoice(1, "A2", "AR", amount="120")
        before = self.report(end=-2)
        self.assertNotIn("fx_cash", before["summary"])
        group = self.apply(self.receipt(dict(a, amount="80"), b, bank_amount="1480.03"))
        self.assertEqual(before, self.report(end=-2))
        bill = self.report(end=-1)
        cash = self.report(currency="CNY", end=-1)
        r = bill["summary"]
        self.assertEqual(
            (r["booked"], r["bank"], r["fx_applied"], r["closing"], r["cash"]),
            ("300.00", "0.00", "200.00", "100.00", "0.00"),
        )
        self.assertEqual([r["event"] for r in bill["history"][-2:]], ["fx_payment", "fx_payment"])
        self.assertEqual(
            (cash["summary"]["fx_cash"], cash["summary"]["cash"], cash["summary"]["closing"]),
            ("1480.03", "1480.03", "0.00"),
        )
        self.assertEqual([r["cash_delta"] for r in cash["history"]], ["592.01", "888.02"])
        self.assertEqual([r["invoice"] for r in cash["history"]], ["A1", "A2"])
        self.assertFalse(cash["open"])
        sealed = self.create("statements", dict(cash["period"], digest=cash["digest"]))
        book = self.sheet(f"statements/{sealed['id']}/sheet", lang="en")
        rows = list(book["Transactions"].values)
        self.assertIn("Cross-currency bank change", str(rows))
        self.assertIn(592.01, rows[2])
        self.assertIn(888.02, rows[3])
        book.close()
        self.reverse(group)
        self.assertEqual(bill, self.report(end=-1))
        self.assertEqual(cash, self.report(currency="CNY", end=-1))
        self.assertEqual(cash, self.call("get", f"statements/{sealed['id']}")["report"])
        out = self.report(currency="CNY", start=0)
        self.assertEqual([x["event"] for x in out["history"]], ["fx_return"] * 2)
        self.assertEqual(out["summary"]["cash"], "-1480.03")
        reopened = self.report(start=0)["summary"]
        self.assertEqual(
            (reopened["opening"], reopened["fx_applied"], reopened["closing"]),
            ("100.00", "-200.00", "300.00"),
        )
        all_rows = self.call("get", "statements/period", dict(q="Aster", from_on=self.date(-10)))
        self.assertEqual(all_rows["totals"]["CNY"]["cash"], "0.00")
        self.assertEqual(all_rows["totals"]["USD"]["fx_applied"], "0.00")

    def test_two_balanced_native_books_one_cash_movement_no_synthetic_profit(self):
        a = self.invoice(0, "AP", "AP", amount="7.99")
        b = self.invoice(1, "AP2", "AP", amount="0.01")
        group = self.apply(self.receipt(a, b, bank_amount="1", bank_currency="JPY"))
        r = self.journal()
        self.assertEqual(self.accounts(r), dict(cost="8.00", payable="0.00", exchange="-8.00"))
        self.assertEqual(self.accounts(r, "JPY"), dict(exchange="1", cash="-1"))
        vouchers = self.journal(account="exchange")
        self.assertEqual(vouchers["count"], 3)
        self.assertEqual([x["event"] for x in vouchers["results"]].count("fx_cash"), 1)
        self.assertEqual({x["remittance"] for x in vouchers["results"]}, {group["id"]})
        bank = values(self.activity(-1, -1, currency="JPY"))
        bill = values(self.activity(-1, -1, currency="USD"))
        self.assertEqual(
            (bank["cash"], bank["cash_AP"], bank["outflow"], bank["settled_AP"], bank["transfers"]),
            ("-1", "1", "1", "0", "1"),
        )
        self.assertEqual(
            (bill["cash"], bill["cash_AP"], bill["settled_AP"], bill["change_AP"]),
            ("0.00", "0.00", "8.00", "-8.00"),
        )
        self.assertEqual(
            self.report(-1, -1, direction="AP", currency="JPY")["summary"]["cash"], "1"
        )
        self.freeze(-1)
        self.reverse(group)
        self.assertEqual(self.accounts(self.journal(), "JPY"), dict(exchange="0", cash="0"))
        self.assertEqual(self.accounts(self.journal())["payable"], "-8.00")
        self.assertEqual(values(self.activity(0, currency="JPY"))["cash_AP"], "-1")
        self.assertEqual(values(self.activity(0, currency="USD"))["settled_AP"], "-8.00")

    def test_cash_and_bill_questions_choose_the_correct_leg_and_return_auditable_sources(self):
        charge = self.invoice(direction="AR")
        group = self.apply(self.receipt(dict(charge, amount="100")))
        info = self.ask("昨天的收款金额")
        self.assertEqual(set(info["proof"]["options"]), {"CNY", "USD"})
        for prompt, metric, value, lang in (
            ("昨天的人民币收款金额", "cash_AR", "765.43", "zh"),
            ("昨天的美元收款金额", "cash_AR", "0.00", "zh"),
            ("USD settled AR in the last 7 days", "settled_AR", "100.00", "en"),
        ):
            proof = self.ask(prompt, lang=lang)["proof"]
            self.assertEqual(
                (proof["report"]["metric"], proof["report"]["value"]), (metric, value), prompt
            )
            if Decimal(value):
                self.assertEqual(proof["records"][0]["to"], "/remittances/" + str(group["id"]))
            self.assertNotIn("Bank transfer slip", str(proof))


class Presentation(Foreign, Ask, BillingClient):
    station = client.ClientPeriods.station
    send = client.ClientPeriods.send
    report = statements.PeriodTests.report

    def test_customer_visible_allocations_exclude_bank_proofs_and_require_ownership_on_both_legs(
        self,
    ):
        bill = self.approved(issue_on=self.date(-4))
        client_path = self.deliver(bill)
        actual = self.bill(bill)
        form = self.receipt(
            *self.bank(actual["lines"])["items"],
            bills=[dict(id=actual["id"], version=actual["version"])],
        )
        self.apply(form)
        copy = self.bill(bill)
        self.assertEqual(
            copy["lines"][0]["payments"][0]["bank_share"], dict(currency="CNY", amount="765.43")
        )
        charge = self.call("get", "charges/" + str(actual["lines"][0]["charge"]))
        self.assertEqual(charge["payments"][0]["bank_share"], dict(currency="CNY", amount="765.43"))
        answer = self.ask("Check payments and reversals", self.ask(bill["number"]), lang="en")
        event = answer["proof"]["rows"][0]
        self.assertEqual(event["value"], "USD 30.00")
        self.assertIn("Bank share CNY 765.43", event["note"])
        visible = self.retrieve(client_path)
        self.assertEqual(visible["events"][0]["event"], "fx_payment")
        self.assertNotIn("765.43", str(visible))
        bank = self.report(currency="CNY")
        item = self.create("statements", dict(bank["period"], digest=bank["digest"]))
        published = self.retrieve(self.send(item))
        self.assertEqual(published["report"]["history"][0]["cash_delta"], "765.43")
        for term in (form["terms"], form["reference"], form["evidence"]):
            self.assertNotIn(term, str(published))
            self.assertNotIn(term, str(visible))
        other = self.create("customers", dict(name="Another customer"))
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(customer_id=other["id"])
        self.assertFalse(self.station(item)["original"])


class Promises(Foreign, FollowCase):
    def test_customer_promise_uses_applied_currency_and_separate_bank_share(self):
        pk = self.issue()
        self.promise("90")

        def payment(ref, value, bank):
            data = dict(charge=pk, version=Charge.objects.get(pk=pk).version, amount=value)
            return self.apply(
                self.receipt(data, reference=ref, bank_amount=bank, paid_on=self.date())
            )

        payment("TX-1", "50", "351")
        state = self.lookup()["promise"]
        self.assertEqual(
            (state["paid"], state["remaining"], state["state"]), ("50.00", "40.00", "part")
        )
        self.assertEqual(state["receipts"][0]["bank_share"], dict(currency="CNY", amount="351.00"))
        group = payment("TX-2", "40", "283.69")
        done = self.lookup()["promise"]
        self.assertEqual(
            (done["paid"], done["remaining"], done["state"]), ("90.00", "0.00", "kept")
        )
        self.reverse(group)
        reopened = self.lookup()["promise"]
        self.assertEqual((reopened["paid"], reopened["remaining"]), ("50.00", "40.00"))
        self.assertTrue(reopened["receipts"][-1]["reversed"])
