# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Role
from ops.road.models import RoadEvent, RoadReceipt

from .trips import TripCase


class DriverKitTests(TripCase):
    def setUp(self):
        super().setUp()
        self.user = self.bind()
        self.mount()
        self.path = f"field/{self.trip['id']}/kit"
        self.party(self.user)
        self.accept(self.duty)
        self.party()
        self.do("offer", -186)
        self.party(self.user)
        self.operator = self.key(self.user)

    def kit(self):
        return self.call("get", self.path)

    def capture(self, action, version, n, code=200, actor=None, key=None, **kw):
        data = dict(at=self.t(n), site="A", sequence=1, **self.proof)
        return self.call(
            "post",
            f"{self.path}/{actor or self.operator}/{action}",
            dict(data, **kw),
            code,
            version,
            HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )

    def test_only_assigned_active_crew_can_prepare_a_minimal_manifest(self):
        self.call("get", self.path, status=400)
        self.start_run()
        bundle = self.kit()
        self.assertEqual(len(bundle["stops"]), 3)
        self.assertEqual(bundle["member"], self.operator)
        self.assertEqual(bundle["stops"][0]["order"], self.order["number"])
        self.assertEqual(
            set(bundle["forms"]), {"arrive", "work", "handover", "leave", "report", "interrupt"}
        )
        for term in ("csrf", "GBP", "hourly", "Greenhouse Books", "road-matrices", "per_km"):
            self.assertNotIn(term, str(bundle))
        self.pick()
        self.assertEqual([x["sequence"] for x in self.kit()["stops"]], [2, 3])
        self.party(self.member(Role.DRIVER, "observer"))
        self.call("get", self.path, status=404)
        self.party()
        self.call("get", self.path, status=403)

    def test_ordered_replay_recovers_lost_ack_and_checks_business_invariants(self):
        self.start_run()
        v = self.kit()["version"]
        arrived = self.capture("arrive", v, -132, km=32000)
        v = arrived["version"]
        work = self.capture("work", v, -129)
        v = work["version"]
        proof = dict(pieces=5, reference="E-001", witness="Ana", order=self.order["number"])
        self.capture("handover", v, -125, 400, **dict(proof, pieces=6))
        key = uuid4()
        rec = self.capture("handover", v, -125, key=key, **proof)
        self.assertEqual(rec, self.capture("handover", v, -125, key=key, **proof))
        self.capture("handover", v, -123, 409, key=key, **proof)
        self.assertEqual(RoadReceipt.objects.count(), 1)
        self.assertEqual(RoadEvent.objects.get(kind="batch").number, rec["event"])
        self.capture("leave", v, -120, 409)
        self.capture("leave", rec["version"], -120)
        self.assertEqual(self.extra(self.trip)["current"], 2)

    def test_wrong_operator_and_newer_run_prevent_silent_rebase(self):
        self.start_run()
        v = self.kit()["version"]
        self.capture("arrive", v, -132, 400, actor=self.operator + 1, km=32000)
        self.capture("offer", v, -132, 400)
        self.point("arrive", 1, -132, km=32000)
        self.capture("arrive", v, -132, 409, km=32000)
        self.assertEqual(RoadEvent.objects.filter(kind="arrive").count(), 1)
        self.capture("report", self.kit()["version"], -131, kind="short")
        self.assertEqual(self.extra(self.trip)["state"], "hold")
        self.call("get", self.path, status=400)
