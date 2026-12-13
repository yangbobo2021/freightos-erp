# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Role
from ops.road.models import RoadEvent, RoadRun, RoadStop

from .trips import TripCase


class TripTests(TripCase):
    def test_partial_pickup_and_delivery_replay_receipts_duty_and_actual_cost_basis(self):
        self.dispatched()
        self.assertIn("在办调度", str(self.call("get", "work/road-runs")))
        self.finish(self.duty, 400)
        self.point("arrive", 1, -132, 400, site="B", km=32000)
        self.point("arrive", 1, -132, 400, km=32001)
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -134, 400)
        self.point("work", 1, -129)
        self.batch(1, -128, code=400, order="WRONG")
        self.batch(1, -128, pieces=2)
        self.activity(self.duty, -127, "drive", "driver", 400)
        self.batch(1, -122, ref="receipt", pieces=1, code=400)
        self.assertEqual(self.extra(self.trip)["pieces"], 2)
        self.assertEqual(self.extra(self.order)["state"], "released")
        self.batch(1, -122, ref="TWO", pieces=4, code=400)
        self.point("leave", 1, -120, 400)
        self.batch(1, -119, ref="TWO", pieces=3)
        self.assertEqual(self.extra(self.order)["state"], "collected")
        self.point("leave", 1, -117)
        self.assertEqual(self.extra(self.duty)["activity"], "drive")
        self.point("arrive", 2, -101, 400, km=32000)
        self.point("arrive", 2, -101, km=32010)
        self.assertEqual(self.extra(self.duty)["activity"], "work")
        self.point("work", 2, -101, 400)
        self.point("work", 2, -98)
        self.batch(2, -96, pieces=3)
        self.assertEqual(self.extra(self.order)["accepted"], 3)
        self.assertEqual(self.extra(self.order)["state"], "collected")
        self.batch(2, -89, "FINAL", 2)
        self.assertEqual(self.extra(self.order)["disposition"], "signed")
        self.point("leave", 2, -87)
        self.point("arrive", 3, -75, km=32024)
        self.assertEqual(self.extra(self.schedule)["state"], "complete")
        self.assertEqual(self.extra(self.trip)["state"], "complete")
        snap = RoadRun.objects.get().snapshot
        self.assertEqual(
            (snap["actual_km"], snap["actual_empty"], snap["actual_drive"], snap["actual_wait"]),
            ("24", "14", 28, 6),
        )
        self.assertEqual(RoadStop.objects.get(sequence=2).details["observed_drive"], 16)
        self.assertEqual(RoadEvent.objects.filter(kind="batch").count(), 4)
        self.finish(self.duty, 400, km=32022)
        self.finish(self.duty, km=32024)
        self.assertEqual(self.extra(self.duty)["elapsed"]["driven"], 28)

    def test_driver_scope_hides_unreleased_runs_costs_customer_and_other_teams(self):
        driver = self.bind()
        stranger = self.member(Role.DRIVER, "second_driver")
        self.mount()
        path = self.trip["link"][1:]
        self.party(driver)
        self.call("get", path, status=404)
        self.assertEqual(self.call("get", "work/road-runs")["count"], 0)
        self.accept(self.duty)
        self.party()
        self.do("offer", -186)
        self.do("respond", -185, 400, decision="accept")
        self.party(stranger)
        self.call("get", path, status=404)
        self.party(driver)
        self.call("get", "work/route-plans", status=403)
        self.call("get", "work/road-orders", status=403)
        self.assertEqual(self.call("get", "work/road-runs")["count"], 1)
        details = str(self.view(self.trip))
        for value in (
            "GBP",
            "road-matrices",
            "运次成本",
            "per_km",
            "Greenhouse Books",
            "road-orders",
            "fleet-rights",
            "Internal estimate",
        ):
            self.assertNotIn(value, details)
        self.assertIn("出车清单", details)
        self.start_run()
        self.delivered()
        self.finish(self.duty, km=32024)
        self.party()
        self.act(self.driver, "bind", self.proof)
        self.party(driver)
        self.call("get", path, status=404)

    def test_decline_releases_order_and_revoke_blocks_departure(self):
        self.mount()
        self.do("offer", -186, 400)
        self.offer()
        self.do("respond", -184, decision="decline")
        self.assertEqual(self.extra(self.order)["state"], "open")
        self.assertEqual(self.extra(self.trip)["state"], "declined")
        self.reserve(self.solve(self.road, [self.order], [self.team(self.duty)])[0])
        self.trip = {"link": f"/work/road-runs/{RoadRun.objects.get(state='planned').pk}"}
        self.do("offer", -180)
        self.act(self.road, "revoke", self.proof)
        self.do("respond", -175, 400, decision="accept")
        self.act(self.trip, "withdraw", self.proof)
        self.assertEqual(self.extra(self.order)["state"], "open")

    def test_atomic_reassignment_rechecks_new_team_before_releasing_old(self):
        self.mount()
        self.offer()
        duty = self.second_shift()
        self.act(self.trip, "swap", dict(matrix=self.road["id"], teams=[self.team(self.duty)]), 400)
        data = dict(matrix=self.road["id"], teams=[self.team(duty)])
        opt = self.act(self.trip, "swap", data)["preview"]["options"][0]
        self.accept(duty)
        self.act(self.trip, "reassign", dict(opt["values"], **self.proof), 409)
        self.assertEqual(self.extra(self.trip)["state"], "offered")
        self.assertEqual(self.extra(self.order)["state"], "released")
        opt = self.act(self.trip, "swap", data)["preview"]["options"][0]
        other = self.act(self.trip, "reassign", dict(opt["values"], **self.proof))
        self.assertEqual(self.extra(self.trip)["state"], "void")
        self.assertEqual(other["slug"], "route-plans")
        self.assertEqual(RoadRun.objects.get(state="planned").shift_id, duty["id"])
        self.assertEqual(self.extra(self.order)["state"], "planned")
        self.assertEqual(RoadStop.objects.filter(kind="pickup", state="planned").count(), 1)

    def test_weak_connection_replayed_receipt_does_not_duplicate_parts(self):
        self.dispatched()
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -129)
        data = dict(
            at=self.t(-125),
            sequence=1,
            site="A",
            witness="Lee",
            reference="P1",
            pieces=3,
            order=self.order["number"],
            **self.proof,
        )
        version = self.view(self.trip)["version"]
        key = str(uuid4())

        def resend(payload, code=200):
            return self.act(
                self.trip, "handover", payload, code, version=version, HTTP_IDEMPOTENCY_KEY=key
            )

        first = resend(data)
        self.assertEqual(resend(data), first)
        resend(dict(data, pieces=4), 409)
        self.assertEqual(self.extra(self.trip)["pieces"], 3)
        self.assertEqual(RoadEvent.objects.filter(kind="batch").count(), 1)

    def test_five_completed_runs_feed_next_forecast_without_shrinking_limits(self):
        from .routing import network

        self.duty = self.plan()
        self.accept(self.duty)
        self.begin(self.duty)
        m = self.matrix(arcs=network("AB", drive=5))
        team = self.team(self.duty)
        for i in range(5):
            self.order = self.move(
                "OBS-" + str(i),
                ready=self.t(-180),
                due_from=self.t(-180),
                load_time=2,
                unload_time=2,
            )
            candidate = self.solve(m, [self.order], [team])[0]
            plan = self.reserve(candidate)
            key = self.extra(plan)["runs"][0]
            self.trip = {"link": f"/work/road-runs/{key}"}
            first = RoadRun.objects.get(pk=key).stops.get(sequence=2)
            self.assertEqual(first.details["drive_samples"], i)
            self.assertEqual(first.drive, 5)
            n = -170 + i * 30
            km = 32000 + i * 20
            self.do("offer", n - 3)
            self.do("respond", n - 2, decision="accept")
            self.do("begin", n, plate="WEST TR1", site="A", km=km)
            self.point("arrive", 1, n, km=km)
            self.point("work", 1, n)
            self.batch(1, n + 4)
            self.point("leave", 1, n + 5)
            self.point("arrive", 2, n + 13, km=km + 10)
            self.point("work", 2, n + 14)
            self.batch(2, n + 18)
            self.point("leave", 2, n + 19)
            self.point("arrive", 3, n + 27, km=km + 20)
        order = self.move("NEXT", load_time=2, unload_time=10)
        raw = self.solve(m, [order], [team], history=False)[0]
        adjusted = self.solve(m, [order], [team])[0]
        self.assertNotEqual(raw["values"]["snapshot"], adjusted["values"]["snapshot"])
        result = self.reserve(adjusted)
        key = self.extra(result)["runs"][0]
        trip = RoadRun.objects.get(pk=key)
        pickup, drop, end = trip.stops.order_by("sequence")
        self.assertEqual(drop.drive, 8)
        self.assertEqual(drop.details["drive_samples"], 5)
        self.assertEqual((pickup.end - pickup.work).total_seconds(), 5 * 60)
        self.assertEqual((drop.end - drop.work).total_seconds(), 10 * 60)
        self.assertEqual(trip.drive, 16)
        self.assertEqual(trip.snapshot["reserved_km"], "50")
