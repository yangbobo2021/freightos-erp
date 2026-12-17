# SPDX-FileCopyrightText: 2026 yangbobo2021
from types import SimpleNamespace

from ops.dialogue.models import WorkThread
from ops.interaction import changes, directory
from ops.models import Membership, Task

from .base import BusinessCase


class DestinationTests(BusinessCase):
    def adjust(self, key, view=None, status=200):
        return self.call(
            "post",
            "views/adjust",
            dict(view=view or {}, operations=[dict(op="open", view=key)]),
            status,
        )

    def test_authorised_workspace_and_subject_are_different_namespaces(self):
        found = {v["key"]: v for v in self.call("get", "views/destinations")}
        for name, path in [("rfqs", "/rfqs"), ("inbox", "/inbox"), ("analysis.inbox", "/explore")]:
            with self.subTest(key=name):
                data = self.adjust(
                    name, dict(route="/explore", kind="shipments", filters={"mode": "air"})
                )
                self.assertEqual(data["view"], dict(route=path, kind="inbox", destination=name))
                self.assertTrue(found[name]["path"].startswith(path))
                self.assertEqual(data["level"], 1)
        self.assertEqual(self.adjust("rfqs.source")["view"]["filters"], dict(stage="source"))
        self.assertEqual(found["rfqs.source"]["path"], "/rfqs?stage=source")
        self.assertEqual(found["analysis.inbox"]["path"], "/explore?kind=inbox")
        self.assertEqual(self.adjust("work.air-bookings")["view"]["route"], "/work/air-bookings")
        self.assertNotIn("work." + self.disabled(), found)
        self.assertFalse(Task.objects.exists())
        self.assertFalse(WorkThread.objects.exists())

    def disabled(self):
        from ops.boards.base import BOARDS
        from ops.product import option

        return next(b.slug for b in BOARDS.values() if option(b) and "admin" in b.read)

    def test_manual_record_routes_and_analysis_keep_the_public_purpose_without_ids(self):
        from ops.intelligence.targets import Index

        member = Membership.objects.get(workspace=self.workspace, user=self.owner)
        index = Index(SimpleNamespace(workspace=self.workspace, member=member, commercial=True))
        info = directory.shell(self.workspace, member.role)
        for path, kind, key in [
            ("/rfqs", "inbox", "rfqs"),
            ("/inbox", "inbox", "inbox"),
            ("/work/air-files", "air-files", "work.air-files"),
            ("/work/flights", "flights", "work.flights"),
            ("/flight-recovery", "flights", "flight-recovery"),
            ("/studio", "briefs", "brief"),
        ]:
            with self.subTest(path=path):
                self.assertEqual(info["records"][path], kind)
                self.assertEqual(index.active(dict(route=path + "/6234")), "view." + key)
        self.assertEqual(
            index.active(dict(route="/rfqs/6234", filters={"stage": "lost"})), "view.rfqs"
        )
        self.assertEqual(index.active(dict(route="/unlisted/6234")), "")
        for kind in info["subjects"]:
            key = "analysis." + kind
            self.assertEqual(index.active(self.adjust(key)["view"]), "view." + key)

    def test_every_unbound_destination_runs_through_the_view_api_without_writes(self):
        member = Membership.objects.get(workspace=self.workspace, user=self.owner)
        req = SimpleNamespace(
            workspace=self.workspace, member=member, commercial=True, user=self.owner
        )
        places = {v["key"]: v for v in self.call("get", "views/destinations")}
        entries = directory.catalogue(req)
        self.assertEqual({k for k, v in entries.items() if not v.requires}, set(places))
        for key, item in entries.items():
            with self.subTest(key=key):
                if item.requires:
                    self.adjust(key, status=400)
                    continue
                result = changes.apply(req, {}, {}, [dict(op="open", view=key)], None)
                view = result["view"]
                self.assertEqual((view["destination"], view["route"]), (key, item.path))
                self.assertEqual(places[key]["path"], item.url)
                if key.startswith("analysis."):
                    self.assertEqual(view["kind"], dict(item.query)["kind"])
                else:
                    self.assertEqual(view.get("filters", {}), dict(item.query))
                self.assertNotIn(":", view["route"])
                self.assertNotIn("draft", result)

    def test_extension_role_and_unknown_targets_fail_closed(self):
        for key in (
            "work." + self.disabled(),
            "/rfqs",
            "https://example.test",
            "rfqs?stage=lost",
            "",
            {},
            None,
        ):
            self.adjust(key, status=403)
        self.call(
            "post",
            "views/adjust",
            dict(operations=[dict(op="open", view="rfqs", url="/inbox")]),
            400,
        )
        self.call(
            "post",
            "views/adjust",
            dict(operations=[dict(op="open", view="rfqs"), dict(op="filter", value={"q": "x"})]),
            400,
        )
        self.use(self.member("viewer"), self.workspace)
        found = {v["key"] for v in self.call("get", "views/destinations")}
        for key in (
            "rfqs",
            "rfqs.source",
            "bills",
            "analytics",
            "ownership.analysis",
            "settings/retention",
            "quality",
            "branches",
            "payables",
        ):
            self.assertNotIn(key, found)
            self.adjust(key, status=403)
        self.assertEqual(self.adjust("report.volume")["view"]["route"], "/performance")

    def test_selection_is_scoped_and_version_checked_before_navigation(self):
        item = self.create("customers", dict(name="Demo client"))
        key = "client-access"
        ref = dict(id=item["id"], version=item["version"], kind="customers")
        active = dict(selected=[ref])
        self.assertEqual(self.adjust(key, active)["view"]["route"], f"/client-access/{item['id']}")
        self.adjust(key, dict(selected=[dict(ref, version=ref["version"] + 1)]), 409)
        self.adjust(key, dict(selected=[dict(ref, kind="inbox")]), 400)
        self.use(self.owner, self.remote)
        self.adjust(key, active, 404)
