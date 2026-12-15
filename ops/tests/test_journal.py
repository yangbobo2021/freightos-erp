# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Balance original-currency service records and preserve an independently reviewed cutoff."""

from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from ops.billing.models import AccountEntry, JournalPage, PeriodReview
from ops.models import Audit, Charge, Remittance, Role

from .test_funds import FundsCase


def assert_voucher(test, ledger, event, moves, **source):
    """Expect one exact set of signed postings for the given source."""
    matches = [
        row
        for row in ledger["results"]
        if row["event"] == event and all(row.get(k) == v for k, v in source.items())
    ]
    test.assertEqual(len(matches), 1, (event, source, matches))
    lines = matches[0]["lines"]
    test.assertCountEqual(
        [(r["account"], Decimal(r["debit"]), Decimal(r["credit"])) for r in lines],
        [(k, max(Decimal(v), 0), max(-Decimal(v), 0)) for k, v in moves.items()],
    )
    test.assertEqual(sum(map(Decimal, moves.values())), 0)
    return matches[0]


class JournalCase(FundsCase):
    def setUp(self):
        super().setUp()
        self.boss = self.member(Role.MANAGER)

    def journal(self, end=0, status=200, **filters):
        return self.call("get", "periods/current", dict(through=self.date(end), **filters), status)

    def copy(self, row, status=200, **filters):
        return self.call("get", f"periods/{row['id']}", filters, status)

    def accounts(self, data, code="USD", key="closing"):
        book = next(x for x in data["summary"]["books"] if x["currency"] == code)
        self.assertEqual(book["debit"], book["credit"])
        amounts = {row["account"]: row[key] for row in book["accounts"]}
        if key in ("opening", "closing"):
            self.assertEqual(sum(map(Decimal, amounts.values())), 0)
        return amounts

    def application(self, summary, **kwargs):
        return dict(
            dict(
                operation="close",
                through=summary["through"],
                digest=summary["digest"],
                reason="Reconciled to statements",
            ),
            **kwargs,
        )

    def submit_close(self, end=0):
        return self.create("periods", self.application(self.journal(end)["summary"]))

    def vote(self, row, decision="approve", status=200, user=None, **kwargs):
        self.use(user or self.boss, self.workspace)
        result = self.call(
            "post",
            f"periods/{row['id']}/decide",
            dict(decision=decision, digest=row["digest"], comment="Checked"),
            status,
            row["version"],
            **kwargs,
        )
        self.use(self.owner, self.workspace)
        return result

    def freeze(self, end=0):
        return self.vote(self.submit_close(end))

    def reopen(self, row, status=201):
        return self.call(
            "post",
            "periods",
            self.application(
                row, operation="reopen", target=row["id"], reason="Late supplier note"
            ),
            status,
        )

    def accrue(self, fee, n=-8, status=201):
        return self.call(
            "post",
            "accruals",
            dict(
                items=[fee], evidence="Cargo receipt", service_on=self.date(n), due_on=self.date(3)
            ),
            status,
        )

    def pay(self, fee, n, amount="12.34", status=200):
        return self.call(
            "post",
            f"charges/{fee['charge']}/pay",
            dict(amount=amount, paid_on=self.date(n), reference=f"PAY-{fee['charge']}"),
            status,
            fee["version"],
        )

    def posted(self, n=-8):
        x = self.charge()
        draft = self.create(
            "bills", self.draft(dict(x, tax="19.03"), issue_on=self.date(n), submit=True)
        )
        self.use(self.peer, self.workspace)
        bill = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        return bill, x

    def credit(self, bill, fee, n=-1, status=200, reference="C1"):
        return self.act(
            bill,
            "credit",
            status,
            issued_on=self.date(n),
            reason="Damage",
            reference=reference,
            evidence="Claim",
            kind="reduce",
            items=[dict(charge=fee["charge"], amount="12.4", tax="1.2")],
        )


