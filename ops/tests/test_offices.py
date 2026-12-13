# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime
from unittest.mock import patch

from ops.models import Membership, Workspace

from .base import BusinessCase


class OfficeTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.profile = {
            "name": "Pacific Trade",
            "code": "LAX",
            "country": "US",
            "time_zone": "America/Los_Angeles",
            "base_currency": "USD",
        }
        self.hub = {
            "code": "USQZX",
            "country": "US",
            "en": "Ocean Logistics Park",
            "zh": "远洋中心",
            "kind": "depot",
            "lat": "35.123456",
            "lon": "-118.12",
            "time_zone": "America/Los_Angeles",
        }

    def test_workspace_language_is_independent_and_admin_only(self):
        profile = dict(self.profile, action="company", language="en")
        self.use(self.member("manager"), self.workspace)
        self.call("post", "offices", profile, 403, 1)
        self.use(self.owner, self.workspace)
        self.call("post", "offices", dict(profile, language="xx"), 400, 1)
        org = self.create("offices", profile, version=1)
        self.assertEqual(org["language"], "en")

        def language():
            return {r["id"]: r["language"] for r in self.call("get", "session")["workspaces"]}

        self.assertEqual(language()[self.workspace.pk], "")
        self.assertEqual(language()[org["id"]], "en")
        self.use(self.owner, Workspace.objects.get(pk=org["id"]))
        legacy = dict(self.profile, action="update")
        self.call("post", "offices", legacy, 200, 1)
        self.assertEqual(language()[org["id"]], "en")
        self.call("post", "offices", dict(legacy, language="zh"), 200, 2)
        self.assertEqual(language()[org["id"]], "zh")
        self.call("post", "offices", dict(legacy, language=""), 200, 3)
        self.assertEqual(language()[org["id"]], "")

    def test_company_scope_calendar_and_local_codes(self):
        source = self.call("get", "geography")
        self.assertGreaterEqual(len(source["countries"]), 249)
        self.assertIn("INR", source["currencies"])
        self.assertIn("America/Sao_Paulo", source["zones"])
        self.call("post", "offices", dict(self.profile, action="branch"), 400, 1)
        office = self.create("offices", dict(self.profile, action="company"), version=1)
        self.call("post", "offices", dict(self.profile, action="company"), 409, 1)
        child = Workspace.objects.get(pk=office["id"])
        user = self.member("manager")
        self.use(user, child)
        self.call("get", "overview", status=403)
        self.use(user, self.workspace)
        self.assertEqual(self.call("get", "offices")["offices"], [])
        self.call("post", "offices", dict(self.profile, action="update"), 403, 1)
        Membership.objects.create(workspace=child, user=user, role="viewer")
        with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 13, 2, tzinfo=UTC)):
            self.assertEqual(str(self.call("get", "overview")["date"]), "2026-12-13")
            self.use(user, child)
            self.assertEqual(self.call("get", "overview")["date"], "2026-12-12")
            self.call("post", "customers", {"name": "New"}, 403)
        self.use(self.owner, child)
        station = self.create("locations", self.hub)
        self.assertEqual(self.call("get", "ports")["USQZX"]["lat"], 35.123456)
        self.call("post", "locations", dict(self.hub, code="CNXYZ"), 400)
        self.call("post", "locations", dict(self.hub, code="USXYB", lat=110), 400)
        self.call("patch", f"locations/{station['id']}", {"code": "USZZZ"}, 400, 1)
        self.use(self.owner, self.workspace)
        self.assertNotIn("USQZX", self.call("get", "ports"))

    def test_currency_lock_and_role_separation(self):
        profile = self.call("post", "offices", dict(self.profile, action="update"), version=1)
        self.assertEqual(profile["base_currency"], "USD")
        self.call("post", "offices", dict(self.profile, action="update"), 409, 1)
        self.call(
            "post", "offices", dict(self.profile, action="update", time_zone="Moon/Sea"), 400, 2
        )
        customer = self.create("customers", {"name": "Shop"})
        job = self.create(
            "shipments",
            dict(
                customer=customer["id"],
                equipment="20GP",
                quantity=1,
                origin="CNSHA",
                destination="USLAX",
            ),
        )
        bill = dict(
            shipment=job["id"],
            item="Transport",
            amount="100",
            direction="AR",
            party="Shop",
            currency="JPY",
        )
        self.use(self.member("accountant"), self.workspace)
        self.create("charges", bill)
        self.use(self.owner, self.workspace)
        self.call(
            "post", "offices", dict(self.profile, action="update", base_currency="EUR"), 400, 2
        )
        for role in ("service", "warehouse", "dispatch", "customs", "hr", "pricing", "auditor"):
            self.use(self.member(role), self.workspace)
            self.call("post", "charges", bill, 403)
            self.call("get", "audit", status=200 if role == "auditor" else 403)
            self.call("get", "rates", status=200 if role in ("pricing", "auditor") else 403)
