# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from ops import product
from ops.access import STATION_BOARDS
from ops.boards.base import BOARDS
from ops.models import Audit, Membership, Role, Task

from .boards import BoardCase
from .road import fleet_data


class ProfileTests(BoardCase):
    def adjust(self, *modules, ws=None, version=None, why="GO-021"):
        owner = ws or self.workspace
        call_command(
            "product_scope",
            "--workspace",
            str(owner.pk),
            "--set",
            *modules,
            "--revision",
            str(owner.version if version is None else version),
            "--evidence",
            why,
            stdout=io.StringIO(),
        )
        owner.refresh_from_db()

    def slugs(self):
        return {b["slug"] for row in self.call("get", "work") for b in row["boards"]}

    def test_fresh_workspace_rejects_direct_extension_access_before_lookup_or_write(self):
        self.assertEqual(self.workspace.extensions, [])
        self.assertEqual(self.slugs(), product.BASE)
        self.assertTrue(
            {"air-files", "ocean-bookings", "exchange-rates", "advance-reports"} <= self.slugs()
        )
        for url in (
            "work/yards",
            "work/drivers/1",
            "work/road-orders/0/new",
            "work/road-orders/0/new/customer",
            "work/rail-notes/1/download/pdf",
            "field",
            "field/1/kit",
        ):
            self.call("get", url, status=404)
        self.add("fleets", fleet_data(), 404)
        for role in product.FIELD:
            self.call("post", "team", dict(action="invite", role=role), 403)
        self.assertTrue(all(not w["extensions"] for w in self.call("get", "session")["workspaces"]))
        self.assertIn("warehouse", self.call("get", "session")["workspaces"][0]["roles"])

    @tag("operator")
    def test_command_rejects_unknown_duplicate_implicit_or_stale_and_audits_only_changes(self):
        for names in [("typo",), ("yard",), ("supply", "supply"), ("stock",)]:
            with self.assertRaises(CommandError):
                self.adjust(*names)
        with self.assertRaises(CommandError):
            self.adjust("road", why=" ")
        self.adjust("supply", "stock")
        with self.assertRaises(CommandError):
            self.adjust("rail", version=1)
        self.adjust("stock", "supply")
        audit = Audit.objects.get(action="extensions")
        self.assertEqual(audit.changes["before"], [])
        self.assertEqual(audit.changes["after"], ["stock", "supply"])
        self.assertEqual(self.workspace.version, 2)
        self.assertTrue({"inventory", "products", "storage-bills"} <= self.slugs())
        self.assertNotIn("entries", self.slugs())
        self.assertTrue(product.BASE <= self.slugs())

    @tag("operator")
    def test_profiles_are_independent_and_closing_blocks_old_replay_and_invites(self):
        self.adjust("road", "yard")
        self.assertIn("yard-visits", self.slugs())
        self.assertNotIn("rail-orders", self.slugs())
        key = str(uuid4())
        fleet = self.add("fleets", fleet_data(), HTTP_IDEMPOTENCY_KEY=key)
        token = self.create("team", dict(action="invite", role="driver"))["token"]
        self.use(self.owner, self.remote)
        self.assertEqual(self.slugs(), product.BASE)
        self.call("get", "work/fleets", status=404)
        driver = self.member(Role.DRIVER)
        self.use(driver, self.workspace)
        self.assertTrue(self.slugs() <= set(("driver-duties", "road-runs", "driver-statements")))
        self.adjust()
        self.call("get", "work", status=403)
        self.assertEqual(self.call("get", "session")["workspaces"], [])
        self.use(self.owner, self.workspace)
        self.add("fleets", fleet_data(), 404, HTTP_IDEMPOTENCY_KEY=key)
        self.call("post", "session", dict(action="join", token=token), 403)
        self.call("get", fleet["link"][1:], status=404)
        self.assertTrue(Membership.objects.get(user=driver).active)
        self.adjust("road")
        self.assertIn("WEST", json.dumps(self.view(fleet)))

    @tag("operator")
    def test_hidden_tasks_are_retained_but_omitted_from_work_search_and_ai(self):
        self.adjust("road")
        f = self.add("fleets", fleet_data())
        task = Task.objects.create(
            workspace=self.workspace,
            number="T1000",
            title="FleetCapacity",
            due_on=timezone.localdate(),
            managed=True,
            work_link=f["link"],
        )
        self.assertEqual(self.call("get", "tasks")["count"], 1)
        self.assertIn("FleetCapacity", json.dumps(self.call("get", "studio")))
        self.assertIn(
            "FleetCapacity", json.dumps(self.call("get", "search", dict(q="FleetCapacity")))
        )
        self.adjust()
        self.assertEqual(self.call("get", "tasks")["count"], 0)
        self.call("get", f"tasks/{task.pk}", status=404)
        for route in ("overview", "studio", "studio/backlog", "search"):
            self.assertNotIn(
                "FleetCapacity", json.dumps(self.call("get", route, dict(q="FleetCapacity")))
            )
        self.assertIsNone(Task.objects.get(pk=task.pk).completed_at)
        self.adjust("road")
        self.assertEqual(self.call("get", "tasks")["count"], 1)

    @tag("operator")
    def test_all_operator_modules_remain_explicitly_reachable(self):
        self.adjust(*product.OPTIONS)
        for role in Role:
            self.use(self.owner if role == Role.ADMIN else self.member(role), self.workspace)
            if role == Role.HR:
                self.call("get", "work", status=403)
                continue
            expected = {
                slug
                for slug, b in BOARDS.items()
                if role in b.read and slug in STATION_BOARDS.get(role, (slug,))
            }
            self.assertEqual(self.slugs(), expected)

    def test_core_booking_uses_no_operator_tables(self):
        import re

        from django.apps import apps

        modules = {
            "supply",
            "road",
            "rail",
            "railnet",
            "river",
            "warehouse",
            "fulfilment",
            "liner",
            "agency",
            "yard",
            "entries",
            "excise",
            "bonded",
            "borders",
            "cds",
            "transit",
            "ncts",
            "duty",
            "lowvalue",
        }
        tables = {
            m._meta.db_table
            for m in apps.get_app_config("ops").get_models()
            if m.__module__.split(".")[1] in modules
        }
        day = str(timezone.localdate())
        lane = dict(origin="CNSHA", destination="DEHAM")
        customer = self.create("customers", {"name": "Eclipse"})
        with CaptureQueriesContext(connection) as actions:
            consol = self.create(
                "consols",
                dict(
                    lane,
                    carrier="Ocean 1",
                    vessel="Arc",
                    voyage="101",
                    etd=day,
                    eta=day,
                    mbl="MB101",
                ),
            )
            job = self.create(
                "shipments",
                dict(
                    lane,
                    customer=customer["id"],
                    quantity=1,
                    equipment="40HQ",
                    goods="Books",
                    packages=12,
                    weight=1200,
                ),
            )
            url = f"shipments/{job['id']}"
            self.call(
                "patch",
                url,
                dict(consol=consol["id"], booking="B101", hbl="H101"),
                version=job["version"],
            )
            self.create("containers", dict(shipment=job["id"], code="CSQU3054383"))
            for stage in ("booked", "loaded", "cleared", "departed", "arrived", "delivered"):
                current = self.call("get", url)
                self.call(
                    "post",
                    url + "/advance",
                    dict(stage=stage, evidence="Received", occurred_on=day),
                    version=current["version"],
                )
            c = self.create(
                "charges",
                dict(
                    shipment=job["id"],
                    direction="AR",
                    currency="USD",
                    amount="120.75",
                    party="Eclipse",
                    item="Transport",
                ),
            )
            self.call(
                "post",
                f"charges/{c['id']}/invoice",
                dict(invoice="EC-B01", due_on=day),
                version=c["version"],
            )
            self.call("get", "charges")
        touched = {
            name
            for row in actions.captured_queries
            for name in re.findall(r'"(ops_[a-z0-9_]+)"', row["sql"])
        }
        self.assertIn("ops_shipment", touched)
        self.assertFalse(tables & touched, tables & touched)
