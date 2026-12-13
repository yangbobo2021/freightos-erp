# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.billing.models import AccountEntry
from ops.exchange.models import RateSheet
from ops.models import Charge

from .test_collection import FollowCase


def values(r, t="current"):
    return {k: x["value"] for k, x in r[t]["measures"].items()}


class EarningsCase(FollowCase):
    def report(self, report="profit", status=200, **kw):
        return self.call("get", "performance", dict(report=report, **kw), status)

    def rate(self):
        data = dict(
            series="PLAN",
            edition="FY-1",
            kind="planning",
            base="EUR",
            source="Approved budget",
            start=self.date(-7),
            end=self.date(30),
            evidence="Published table",
            rows=[
                dict(currency="USD", rate="1.20"),
                dict(currency="JPY", rate="180"),
                dict(currency="KWD", rate="0.50"),
            ],
        )
        s = self.create("work/exchange-rates/0/new", data)
        self.use(self.member("manager"), self.workspace)
        self.call(
            "post",
            s["link"].lstrip("/") + "/review",
            dict(decision="accept", evidence="Second review"),
            version=1,
        )
        self.use(self.owner, self.workspace)
        return s["id"]

    def approve(self, *rows, **kw):
        draft = self.create("bills", self.draft(*rows, submit=True, **kw))
        self.use(self.peer, self.workspace)
        reviewed = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        return reviewed

    def adjust(self, b, **kw):
        d = self.act(
            b,
            "credit",
            issued_on=self.date(),
            reference="NOTE-" + b["number"],
            reason="Adjusted stop",
            evidence="Signed correction",
            **kw,
        )
        self.use(self.peer, self.workspace)
        self.act(d, "decide", decision="approve", reason="Checked")
        self.use(self.owner, self.workspace)


