# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.models import Audit, Role, Task
from ops.road.models import RoadDispatchNote, RoadSignal

from .trips import TripCase


class FieldTests(TripCase):
    def setUp(self):
        super().setUp()
        self.user = self.bind()
        self.mount()
        self.path = f"field/{self.trip['id']}"
        self.party(self.user)
        self.accept(self.duty)
        self.party()
        self.do("offer", -186)
        self.party(self.user)

    def feed(self):
        return self.call("get", self.path)

    def post(self, code=200, key=None, **payload):
        return self.call("post", self.path, payload, code, HTTP_IDEMPOTENCY_KEY=str(key or uuid4()))

    def ping(self, code=200, **kw):
        fix = dict(
            kind="position",
            at=timezone.now().isoformat(),
            lat=51.47,
            lon=-0.45,
            accuracy=10,
            sequence=1,
            mode="once",
            authorised=True,
        )
        return self.post(code, **dict(fix, **kw))

    def test_message_retry_and_two_way_ack_do_not_invalidate_driver_actions(self):
        v = self.feed()["version"]
        key = uuid4()
        d = dict(kind="message", body="Gate 4", priority=True, key=key)
        note = self.post(**d)
        self.assertEqual(note, self.post(**d))
        self.post(409, **dict(d, body="Gate 5"))
        self.assertEqual(RoadDispatchNote.objects.count(), 1)
        self.assertEqual(self.call("get", "field")["unread"], 0)
        task = Task.objects.get(source="driver-priority")
        self.assertIsNone(task.completed_at)
        ack = dict(kind="ack", message=note["id"])
        self.post(400, **ack)
        self.party(self.desk)
        self.assertEqual(self.call("get", "field")["trips"][0]["priority"], 1)
        self.assertEqual(self.feed()["messages"][0]["body"], "Gate 4")
        self.post(**ack)
        self.post(409, **ack)
        task.refresh_from_db()
        self.assertTrue(task.completed_at)
        msg = self.post(kind="message", body="Dispatch ready")
        self.party(self.user)
        self.assertTrue(self.feed()["messages"][0]["seen"])
        self.post(kind="ack", message=msg["id"])
        self.assertEqual(self.feed()["version"], v)
        self.start_run()
        self.assertEqual(self.extra(self.trip)["state"], "active")

    def test_channels_are_isolated_by_role_tenant_and_duty(self):
        self.post(kind="message", body="Gate 4")
        self.party(self.member(Role.DRIVER, "another_driver"))
        self.assertEqual(self.call("get", "field")["unread"], 0)
        self.call("get", self.path, status=404)
        self.post(404, kind="message", body="x")
        self.party(self.member(Role.AUDITOR))
        self.assertEqual(self.feed()["messages"][0]["body"], "Gate 4")
        self.post(403, kind="message", body="Edit")
        self.party(self.member(Role.HANDLER))
        self.call("get", "field", status=403)
        self.party(workspace=self.remote)
        self.call("get", self.path, status=404)
        self.party()
        self.act(self.trip, "withdraw", self.proof)
        self.post(400, kind="message", body="Past")
        self.party(self.user)
        self.call("get", self.path, status=404)

    def test_only_authorised_fresh_driver_position_for_the_right_stop(self):
        self.ping(400)
        self.start_run()
        self.ping(400, authorised=False)
        self.ping(400, at=self.t(-3))
        self.ping(400, at=self.t(2))
        self.ping(409, sequence=2)
        self.ping(400, lat=-91)
        self.ping(400, accuracy=-1)
        self.party(self.desk)
        self.ping(403)
        self.party(self.user)
        self.ping(accuracy=200)
        p = self.feed()["position"]
        self.assertEqual(p["fence"], "boundary")
        self.assertIsNone(p["entered"])
        self.ping(mode="watch", lat="51.470125")
        p = self.feed()["position"]
        self.assertEqual((p["status"], p["fence"]), ("candidate", "inside"))
        self.assertTrue(p["entered"])
        self.assertEqual(self.extra(self.trip)["stop"], "planned")
        self.assertNotIn(
            "51.470125",
            str(p)
            + str(RoadSignal.objects.values().get())
            + str(list(Audit.objects.filter(action="position").values())),
        )
        self.ping(400, at=self.t(-1))
        self.point("arrive", 1, -132, km=32000)
        self.ping(lat=51.51)
        self.assertEqual(self.feed()["position"]["status"], "mismatch")
        self.assertEqual(self.extra(self.trip)["stop"], "arrived")
        self.assertEqual(RoadSignal.objects.count(), 1)

    def test_geofence_estimate_rejects_outliers_and_expires_without_arrival(self):
        self.start_run()
        self.pick()
        self.ping(sequence=2, lat="51.476", lon="-0.395")
        self.party(self.desk)
        p = self.feed()["position"]
        self.assertTrue(p["eta"])
        self.assertIn("围栏外", str(self.call("get", "work/road-runs")))
        self.assertEqual(p["status"], "estimate")
        self.assertTrue(5 <= p["basis"]["remaining"] <= 8)
        RoadSignal.objects.update(at=timezone.now() - timedelta(minutes=6))
        p = self.feed()["position"]
        self.assertTrue(p["stale"])
        self.assertIsNone(p["eta"])
        self.party(self.user)
        self.ping(sequence=2, lon=1)
        p = self.feed()["position"]
        self.assertEqual(p["status"], "review")
        self.assertIsNone(p["eta"])
        self.assertEqual(self.extra(self.trip)["stop"], "planned")
