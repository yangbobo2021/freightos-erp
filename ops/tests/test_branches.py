# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One office's authority and calendar cannot imply another's."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from urllib.parse import parse_qsl, urlsplit

from django.utils import timezone
from openpyxl import load_workbook

from ops.models import Membership, Role, Shipment, Workspace

from .air import AirCase
from .base import BusinessCase
from .sea import SeaCase

PATH = "performance/branches"


def amounts(data, key="current"):
    return {k: s["value"] for k, s in data[key]["measures"].items()}


def conditions(*offices):
    return ",".join(str(w.pk) for w in offices)


class Comparing:
    def branch(self, code="WEST", country="US", zone="America/Los_Angeles", kind="branch"):
        self.use(self.owner, self.workspace)
        w = self.call(
            "post",
            "offices",
            dict(
                name="Office " + code,
                country=country,
                code=code,
                time_zone=zone,
                action=kind,
                base_currency=self.workspace.base_currency,
            ),
            201,
            self.workspace.version,
        )
        return Workspace.objects.get(pk=w["id"])

    def meta(self, status=200):
        return self.call("get", PATH, dict(meta="1"), status)

    def compare(self, *selected, status=200, **params):
        today = timezone.localdate()
        defaults = dict(
            offices=conditions(*selected),
            from_on=str(today.replace(day=1)),
            through=str(today),
            report="volume",
        )
        return self.call("get", PATH, dict(defaults, **params), status)

    def question(self, text, data=None, lang="zh", status=200):
        opts = dict(question=text, lang=lang)
        if data:
            opts["context"] = data.get("proof", data)["context"]
        return self.call("post", "assist", opts, status)

    def reconcile(self, data):
        origin = self.workspace
        for row in data["offices"]:
            self.use(self.owner, Workspace.objects.get(pk=row["id"]))
            for k in ("to", "prior"):
                self.assertEqual(urlsplit(row[k]).path, f"/analytics/office/{row['id']}")
            args = dict(parse_qsl(urlsplit(row["to"]).query))
            q = self.call("get", "performance", args)
            self.assertEqual(q["digest"], row["digest"])
            for window in ("current", "previous"):
                self.assertEqual(row[window], q[window])
            prior = self.call("get", "performance", dict(parse_qsl(urlsplit(row["prior"]).query)))
            self.assertEqual(prior["current"], row["previous"])
        self.use(self.owner, origin)


