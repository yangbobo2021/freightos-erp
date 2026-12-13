# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase
from openpyxl import load_workbook

from ops.billing.cash_history import conditional

from .test_collection import FollowCase


class ConditionalDelay(SimpleTestCase):
    def test_censored_invoices_and_conditional_median(self):
        self.assertIsNone(conditional({(1, True): 4, (5, False): 7}, 0)["median"])
        self.assertIsNone(conditional({(15, True): 7}, 0)["median"])
        cohort = {(0, True): 10, (2, False): 2, (4, True): 2, (8, True): 4, (12, False): 2}
        self.assertEqual(conditional(cohort, 0)["median"], 0)
        self.assertEqual(
            conditional(cohort, 1), dict(sample=10, settled=6, censored=4, age=1, median=8)
        )


class Outlook(FollowCase):
    def report(self, **params):
        return self.call("get", "cashflow", params)

    def test_window_never_adds_different_currencies_and_export_matches_digest(self):
        self.issue("INV-1", 5, amount="70.19")
        self.issue("INV-2", 5, direction="AP", amount="100")
        self.issue("INV-3", 10, amount="12.003", currency="KWD", party="West")
        self.issue("INV-4", 6, amount="75", currency="JPY")
        data = self.report(days=7)
        self.assertEqual(len(data["totals"]), 3)
        self.assertEqual(data["totals"][0]["buckets"]["window"]["net"], "75")
        self.assertEqual(data["totals"][1]["buckets"]["later"]["AR"], "12.003")
        auto = self.report(days=7, pick=1, focus="USD")
        self.assertEqual((auto["focus"], auto["count"]), ("USD", 2))
        self.assertEqual(self.report(pick=1, focus="USD", q="West")["focus"], "KWD")
        usd = data["totals"][2]
        self.assertEqual(
            usd["daily"],
            [
                dict(
                    date=self.date(5),
                    AR="70.19",
                    AP="100.00",
                    net="-29.81",
                    cumulative="-29.81",
                    count=2,
                )
            ],
        )
        self.assertEqual(self.report(days=7, band="later")["count"], 1)
        self.assertEqual(self.report(q="West")["count"], 1)
        self.assertEqual(self.report(days=7, focus="USD", side="AP", on=self.date(5))["count"], 1)
        self.assertEqual(self.report(days=7, focus="JPY", side="AP")["digest"], data["digest"])
        args = dict(days=7, export=1, digest=data["digest"], lang="en")
        res = self.client.get("/api/cashflow/", args)
        self.assertEqual(res.status_code, 200)
        book = load_workbook(BytesIO(b"".join(res.streaming_content)), data_only=False)
        self.assertEqual(book.sheetnames, ["Summary", "Daily", "All items"])
        self.assertIn(data["digest"], book["Summary"]["A1"].value)
        self.assertEqual(book["Daily"]["E4"].value, -29.81)
        self.assertEqual(book["All items"].max_row, 6)
        self.issue("INV-5", 1, amount="55")
        self.call("get", "cashflow", args, 409)
        self.call("get", "cashflow", dict(days=6), 400)
        self.call("get", "cashflow", dict(basis="optimistic"), 400)

    def test_partial_payout_reserves_only_its_cash_and_execution_removes_it_once(self):
        fee = self.invoice()
        order = self.create("funds", dict(self.payout(fee, "60.77"), planned_on=self.date(2)))

        def tally():
            return {x["method"]: x["amount"] for x in self.report()["results"]}

        self.assertEqual(tally(), {"terms": "105.01", "pending": "60.77"})
        approved = self.approve(order)
        self.assertEqual(tally(), {"terms": "105.01", "payment": "60.77"})
        with patch("django.utils.timezone.localdate", return_value=self.today + timedelta(days=3)):
            self.assertEqual(tally(), {"terms": "105.01", "expired": "60.77"})
        paid = self.record(approved)
        self.assertEqual(tally(), {"terms": "105.01"})
        self.back(self.remittance(paid))
        self.assertEqual(tally(), {"terms": "165.78"})

    def test_partial_promise_allocated_by_oldest_and_no_past_day_in_forecast(self):
        self.issue("A", -4, amount="65")
        b = self.issue("B", -12, amount="45")
        self.promise("90", 2)
        self.issue("C", -20, amount="50")
        self.bank(b, "15")
        data = self.report()
        self.assertEqual(
            {(x["invoice"], x["method"]): x["amount"] for x in data["results"]},
            {
                ("A", "promise"): "45.00",
                ("A", "overdue"): "20.00",
                ("B", "promise"): "30.00",
                ("C", "overdue"): "50.00",
            },
        )
        buckets = data["totals"][0]["buckets"]
        self.assertEqual((buckets["window"]["AR"], buckets["unknown"]["AR"]), ("75.00", "70.00"))
        with patch("django.utils.timezone.localdate", return_value=self.today + timedelta(days=3)):
            later = self.report()
            self.assertFalse(later["totals"][0]["daily"])
            self.assertEqual(later["totals"][0]["buckets"]["unknown"]["AR"], "145.00")
            self.assertEqual([r["method"] for r in later["results"]].count("missed"), 2)

    def test_advance_refund_and_offset_do_not_overstate_cash(self):
        slip = self.approve(self.advance())
        self.assertEqual(self.report()["results"][0]["method"], "advance")
        o = self.record(slip)
        self.assertFalse(self.report()["totals"])
        fee = self.invoice()
        o = self.offset(o, dict(fee, amount="100"))
        refund = self.post(o, "refund", 201, **self.data("40"))
        self.assertEqual(self.report()["totals"][0]["buckets"]["window"]["net"], "-65.78")
        approved = self.approve(refund)
        r = self.report()
        self.assertEqual(r["totals"][0]["buckets"]["window"]["net"], "-25.78")
        self.record(approved, "RETURN")
        self.assertEqual(self.report()["totals"][0]["buckets"]["window"]["net"], "-65.78")

    def test_historical_lag_groups_invoice_and_retains_unpaid_observations(self):
        for i, n in enumerate((1, 1, 3, 4, 7, 11)):
            fee = self.issue("SET-" + str(i), -20)
            self.bank(fee, "165.78", "PAID" + str(i), -20 + n)
        self.bank(self.issue("SET-0", -20), "165.78", "SAME-REF", -19)
        self.issue("OPEN1", -18)
        self.issue("OPEN2", -10)
        self.issue("CURRENT", 2)
        self.issue("OTHER", 3, party="unrelated")
        data = self.report(band="window")
        self.assertEqual(len(data["results"]), 2)
        current = next(r for r in data["results"] if r["invoice"] == "CURRENT")
        self.assertEqual(current["sample"], dict(sample=8, settled=6, censored=2, age=0, median=4))
        self.assertEqual((current["method"], current["scheduled"]), ("history", self.date(6)))
        self.assertEqual(self.report(q="unrelated")["results"][0]["method"], "terms")
        self.assertEqual(
            self.report(basis="terms", q="Aster", band="window")["results"][0]["scheduled"],
            self.date(2),
        )
        self.assertEqual(self.report(band="unknown")["count"], 2)

    def test_dispute_suspends_plan_and_finance_only(self):
        draft = self.create("bills", self.draft(self.charge(), submit=True))
        self.use(self.peer, self.workspace)
        bill = self.act(draft, "approve")
        self.act(
            bill,
            "contact",
            channel="email",
            party="Accounts",
            occurred_on=self.date(),
            evidence="Check",
            event="disputed",
            reason="Need docs",
            owner=self.staff.pk,
            due_on=self.date(1),
        )
        r = self.report()
        self.assertEqual(r["results"][0]["band"], "held")
        self.assertEqual(
            sum(Decimal(x["AR"]) for x in r["totals"][0]["buckets"].values()), Decimal("165.78")
        )
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.report()["count"], 1)
        self.use(self.member("sales"), self.workspace)
        self.call("get", "cashflow", status=403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.report()["count"], 0)
