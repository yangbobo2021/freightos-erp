# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.explore.models import BusinessView, ViewPin, ViewSnapshot
from ops.facts.models import FactRevision, Original
from ops.models import Audit, Membership
from ops.teamwork.models import DeskSeat, DeskTeam

from .test_explore import ExploreCase


class BusinessViews(ExploreCase):
    base = "views/library"
    title = "Air control"

    def setUp(self):
        super().setUp()
        self.i = self.air()
        self.view = dict(
            kind="shipments",
            layout="cards",
            columns=["number", "weight", "reference", "customer.name"],
            filters=dict(mode="air"),
            sort=["-weight"],
            group=["destination"],
            definition=dict(metrics=["sum:weight"]),
        )

    def payload(self, **more):
        view = more.pop("view", self.view)
        return dict(
            dict(
                action="create",
                title=self.title,
                view=view,
                digest=self.explore(view)["digest"],
                keep=True,
                confirm=True,
            ),
            **more,
        )

    def test_destinations_bind_current_version_and_do_not_publish_private_titles(self):
        from types import SimpleNamespace

        from ops.intelligence.targets import Index

        uid = self.create(self.base, self.payload())["uid"]
        key = f"saved.{uid}.1"
        operation = dict(operations=[dict(op="open", view=key)])

        def keys():
            return {v["key"] for v in self.call("get", "views/destinations")}

        self.assertIn(key, keys())
        req = SimpleNamespace(
            workspace=self.workspace,
            user=self.owner,
            member=Membership.objects.get(workspace=self.workspace, user=self.owner),
            commercial=True,
        )
        index = Index(req)
        self.assertEqual(index.personal(self.title), [key])
        for en in [False, True]:
            plan = str(index.model_context(en))
            self.assertNotIn(self.title, plan)
            self.assertNotIn(uid, plan)
        opened = self.call("post", "views/adjust", operation)["view"]
        self.assertEqual(opened["library"], dict(uid=uid, version=1))
        self.assertEqual(opened["filters"], self.view["filters"])
        self.use(self.peer, self.workspace)
        self.assertNotIn(key, keys())
        self.call("post", "views/adjust", operation, 403)
        self.use(self.owner, self.workspace)
        self.call(
            "post", self.base, self.payload(action="update", uid=uid, title="Revised"), version=1
        )
        self.assertIn(f"saved.{uid}.2", keys())
        self.assertNotIn(key, keys())
        self.call("post", "views/adjust", operation, 403)

    def test_private_rerun_capture_compare_pin_and_archive(self):
        key = str(uuid4())
        raw = self.payload(pinned=True)
        id = self.create(self.base, raw, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(id, self.create(self.base, raw, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(ViewPin.objects.count(), 1)
        self.assertEqual(ViewSnapshot.objects.count(), 1)
        path = self.base + "/" + id["uid"]
        self.assertTrue(self.call("get", self.base, dict(pinned=1))["results"][0]["mine"])
        stored = self.call("get", path)
        self.assertEqual(stored["view"], self.view)
        self.assertEqual(stored["snapshots"][0]["version"], 1)
        j = self.jobs[self.i]
        self.call(
            "patch", "shipments/" + str(j["id"]), dict(reference="Revised"), version=j["version"]
        )
        self.air("NEXT")
        self.assertEqual(self.explore(stored["view"])["counts"]["matched"], 2)
        shot = self.call("get", path, dict(snapshot=1))
        self.assertEqual(shot["counts"]["matched"], 1)
        self.assertEqual(shot["captured"]["comparison"]["added"], 1)
        self.assertEqual(shot["captured"]["comparison"]["changed"], 1)
        self.assertEqual(shot["rows"][0]["comparison"]["values"]["reference"], ["DDP1", "Revised"])
        self.assertEqual(shot["rows"][0]["values"]["reference"], "DDP1")
        self.assertTrue(
            FactRevision.objects.filter(
                resource="businessview", target=BusinessView.objects.get().pk
            ).exists()
        )
        self.use(self.peer, self.workspace)
        self.call("get", path, status=404)
        self.assertFalse(self.call("get", self.base)["results"])
        self.use(self.owner, self.remote)
        self.call("get", path, dict(snapshot=1), 404)
        self.use(self.owner, self.workspace)
        self.call("post", self.base, dict(action="pin", pinned=False, uid=id["uid"]), version=1)
        self.assertFalse(self.call("get", self.base, dict(pinned=1))["results"])
        self.call("post", self.base, dict(action="archive", uid=id["uid"], confirm=True), version=1)
        self.call("get", path, status=404)
        self.assertEqual(Audit.objects.filter(action="business_view_archive").count(), 1)

    def test_retain_private_history_and_reauthorize_published_fields(self):
        a = self.create(
            self.base, self.payload(view=dict(self.view, columns=["number", "actual_profit"]))
        )
        path = self.base + "/" + a["uid"]
        update = self.payload(
            action="update",
            uid=a["uid"],
            audience="office",
            view=dict(self.view, columns=["number", "actual_profit"]),
        )
        self.call("post", self.base, update, version=1)
        self.call("post", self.base, update, 409, 1)
        self.use(self.peer, self.workspace)
        self.assertEqual([s["version"] for s in self.call("get", path)["snapshots"]], [2])
        self.call("get", path, dict(snapshot=1), 404)
        self.call("get", path, dict(snapshot=2))
        self.call("post", self.base, update, 403, 2)
        Membership.objects.filter(user=self.peer).update(role="ops", version=2)
        self.assertFalse(self.call("get", self.base)["results"])
        self.call("get", path, dict(snapshot=2), 404)
        self.use(self.member("finance"), self.workspace)
        self.call("get", path)
        Membership.objects.filter(workspace=self.workspace, user=self.owner).update(active=False)
        self.call("get", path, status=404)

    def test_team_membership_both_publisher_and_reader(self):
        sender = self.member("sales")
        author = Membership.objects.get(user=sender)
        self.call(
            "post",
            "teams",
            dict(
                name="Control tower",
                minutes=60,
                urgent=30,
                seats=[dict(member=m.pk, capacity=3) for m in (author, self.staff)],
            ),
        )
        team = DeskTeam.objects.get()
        self.use(sender, self.workspace)
        self.call("post", self.base, self.payload(audience="office"), 403)
        response = self.create(self.base, self.payload(audience="team", team=team.pk))
        path = self.base + "/" + response["uid"]
        self.use(self.member("ops"), self.workspace)
        self.call("get", path, status=404)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", path)["team"], team.pk)
        self.call("get", path, dict(snapshot=1))
        DeskSeat.objects.filter(member=author).update(active=False)
        self.call("get", path, status=404)
        DeskSeat.objects.filter(member=author).update(active=True)
        DeskSeat.objects.filter(member=self.staff).update(active=False)
        self.call("get", path, dict(snapshot=1), 404)

    def test_no_stale_or_tampered_evidence(self):
        data = self.payload()
        self.air("AFTER")
        self.call("post", self.base, data, 409)
        self.call("post", self.base, self.payload(confirm=False), 400)
        self.assertFalse(BusinessView.objects.exists())
        saved = self.create(self.base, self.payload())
        self.assertTrue(Original.objects.filter(resource="viewsnapshot").update(payload=b"changed"))
        self.call("get", self.base + "/" + saved["uid"], dict(snapshot=1), 409)

    def test_thread_selection_hides_old_shared_view_when_owner_withdraws_it(self):
        a = self.create(self.base, self.payload(audience="office"))
        shared = dict(**self.view, library=a, route="/explore")
        self.use(self.peer, self.workspace)
        thread = self.create("threads", dict(scope="view", view=shared))
        self.assertEqual(thread["view"]["library"], a)
        refined = self.call(
            "post", "assist", dict(question="再加条件，毛重超过 10 kg", work={"view": shared})
        )
        self.assertEqual(refined["interaction"]["view"]["library"], a)
        self.call(
            "post",
            "assist",
            dict(
                question="再加条件，毛重超过 10 kg",
                work={"view": dict(shared, library={**a, "snapshot": 1})},
            ),
            400,
        )
        self.explore(shared)
        self.explore(dict(shared, library={**a, "snapshot": 1}), 400)
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            self.base,
            self.payload(action="update", uid=a["uid"], audience="private"),
            version=1,
        )
        self.use(self.peer, self.workspace)
        self.explore(shared, 404)
        restored = self.call("get", "threads/" + thread["uid"])
        self.assertTrue(restored["turns"][0]["restricted"])
        self.assertNotIn("filters", restored["view"])
        hidden = self.call("get", "threads/" + refined["work"]["uid"])
        self.assertNotIn("filters", hidden["view"])
        self.assertTrue(hidden["turns"][0]["restricted"])