class BranchReports(Comparing, BusinessCase):
    def job_at(self, office, when=None, **fields):
        self.use(self.owner, office)
        c = self.create("customers", dict(name="Customer " + office.name))
        j = self.create(
            "shipments",
            dict(
                dict(
                    origin="CNSHA",
                    destination="USLAX",
                    reference="PO-015A",
                    equipment="20GP",
                    quantity=1,
                    customer=c["id"],
                ),
                **fields,
            ),
        )
        if when:
            Shipment.objects.filter(pk=j["id"]).update(created_at=when)
        return j

    def fee(self, job, side, amount, code="USD"):
        return self.create(
            "charges",
            dict(
                shipment=job["id"],
                direction=side,
                currency=code,
                party="Sample",
                item="Freight",
                amount=amount,
            ),
        )

    def test_same_instant_uses_different_local_days_and_preserves_source_links(self):
        west = self.branch()
        cn = self.branch("EAST", "CN", "Asia/Shanghai")
        t = datetime(2025, 3, 9, 7, 30, tzinfo=UTC)
        for office in (cn, self.workspace, west):
            self.job_at(office, t, weight="43", packages=3)
        before = timezone.get_current_timezone()
        data = self.compare(self.workspace, cn, west, from_on="2025-03-09", through="2025-03-09")
        self.assertEqual(timezone.get_current_timezone(), before)
        self.assertEqual(amounts(data)["jobs"], "2")
        self.assertEqual(amounts(data, "previous")["jobs"], "1")
        self.assertEqual(
            (data["previous_from"], data["previous_through"]), ("2025-03-08", "2025-03-08")
        )
        china, usa = data["regions"]
        self.assertEqual((china["country"], amounts(china)["kg"]), ("CN", "86.000"))
        self.assertEqual(
            (usa["country"], amounts(usa)["jobs"], amounts(usa)["kg"]), ("US", "0", None)
        )
        self.assertEqual(amounts(usa, "previous")["kg"], "43.000")
        self.reconcile(data)
        filtered = self.compare(
            cn, west, **{**data["scope"], "offices": conditions(cn, west), "f_direction": "import"}
        )
        self.assertEqual(amounts(filtered)["jobs"], "0")
        self.reconcile(filtered)
        self.assertNotIn("offices", self.call("get", "performance", dict(report="volume")))

    def test_other_companies_users_and_expired_memberships_stop_the_entire_read(self):
        west = self.branch()
        east = self.branch("EAST", "CN", "Asia/Shanghai")
        subsidiary = self.branch("SUB", kind="company")

        def allowed(*offices):
            self.assertCountEqual(
                [o["id"] for o in self.meta()["offices"]], [o.pk for o in offices]
            )

        def matched(*offices):
            result = self.compare(*offices)
            self.assertCountEqual([o["id"] for o in result["offices"]], [o.pk for o in offices])
            self.assertCountEqual(
                result["scope"]["offices"].split(","), [str(o.pk) for o in offices]
            )

        allowed(self.workspace, west, east)
        for excluded in (self.remote, subsidiary):
            self.compare(self.workspace, east, excluded, status=403)
        matched(west, east)
        self.use(self.owner, west)
        allowed(east, west, self.workspace)
        matched(self.workspace, east)
        role = Membership.objects.get(user=self.owner, workspace=east)
        for position in ("sales", "finance", "ops", "viewer"):
            role.role = position
            role.save(update_fields=["role"])
            self.compare(east, west, status=403)
            allowed(west, self.workspace)
        role.role = Role.AUDITOR
        role.save()
        allowed(east, west, self.workspace)
        matched(east, west)
        role.active = False
        role.save()
        self.compare(east, west, status=403)
        allowed(west, self.workspace)
        Workspace.objects.filter(pk=west.pk).update(training=True)
        self.meta(403)
        self.use(self.owner, self.workspace)
        self.compare(self.workspace, west, status=403)
        self.use(self.member("finance"), self.workspace)
        self.meta(403)
        self.compare(east, west, status=403)

    def test_follow_up_respects_selection_local_windows_and_current_authority(self):
        west = self.branch()
        east = self.branch("EAST", "CN", "Asia/Shanghai")
        t = datetime(2025, 3, 9, 7, 30, tzinfo=UTC)
        for office in (east, west, self.workspace):
            self.job_at(office, t)
        choose = self.question("哪些分支变化最大？")
        self.assertEqual(choose["proof"]["to"], "/analytics/branches")
        self.assertNotIn("WEST", str(choose))
        settings = dict(
            report="volume",
            metric="jobs",
            from_on="2025-03-09",
            through="2025-03-09",
            f_direction="export",
        )
        data = self.compare(self.workspace, west, **settings)
        delta = self.question("哪些分支变化最大？", data)
        p = delta["proof"]
        self.assertTrue(p["comparison"])
        self.assertFalse(p["changed"])
        self.assertEqual(len(p["rows"]), 2)
        self.assertNotIn("EAST", str(delta))
        self.assertIn("出口", str(p["notes"]))
        self.assertEqual(dict(parse_qsl(urlsplit(p["to"]).query)), data["scope"])
        drop = self.question("Which offices had the biggest drop?", delta, "en")
        self.assertIn("Largest drop", drop["answer"])
        self.assertIn("WEST", drop["answer"])
        self.assertEqual(len(drop["proof"]["rows"]), 1)
        self.assertIn("focus=" + str(west.id), drop["proof"]["rows"][0]["to"])
        regions = self.question("按地区比较", drop)
        self.assertEqual(len(regions["proof"]["rows"]), 2)
        self.assertIn("country=US", str(regions["proof"]["rows"]))
        self.assertIn("中国", regions["answer"])
        increase = self.question("哪些分支上升最多？", regions)
        self.assertNotIn("WEST", increase["answer"])
        prior = self.question("上期最高？", increase)
        self.assertIn("2025-03-08 – 2025-03-08", prior["answer"])
        self.assertIn("WEST", prior["answer"])
        self.assertIn("2025-03-09", self.question("Highest this period?", data, "en")["answer"])
        self.assertIn("2025-02-28", self.question("改看2025年2月票量", data)["answer"])
        Shipment.objects.filter(workspace=west).update(created_at=t + timedelta(hours=2))
        fresh = self.question("Refresh comparison", delta, "en")
        self.assertTrue(fresh["proof"]["changed"])
        self.assertIn("Sources changed", str(fresh["proof"]["notes"]))
        self.assertFalse(self.question("刷新对照", fresh)["proof"]["changed"])
        self.use(self.owner, west)
        self.question("刷新对照", fresh, status=403)
        self.use(self.owner, self.workspace)
        Membership.objects.filter(user=self.owner, workspace=west).update(active=False)
        self.question("按地区比较", fresh, status=403)

    def test_follow_up_changes_measure_without_adding_conditions_or_currency(self):
        west = self.branch()
        data = self.compare(self.workspace, west)
        for text in (
            "哪些分支高于整体？",
            "改看上海分支",
            "改成毛利",
            "改成毛利 USD 和 CNY",
            "多少票和毛利 USD",
            "最高和最低",
            "按客户比较",
            "how many air shipments",
            "write an email",
            "改看本期和上期最高",
            "收入增长 100 万",
            "只看澳洲地区",
            "删除原始记录",
            "改到西区",
        ):
            with self.subTest(text=text):
                self.question(text, data, status=400)
        money = self.question("改成毛利 USD", data)
        self.assertIn("currency=USD", money["proof"]["to"])
        self.assertIn("USD", money["answer"])
        self.assertIn("currency=JPY", self.question("改看日元", money)["proof"]["to"])
        self.assertNotIn("currency=", self.question("改看本月票量", money)["proof"]["to"])
        filtered = self.compare(self.workspace, west, report="ocean", f_channel="manual")
        self.question("改看本月票量", filtered, status=400)

    def test_no_silent_filters_missing_dates_duplicate_or_implicit_offices(self):
        w = self.branch()
        for options in [
            dict(offices=str(w.pk)),
            dict(offices=conditions(w, w)),
            dict(offices="1,2,"),
            dict(offices=",".join(map(str, range(1, 32)))),
            dict(through=""),
            dict(sheet="17"),
            dict(q="pay"),
            dict(f_owner="14"),
            dict(f_unsupported="1"),
            dict(metric="pass"),
            dict(report="aging"),
            dict(report="profit"),
            dict(report="profit", currency="ABC"),
            dict(currency="JPY"),
            dict(export="xlsx"),
            dict(report="ocean", f_customer="12"),
            dict(from_on="2020-06-01", through="2021-06-30"),
        ]:
            with self.subTest(args=options):
                self.compare(self.workspace, w, status=400, **options)
        self.call("get", PATH, {"offices": [str(self.workspace.pk), str(w.pk)]}, 400)

    def test_original_currency_margin_recomputed_from_unrounded_revenue_and_cost(self):
        west = self.branch()
        for office, sale, buy in ((west, "100", "90"), (self.workspace, "300", "120")):
            job = self.job_at(office)
            self.fee(job, "AR", sale)
            self.fee(job, "AP", buy)
            self.fee(job, "AP", "9000", "JPY")
        periods = dict(from_on="2025-01-01", through="2025-12-31")
        Shipment.objects.filter(workspace__in=[self.workspace, west]).update(
            created_at=datetime(2025, 7, 1, 8, tzinfo=UTC)
        )
        data = self.compare(
            west, self.workspace, report="profit", currency="USD", metric="margin_pct", **periods
        )
        v = amounts(data)
        self.assertEqual(
            (v["revenue"], v["cost"], v["profit"], v["margin_pct"]),
            ("400.00", "210.00", "190.00", "47.50"),
        )
        self.assertTrue(all(x["other_currencies"] == ["JPY"] for x in data["offices"]))
        self.assertEqual(data["current"]["measures"]["margin_pct"]["denominator"], "400.00")
        self.assertEqual(
            {r["country"]: r["vs_total"]["margin_pct"] for r in data["regions"]},
            {"US": "-37.50", "CN": "12.50"},
        )
        gap = self.question("哪些地区低于整体？", data)
        self.assertIn("-37.50 个百分点", gap["answer"])
        self.assertIn("country=US", gap["proof"]["rows"][0]["to"])
        self.assertNotIn("country=CN", str(gap["proof"]["rows"]))
        self.reconcile(data)
        yen = self.compare(west, self.workspace, report="profit", currency="JPY", **periods)
        self.assertEqual(amounts(yen)["profit"], "-18000")
        self.assertIsNone(amounts(yen)["margin_pct"])
        self.assertTrue(all(r["vs_total"]["margin_pct"] is None for r in yen["offices"]))
        self.reconcile(yen)

    def test_all_choices_and_current_links_agree_with_single_office_reports(self):
        w = self.branch()
        self.job_at(w)
        self.job_at(self.workspace)
        reports = self.meta()["reports"]
        self.assertGreaterEqual(len(reports), 12)
        for r in reports:
            with self.subTest(report=r["key"]):
                selection = dict(report=r["key"], metric=r["metric"])
                if r["financial"]:
                    selection["currency"] = "USD"
                data = self.compare(self.workspace, w, **selection)
                self.reconcile(data)
                self.assertEqual(self.compare(**data["scope"])["digest"], data["digest"])

    def test_office_workbook_rechecks_the_set_and_current_rows_before_export(self):
        west = self.branch()
        self.job_at(west, weight="490.125", category="general")
        self.use(self.owner, self.workspace)
        data = self.compare(
            self.workspace,
            west,
            metric="kg",
            f_direction="export",
            from_on="2025-02-01",
            through="2025-02-28",
        )
        selection = dict(data["scope"], export="xlsx", lang="en", digest=data["digest"])
        res = self.client.get("/api/" + PATH + "/", selection)
        self.assertEqual(res.status_code, 200, getattr(res, "data", None))
        book = load_workbook(BytesIO(b"".join(res.streaming_content)))
        self.assertEqual(
            book.sheetnames,
            ["Selected offices", "Office comparison", "Regional comparison", "Basis", "Sources"],
        )
        source = list(book["Sources"].values)[-1]
        self.assertIn(west.time_zone, source)
        self.assertIn(data["offices"][-1]["digest"], source)
        self.assertIn("f_direction=export", source[-1])
        self.assertEqual(Decimal(str(book["Selected offices"]["C3"].value)), 0)
        Shipment.objects.filter(workspace=west).update(
            created_at=datetime(2025, 2, 16, 9, tzinfo=UTC)
        )
        self.compare(status=409, **selection)
        fresh = self.compare(**data["scope"])
        self.assertEqual(amounts(fresh)["kg"], "490.125")
        Membership.objects.filter(workspace=west, user=self.owner).update(active=False)
        self.compare(status=403, **dict(selection, digest=fresh["digest"]))


