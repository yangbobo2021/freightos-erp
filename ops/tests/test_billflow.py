# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Confirm delivery cohorts stay stable across amendments, posting delays and payment events."""

from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.utils import timezone

from ops.billing.models import AccountEntry, FreightBill
from ops.models import Charge, Membership, Milestone, Shipment, Stage

from .test_profit import EarningsCase, values
from .test_questions import Ask


class BillFlowCase(Ask, EarningsCase):
    def mark(self, job, days, key=Stage.DELIVERED):
        pk = self.jobs[job]["id"]
        row = Milestone.objects.create(
            workspace=self.workspace,
            shipment_id=pk,
            stage=key,
            occurred_on=self.today + timedelta(days=days),
            actor=Membership.objects.get(user=self.owner, workspace=self.workspace),
            evidence="Signed service receipt",
        )
        Shipment.objects.filter(pk=pk).update(stage=key)
        return row

    def flow(self, status=200, **kw):
        return self.report("billflow", status, **dict(dict(currency="USD"), **kw))

    def batch(self, *rows):
        page = self.call("get", "bill-runs/candidates")
        form = dict(
            scope=page["scope"],
            token=page["token"],
            submit=True,
            items=[dict(id=r["charge"]) for r in rows],
        )
        plan = self.call("post", "bill-runs/preview", form)
        return self.create(
            "bill-runs",
            dict(form, digest=plan["digest"], evidence="Cycle 28", checked=True),
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )


