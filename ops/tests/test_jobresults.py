# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

from django.utils import timezone

from ops.models import Charge, Role, Shipment

from .test_profit import EarningsCase, values
from .test_questions import Ask


class Results(Ask, EarningsCase):
    def find(self, index=0):
        return self.call("get", f"shipments/{self.jobs[index]['id']}/outcome")

    def inspect(self, path):
        url = urlsplit(path)
        self.assertEqual(url.path, "/performance")
        return self.call("get", "performance", dict(parse_qsl(url.query)))

    def test_unmixed_native_profit_matches_reports_after_credits_pass_throughs_and_provisions(self):
        revenue = dict(self.charge(), tax="15.78")
        other = dict(self.charge(1, amount="331.00"))
        bill = self.approve(revenue, other, issue_on=self.date(-7), due_on=self.date(-3))
        self.adjust(
            bill, kind="reduce", items=[dict(charge=revenue["charge"], amount="55.78", tax="5.78")]
        )
        outlay = self.charge(direction="AP", item="Advance", amount="12")
        Charge.objects.filter(pk=outlay["charge"]).update(pass_through=True)
        ap = self.charge(direction="AP", amount="30")
        self.create(
            "accruals",
            dict(
                items=[dict(ap, amount="40")],
                evidence="Service",
                service_on=self.date(-5),
                due_on=self.date(-4),
            ),
        )
        self.charge(currency="JPY", amount="5021")
        self.charge(currency="KWD", direction="AP", amount="3.427")
        part = self.bank(revenue["charge"], "44.21")
        result = self.find()["financial"]["currencies"]
        usd = result["USD"]
        self.assertEqual(usd["profit"]["profit"], "60.00")
        self.assertEqual(usd["profit"]["estimated_profit"], "-40.00")
        self.assertEqual(usd["profit"]["margin_pct"], "60.00")
        self.assertEqual(usd["profit"]["accrued"], "40.00")
        self.assertEqual(usd["bridge"], dict(gross="58.00", tax="10.00", passed="-12.00"))
        self.assertEqual(usd["costs"]["unpaid_AR"], "65.79")
        self.assertEqual(usd["costs"]["overdue_AR"], "65.79")
        self.assertEqual(usd["outstanding"][0]["balance"], "65.79")
        self.assertEqual(usd["outstanding"][0]["bill"], bill["id"])
        self.assertEqual(result["JPY"]["profit"]["profit"], "5021")
        self.assertEqual(result["KWD"]["profit"]["profit"], "-3.427")
        self.assertIsNone(result["KWD"]["profit"]["margin_pct"])
        self.assertEqual(
            self.find(1)["financial"]["currencies"]["USD"]["costs"]["unpaid_AR"], "331.00"
        )
        for basis in result.values():
            self.assertEqual(basis["profit"], values(self.inspect(basis["profit_report"])))
            self.assertEqual(basis["costs"], values(self.inspect(basis["charge_reports"][0]["to"])))
        self.back(part)
        self.assertEqual(
            self.find()["financial"]["currencies"]["USD"]["costs"]["unpaid_AR"], "110.00"
        )

    def test_held_receipt_is_a_subset_of_outstanding_and_old_charge_years_stay_accessible(self):
        x = self.charge()
        Charge.objects.filter(pk=x["charge"]).update(
            created_at=timezone.now() - timedelta(days=735)
        )
        self.charge(amount="57.23")
        invoice = self.approve(
            x, issue_on=self.date(-15), due_on=self.date(-3), reference="IN-REVIEW"
        )
        self.act(
            invoice,
            "contact",
            channel="email",
            party="Accounts",
            occurred_on=self.date(),
            evidence="Missing POD",
            event="disputed",
            reason="Need docs",
            owner=self.staff.pk,
            due_on=self.date(1),
        )
        usd = self.find()["financial"]["currencies"]["USD"]
        self.assertEqual(usd["held"]["AR"], "165.78")
        self.assertTrue(usd["outstanding"][0]["held"])
        self.assertEqual(usd["costs"]["overdue_AR"], "165.78")
        self.assertEqual(usd["costs"]["unpaid_AR"], "165.78")
        reports = usd["charge_reports"]
        self.assertEqual(len(reports), 2)
        billed = sum(Decimal(values(self.inspect(r["to"]))["billed_AR"]) for r in reports)
        self.assertEqual(billed, Decimal("165.78"))

    def test_actual_vs_projected_margin_mixed_cohort_revision_and_cash_reversal(self):
        revenue = dict(self.charge(amount="109"), tax="9.00")
        cost = dict(self.charge(direction="AP", amount="72"), tax="2.00")
        more = self.charge(1, amount="300")
        more_ap = self.charge(1, amount="280", direction="AP")
        self.approve(revenue, more)
        empty = self.report(currency="USD", metric="actual_profit")
        self.assertIsNone(values(empty)["actual_profit"])
        self.assertEqual(values(empty)["billed_profit"], "400.00")
        self.assertEqual(values(empty)["incomplete_jobs"], "2")
        self.assertIsNone(values(empty)["actual_margin_pct"])
        first = self.ask(self.jobs[0]["number"] + " 实际毛利")
        self.assertIn("费用尚未全部开账", first["answer"])

        bill = self.approve(cost, reference="AP-01", evidence="Supplier invoice 01")

        def actual():
            return self.find()["financial"]["currencies"]["USD"]

        current = actual()
        self.assertIsNone(current["actual_reason"])
        self.assertEqual(current["profit"]["actual_profit"], "30.00")
        self.assertEqual(current["profit"], values(self.inspect(current["profit_report"])))
        self.assertIn("metric=actual_profit", current["profit_report"])
        group = self.report(metric="actual_margin_pct")
        self.assertEqual(values(group)["actual_margin_pct"], "30.00")
        self.assertEqual(group["current"]["measures"]["actual_margin_pct"]["denominator"], "100.00")
        self.assertEqual(values(group)["actual_jobs"], "1")
        self.assertEqual(values(group)["incomplete_jobs"], "1")
        self.assertEqual(values(group)["profit"], "50.00")
        missing = self.report(metric="actual_profit", include="absent")
        self.assertEqual([r["number"] for r in missing["results"]], [self.jobs[1]["number"]])
        self.assertIn("费用尚未全部开账", str(missing["results"]))
        self.approve(more_ap, reference="AP-02", evidence="Supplier invoice 02")
        group = self.report(metric="actual_margin_pct")
        self.assertEqual(values(group)["actual_margin_pct"], "12.50")
        self.assertEqual(group["current"]["measures"]["actual_margin_pct"]["denominator"], "400.00")
        self.assertEqual(values(group)["actual_profit"], "50.00")
        self.assertEqual(values(group)["actual_jobs"], "2")
        self.assertEqual(values(group)["incomplete_jobs"], "0")
        self.adjust(bill, kind="reduce", items=[dict(charge=cost["charge"], amount="11", tax="1")])
        self.assertEqual(actual()["profit"]["actual_profit"], "40.00")
        self.assertIn("实际业务毛利 40.00", self.ask("本票实际毛利", first)["answer"])
        pay = self.bank(revenue["charge"], "109")
        self.assertEqual(actual()["profit"]["actual_profit"], "40.00")
        self.back(pay)
        self.assertEqual(actual()["profit"]["actual_profit"], "40.00")
        self.assertEqual(actual()["costs"]["unpaid_AR"], "109.00")
        for prompt, metric, value in (
            ("本月美元实际业务毛利", "actual_profit", "60.00"),
            ("本月美元实际毛利率", "actual_margin_pct", "15.00"),
            ("Actual gross margin this month in USD", "actual_margin_pct", "15.00"),
        ):
            result = self.ask(prompt)["proof"]["report"]
            self.assertEqual(result["value"], value)
            self.assertEqual(result["metric"], metric)

    def test_other_billed_currency_requires_conversion_for_the_whole_job(self):
        self.approve(self.charge(amount="120"))
        self.approve(
            self.charge(direction="AP", amount="60"), reference="AP-60", evidence="Bill 60"
        )
        self.approve(
            self.charge(direction="AP", currency="JPY", amount="1800"),
            reference="AP-JPY",
            evidence="Supplier invoice JPY",
        )
        rows = self.find()["financial"]["currencies"]
        for code, row in rows.items():
            self.assertIsNone(row["profit"]["actual_profit"])
            self.assertIn("跨币种缺指定折算表", row["actual_reason"])
            self.assertEqual(row["profit"], values(self.report(currency=code)))
        report = self.report(currency="USD", sheet=self.rate(), metric="actual_profit")
        self.assertEqual(values(report)["actual_profit"], "48.00")
        self.assertEqual(values(report)["actual_margin_pct"], "40.00")

    def test_scope_empty_currency_and_role_specific_sources(self):
        self.assertFalse(self.find()["financial"]["currencies"])
        money = self.charge(direction="AP", amount="911.29")
        Charge.objects.filter(pk=money["charge"]).update(pass_through=True)
        passed = self.find()["financial"]["currencies"]["USD"]
        self.assertIsNone(passed["profit"])
        self.assertFalse(passed["profit_report"])
        self.assertEqual(passed["bridge"]["passed"], "-911.29")
        self.assertIsNone(self.find()["service"]["eta_hit"])
        for role in (Role.OPS, Role.SERVICE, Role.VIEWER, Role.WAREHOUSE):
            self.use(self.member(role), self.workspace)
            panel = self.find()
            self.assertNotIn("financial", panel)
            self.assertNotIn("911.29", str(panel))
            self.assertNotIn("quote", str(panel))
            for path in panel["reports"].values():
                self.assertEqual(self.inspect(path)["current"]["count"], 2)
        self.use(self.owner, self.remote)
        self.call("get", f"shipments/{self.jobs[0]['id']}/outcome", status=404)

    def test_lane_and_customer_month_filters_are_distinct_and_exclude_cancelled(self):
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNSHA",
                destination="BEANR",
                equipment="LCL",
                quantity=1,
            ),
        )
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                direction="import",
                equipment="LCL",
                quantity=1,
            ),
        )
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(
            created_at=timezone.now() - timedelta(days=62)
        )
        links = self.find()["reports"]
        self.assertEqual(self.inspect(links["lane"])["current"]["count"], 1)
        self.assertEqual(self.inspect(links["customer"])["current"]["count"], 3)
        self.call(
            "post",
            f"shipments/{self.jobs[0]['id']}/advance",
            dict(stage="cancelled", evidence="Withdrawn", occurred_on=self.date()),
            version=1,
        )
        result = self.find()
        self.assertEqual(result["stage"], "cancelled")
        self.assertNotIn("financial", result)
        self.assertNotIn("reports", result)
        self.assertEqual(self.inspect(links["lane"])["current"]["count"], 0)

    def test_assistant_traces_the_job_and_rechecks_actual_sources_without_including_money_in_customer_text(
        self,
    ):
        job = self.jobs[0]
        self.charge(amount="310")
        self.charge(direction="AP", amount="61.53")
        result = self.ask(job["number"] + " 本票毛利和成本")
        self.assertIn("预计业务毛利 248.47", result["answer"])
        self.assertEqual(result["proof"]["to"], f"/shipments/{job['id']}?tab=results")
        self.assertTrue(result["proof"]["rows"][0]["to"].startswith("/performance?"))
        self.assertFalse(self.ask("核对本票毛利", result)["proof"]["changed"])
        self.charge(direction="AP", amount="3.47")
        now = self.ask("Check job profit", result, lang="en")
        self.assertTrue(now["proof"]["changed"])
        self.assertIn("projected gross profit 245.00", now["answer"])
        timing = self.ask("Check timing", now, lang="en")
        self.assertIn("Actual pending", timing["answer"])
        self.assertNotIn("310.00", str(timing))
        customer = self.ask("给客户写进度邮件和毛利", now)
        self.assertNotIn("245.00", str(customer))
        self.assertNotIn("净成本", customer["answer"])
        self.use(self.member(Role.OPS), self.workspace)
        self.ask(job["number"] + " 本票毛利", status=403)
        held = self.ask("核对本票时效", shipment=job["id"])
        self.assertNotIn("毛利", str(held))
        self.assertNotIn("310.00", held["answer"])
        self.ask("What is the margin?", held, 403, lang="en")
