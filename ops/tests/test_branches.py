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

    def reconcile(self, data):
        origin = self.workspace
        for row in data["offices"]:
            self.use(self.owner, Workspace.objects.get(pk=row["id"]))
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
        self.assertEqual(
            {w["id"] for w in self.meta()["offices"]}, {east.pk, west.pk, self.workspace.pk}
        )
        for excluded in (self.remote, subsidiary):
            self.compare(self.workspace, east, excluded, status=403)
        self.compare(west, east)
        self.use(self.owner, west)
        self.assertEqual(len(self.meta()["offices"]), 3)
        self.compare(self.workspace, east)
        role = Membership.objects.get(user=self.owner, workspace=east)
        for position in ("sales", "finance", "ops", "viewer"):
            role.role = position
            role.save(update_fields=["role"])
            self.compare(east, west, status=403)
            self.assertNotIn(east.pk, [r["id"] for r in self.meta()["offices"]])
        role.role = Role.AUDITOR
        role.save()
        self.compare(east, west)
        role.active = False
        role.save()
        self.compare(east, west, status=403)
        Workspace.objects.filter(pk=west.pk).update(training=True)
        self.meta(403)
        self.use(self.owner, self.workspace)
        self.compare(self.workspace, west, status=403)
        self.use(self.member("finance"), self.workspace)
        self.meta(403)
        self.compare(east, west, status=403)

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
        self.reconcile(data)
        yen = self.compare(west, self.workspace, report="profit", currency="JPY", **periods)
        self.assertEqual(amounts(yen)["profit"], "-18000")
        self.assertIsNone(amounts(yen)["margin_pct"])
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
        self.assertEqual(amounts(data)["acceptance"], "40.00")
        self.assertEqual(amounts(data)["manual"], "3")
        self.assertEqual(amounts(data)["unknown"], "1")
        self.assertEqual(len(data["regions"]), 1)
        self.assertEqual(amounts(data["regions"][0])["automation"], "25.00")
        self.reconcile(data)
        changed = self.compare(**data["scope"], f_channel="manual")
        self.assertEqual(amounts(changed)["requests"], "2")
        self.reconcile(changed)


class AirBranches(Comparing, AirCase):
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