class SeaBranches(Comparing, SeaCase):
    def test_automation_weighted_by_known_requests_and_actual_replies(self):
        branch = self.branch("SECOND", "CN", "Asia/Shanghai")
        day = self.now - timedelta(days=3)
        for office, channels in (
            (branch, ["exchange"]),
            (self.workspace, ["manual", "portal", "manual", "unknown"]),
        ):
            self.use(self.owner, office)
            self.owner_org = self.create("customers", dict(name="Lumen"))
            for i, channel in enumerate(channels):
                booking = self.booking(consol=self.sailing()["id"])
                self.attach(booking, self.job())
                self.request(booking, via=channel)
                self.response(
                    booking,
                    "accept" if i == 0 else "change",
                    via="exchange" if i == 0 else "manual",
                )
        data = self.compare(
            self.workspace,
            branch,
            report="ocean",
            metric="automation",
            from_on=day.date().isoformat(),
            through=self.date(),
        )
        stats = data["current"]["measures"]
        self.assertEqual(stats["automation"], dict(value="25.00", sum="1", n=4, denominator="4"))
        self.assertEqual(stats["auto_reply"]["value"], "40.00")
        watch = self.compare(
            self.workspace,
            branch,
            report="forward",
            metric="watch",
            from_on=self.date(),
            through=self.date(1),
            f_attention="watch",
            f_booked_by="desk",
        )
        self.assertEqual(watch["current"]["measures"]["watch"]["value"], "3")
        self.assertEqual(watch["current"]["measures"]["change"]["value"], "3")
        self.assertIsNone(watch["current"]["measures"]["slow"]["value"])
        self.assertEqual(watch["current"]["measures"]["history"]["value"], "33.33")
        day_result = self.question("明天哪个分支优先跟进的订舱最多", watch)
        self.assertIn(self.date(1), day_result["answer"])
        self.assertIn("优先跟进", day_result["answer"])
        none = self.compare(
            self.workspace,
            branch,
            report="forward",
            metric="with_history",
            from_on=self.date(),
            through=self.date(1),
            f_history_size="none",
        )
        self.assertEqual(none["current"]["count"], 1)
        self.assertEqual(none["current"]["measures"]["with_history"]["value"], "0")
        self.assertEqual(stats["manual_share"], dict(value="75.00", sum="3", n=4, denominator="4"))
        self.assertEqual(stats["manual_reply"], dict(value="60.00", sum="3", n=5, denominator="5"))
        self.assertEqual(
            {w["id"]: w["vs_total"]["manual_share"] for w in data["offices"]},
            {branch.id: "-75.00", self.workspace.id: "25.00"},
        )
        self.assertEqual(data["regions"][0]["vs_total"]["manual_share"], "0.00")
        distance = self.question("人工提交比例低于整体的分支", data)
        self.assertIn("SECOND", distance["answer"])
        self.assertIn("-75.00 个百分点", distance["answer"])
        self.assertIn("整体 75.00 % (3 / 4)", distance["proof"]["rows"][0]["note"])
        other = self.question("Which offices are above the overall value?", distance, "en")
        self.assertIn("+25.00 pp", other["answer"])
        self.assertNotIn("SECOND", other["answer"])
        self.assertIn("60.00 % (3 / 5)", self.question("改看人工回复比例", other)["answer"])
        picked = dict(data["scope"], export="xlsx", lang="en", digest=data["digest"])
        downloaded = self.client.get("/api/" + PATH + "/", picked)
        book = load_workbook(BytesIO(b"".join(downloaded.streaming_content)))
        entries = [
            r
            for r in book["Office comparison"].values
            if r[4] == "Manual submission share" and r[1] == "SECOND"
        ]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0][-1], -75)
        self.assertIn(f"/analytics/office/{branch.pk}?", str(list(book["Sources"].values)))
        self.assertEqual(amounts(data)["acceptance"], "40.00")
        self.assertEqual(amounts(data)["manual"], "3")
        self.assertEqual(amounts(data)["unknown"], "1")
        self.assertEqual(len(data["regions"]), 1)
        self.assertEqual(amounts(data["regions"][0])["automation"], "25.00")
        self.reconcile(data)
        result = self.question("海运订舱自动提交比例最高", data)
        self.assertIn("25.00 % (1 / 4)", result["answer"])
        self.assertIn("SECOND", result["answer"])
        self.assertIn("100.00 % (1 / 1)", result["answer"])
        by_country = self.question("Compare by region", result, "en")
        self.assertEqual(by_country["proof"]["rows"], [])
        self.assertIn("without samples", str(by_country["proof"]["notes"]))
        self.assertIn(
            "country=CN",
            str(
                self.question("Highest sea booking automation rate by region", result, "en")[
                    "proof"
                ]["rows"]
            ),
        )
        self.assertIn("metric=manual", self.question("改成人工提交数", result)["proof"]["to"])
        changed = self.compare(**data["scope"], f_channel="manual")
        self.assertEqual(amounts(changed)["requests"], "2")
        self.reconcile(changed)


