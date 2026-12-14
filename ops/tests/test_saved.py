# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from openpyxl import load_workbook

from ops.exchange.models import RateSheet
from ops.models import Audit, Charge, Membership, Role

from .test_profit import EarningsCase

PATH = "performance/views"


class Preferences(EarningsCase):
    def test_role_shortcuts_resolve_under_the_current_membership(self):
        for role in (
            Role.ADMIN,
            Role.AUDITOR,
            Role.MANAGER,
            Role.SALES,
            Role.OPS,
            Role.CUSTOMS,
            Role.VIEWER,
            Role.PRICING,
            Role.SERVICE,
            Role.DISPATCH,
            Role.ACCOUNTANT,
            Role.WAREHOUSE,
            Role.FINANCE,
        ):
            self.use(self.member(role, "check_" + role), self.workspace)
            menu = self.call("get", PATH)
            self.assertTrue(menu["presets"])
            for starter in menu["presets"]:
                q = starter["params"]
                self.report(**q)
                if role in (Role.OPS, Role.VIEWER):
                    self.assertNotIn(q["report"], ("profit", "quotes", "aging", "costs"))
        self.use(self.member("hr"), self.workspace)
        self.call("get", PATH, status=403)

    def test_private_scope_role_changes_rename_archive_and_stale_version(self):
        payload = dict(
            title="East lane",
            params=dict(
                report="volume", f_mode="ocean", q="Trade notes", group="customer", sort="label"
            ),
        )
        key = str(uuid4())
        item = self.create(PATH, payload, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(item, self.create(PATH, payload, HTTP_IDEMPOTENCY_KEY=key))
        self.call("post", PATH, dict(payload, title="EAST LANE"), 409)
        action = dict(action="update", id=item["id"], params=payload["params"], title="Revised")
        result = self.call("post", PATH, action, version=1)
        self.assertEqual(result["params"]["sort"], "label")
        self.assertEqual(result["params"]["q"], "Trade notes")
        self.call("post", PATH, action, 409, 1)
        self.use(self.owner, self.remote)
        self.assertFalse(self.call("get", PATH)["results"])
        self.call("post", PATH, action, 404, 2)
        self.use(self.peer, self.workspace)
        self.assertFalse(self.call("get", PATH)["results"])
        self.call("post", PATH, action, 404, 2)
        self.use(self.owner, self.workspace)
        m = Membership.objects.filter(workspace=self.workspace, user=self.owner)
        m.update(role="manager")
        self.assertFalse(self.call("get", PATH)["results"])
        m.update(role="admin")
        self.assertEqual(self.call("get", PATH)["results"], [result])
        self.call("post", PATH, dict(id=item["id"], action="archive"), version=2)
        self.assertFalse(self.call("get", PATH)["results"])
        self.create(PATH, payload)
        events = Audit.objects.filter(resource="analysisview")
        self.assertEqual(events.count(), 4)
        self.assertFalse(any("Trade notes" in str(e.changes) for e in events))

    def test_published_operations_view_never_contains_rates_or_other_role_filters(self):
        ref = dict(
            title="Handoffs",
            window="week",
            params=dict(report="tasks", f_state="overdue", group="owner"),
            audience="ops",
        )
        self.call("post", PATH, dict(ref, params=dict(report="profit")), 400)
        rate = self.rate()
        self.call(
            "post",
            PATH,
            dict(ref, audience="sales", params=dict(report="profit", sheet=rate, currency="USD")),
            400,
        )
        self.create(
            PATH,
            dict(
                ref, audience="accountant", params=dict(report="profit", sheet=rate, currency="USD")
            ),
        )
        item = self.create(PATH, ref)
        self.use(self.member("ops"), self.workspace)
        rows = self.call("get", PATH)["results"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["can_edit"])
        self.assertEqual(rows[0]["params"]["f_state"], "overdue")
        self.call("post", PATH, ref, 403)
        self.call("post", PATH, dict(id=item["id"], action="archive"), 403, 1)
        self.create(PATH, dict(title=ref["title"], params=ref["params"]))
        self.assertEqual(len(self.call("get", PATH)["results"]), 2)
        Membership.objects.filter(user=self.owner, workspace=self.workspace).update(role="ops")
        self.assertEqual(len(self.call("get", PATH)["results"]), 1)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", PATH)["results"], [])
        self.use(self.member("viewer"), self.workspace)
        self.call("post", PATH, dict(title="Private", params=dict(report="volume")), 403)

    def test_rolling_dates_across_leap_year_and_fixed_drill(self):
        self.create(
            PATH,
            dict(
                title="Last month",
                window="prev",
                params=dict(
                    report="service",
                    metric="missing_arr",
                    include="positive",
                    grain="week",
                    f_mode="air",
                ),
            ),
        )
        fixed = dict(
            from_on=self.date(-8),
            through=self.date(),
            grain="day",
            slice=self.date(-7),
            f_direction="import",
        )
        self.create(PATH, dict(title="Static", window="fixed", params=fixed))
        self.call("post", PATH, dict(title="Rolling", window="week", params=fixed), 400)
        with patch("ops.metrics.saved.timezone.localdate", return_value=date(2024, 3, 15)):
            last, regular = self.call("get", PATH)["results"]
        self.assertEqual(last["params"]["from_on"], "2024-02-01")
        self.assertEqual(last["params"]["through"], "2024-02-29")
        self.assertEqual(last["params"]["include"], "positive")
        for k, v in fixed.items():
            self.assertEqual(regular["params"][k], v)
        self.call("post", PATH, dict(title="No", params=dict(export=1)), 400)
        self.call(
            "post", PATH, dict(title="Future", window="next", params=dict(report="aging")), 400
        )

    def test_retired_rate_cannot_be_substituted_when_view_opens(self):
        pk = self.rate()
        opts = dict(report="profit", sheet=pk, currency="USD", valuation_on=self.date(-2))
        item = self.create(PATH, dict(title="Plan", window="month", params=opts))
        self.assertEqual(item["params"]["valuation_on"], self.date(-2))
        RateSheet.objects.filter(pk=pk).update(state="retired")
        data = self.call("get", PATH)["results"][0]["params"]
        self.assertEqual(data["sheet"], str(pk))
        self.report(status=400, **data)


class Workbooks(EarningsCase):
    def book(self, r, lang="zh"):
        query = {
            **r["scope"],
            **r["selection"],
            "export": "xlsx",
            "digest": r["digest"],
            "lang": lang,
            "limit": "1",
            "group_limit": "1",
        }
        reply = self.client.get("/api/performance/", query)
        self.assertEqual(reply.status_code, 200, getattr(reply, "data", reply.status_code))
        return load_workbook(BytesIO(b"".join(reply.streaming_content)))

    def test_shared_status_group_preserves_import_and_export_meaning_in_both_languages(self):
        inbound = self.create(
            "shipments",
            dict(
                mode="air",
                direction="import",
                customer=self.customer["id"],
                origin="DEFRA",
                destination="CNPVG",
                equipment="LOOSE",
                quantity=1,
            ),
        )
        summary = self.report("volume", group="stage", metric="kg")
        self.assertEqual(summary["current"]["count"], 3)
        self.assertEqual([r["key"] for r in summary["groups"]], ["draft"])
        for lang, group, prealert, booking in (
            ("zh", "待订舱或预报", "待预报", "待订舱"),
            ("en", "Awaiting booking or pre-alert", "Awaiting pre-alert", "Awaiting booking"),
        ):
            book = self.book(summary, lang)
            self.addCleanup(book.close)
            grouped = book["分组" if lang == "zh" else "Groups"]
            jobs = book["构成明细" if lang == "zh" else "Contributors"]
            self.assertEqual((grouped["A3"].value, grouped["B3"].value), (group, "draft"))
            rows = list(jobs.values)
            index = rows[1].index("业务状态" if lang == "zh" else "Status")
            self.assertEqual(
                {row[0]: row[index] for row in rows[2:]},
                {inbound["number"]: prealert, **{j["number"]: booking for j in self.jobs}},
            )

    def test_all_rows_and_groups_include_other_pages_with_preserved_text_and_units(self):
        self.charge(amount="9.006", currency="KWD", item="=Handling", party="=Client name")
        self.charge(amount="140.210", currency="KWD", party="000154")
        self.charge(1, amount="8.623", currency="KWD", party="Next", direction="AP")
        r = self.report(
            "costs", currency="KWD", group="party", limit=1, group_limit=1, metric="estimated_AR"
        )
        self.assertEqual(len(r["results"]), 1)
        self.assertEqual(len(r["groups"]), 1)
        book = self.book(r, "en")
        self.assertEqual(
            book.sheetnames, ["Scope", "Measures", "Groups", "Trend", "Contributors", "Evidence"]
        )
        self.assertEqual(book["Groups"].max_row, 5)
        self.assertEqual(book["Contributors"].max_row, 5)
        self.assertEqual(book["Trend"].max_row, len(r["trend"]) + 2)
        self.assertIn(r["digest"], [x.value for x in book["Scope"]["B"]])
        amounts = [
            cell for row in book["Contributors"].rows for cell in row if cell.value == 140.21
        ]
        self.assertTrue(amounts)
        self.assertIn("0.000", amounts[0].number_format)
        for sheet in book:
            self.assertTrue(all(c.data_type != "f" for row in sheet.rows for c in row))
        parties = [c.value for c in book["Groups"]["A"]]
        self.assertIn("000154", parties)
        self.assertIn("=Client name", parties)
        self.assertIn("=Handling", [c.value for row in book["Contributors"].rows for c in row])
        book.close()

    def test_slice_aging_exports_only_its_closing_balance_and_preserves_rates(self):
        x = self.issue()
        self.bank(x, "10")
        sid = self.rate()
        r = self.report("aging", sheet=sid, currency="USD", slice=self.date(-1), grain="day")
        book = self.book(r)
        self.assertEqual(book["构成明细"].max_row, 3)
        self.assertEqual(book["构成明细"]["B3"].value.date(), self.today - timedelta(days=1))
        self.assertEqual(book["构成明细"]["E3"].value, 165.78)
        self.assertEqual(book["指标"]["D3"].value, 155.78)
        self.assertEqual(book["指标"]["L3"].value, 165.78)
        self.assertIn("JPY", [c.value for c in book["估值依据"]["A"]])
        self.assertTrue(any("/shipments/" in str(c.value) for c in book["核对依据"]["E"]))
        book.close()

    def test_require_screen_digest_filter_scope_and_live_role(self):
        ar = self.issue()
        old = self.report()
        proof = dict(export="xlsx", digest=old["digest"])
        self.report(status=400, export=1)
        self.report(status=409, group="lane", **proof)
        self.use(self.peer, self.workspace)
        self.report(status=409, **proof)
        self.use(self.member("ops"), self.workspace)
        self.report(status=400, **proof)
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            f"charges/{ar}/void",
            dict(reason="Duplicate"),
            version=Charge.objects.get(pk=ar).version,
        )
        self.report(status=409, **proof)