class Earnings(EarningsCase):
    def test_one_currency_and_explicit_rate_scope_per_role(self):
        self.charge(amount="123")
        self.charge(1, amount="343", currency="JPY")
        sid = self.rate()
        report = self.report()
        self.assertEqual(report["current"]["count"], 1)
        for currency, expected in [("USD", "123.00"), ("JPY", "343")]:
            self.assertEqual(values(self.report(currency=currency))["profit"], expected)
        self.report("volume", 400, currency="JPY")
        self.report(status=400, currency="XYZ")
        self.use(self.member("sales"), self.workspace)
        self.assertEqual(self.report()["finance"]["choices"], [])
        self.report(status=403, sheet=sid)
        self.use(self.member("ops"), self.workspace)
        for report in ("profit", "aging", "payable_age", "costs"):
            self.report(report, 400)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(values(self.report(currency="JPY", sheet=sid))["profit"], "18793")
        self.use(self.owner, self.remote)
        self.report(status=400, sheet=sid)

    def test_line_valuation_and_frozen_exchange_inputs(self):
        self.charge(amount="10.01")
        self.charge(amount="10.01")
        self.charge(1, amount="901", currency="JPY", direction="AP")
        sid = self.rate()
        args = dict(currency="KWD", sheet=sid, valuation_on=self.date(-1))
        r = self.report(**args)
        self.assertEqual(values(r)["profit"], "5.839")
        self.assertEqual(values(r)["revenue"], "8.342")
        self.assertEqual(values(r)["cost"], "2.503")
        basis = r["finance"]["basis"]
        self.assertEqual((basis["base"], basis["edition"], basis["id"]), ("EUR", "FY-1", sid))
        self.assertEqual(Decimal(basis["rates"]["JPY"]), 180)
        self.assertEqual(r["scope"]["valuation_on"], self.date(-1))
        dash = self.report("costs", **args)
        self.assertEqual(values(dash)["estimated_AP"], "2.503")
        RateSheet.objects.filter(pk=sid).update(version=9)
        self.report(status=409, digest=r["digest"], **args)

    def test_incomplete_rate_is_rejected_before_totals_for_current_and_previous(self):
        self.charge(amount="123")
        self.charge(1, amount="2.01", currency="CHF")
        sid = self.rate()
        self.report(status=400, currency="USD", sheet=sid)
        self.report(
            status=400, currency="USD", sheet=sid, from_on=self.date(1), through=self.date(1)
        )
        ok = self.report(currency="USD", sheet=sid, f_job=self.jobs[0]["id"])
        self.assertEqual(values(ok)["profit"], "123.00")
        self.report(status=400, currency="CHF", sheet=sid)
        self.report(status=400, currency="USD", sheet=sid, valuation_on=self.date(-8))
        for attrs in (
            dict(kind="customs"),
            dict(kind="planning", state="draft"),
            dict(state="active", jurisdiction="XY"),
        ):
            RateSheet.objects.filter(pk=sid).update(**attrs)
            self.report(status=400, currency="USD", sheet=sid, f_job=self.jobs[0]["id"])

    def test_accepted_quote_estimates_margin_and_unquoted_loss_by_customer(self):
        price = dict(
            customer=self.customer["id"],
            quantity=1,
            equipment="20GP",
            currency="USD",
            buy="470",
            sell="570",
            valid_until=self.date(5),
            carrier="North",
            origin="CNSHA",
            destination="NLRTM",
        )
        quote = self.create("quotes", price)
        path = f"quotes/{quote['id']}"
        self.call("post", path + "/review", dict(decision="approved"), version=1)
        job = self.create(path + "/accept", dict(evidence="Mail"), HTTP_IF_MATCH="2")
        self.charge(amount="9", shipment=job["id"], direction="AP")
        outcome = self.call("get", f"shipments/{job['id']}/outcome")["financial"]
        self.assertEqual(outcome["quote"]["number"], quote["number"])
        result = outcome["currencies"]["USD"]["profit"]
        self.assertEqual(
            (result["quoted_profit"], result["profit_delta"], result["profit"]),
            ("100.00", "-9.00", "91.00"),
        )
        self.charge(1, amount="45", direction="AP")
        self.charge(1, amount="1000", item="Recovery")
        Charge.objects.filter(item="Recovery").update(pass_through=True)
        report = self.report(metric="margin_pct")
        r = values(report)
        self.assertEqual(
            (r["profit"], r["quoted_profit"], r["profit_delta"]), ("46.00", "100.00", "-9.00")
        )
        self.assertEqual((r["cost_delta"], r["negative"], r["jobs"]), ("9.00", "1", "2"))
        self.assertEqual(r["margin_pct"], "8.07")
        self.assertEqual(report["current"]["measures"]["margin_pct"]["denominator"], "570.00")
        self.assertEqual(report["groups"][0]["current"]["value"], r["margin_pct"])
        self.assertEqual(self.report(group="lane")["groups"][0]["current"]["value"], r["profit"])
        loss = self.report(include="negative")
        self.assertEqual(loss["selected"]["count"], 1)
        self.assertIsNone(values(loss, "selected")["margin_pct"])
        self.assertIsNone(values(loss, "selected")["quoted_buy"])
        self.assertEqual(values(self.report("costs"))["pass_amount"], "1000.00")

    def test_tax_credit_history_and_reissue_are_not_counted_twice(self):
        x = dict(self.charge(), tax="15.78")
        b = self.approve(x, issue_on=self.date(-8), due_on=self.date(-5))
        self.assertEqual(values(self.report())["profit"], "150.00")
        self.adjust(b, kind="reduce", items=[dict(charge=x["charge"], amount="55.78", tax="5.78")])
        self.assertEqual(values(self.report())["profit"], "100.00")
        self.assertEqual(values(self.report("costs"))["ar_tax"], "10.00")
        self.assertEqual(values(self.report("aging", through=self.date(-1)))["balance"], "165.78")
        self.assertEqual(values(self.report("aging"))["balance"], "110.00")
        other = self.approve(self.charge(1, amount="7"), issue_on=self.date(-6))
        self.adjust(other, kind="replace")
        res = values(self.report())
        self.assertEqual(
            (res["profit"], res["estimated_revenue"], res["billed_profit"]),
            ("107.00", "7.00", "100.00"),
        )
        self.assertEqual(values(self.report("costs"))["charges"], "2")

    def test_provision_is_a_subset_then_clears_to_actual_net_and_gross_variance(self):
        x = self.charge(direction="AP", amount="90")
        self.create(
            "accruals",
            dict(
                items=[dict(x, amount="100")],
                evidence="Service",
                service_on=self.date(-5),
                due_on=self.date(-4),
            ),
        )
        self.charge(amount="220")
        r = values(self.report())
        self.assertEqual((r["cost"], r["accrued"], r["profit"]), ("100.00", "100.00", "120.00"))
        bill = self.approve(
            dict(x, version=2, amount="120", tax="10", reason="Overtime"),
            reference="OVR",
            evidence="Signed supplier invoice",
        )
        r = self.report()
        v = values(r)
        self.assertEqual(
            (v["cost"], v["ap_baseline"], v["ap_delta"], v["accrued"]),
            ("110.00", "100.00", "10.00", "0.00"),
        )
        self.assertTrue(
            any("/bills/" + str(bill["id"]) in line for line in r["results"][0]["details"])
        )
        issued = values(self.report("costs", by="issued"))
        self.assertEqual(
            (issued["billed_AP"], issued["estimate"], issued["variance"]),
            ("120.00", "100.00", "20.00"),
        )

    def test_paid_and_unpaid_gross_by_direction_include_due_today_and_pass_through(self):
        self.issue("Supplier", 0, direction="AP")
        x = self.issue()
        paid = self.bank(x, "30")
        self.charge(1, amount="45")
        costs = values(self.report("costs"))
        self.assertEqual(
            (costs["settled_AR"], costs["unpaid_AR"], costs["overdue_AR"]),
            ("30.00", "135.78", "135.78"),
        )
        self.assertEqual((costs["overdue_AP"], costs["unpaid_AP"]), ("0.00", "165.78"))
        self.assertEqual(values(self.report("payable_age"))["current"], "165.78")
        self.assertEqual(values(self.report("costs", by="due", f_side="AR"))["charges"], "1")
        self.back(paid)
        self.assertEqual(values(self.report("costs"))["unpaid_AR"], "165.78")

    def test_closing_aging_matches_period_statement_after_late_reversal_and_void(self):
        pk = self.issue(n=-46)
        paid = self.bank(pk, "20", n=-7)
        self.back(paid)
        self.issue("OPEN", -95, index=1, amount="9")
        args = dict(from_on=self.date(-12), through=self.date())
        data = self.report("aging", **args)
        self.assertEqual(values(data)["balance"], "174.78")
        self.assertEqual(values(data, "previous")["balance"], "174.78")
        self.assertEqual(values(data)["late60"], "165.78")
        self.assertEqual(values(data)["older"], "9.00")
        self.assertEqual(data["current"]["count"], 2)
        for t in data["trend"]:
            period = self.call(
                "get",
                "statements/period",
                dict(self.params, direction="AR", from_on=args["from_on"], as_of=t["end"]),
            )
            self.assertEqual(t["current"]["value"], period["summary"]["closing"])
        charge = Charge.objects.get(pk=pk)
        self.call("post", f"charges/{pk}/void", dict(reason="Duplicate"), version=charge.version)
        self.assertEqual(values(self.report("aging"))["balance"], "9.00")
        self.assertEqual(values(self.report("aging", through=self.date(-1)))["balance"], "154.78")

    def test_single_net_charge_across_credit_payments_and_reversal(self):
        line = dict(self.charge(), tax="15.78")
        bill = self.approve(line, issue_on=self.date(-8), due_on=self.date(-5))
        pk = line["charge"]
        self.adjust(bill, kind="reduce", items=[dict(charge=pk, amount="55.78", tax="5.78")])
        initial = self.report()
        costs = self.report("costs")
        self.bank(pk, "33.71", "FIRST")
        self.bank(pk, "27.11", "SECOND")
        self.back(self.bank(pk, "4.01", "RETURNED"))
        # Receipt movements have no effect on realized revenue or tax.
        self.assertEqual(self.report()["digest"], initial["digest"])
        self.assertEqual(values(initial)["profit"], "100.00")
        updated = self.report("costs")
        self.assertNotEqual(costs["digest"], updated["digest"])
        totals = values(updated)
        expected = dict(
            charges="1",
            net_sale="100.00",
            ar_tax="10.00",
            billed_AR="110.00",
            settled_AR="60.82",
            unpaid_AR="49.18",
        )
        self.assertEqual({k: totals[k] for k in expected}, expected)
        self.assertEqual(values(self.report("aging"))["balance"], totals["unpaid_AR"])
        self.assertEqual(self.lookup()["balance"], totals["unpaid_AR"])

    def test_snapshot_grain_closing_drill_and_missing_dates(self):
        pk = self.issue(n=-42)
        self.bank(pk, "100", n=-4)
        for grain in ("week", "month", "day"):
            r = self.report("aging", grain=grain, from_on=self.date(-15))
            self.assertEqual(r["groups"][0]["current"]["value"], "65.78")
            self.assertEqual(r["selected"]["count"], 1)
            for item in r["trend"]:
                p = self.report("aging", grain=grain, from_on=self.date(-15), slice=item["start"])
                self.assertEqual(p["results"][0]["day"], item["end"])
                self.assertEqual(values(p, "selected")["balance"], item["current"]["value"])
        self.report("aging", 400, through=self.date(1))
        Charge.objects.filter(pk=pk).update(due_on=None)
        self.report("aging", 400)
        Charge.objects.filter(pk=pk).update(due_on=self.today)
        AccountEntry.objects.filter(charge_id=pk, event="payment").update(delta=-800)
        self.report("aging", 400)

    def test_assistant_uses_registered_tax_and_omits_from_customer_draft(self):
        self.approve(dict(self.charge(amount="110"), tax="10"))
        job = self.jobs[0]["id"]
        for query in (dict(question="本月毛利"), dict(question="本票毛利", shipment=job)):
            reply = self.call("post", "assist", query)["answer"]
            self.assertIn("预计业务毛利 100.00", reply)
            self.assertIn("含税收支差额 110.00", reply)
        mail = self.call("post", "assist", dict(question="给客户写进度邮件和毛利", shipment=job))
        self.assertNotIn("100.00", mail["answer"])
        self.assertNotIn("毛利", mail["answer"])
        self.assertNotIn("110.00", mail["answer"])