class AirBranches(Comparing, AirCase):
    def test_documented_air_response_uses_lots_not_office_averages(self):
        branch = self.branch("EAST", "CN", "Asia/Shanghai")
        for office, intervals in ((branch, [8]), (self.workspace, [1, 3, None])):
            self.use(self.owner, office)
            self.customer = self.create("customers", dict(name="Atlas Books"))
            for i, interval in enumerate(intervals):
                self.setup_file()
                times = (
                    dict(applied_at=self.t(-48), answered_at=self.t(-48 + interval))
                    if interval
                    else {}
                )
                self.book(
                    [self.flight(f"ZX1{i}")],
                    f"Reference {i}",
                    recorded=True,
                    confirmation="Earlier booking",
                    **times,
                )
        data = self.compare(
            self.workspace,
            branch,
            report="air",
            metric="actual_response",
            from_on=str(timezone.localdate() - timedelta(days=5)),
            through=str(timezone.localdate() + timedelta(days=1)),
        )
        m = data["current"]["measures"]
        self.assertEqual(m["actual_response"], dict(value="4.00", n=3, sum="12", denominator="3"))
        self.assertEqual(m["time_coverage"]["value"], "75.00")
        self.assertEqual(m["untimed"]["value"], "1")
        self.assertIsNone(m["response"]["value"])
        self.reconcile(data)
        result = self.question("各分支空运订舱平均实际响应时长", data)
        for n in ("4.00", "2.00", "8.00"):
            self.assertIn(n, result["answer"] + str(result["proof"]["rows"]))
        coverage = self.question("各分支空运订舱响应时刻齐备率", result)
        self.assertIn("75.00", coverage["answer"])
        self.assertEqual(len(coverage["proof"]["rows"]), 2)
        en = self.question("Air booking response time by office", data, lang="en")
        self.assertEqual(len(en["proof"]["rows"]), 2)
        delta = self.question("各分支空运订舱平均实际响应时长变化最大", data)
        self.assertEqual(delta["proof"]["rows"], [])
        self.assertIn("缺少样本", str(delta["proof"]["notes"]))

    def test_confirmed_air_bookings_keep_previously_confirmed_lots_out_of_response_time(self):
        branch = self.branch("EAST", "CN", "Asia/Shanghai")
        for office in (branch, self.workspace):
            self.use(self.owner, office)
            self.customer = self.create("customers", dict(name="Polar"))
            self.setup_file(n=2)
            b = self.book([self.flight()], recorded=True, confirmation="Earlier booking")
            self.assertTrue(b["id"])
        data = self.compare(
            self.workspace,
            branch,
            report="air",
            from_on=str(timezone.localdate() - timedelta(days=2)),
        )
        self.assertEqual(amounts(data)["orders"], "2")
        self.assertEqual(amounts(data)["jobs"], "4")
        self.assertEqual(amounts(data)["confirmed"], "100.00")
        self.assertIsNone(amounts(data)["response"])
        self.reconcile(data)
        flights = self.compare(
            self.workspace,
            branch,
            report="flights",
            by="plan",
            through=str(timezone.localdate() + timedelta(days=3)),
        )
        self.assertEqual(amounts(flights)["flights"], "2")
        self.assertEqual(amounts(flights)["jobs"], "4")
        self.reconcile(flights)