class FreightJournal(JournalCase):
    def test_gross_tax_and_partial_credit_balance_by_currency_and_statement(self):
        bill, fee = self.posted()
        pending = self.credit(bill, fee)
        self.use(self.peer, self.workspace)
        self.act(pending, "decide", decision="approve", reason="Verified")
        self.use(self.owner, self.workspace)
        yen = self.invoice(ref="WON", currency="JPY", amount="7200")
        dinar = self.invoice(ref="KWD", currency="KWD", amount="0.019")
        results = self.journal()
        self.assertEqual(len(results["summary"]["books"]), 3)
        self.assertEqual(results["summary"]["lines"], 10)
        self.assertEqual(self.accounts(results, "JPY"), dict(payable="-7200", cost="7200"))
        self.assertEqual(self.accounts(results, "KWD"), dict(payable="-0.019", cost="0.019"))
        self.assertEqual(
            self.accounts(results), dict(receivable="153.38", sale="-135.55", sales_tax="-17.83")
        )
        summary = self.call(
            "get",
            "statements/period",
            dict(direction="AR", party=self.party, currency="USD", from_on=self.date(-15)),
        )["summary"]
        self.assertEqual(summary["closing"], self.accounts(results)["receivable"])
        self.assertEqual(Decimal(summary["tax"]), -Decimal(self.accounts(results)["sales_tax"]))
        one = self.journal(account="sales_tax", q="C1")
        self.assertEqual(one["summary"], results["summary"])
        self.assertEqual(one["count"], 1)
        item = one["results"][0]
        self.assertEqual(
            (item["event"], item["bill"], item["charge"]), ("credit", bill["id"], fee["charge"])
        )
        self.assertEqual(len(item["lines"]), 3)
        self.assertEqual(results["count"], 4)
        self.assertEqual(len(results["results"]), 4)
        assert_voucher(
            self,
            results,
            "invoice",
            dict(cost="7200", payable="-7200"),
            direction="AP",
            currency="JPY",
            charge=yen["charge"],
        )
        kwd = assert_voucher(
            self,
            results,
            "invoice",
            dict(cost="0.019", payable="-0.019"),
            direction="AP",
            currency="KWD",
            charge=dinar["charge"],
        )
        source = dict(direction="AR", currency="USD", charge=fee["charge"], bill=bill["id"])
        assert_voucher(
            self,
            results,
            "invoice",
            dict(receivable="165.78", sale="-146.75", sales_tax="-19.03"),
            **source,
        )
        self.assertEqual(
            assert_voucher(
                self,
                results,
                "credit",
                dict(receivable="-12.40", sale="11.20", sales_tax="1.20"),
                **source,
            ),
            item,
        )
        before = self.journal(-2)
        self.assertEqual(self.accounts(before)["sales_tax"], "-19.03")
        page = self.journal(-2, limit=1, page=2)
        self.assertEqual(page["summary"], before["summary"])
        self.assertEqual(page["results"], [before["results"][1]])
        filtered = self.journal(currency="KWD")
        self.assertEqual(filtered["count"], 1)
        self.assertEqual(filtered["results"], [kwd])
        self.assertEqual(filtered["summary"], results["summary"])

    def test_deposits_offset_reversal_and_refund_do_not_inflate_cash(self):
        deposit = self.record(self.approve(self.advance(direction="AR")), day=self.date(-10))
        fee = self.invoice(direction="AR")
        posted = self.offset(deposit, dict(fee, amount="90"), n=-2)
        self.assertEqual(
            self.accounts(self.journal(-1)),
            dict(cash="150.00", receivable="75.78", deposit="-60.00", sale="-165.78"),
        )
        self.assertEqual(self.journal(account="cash")["count"], 1)
        movement = self.remittance(posted, 1)
        self.call(
            "post", f"remittances/{movement['id']}/reverse", dict(reason="Reapply"), version=1
        )
        refund = self.post(self.order(posted), "refund", 201, **self.data("47.93"))
        returned = self.record(self.approve(refund), reference="RETURN")
        prepay = self.record(self.approve(self.advance()), day=self.date(-5), reference="VENDOR")
        vendor = self.invoice(ref="Receipt")
        used = self.offset(prepay, dict(vendor, amount="80"))
        data = self.journal()
        self.assertEqual(
            self.accounts(data),
            dict(
                cash="-47.93",
                receivable="165.78",
                deposit="-102.07",
                sale="-165.78",
                cost="165.78",
                payable="-85.78",
                prepaid="70.00",
            ),
        )
        self.assertEqual(self.journal(account="cash")["count"], 3)
        self.assertEqual(self.journal(event="restore")["results"][0]["funds"], posted["id"])
        self.assertEqual(self.journal(event="refund")["results"][0]["direction"], "AR")
        self.assertEqual(self.journal(event="offset")["count"], 2)
        self.assertEqual(self.journal(event="advance")["count"], 2)
        supplier_tx = self.remittance(used, 1)
        self.call(
            "post",
            f"remittances/{supplier_tx['id']}/reverse",
            dict(reason="Supplier returned payment"),
            version=1,
        )
        restored = self.order(prepay)
        self.assertEqual(restored["remaining"], "150.00")
        repay = self.post(restored, "refund", 201, **self.data("111.13"))
        incoming = self.record(self.approve(repay), reference="SUP-REFUND")
        self.assertEqual(self.order(prepay)["remaining"], "38.87")
        self.assertEqual(self.order(deposit)["remaining"], "102.07")
        final = self.journal()
        self.assertEqual(
            self.accounts(final),
            dict(
                cash="63.20",
                receivable="165.78",
                deposit="-102.07",
                sale="-165.78",
                cost="165.78",
                payable="-165.78",
                prepaid="38.87",
            ),
        )
        self.assertEqual(final["count"], 10)
        self.assertEqual(len(final["results"]), 10)
        for direction, base, offset, invoice, account, held, amount, bank, net, receipt in [
            ("AR", deposit, movement, fee, "receivable", "deposit", 90, returned, "-47.93", 150),
            (
                "AP",
                prepay,
                supplier_tx,
                vendor,
                "payable",
                "prepaid",
                -80,
                incoming,
                "111.13",
                -150,
            ),
        ]:
            origin = dict(direction=direction, currency="USD", shipment=self.jobs[0]["id"])
            gross = Decimal("165.78") * (1 if direction == "AR" else -1)
            item = "sale" if direction == "AR" else "cost"
            assert_voucher(
                self,
                final,
                "invoice",
                {account: gross, item: -gross},
                charge=invoice["charge"],
                day=self.date(-3),
                **origin,
            )
            source = dict(
                **origin, funds=base["id"], charge=invoice["charge"], remittance=offset["id"]
            )
            assert_voucher(
                self,
                final,
                "advance",
                dict(cash=receipt, **{held: -receipt}),
                **origin,
                funds=base["id"],
                remittance=base["moves"][0]["remittance"],
            )
            assert_voucher(self, final, "restore", {account: amount, held: -amount}, **source)
            assert_voucher(self, final, "offset", {account: -amount, held: amount}, **source)
            assert_voucher(
                self,
                final,
                "refund",
                {"cash": net, held: -Decimal(net)},
                **origin,
                funds=bank["id"],
                remittance=bank["moves"][0]["remittance"],
            )

    def test_reverse_issued_bills_and_void_single_fees_by_side_day_and_tax(self):
        for i, side in enumerate(("AR", "AP")):
            lines = [
                self.charge(n, direction=side, amount=value)
                for n, value in enumerate(("21.34", "44.97"))
            ]
            supplier = {"reference": "PU-5", "evidence": "Signed supplier original"} if i else {}
            draft = self.create(
                "bills",
                self.draft(
                    dict(lines[0], tax="1.21"),
                    dict(lines[1], tax="3.67"),
                    issue_on=self.date(-7),
                    submit=True,
                    **supplier,
                ),
            )
            self.use(self.peer, self.workspace)
            bill = self.act(draft, "approve")
            self.use(self.owner, self.workspace)
            individual = self.invoice(i, f"V-{side}", side, amount="15.73")
            pending = self.act(
                bill,
                "credit",
                kind="reverse",
                reference=f"FULL-{side}",
                issued_on=self.date(-1),
                reason="Original cancelled",
                evidence="Cancellation notice",
            )

            # Neither the request nor the previous side may offset this side.
            def events(end):
                return [x for x in self.journal(end)["results"] if x["direction"] == side]

            self.assertCountEqual(
                [(x["event"], x["charge"]) for x in events(0)],
                [("invoice", line["charge"]) for line in [*lines, individual]],
            )
            self.use(self.peer, self.workspace)
            approved = self.act(pending, "decide", decision="approve", reason="Agreed with issuer")
            self.use(self.owner, self.workspace)
            self.assertEqual(approved["state"], "void")
            charge = individual["charge"]
            result = self.call(
                "post",
                f"charges/{charge}/void",
                dict(reason="Duplicate reference"),
                version=individual["version"],
            )
            self.assertEqual(result["state"], "void")
            self.assertEqual([len(events(x)) for x in (-8, -7, -3, -1)], [0, 2, 3, 5])
            sign = 1 if side == "AR" else -1
            account, item, tax_code = (
                ("receivable", "sale", "sales_tax")
                if side == "AR"
                else ("payable", "cost", "cost_tax")
            )
            ledger = self.journal()
            self.assertEqual(len([x for x in ledger["results"] if x["direction"] == side]), 6)
            for n, fee, net, tax, gross in [
                (0, lines[0], "20.13", "1.21", "21.34"),
                (1, lines[1], "41.30", "3.67", "44.97"),
            ]:
                for event, day, direction in (("invoice", -7, sign), ("credit", -1, -sign)):
                    row = assert_voucher(
                        self,
                        ledger,
                        event,
                        {
                            account: direction * Decimal(gross),
                            item: -direction * Decimal(net),
                            tax_code: -direction * Decimal(tax),
                        },
                        currency="USD",
                        direction=side,
                        bill=bill["id"],
                        charge=fee["charge"],
                        shipment=self.jobs[n]["id"],
                        day=self.date(day),
                    )
                    if event == "credit":
                        self.assertEqual(
                            (row["reference"], row["correction"]),
                            (f"FULL-{side}", approved["credits"][0]["number"]),
                        )
            for event, day, direction in (("invoice", -3, sign), ("void", 0, -sign)):
                val = Decimal("15.73") * direction
                assert_voucher(
                    self,
                    ledger,
                    event,
                    {account: val, item: -val},
                    charge=charge,
                    shipment=self.jobs[i]["id"],
                    day=self.date(day),
                    currency="USD",
                    direction=side,
                    bill=None,
                )
        self.assertEqual(ledger["count"], 12)
        self.assertTrue(all(Decimal(x) == 0 for x in self.accounts(ledger).values()))

    def test_previously_accrued_cost_is_released_once_at_actual_invoice_or_withdrawal(self):
        fee = self.charge(direction="AP")
        first = self.accrue(dict(fee, amount="173.14"))["results"][0]
        past = self.journal(-5)
        self.assertEqual(self.accounts(past), dict(cost="173.14", accrued="-173.14"))
        previous = self.freeze(-5)
        draft = self.create(
            "bills",
            self.draft(
                dict(fee, amount="170.17", version=2, tax="2.43", reason="Adjustment"),
                issue_on=self.date(-1),
                submit=True,
                reference="SUP",
                evidence="Supplier bill",
            ),
        )
        self.use(self.peer, self.workspace)
        self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        other = self.charge(1, direction="AP")
        second = self.accrue(other, -3)["results"][0]
        self.call("post", f"accruals/{second['id']}/release", dict(reason="Not needed"), version=1)
        current = self.journal()
        self.assertEqual(
            self.accounts(current),
            dict(cost="167.74", accrued="0.00", payable="-170.17", cost_tax="2.43"),
        )
        previous_source = dict(
            direction="AP", currency="USD", shipment=self.jobs[0]["id"], charge=fee["charge"]
        )
        next_source = dict(
            direction="AP",
            currency="USD",
            shipment=self.jobs[1]["id"],
            charge=other["charge"],
            accrual=second["id"],
        )
        self.assertEqual(past["count"], 1)
        self.assertEqual(current["count"], 4)
        assert_voucher(
            self,
            past,
            "accrued",
            dict(cost="173.14", accrued="-173.14"),
            accrual=first["id"],
            **previous_source,
        )
        assert_voucher(
            self,
            current,
            "cleared",
            dict(cost="-173.14", accrued="173.14"),
            accrual=first["id"],
            reference="SUP",
            **previous_source,
        )
        assert_voucher(
            self,
            current,
            "invoice",
            dict(cost="167.74", cost_tax="2.43", payable="-170.17"),
            bill=draft["id"],
            **previous_source,
        )
        assert_voucher(
            self, current, "accrued", dict(cost="165.78", accrued="-165.78"), **next_source
        )
        assert_voucher(
            self, current, "released", dict(cost="-165.78", accrued="165.78"), **next_source
        )
        self.assertEqual(self.accounts(current, key="opening")["cost"], "173.14")
        self.assertEqual(self.copy(previous)["summary"], past["summary"])
        self.assertEqual(self.copy(previous)["results"], past["results"])
        self.assertEqual(self.journal()["summary"]["previous"], previous["id"])

    def test_register_access_precision_and_archived_workbook(self):
        self.invoice(ref="=1+5", currency="KWD", amount="415.741")
        self.invoice(ref="YEN", currency="JPY", amount="673")
        saved = self.freeze()
        self.use(self.member(Role.AUDITOR), self.workspace)
        row = self.copy(saved, limit=1)
        self.assertFalse(row["can_reopen"])
        url = f"/api/periods/{saved['id']}/"
        res = self.client.get(
            url, dict(export=1, digest=saved["digest"], limit=1, lang="en", currency="JPY")
        )
        self.assertEqual(res.status_code, 200)
        book = load_workbook(BytesIO(b"".join(res.streaming_content)))
        self.assertEqual(book.sheetnames, ["Currency totals", "Balances", "Journal"])
        self.assertEqual(book["Currency totals"].max_row, 4)
        self.assertEqual(book["Journal"].max_row, 6)
        self.assertEqual({r[4].value for r in list(book["Journal"].rows)[2:]}, {"JPY", "KWD"})
        self.assertTrue(all(c.data_type != "f" for r in book["Journal"].rows for c in r))
        self.assertIn(415.741, [r[6].value for r in list(book["Journal"].rows)[2:]])
        book.close()
        self.reopen(saved, 403)
        self.copy(saved, 409, export=1, digest="b" * 64)
        self.use(self.member(Role.SALES), self.workspace)
        self.journal(status=403)
        self.call("get", "periods", status=403)
        self.copy(saved, 403)
        self.use(self.owner, self.remote)
        self.copy(saved, 404)
        self.assertFalse(self.journal()["active"])
        self.assertEqual(self.journal()["count"], 0)
        self.reopen(saved, 409)