class DeliveryBilling(BillFlowCase):
    def test_unbilled_amount_partitions_by_current_step_and_preserves_proposed_variance(self):
        a = self.charge(amount="15.90")
        b = self.charge(amount="100")
        c = self.charge(1, amount="55.25")
        d = self.charge(1, amount="18.20")
        self.charge(1, direction="AP", amount="8000")
        self.charge(1, currency="KWD", amount="5.100")
        self.mark(0, -8)
        self.mark(0, -6)
        self.mark(1, -7)
        self.create("bills", self.draft(dict(a, amount="17", reason="Extra leg")))
        back = self.create("bills", self.draft(b, submit=True))
        self.use(self.peer, self.workspace)
        self.act(back, "reject", reason="Check original")
        self.use(self.owner, self.workspace)
        run = self.batch(c)
        view = self.flow()
        self.assertEqual(view["scope"]["by"], "deliver")
        self.assertEqual(view["current"]["count"], 4)
        summary = values(view)
        self.assertEqual(summary["jobs"], "2")
        self.assertEqual(summary["unbilled_jobs"], "2")
        self.assertEqual(summary["wait_days"], "7.50")
        self.assertEqual(summary["over_week"], "115.90")
        self.assertEqual(summary["unbilled"], "189.35")
        self.assertEqual(summary["proposed"], "172.25")
        self.assertEqual(summary["unassigned"], d["amount"])
        self.assertEqual(summary["draft"], "15.90")
        self.assertEqual(summary["review"], "55.25")
        self.assertEqual(summary["returned"], "100.00")
        self.assertEqual(summary["submitted_bills"], "1")
        self.assertEqual(summary["billed_pct"], "0.00")
        self.assertEqual(summary["bills"], "3")
        self.assertEqual(values(self.flow(f_wait_bucket="d7"))["unbilled"], "73.45")
        self.assertEqual(values(self.flow(f_wait_bucket="d14"))["unbilled"], "115.90")
        data = self.flow(f_bill_run=run["id"], group="preparer")
        self.assertEqual(data["current"]["count"], 1)
        self.assertEqual(data["groups"][0]["label"], self.owner.username)
        detail = data["results"][0]
        self.assertEqual(detail["dimensions"]["billing_phase"]["key"], "review")
        self.assertEqual(detail["href"], f"/charges/{c['charge']}")
        links = [x[2] for x in detail["details"]]
        self.assertIn(f"/bill-runs/{run['id']}", links)
        breakdown = self.flow(
            f_bill_run=run["id"], by="run", from_on=self.date(), through=self.date()
        )
        self.assertEqual(values(breakdown)["gross"], "55.25")
        self.assertEqual(breakdown["results"][0]["day"], self.date())
        self.assertEqual(
            values(self.flow(f_bill_run=run["id"], by="run", currency="KWD"))["lines"], "0"
        )
        bill = FreightBill.objects.get(run_id=run["id"])
        self.assertIn(f"/bills/{bill.pk}", links)
        self.assertIn(f"/shipments/{self.jobs[1]['id']}?tab=charges", links)
        self.assertEqual(values(self.flow(currency="KWD"))["unbilled"], "5.100")

    def test_late_recording_separate_from_issue_and_effective_delivery_with_partial_payments(self):
        a, b = self.charge(amount="400"), self.charge(1, amount="100")
        self.mark(0, -18, Stage.DEPARTED)
        self.mark(0, -11, Stage.ARRIVED)
        self.mark(0, -9)
        self.mark(1, -2)
        before = self.flow()
        bill = self.approve(a, b, issue_on=self.date(-6))
        self.flow(409, digest=before["digest"])
        self.call(
            "post",
            f"charges/{a['charge']}/pay",
            dict(reference="Transfer 1", paid_on=self.date(), amount="10"),
            version=2,
        )
        self.call(
            "post",
            f"charges/{a['charge']}/pay",
            dict(reference="Transfer 2", paid_on=self.date(), amount="30"),
            version=3,
        )
        bill = self.call("get", f"bills/{bill['id']}")
        self.adjust(bill, kind="reduce", items=[dict(charge=b["charge"], amount="35.56")])
        scope = self.flow()
        v = values(scope)
        self.assertEqual(v["lines"], "2")
        self.assertEqual(v["bills"], "1")
        self.assertEqual(v["billed_pct"], "100.00")
        self.assertEqual(v["delivered_AR"], "464.44")
        self.assertEqual(v["billed_AR"], v["delivered_AR"])
        self.assertEqual(v["unbilled"], "0.00")
        self.assertIsNone(v["wait_days"])
        self.assertEqual(v["before"], "1")
        self.assertEqual(v["to_issue"], "1.50")
        self.assertEqual(v["to_record"], "5.50")
        self.assertEqual(v["entry_delay"], "6.00")
        old = self.flow(from_on=self.date(-12), through=self.date(-7))
        self.assertEqual(values(old)["billed_AR"], "400.00")
        recent = self.flow(from_on=self.date(-6), through=self.date(-1))
        self.assertEqual(values(recent)["billed_AR"], "64.44")
        self.assertEqual(values(recent, "previous")["billed_AR"], "400.00")
        self.assertEqual(values(self.flow(by="depart"))["lines"], "1")
        self.assertEqual(values(self.flow(by="arrive"))["lines"], "1")
        self.assertEqual(
            values(self.flow(by="issued", from_on=self.date(-6), through=self.date(-6)))["lines"],
            "2",
        )
        self.assertEqual(self.flow(by="issued")["current"]["measures"]["to_issue"]["n"], 2)

    def test_unknown_event_days_are_not_replaced_by_migration_or_approval_time(self):
        a = self.charge()
        self.charge(1)
        self.mark(0, -5)
        self.call(
            "post",
            f"charges/{a['charge']}/invoice",
            dict(invoice="AR-Old", due_on=self.date(5)),
            version=1,
        )
        AccountEntry.objects.filter(charge_id=a["charge"]).update(inferred=True, actor=None)
        scope = self.flow(by="created")
        self.assertEqual(scope["current"]["count"], 2)
        self.assertEqual(values(scope)["missing_day"], "1")
        self.assertEqual(scope["current"]["measures"]["billed_pct"]["n"], 1)
        self.assertIsNone(values(scope)["to_issue"])
        self.assertIsNone(values(scope)["to_record"])
        self.assertIsNone(values(scope)["entry_delay"])
        self.assertEqual(self.flow()["current"]["count"], 1)
        self.assertIn("推定开账日", str(self.flow()["results"][0]["details"]))

    def test_delivery_membership_role_currency_and_exclusions(self):
        self.charge(amount="10.01")
        self.charge(amount="10.01")
        self.charge(amount="901", currency="JPY")
        self.charge(1, amount="500")
        c = self.charge(item="Government")
        Charge.objects.filter(pk=c["charge"]).update(pass_through=True)
        v = self.charge(item="Cancellation")
        self.call("post", f"charges/{v['charge']}/void", dict(reason="Changed scope"), version=1)
        self.mark(0, -2)
        self.mark(1, -2)
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(stage=Stage.CANCELLED)
        sid = self.rate()
        z = values(self.flow(currency="KWD", sheet=sid))
        self.assertEqual(z["lines"], "3")
        self.assertEqual(z["unbilled"], "10.845")
        self.assertEqual(z["jobs"], "1")
        self.use(self.member("ops"), self.workspace)
        self.flow(400)
        self.flow(400, export="xlsx")
        self.assertNotIn(
            "billflow", [r["key"] for r in self.call("get", "performance", dict(meta=1))["reports"]]
        )
        self.use(self.member("sales"), self.workspace)
        self.flow(403, sheet=sid)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(values(self.flow())["unbilled"], "20.02")
        self.use(self.owner, self.remote)
        self.assertEqual(self.flow()["current"]["count"], 0)

    def test_bilingual_inquiry_matches_charge_workbook_without_exposing_to_operations(self):
        from . import test_saved as reports

        a = self.charge()
        self.mark(0, -2)
        self.mark(1, 0)
        self.charge(1, amount="70")
        record = self.batch(a)
        rows = self.flow(f_billing_phase="review")
        book = reports.Workbooks.book(self, rows, "en")
        self.addCleanup(book.close)
        evidence = [cell.value for line in book["Evidence"].rows for cell in line]
        self.assertIn(record["number"], evidence)
        self.assertIn(f"/bill-runs/{record['id']}", evidence)
        self.assertIn("In review", [c.value for c in book["Groups"]["A"]])
        for text, lang, metric, value in [
            ("最近7天签收待开金额按制单进度", "zh", "unbilled", "235.78"),
            ("最近7天有多少票已签收但还没开账", "zh", "unbilled_jobs", "2"),
            ("最近7天签收后待复核金额", "zh", "review", "165.78"),
            ("最近7天已签收未开票应收按客户", "zh", "unbilled", "235.78"),
            (
                "上月签收但还没开账的应收有多少",
                "zh",
                "unbilled",
                "165.78" if self.today.day <= 2 else "0.00",
            ),
            (
                "delivered unbilled AR in USD by billing phase in the last 7 days",
                "en",
                "unbilled",
                "235.78",
            ),
            (
                "how many delivered jobs are still unbilled in the last 7 days",
                "en",
                "unbilled_jobs",
                "2",
            ),
            (
                "Average days awaiting billing in the past 7 days by customer",
                "en",
                "wait_days",
                "1.00",
            ),
        ]:
            with self.subTest(text=text):
                res = self.ask(text, lang=lang)
                self.assertIn("report", res["proof"], str(res)[:230])
                result = res["proof"]["report"]
                self.assertEqual(result["scope"]["report"], "billflow")
                self.assertEqual(result["scope"]["by"], "deliver")
                self.assertEqual(result["metric"], metric)
                self.assertEqual(result["value"], value)
        entry = self.ask("最近7天签收后待复核金额")["proof"]["records"][0]
        self.assertEqual(entry["to"], f"/charges/{a['charge']}")
        self.assertIn(self.jobs[0]["number"], entry["note"])
        self.assertIn("待复核", entry["note"])
        self.assertIn("2 天待开", entry["note"])
        query = self.ask("delivered unbilled AR by billing run date in the last 7 days", lang="en")[
            "proof"
        ]["report"]
        self.assertEqual(query["scope"]["by"], "run")
        self.assertEqual(query["scope"]["group"], "billing_phase")
        self.assertEqual(query["value"], "165.78")
        self.ask("签收未开票的应付", status=400)
        self.ask("已签收待开应付", status=400)
        self.ask("delivered unbilled AP", lang="en", status=400)
        self.use(self.member("ops"), self.workspace)
        self.ask("签收待开金额", status=403)
        self.call(
            "post", "performance/views", dict(title="Hidden", params=dict(report="billflow")), 400
        )

    def test_local_midnight_and_wait_bands_use_deliveries_not_the_charge_creation_date(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        zone = ZoneInfo(self.workspace.time_zone)
        now = timezone.localdate(timezone=zone)
        midnight = datetime.combine(now, time.min, zone)
        x, y = self.charge(amount="41.09"), self.charge(1, amount="5")
        Charge.objects.filter(pk=x["charge"]).update(created_at=midnight - timedelta(seconds=1))
        Charge.objects.filter(pk=y["charge"]).update(created_at=midnight)
        self.today = now
        older = self.mark(0, -31)
        self.mark(1, 0)
        data = self.flow(by="created", from_on=str(now), through=str(now))
        self.assertEqual(values(data)["unbilled"], "5.00")
        self.assertEqual(values(data, "previous")["unbilled"], "41.09")
        self.assertEqual(data["results"][0]["dimensions"]["wait_bucket"]["key"], "today")
        self.assertEqual(values(data)["wait_days"], "0.00")
        for days, bucket in [
            (31, "long"),
            (30, "d30"),
            (15, "d30"),
            (14, "d14"),
            (8, "d14"),
            (7, "d7"),
            (4, "d7"),
            (3, "d3"),
            (1, "d3"),
        ]:
            with self.subTest(days=days):
                Milestone.objects.filter(pk=older.pk).update(occurred_on=now - timedelta(days=days))
                item = self.flow(
                    from_on=str(now - timedelta(days=32)), through=str(now), f_wait_bucket=bucket
                )
                self.assertEqual(values(item)["unbilled"], "41.09")
                self.assertEqual(values(item)["wait_days"], f"{days}.00")
                self.assertEqual(values(item)["over_week"], "41.09" if days > 7 else "0.00")

    def test_only_current_reservations_keep_their_batch_after_return_replacement_and_cancel(self):
        x = self.charge(amount="84")
        y = self.charge(1, amount="29.42")
        self.mark(0, -4)
        self.mark(1, -2)
        run = self.batch(x)
        bill = FreightBill.objects.get(run_id=run["id"])
        args = dict(by="run", f_bill_run=run["id"])
        initial = self.flow(**args)
        self.assertEqual(values(initial)["review"], "84.00")
        self.use(self.peer, self.workspace)
        back = self.act(self.call("get", f"bills/{bill.pk}"), "reject", reason="Check account")
        self.use(self.owner, self.workspace)
        self.flow(409, **args, digest=initial["digest"])
        self.assertEqual(values(self.flow(**args))["returned"], "84.00")
        draft = self.act(back, "edit", **self.draft(y))
        revised = self.flow(**args)
        self.assertEqual(values(revised)["draft"], "29.42")
        self.assertEqual(revised["results"][0]["href"], f"/charges/{y['charge']}")
        self.assertEqual(values(self.flow())["unassigned"], "84.00")
        self.act(draft, "cancel", reason="Combine both charges")
        self.flow(409, **args, digest=revised["digest"])
        self.assertEqual(values(self.flow(**args))["lines"], "0")
        self.assertEqual(values(self.flow())["unassigned"], "113.42")
        new_run = self.batch(x, y)
        self.assertEqual(values(self.flow(**args))["lines"], "0")
        self.assertEqual(values(self.flow(f_bill_run=new_run["id"]))["review"], "113.42")
