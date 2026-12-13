# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check reporting against signed voucher movements, not current invoice flags."""

from decimal import Decimal

from ops.models import Charge, Role

from . import test_saved as saved
from .test_journal import JournalCase
from .test_profit import EarningsCase, values
from .test_questions import Ask


class Activity(Ask, JournalCase):
    book = saved.Workbooks.book

    def activity(self, start=-30, end=0, **fields):
        return self.call(
            "get",
            "performance",
            dict(report="postings", from_on=self.date(start), through=self.date(end), **fields),
        )

    def test_questions_trace_allocations_not_unrelated_issues_and_keep_three_dates_distinct(self):
        line = self.invoice(direction="AR")
        for n in range(7):
            self.invoice(ref=f"VR{n}")
        tx = self.create(
            "remittances",
            dict(
                reference="CREDIT-TICKET",
                paid_on=self.date(-1),
                amount="30.00",
                items=[dict(line, amount="30.00")],
            ),
        )
        q = self.ask("近7天美元应收已经核销了多少，按凭证类型")
        proof = q["proof"]
        self.assertEqual(proof["report"]["scope"]["by"], "effective")
        self.assertEqual(proof["report"]["value"], "30.00")
        self.assertEqual(proof["report"]["sample"], 1)
        self.assertEqual(proof["report"]["total"], 9)
        records = proof["records"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["to"], "/remittances/" + str(tx["id"]))
        self.assertEqual(records[0]["value"], "USD 30.00")
        for part in ("CREDIT-TICKET", self.date(-1), self.jobs[0]["number"], "收付"):
            self.assertIn(part, records[0]["note"])
        self.assertIn("凭证生效日", q["answer"])
        for text, report, metric, basis, amount in (
            ("今天应收净核销", "postings", "settled_AR", "effective", "0.00"),
            ("昨天的收款金额", "postings", "cash_AR", "effective", "30.00"),
            ("按费用登记日查今天应收已核销", "costs", "settled_AR", "created", "30.00"),
            ("今天的应收余额", "aging", "balance", "close", "135.78"),
            ("按开账日查今天应收已核销", "costs", "settled_AR", "issued", "0.00"),
        ):
            reply = self.ask(text)
            summary = reply["proof"]["report"]
            self.assertEqual(
                (
                    summary["scope"]["report"],
                    summary["metric"],
                    summary["scope"]["by"],
                    summary["value"],
                ),
                (report, metric, basis, amount),
                text,
            )
        self.use(self.member(Role.PRICING), self.workspace)
        self.ask("昨天的美元收款金额", status=403)

    def test_query_distinguishes_cash_from_applying_an_advance_and_currency_choice(self):
        self.record(self.approve(self.advance(currency="EUR")), day=self.date(-4))
        deposit = self.record(
            self.approve(self.advance(direction="AR")), day=self.date(-4), reference="USD-ADV"
        )
        fee = self.invoice(direction="AR")
        self.offset(deposit, dict(fee, amount="90"), n=-1)
        r = self.ask("Net customer receipts in the last 7 days by customer", lang="en")
        self.assertEqual(set(r["proof"]["options"]), {"EUR", "USD"})
        usd = self.ask("USD", r, lang="en")
        self.assertEqual(usd["proof"]["report"]["value"], "150.00")
        self.assertEqual(usd["proof"]["report"]["scope"]["currency"], "USD")
        allocated = self.ask("Settled AR by voucher event", usd, lang="en")
        self.assertEqual(allocated["proof"]["report"]["value"], "90.00")
        self.assertEqual(allocated["proof"]["report"]["metric"], "settled_AR")
        self.assertIn("Applied advance", str(allocated["proof"]["records"]))
        outstanding = self.ask("Outstanding receivables in USD", lang="en")
        self.assertEqual(outstanding["proof"]["report"]["value"], "75.78")
        self.assertFalse(self.ask("EUR", allocated)["proof"]["records"])

    def test_receipt_of_prior_charge_and_its_later_reversal_belong_to_different_days(self):
        main = self.invoice(direction="AR")
        extra = self.invoice(1, direction="AR", ref="INV-A")
        payment = self.create(
            "remittances",
            dict(
                reference="ONE-WIRE",
                paid_on=self.date(-1),
                amount="170.00",
                items=[dict(main, amount="160.00"), dict(extra, amount="10.00")],
            ),
        )
        posted = self.activity(-1, -1, metric="settled_AR")
        self.assertEqual(posted["current"]["count"], 2)
        for key, value in dict(
            cash="170.00",
            inflow="170.00",
            outflow="0.00",
            cash_AR="170.00",
            settled_AR="170.00",
            billed_AR="0.00",
            change_AR="-170.00",
            transfers="1",
        ).items():
            self.assertEqual(values(posted)[key], value, key)
        self.assertEqual(
            {row["href"] for row in posted["results"]}, {"/remittances/" + str(payment["id"])}
        )
        only = self.activity(-1, -1, f_job=str(self.jobs[1]["id"]))
        self.assertEqual(values(only)["cash"], "10.00")
        self.call(
            "post",
            f"remittances/{payment['id']}/reverse",
            dict(reason="Wrong currency"),
            version=payment["version"],
        )
        self.assertEqual(self.activity(-1, -1, metric="settled_AR")["digest"], posted["digest"])
        today = self.activity(0)
        self.assertEqual(values(today)["cash"], "-170.00")
        self.assertEqual(values(today)["outflow"], "170.00")
        self.assertEqual(values(today)["applied_AR"], "0.00")
        self.assertEqual(values(today)["settled_AR"], "-170.00")
        self.assertEqual(values(today)["reversed_AR"], "170.00")
        self.assertEqual(values(today, "previous")["settled_AR"], "170.00")
        both = self.activity()
        self.assertEqual(values(both)["settled_AR"], "0.00")
        self.assertEqual(values(both)["change_AR"], "331.56")
        self.assertEqual(values(both)["transfers"], "1")
        self.assertEqual(values(both)["cash"], "0.00")
        self.assertEqual(self.accounts(self.journal())["receivable"], values(both)["change_AR"])

    def test_deposits_offsets_refunds_and_restored_allocations_balance_separately(self):
        deposit = self.record(self.approve(self.advance(direction="AR")), day=self.date(-10))
        fee = self.invoice(direction="AR")
        applied = self.offset(deposit, dict(fee, amount="90"), n=-2)
        result = self.activity(-2, -2, group="event")
        for key, v in dict(
            settled_AR="90.00", offset_AR="90.00", cash="0.00", transfers="0"
        ).items():
            self.assertEqual(values(result)[key], v)
        self.assertEqual(result["groups"][0]["key"], "offset")
        movement = self.remittance(applied, 1)
        self.call(
            "post", f"remittances/{movement['id']}/reverse", dict(reason="Reapply"), version=1
        )
        refund = self.post(self.order(applied), "refund", 201, **self.data("47.93"))
        self.record(self.approve(refund), reference="RETURN")
        prepay = self.record(self.approve(self.advance()), day=self.date(-5), reference="VENDOR")
        vendor = self.invoice(ref="Vendor")
        self.offset(prepay, dict(vendor, amount="80"))
        all_rows = self.activity()
        money = values(all_rows)
        for key, v in dict(
            advance_AR="102.07",
            advance_AP="150.00",
            settled_AR="0.00",
            settled_AP="80.00",
            offset_AR="0.00",
            offset_AP="80.00",
            cash="-47.93",
            inflow="150.00",
            outflow="197.93",
            cash_AR="102.07",
            cash_AP="150.00",
            change_AR="165.78",
            change_AP="85.78",
            transfers="3",
        ).items():
            self.assertEqual(money[key], v, key)
        accounts = self.accounts(self.journal())
        self.assertEqual(accounts["cash"], money["cash"])
        self.assertEqual(accounts["receivable"], money["change_AR"])
        self.assertEqual(Decimal(accounts["payable"]), -Decimal(money["change_AP"]))
        only = self.activity(f_event="restore")
        self.assertEqual(values(only)["settled_AR"], "-90.00")
        self.assertEqual(values(only)["cash"], "0.00")
        self.assertTrue(
            any(
                href == "/funds/" + str(applied["id"])
                for _, _, href in only["results"][0]["details"]
            )
        )

    def test_sales_credit_tax_and_issued_amounts_preserve_source_currency_and_date(self):
        bill, fee = self.posted()
        pending = self.credit(bill, fee)
        self.use(self.peer, self.workspace)
        self.act(pending, "decide", decision="approve", reason="Verified")
        self.use(self.owner, self.workspace)
        self.invoice(ref="JPY1", currency="JPY", amount="7500")
        self.invoice(ref="KWD1", currency="KWD", amount="0.019")
        issued = self.activity(-8, -8, currency="USD")
        self.assertEqual(values(issued)["billed_AR"], "165.78")
        self.assertEqual(values(issued)["tax_AR"], "19.03")
        self.assertEqual(values(issued)["reduced_AR"], "0.00")
        all_rows = self.activity(currency="USD", group="event")
        self.assertEqual(values(all_rows)["net_billed_AR"], "153.38")
        self.assertEqual(values(all_rows)["reduced_AR"], "12.40")
        self.assertEqual(values(all_rows)["tax_AR"], "17.83")
        self.assertEqual(values(self.activity(currency="JPY"))["billed_AP"], "7500")
        self.assertEqual(values(self.activity(currency="KWD"))["billed_AP"], "0.019")
        self.assertTrue(
            all(
                any(href == "/bills/" + str(bill["id"]) for _, _, href in row["details"])
                for row in all_rows["results"]
            )
        )
        book = self.book(all_rows, "en")
        content = [str(cell.value) for table in book for line in table for cell in line]
        self.assertTrue(any("Billing and settlement activity" in v for v in content))
        self.assertIn("Voucher event", content)
        self.assertTrue(any("153.38" in v for v in content))

    def test_subsequent_void_does_not_hide_the_original_or_its_currency(self):
        fee = self.charge(currency="KWD", amount="20.176")
        issued = self.call(
            "post",
            f"charges/{fee['charge']}/invoice",
            dict(invoice="Inv", due_on=self.date(-7)),
            version=1,
        )
        self.call(
            "post",
            f"charges/{fee['charge']}/void",
            dict(reason="Duplicate"),
            version=issued["version"],
        )
        r = self.activity()
        self.assertEqual(r["scope"]["currency"], "KWD")
        self.assertEqual(values(r)["billed_AR"], "20.176")
        self.assertEqual(values(r)["reduced_AR"], "20.176")
        self.assertEqual(values(r)["change_AR"], "0.000")
        self.assertEqual(values(r)["inferred"], "1")
        prior = self.activity(-7, -7)
        self.assertEqual(values(prior)["change_AR"], "20.176")
        self.assertIn("Inferred date", str(prior["results"][0]["details"]))

    def test_standalone_advance_supplies_currency_but_not_any_invoice_or_application(self):
        self.record(self.approve(self.advance(currency="EUR", direction="AR")), day=self.date(-1))
        self.assertFalse(Charge.objects.exists())
        r = self.activity()
        self.assertEqual(r["scope"]["currency"], "EUR")
        self.assertEqual(values(r)["cash"], "150.00")
        self.assertEqual(values(r)["settled_AR"], "0.00")
        self.assertEqual(values(r)["billed_AR"], "0.00")
        self.use(self.owner, self.remote)
        self.assertEqual(self.activity()["current"]["count"], 0)

    def test_the_report_obeys_register_access_including_metadata_and_downloads(self):
        self.invoice()
        report = self.activity()
        for role in (Role.SALES, Role.PRICING, Role.OPS, Role.AUDITOR, Role.FINANCE):
            self.use(self.member(role), self.workspace)
            allowed = role in {Role.AUDITOR, Role.FINANCE}
            names = {r["key"] for r in self.call("get", "performance", {"meta": 1})["reports"]}
            self.assertEqual("postings" in names, allowed)
            self.call("get", "performance", report["scope"], 200 if allowed else 400)
            if not allowed:
                self.call(
                    "get",
                    "performance",
                    dict(report["scope"], export="xlsx", digest=report["digest"]),
                    400,
                )


class ValuedActivity(EarningsCase):
    def test_fixed_rate_uses_the_same_vouchers_and_requires_all_included_currencies(self):
        table = self.rate()
        for code, amount in (("USD", "120"), ("JPY", "18000")):
            self.invoice(currency=code, amount=amount, ref=code)
        joint = self.report("postings", currency="EUR", sheet=table)
        self.assertEqual(values(joint)["billed_AP"], "200.00")
        self.assertEqual(joint["finance"]["basis"]["id"], table)
        self.invoice(currency="GBP", amount="50", ref="Foreign")
        self.report("postings", 400, currency="EUR", sheet=table)
        only = self.report("postings", currency="EUR", sheet=table, f_currency="USD")
        self.assertEqual(values(only)["billed_AP"], "100.00")