class PeriodControls(JournalCase):
    def test_preview_approval_and_archive_reject_changes_without_losing_work(self):
        before = self.journal()
        form = self.application(before["summary"])
        self.invoice()
        self.call("post", "periods", form, 409)
        self.assertFalse(PeriodReview.objects.exists())
        self.assertFalse(JournalPage.objects.exists())
        key = str(uuid4())
        form = self.application(self.journal()["summary"])
        row = self.create("periods", form, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.create("periods", form, HTTP_IDEMPOTENCY_KEY=key), row)
        self.assertTrue(row["can_withdraw"])
        self.call("post", "periods", form, 409)
        self.vote(row, status=403, user=self.owner)
        self.vote(row, status=403, user=self.peer)
        self.vote(row, "withdraw", 403)
        self.assertEqual(self.journal()["pending"]["id"], row["id"])
        self.invoice(1, "LATE")
        self.vote(row, status=409)
        self.assertEqual(self.copy(row)["count"], 1)
        self.assertEqual(self.journal()["count"], 2)
        declined = self.vote(row, "reject")
        self.assertEqual(declined["state"], "rejected")
        self.assertFalse(self.journal()["active"])
        self.vote(row, status=409)
        application = self.submit_close()
        self.vote(application, "withdraw", user=self.owner)
        current = self.submit_close()
        first = self.vote(current, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(first, self.vote(current, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(self.journal()["active"]["id"], first["id"])
        self.assertEqual(
            Audit.objects.filter(resource="periodreview", action="close_approved").count(), 1
        )
        self.assertFalse(self.journal()["can_submit"])
        self.call("post", "periods", self.application(self.copy(first)["summary"]), 409)
        self.assertEqual(self.journal()["active"]["id"], first["id"])
        self.assertFalse(PeriodReview.objects.filter(state="pending").exists())
        self.assertEqual(PeriodReview.objects.filter(state="approved").count(), 1)
        self.journal(-1, status=409)
        self.journal(1, status=400)
        self.assertEqual(self.copy(row)["review"]["state"], "rejected")
        self.assertEqual(self.copy(row)["summary"]["count"], 1)

    def test_only_top_close_can_reopen_and_the_old_versions_still_balance(self):
        self.invoice()
        oldest = self.freeze(-3)
        before = self.copy(oldest)
        fee = self.charge(1, direction="AR")
        path = f"charges/{fee['charge']}/invoice"
        payload = dict(invoice="AR-2", due_on=self.date(1), issue_on=self.date(-1))
        self.call("post", path, payload, version=1)
        last = self.freeze(-1)
        old_last = self.copy(last)
        self.reopen(oldest, 409)
        request = self.reopen(last)
        self.vote(request, status=403, user=self.owner)
        self.assertEqual(self.journal()["active"]["id"], last["id"])
        self.vote(request)
        self.assertEqual(self.journal()["active"]["id"], oldest["id"])
        self.assertEqual(self.copy(request)["summary"], old_last["summary"])
        self.reopen(last, 409)
        another = self.charge(1, direction="AP")
        actual = f"charges/{another['charge']}/invoice"
        self.call("post", actual, dict(payload, invoice="SUP-2", issue_on=self.date(-3)), 400, 1)
        self.call("post", actual, dict(payload, invoice="SUP-2"), version=1)
        self.assertEqual(self.journal()["count"], 2)
        replacement = self.freeze(-1)
        self.assertNotEqual(replacement["digest"], last["digest"])
        updated = self.copy(replacement)
        self.assertEqual(updated["count"], 2)
        self.assertEqual(
            {r["charge"] for r in updated["results"]}, {fee["charge"], another["charge"]}
        )
        self.assertEqual(self.copy(last)["summary"], old_last["summary"])
        self.assertEqual(self.copy(last)["results"], old_last["results"])
        self.vote(self.reopen(replacement))
        self.vote(self.reopen(oldest))
        self.assertFalse(self.journal()["active"])
        self.assertEqual(self.journal()["count"], 3)
        for version, archive in [(oldest, before), (last, old_last), (replacement, updated)]:
            row = self.copy(version)
            self.assertEqual(row["review"]["id"], version["id"])
            self.assertEqual(row["review"]["digest"], version["digest"])
            self.assertEqual(row["summary"], archive["summary"])
            self.assertEqual(row["results"], archive["results"])
        self.assertEqual(
            self.call("get", "periods", dict(operation="reopen", state="approved"))["count"], 3
        )
        self.assertEqual(self.accounts(self.journal())["payable"], "-331.56")

    def test_cutoff_blocks_all_origins_including_an_earlier_inferred_date(self):
        posted, a = self.posted()
        issued = self.invoice()
        inferred = self.charge()
        path = f"charges/{inferred['charge']}"
        self.call(
            "post", path + "/invoice", dict(invoice="Late proof", due_on=self.date(2)), version=1
        )
        fee = self.charge(direction="AP")
        advance = self.approve(self.advance())
        locked = self.freeze(-2)
        frozen = self.copy(locked)
        data = self.application(frozen["summary"])
        self.assertEqual(data["through"], self.date(-2))
        self.credit(posted, a, -2, 400)
        self.accrue(fee, -2, 400)
        self.record(advance, day=self.date(-2), status=400)
        self.pay(issued, -2, status=400)
        self.pay(dict(inferred, version=2), -3, status=400)
        self.assertEqual(
            AccountEntry.objects.get(charge_id=inferred["charge"]).effective_on, self.today
        )
        self.assertFalse(Remittance.objects.exists())
        self.assertEqual(self.order(advance)["state"], "approved")
        self.call(
            "post",
            "bills",
            self.draft(
                fee, reference="V1", evidence="Invoice", issue_on=self.date(-4), submit=True
            ),
            400,
        )
        self.call(
            "post",
            f"charges/{fee['charge']}/invoice",
            dict(invoice="V2", issue_on=self.date(-4), due_on=self.date(2)),
            400,
            1,
        )
        self.assertEqual(Charge.objects.get(pk=fee["charge"]).state, "estimated")
        self.accrue(fee, -1)
        self.pay(issued, -1)
        self.record(advance, day=self.date())
        self.credit(posted, a, 0)
        self.assertEqual(self.copy(locked)["summary"]["count"], 2)
        self.assertEqual(self.journal()["summary"]["count"], 4)
        updated = dict(fee, version=2)
        pending = self.create(
            "bills",
            self.draft(
                updated, reference="V1", evidence="Invoice", issue_on=self.date(-1), submit=True
            ),
        )
        self.assertEqual(
            (pending["state"], pending["lines"][0]["charge"]), ("review", fee["charge"])
        )
        self.assertEqual(self.act(pending, "cancel", reason="Issue directly")["state"], "cancelled")
        result = self.call(
            "post",
            f"charges/{fee['charge']}/invoice",
            dict(invoice="V2", issue_on=self.date(-1), due_on=self.date(2)),
            version=2,
        )
        self.assertEqual((result["id"], result["state"]), (fee["charge"], "invoiced"))
        current = self.journal()
        self.assertCountEqual(
            [x["event"] for x in current["results"] if x.get("charge") == fee["charge"]],
            ["accrued", "cleared", "invoice"],
        )
        assert_voucher(
            self,
            current,
            "invoice",
            dict(cost="165.78", payable="-165.78"),
            charge=fee["charge"],
            day=self.date(-1),
            reference="V2",
        )
        self.assertEqual(current["count"], 6)
        original = self.copy(locked)
        self.assertEqual(original["summary"], frozen["summary"])
        self.assertEqual(original["results"], frozen["results"])

    def test_cutoff_applies_to_both_offsets_and_both_returns_before_open_posting(self):
        sources = []
        for n, side in enumerate(("AR", "AP")):
            base = self.record(
                self.approve(self.advance(direction=side, shipment=self.jobs[n]["id"])),
                day=self.date(-6),
                reference="ADV-" + side,
            )
            fee = self.invoice(n, "INV-" + side, side)
            sources.append((side, base, fee))
        closed = self.freeze(-2)
        locked = self.copy(closed)
        self.assertEqual(locked["count"], 4)
        for side, base, fee in sources:
            allocation = dict(fee, amount="42.75")
            initial = self.order(base)
            for day in (-2, -3):
                denied = self.offset(base, allocation, n=day, status=400)
                self.assertIn(self.date(-2), str(denied))
            self.assertEqual(self.order(base), initial)
            self.assertEqual(self.journal(event="offset")["count"], 0 if side == "AR" else 1)
            self.assertEqual(self.copy(closed)["results"], locked["results"])
            used = self.offset(base, allocation, n=-1)
            self.assertEqual(used["remaining"], "107.25")
            paid = self.remittance(used, 1)
            auth = self.approve(self.post(used, "refund", 201, **self.data("36.53")))
            before = self.order(base)
            for day in (-2, -3):
                denied = self.record(auth, reference="RET-" + side, day=self.date(day), status=400)
                self.assertIn(self.date(-2), str(denied))
            self.assertEqual(self.order(base), before)
            self.assertEqual(
                (self.order(auth)["state"], self.order(auth)["moves"]), ("approved", [])
            )
            self.assertEqual(self.journal(event="refund")["count"], 0 if side == "AR" else 1)
            self.assertEqual(self.copy(closed)["results"], locked["results"])
            returned = self.record(auth, reference="RET-" + side, day=self.date(-1))
            self.assertEqual(self.order(base)["remaining"], "70.72")
            account, held, sign = (
                ("receivable", "deposit", 1) if side == "AR" else ("payable", "prepaid", -1)
            )
            value = sign * Decimal("42.75")
            refund = sign * Decimal("36.53")
            current = self.journal()
            assert_voucher(
                self,
                current,
                "offset",
                {account: -value, held: value},
                direction=side,
                day=self.date(-1),
                currency="USD",
                funds=base["id"],
                charge=fee["charge"],
                remittance=paid["id"],
            )
            assert_voucher(
                self,
                current,
                "refund",
                {"cash": -refund, held: refund},
                direction=side,
                day=self.date(-1),
                currency="USD",
                funds=auth["id"],
                remittance=returned["moves"][0]["remittance"],
            )
        self.assertEqual(
            (current["count"], len(current["results"]), Remittance.objects.count()), (4, 4, 6)
        )
        again = self.copy(closed)
        self.assertEqual(
            (again["results"], again["summary"]), (locked["results"], locked["summary"])
        )

    def test_inferred_dates_require_acknowledgement_and_locked_offsets_cannot_be_reversed(self):
        advance = self.record(self.approve(self.advance()), day=self.date(-5))
        fee = self.invoice()
        self.offset(advance, dict(fee, amount="25"), n=-2)
        other = self.charge(1)
        self.call(
            "post",
            f"charges/{other['charge']}/invoice",
            dict(invoice="Approx", due_on=self.date()),
            version=1,
        )
        data = self.journal(inferred=1)
        self.assertEqual(data["count"], 1)
        (unknown,) = data["results"]
        self.assertTrue(unknown["inferred"])
        self.assertEqual(
            (unknown["event"], unknown["charge"], unknown["shipment"], unknown["day"]),
            ("invoice", other["charge"], self.jobs[1]["id"], self.date()),
        )
        today = self.application(data["summary"])
        self.call("post", "periods", today, 400)
        request = self.create("periods", dict(today, acknowledged=True))
        self.assertTrue(request["acknowledged"])
        saved = self.vote(request)
        movement = self.remittance(self.order(advance), 1)
        self.call("post", f"remittances/{movement['id']}/reverse", dict(reason="Refund"), 400, 1)
        self.assertEqual(self.order(advance)["remaining"], "125.00")
        self.call("post", f"charges/{other['charge']}/void", dict(reason="Duplicate"), 400, 2)
        self.assertEqual(self.copy(saved)["summary"], data["summary"])

    def test_reviewing_documents_due_by_cutoff_blocks_closure_and_late_approval(self):
        bill, fee = self.posted()
        saved = self.journal()["summary"]

        def blocked(pending, *items):
            if pending:
                self.vote(pending, status=409)
                snapshot = self.copy(pending)
                self.assertEqual(snapshot["review"]["state"], "pending")
            else:
                self.call("post", "periods", self.application(saved), 409)
                self.assertFalse(PeriodReview.objects.exists())
                snapshot = self.journal()
            blockers = snapshot["blockers"]
            self.assertEqual(blockers["count"], len(items))
            self.assertCountEqual([(x["event"], x["bill"]) for x in blockers["items"]], items)

        for review in (False, True):
            pending = self.submit_close() if review else None
            adjusting = self.credit(bill, fee, reference="C2" if pending else "C1")
            blocked(pending, ("credit", bill["id"]))
            to_review = self.create("bills", self.draft(self.charge(1), submit=True))
            blocked(pending, ("credit", bill["id"]), ("invoice", to_review["id"]))
            bill = self.act(adjusting, "decide", decision="withdraw", reason="Needs receipt")
            blocked(pending, ("invoice", to_review["id"]))
            self.use(self.peer, self.workspace)
            returned = self.act(to_review, "reject", reason="Invalid")
            self.assertEqual(returned["state"], "returned")
            self.use(self.owner, self.workspace)
            self.assertEqual(self.journal()["blockers"]["count"], 0)
        self.vote(pending)
        self.assertEqual(self.copy(pending)["review"]["state"], "approved")

    def test_newer_reversals_keep_closed_original_allocations_and_saved_version(self):
        fee = self.invoice()
        self.pay(fee, -1)
        locked = self.freeze(-1)
        old = self.copy(locked)
        self.call(
            "post",
            f"remittances/{Remittance.objects.get().pk}/reverse",
            dict(reason="Mismatch"),
            version=1,
        )
        history = self.copy(locked)
        self.assertEqual(old["results"], history["results"])
        self.assertEqual(old["summary"], history["summary"])
        current = self.journal()
        self.assertEqual([v["event"] for v in current["results"]], ["reversal"])
        self.assertEqual(self.accounts(current, key="opening")["payable"], "-153.44")
        self.assertEqual(self.accounts(current)["payable"], "-165.78")
        self.assertEqual(self.accounts(current)["cash"], "0.00")

    def test_same_currency_receipt_and_payout_reverse_in_the_open_period(self):
        sources = []
        for index, (direction, amount, account, cash) in enumerate(
            [
                ("AP", "12.34", "payable", Decimal("-12.34")),
                ("AR", "18.06", "receivable", Decimal("18.06")),
            ]
        ):
            fee = self.invoice(index, f"LOCAL-{direction}", direction)
            self.pay(fee, -1, amount)
            reference = f"PAY-{fee['charge']}"
            transfer = Remittance.objects.get(reference=reference)
            source = dict(
                charge=fee["charge"],
                shipment=self.jobs[index]["id"],
                direction=direction,
                currency="USD",
                reference=reference,
                remittance=transfer.pk,
            )
            sources.append((source, account, cash))
        closed = self.freeze(-1)
        original = self.copy(closed)
        self.assertEqual(len(original["results"]), 4)
        for source, account, cash in sources:
            assert_voucher(
                self,
                original,
                "payment",
                {"cash": cash, account: -cash},
                day=self.date(-1),
                **source,
            )
            self.call(
                "post",
                f"remittances/{source['remittance']}/reverse",
                dict(reason="Reconcile bank statement"),
                version=1,
            )
        current = self.journal()
        self.assertEqual(len(current["results"]), 2)
        for source, account, cash in sources:
            assert_voucher(
                self, current, "reversal", {"cash": -cash, account: cash}, day=self.date(), **source
            )
        self.assertEqual(self.accounts(current)["cash"], "0.00")
        saved = self.copy(closed)
        for key in ("results", "summary"):
            self.assertEqual(saved[key], original[key])

    def test_cross_page_review_finds_last_charge_and_rechecks_archived_vouchers(self):
        for block in range(2):
            lines = [self.charge(item=f"Handling {block}-{i}", amount="0.01") for i in range(84)]
            draft = self.create("bills", self.draft(*lines, submit=True))
            self.use(self.peer, self.workspace)
            self.act(draft, "approve")
            self.use(self.owner, self.workspace)
        current = self.journal(page=7)
        self.assertEqual((current["count"], len(current["results"])), (168, 18))
        frozen = self.freeze()
        self.assertEqual(JournalPage.objects.filter(period_id=frozen["id"]).count(), 2)
        copy = self.copy(frozen, page=7)
        self.assertEqual(copy["results"], current["results"])
        self.assertEqual(self.accounts(copy)["receivable"], "1.68")
        hit = self.copy(frozen, q="Handling 1-83")
        self.assertEqual(hit["count"], 1)
        self.assertEqual(hit["results"][0]["charge"], lines[-1]["charge"])
        # Simulate an incomplete archive during recovery. Do not silently present it as audited.
        JournalPage.objects.filter(period_id=frozen["id"], sequence=2).update(rows=[])
        self.copy(frozen, 409)
        self.reopen(frozen, 409)


class CloseAssistance(JournalCase):
    def ask(self, text, previous=None, status=200, **fields):
        if previous:
            fields["context"] = previous["proof"]["context"]
        return self.call("post", "assist", dict(question=text, **fields), status)

    def test_local_close_review_tracks_charge_evidence_and_only_eligible_approvers(self):
        fee = self.charge()
        self.call(
            "post",
            f"charges/{fee['charge']}/invoice",
            dict(invoice="UNCERTAIN", due_on=self.date(-7)),
            version=1,
        )
        end = self.date(-3)
        result = self.ask(f"请直接帮我锁账到 {end}")
        self.assertEqual(result["mode"], "local")
        self.assertIn("推定日期", result["answer"])
        self.assertEqual(result["proof"]["to"], f"/periods?through={end}")
        self.assertIn("UNCERTAIN", str(result["proof"]["rows"]))
        self.assertFalse(PeriodReview.objects.exists())
        form = self.application(self.journal(-3)["summary"], acknowledged=True)
        pending = self.create("periods", form)

        def review():
            return self.call(
                "get", "decisions", dict(scope="review", group="money", q=pending["number"])
            )["results"]

        self.assertFalse(review())
        self.use(self.peer, self.workspace)
        self.assertFalse(review())
        self.use(self.boss, self.workspace)
        self.assertEqual([p["path"] for p in review()], [f"/periods/{pending['id']}"])
        self.use(self.owner, self.workspace)
        self.invoice()
        change = self.ask("再查一次", result)
        self.assertIn("不一致", change["answer"])
        self.assertIn("已变化", str(change["proof"]["notes"]))
        self.assertIn(pending["number"], str(change["proof"]["rows"]))
        self.assertEqual(change["proof"]["to"], result["proof"]["to"])
        self.vote(pending, "reject")
        self.use(self.boss, self.workspace)
        self.assertFalse(review())
        self.use(self.owner, self.workspace)
        accepted = self.create(
            "periods", self.application(self.journal(-3)["summary"], acknowledged=True)
        )
        self.vote(accepted)
        locked = self.ask("再查一次", result)
        self.assertEqual(locked["proof"]["to"], f"/periods/{accepted['id']}")
        self.assertIn("已变化", str(locked["proof"]["notes"]))
        self.assertIn("已在锁定期间", locked["answer"])
        self.ask("能锁账吗", shipment=self.jobs[0]["id"], status=400)
        self.ask("明天锁账", status=400)
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.assertIn(
            "locked", self.ask(f"Can we close the books through {end}?", lang="en")["answer"]
        )
        self.ask("再查一次", result, 403)
        self.use(self.member(Role.SALES), self.workspace)
        self.ask("可以锁账吗", status=403)

    def test_pending_bill_has_direct_link_and_future_documents_do_not_block_yesterday(self):
        bill = self.create("bills", self.draft(self.charge(), submit=True))
        answered = self.ask("Can we close the period today?", lang="en")
        self.assertIn("Cannot close", answered["answer"])
        self.assertIn("Cannot close", self.ask("May I close the books?", lang="en")["answer"])
        self.assertEqual(answered["proof"]["rows"][0]["to"], f"/bills/{bill['id']}")
        yesterday = self.ask("昨天可以锁账吗？", answered)
        self.assertIn("未发现阻止", yesterday["answer"])
        self.assertEqual(yesterday["proof"]["to"], "/periods?through=" + self.date(-1))
        self.assertFalse(PeriodReview.objects.exists())
