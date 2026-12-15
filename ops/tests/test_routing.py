# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from ops.models import Task
from ops.road.models import RoadMatrix, RoadOrder, RoadPlan, RoadRun, RoadStop

from .cartage import point
from .routing import PlanningCase, edge, network


class RoutingTests(PlanningCase):
    def test_directed_matrix_review_and_import_checks(self):
        csv = "origin,destination,km,drive,gross,clearance,toll,via\nA,B,10,15,19000,4.3,0.30,GB"
        self.register(data=csv + "\nA,B,3,5,9000,3,0", code=400)
        self.register(data=csv.replace(",GB", ",XX"), code=400)
        self.register(data=csv.replace("0.30", "0.301"), code=400)
        self.register(data=csv.replace(",B,", ",X,"), code=400)
        self.register(arcs=[edge()], data=csv, code=400)
        m = self.register(data=csv)
        self.assertEqual(self.extra(m), {"count": 1, "state": "draft"})
        self.act(m, "review", self.agree, 400)
        order = self.move()
        team = self.team(self.plan())
        self.solve(m, [order], [team], 400)
        self.review(m)
        row = RoadMatrix.objects.get()
        self.assertEqual(len(row.source), 64)
        self.assertEqual(row.arcs.get().countries, ["GB"])
        missing = self.solve(m, [order], [team])[0]
        self.assertIn("B → A", str(missing))
        self.assertFalse(missing["values"])
        self.act(m, "revoke", self.proof)
        self.solve(m, [order], [team], 400)

    def test_pooling_cost_payload_stop_order_and_withdrawal(self):
        m = self.matrix()
        duty = self.plan()
        orders = [self.move(), self.move("OTH")]
        option = self.solve(m, orders, [self.team(duty)])[0]
        self.assertIn("2/2", option["title"][0])
        self.assertFalse(RoadRun.objects.exists())
        self.reserve(option, 409, snapshot="0" * 64)
        plan = self.reserve(option)
        self.assertIn("出车安排", str(self.view(plan)))
        run = RoadRun.objects.get()
        self.assertEqual(run.peak, 600)
        self.assertEqual(run.km, 20)
        self.assertEqual(run.empty, 10)
        self.assertEqual(run.drive, 24)
        self.assertEqual(run.cost, 20 + 15 + 58 + 5)
        self.assertEqual(
            list(run.stops.order_by("sequence").values_list("kind", flat=True)),
            ["pickup", "pickup", "drop", "drop", "base"],
        )
        self.assertEqual(RoadOrder.objects.filter(state="planned").count(), 2)
        self.reserve(option, 400)
        self.act(duty, "cancel", self.proof)
        self.assertEqual(RoadStop.objects.filter(state="void").count(), 5)
        self.assertEqual(self.extra(plan)["state"], "void")
        self.assertEqual(RoadOrder.objects.filter(state="open").count(), 2)
        self.assertFalse(Task.objects.filter(source="route-plan", completed_at=None).exists())
        y = self.plan()
        res = self.reserve(self.solve(m, orders, [self.team(y)])[0])
        self.act(res, "withdraw", self.proof)
        self.assertEqual(self.extra(res)["state"], "void")
        self.assertEqual(RoadOrder.objects.filter(state="open").count(), 2)

    def test_conflicts_exclusivity_priority_and_capacity_keep_open_work(self):
        m = self.matrix()
        duty = self.plan()
        orders = [
            self.move("SLOW", weight=5000, priority=9),
            self.move("HOT", weight=5000, priority=1),
            self.move("WHOLE", exclusive=True),
        ]
        option = self.solve(m, orders, [self.team(duty)])[0]
        self.assertIn("1/3", option["title"][0])
        self.reserve(option, 400)
        self.reserve(option, partial=True)
        self.assertEqual(RoadOrder.objects.get(state="planned").reference, "HOT")
        unfinished = [
            (orders[i]["id"], orders[i]["number"], ref) for i, ref in [(0, "SLOW"), (2, "WHOLE")]
        ]
        self.assertCountEqual(
            RoadOrder.objects.filter(state="open").values_list("pk", "number", "reference"),
            unfinished,
        )
        decisions = RoadPlan.objects.get().summary["skipped"]
        self.assertCountEqual(
            [(r["order"], r["number"], r["reference"]) for r in decisions], unfinished
        )
        for row in decisions:
            self.assertTrue(row["reason"].strip())
        self.assertIn("已有未结束", str(self.solve(m, [orders[0]], [self.team(duty)])))

    def test_multiple_teams_objectives_and_pinned_crew(self):
        m = self.matrix()
        duty = self.plan()
        other = self.second_shift()
        teams = [
            self.team(duty, origin=self.c, fixed=0, hourly=0),
            self.team(other, destination=self.b, fixed=90, hourly=0),
        ]
        orders = [self.move(exclusive=True)]
        options = self.solve(m, orders, teams)
        self.assertGreaterEqual(len(options), 2)
        self.assertIn("30.00", options[0]["title"][0])
        self.assertIn("0 km", options[1]["why"][0])
        pinned = self.add(
            "route-plans",
            dict(
                matrix=m["id"],
                teams=teams,
                orders=[dict(order=orders[0]["id"], pinned=other["id"])],
            ),
            200,
            "solve",
        )["preview"]["options"][0]
        self.assertIn(other["number"], str(pinned["sections"]))
        orders.append(self.move("OTHER", exclusive=True))
        both = self.solve(m, orders, teams)[0]
        self.assertIn("2/2", both["title"][0])
        plan = self.reserve(both)
        self.assertEqual(len(self.extra(plan)["runs"]), 2)
        self.assertEqual(RoadRun.objects.get(shift_id=other["id"]).cost, Decimal("100.00"))
        self.accept(other, decision="decline")
        self.assertEqual(RoadOrder.objects.filter(state="open").count(), 1)
        self.act(plan, "withdraw", self.proof)
        self.assertEqual(RoadOrder.objects.filter(state="open").count(), 2)

    def test_bounds_clearances_mileage_duty_and_direction_checks(self):
        duty = self.plan(km=30)
        team = self.team(duty)
        order = self.move()
        for i, (values, phrase) in enumerate(
            [
                ({"gross": 4200}, "总重"),
                ({"clearance": "3.4"}, "限高"),
                ({"via": "FR"}, "地域"),
                ({"km": "15.1"}, "里程"),
                ({"drive": 122}, "连续驾驶"),
                ({"drive": 80}, "时间窗"),
            ]
        ):
            matrix = self.matrix(f"MX{i}", arcs=network("AB", **values))
            option = self.solve(matrix, [order], [team])[0]
            self.assertFalse(option["values"])
            self.assertIn(phrase, str(option["sections"]))
        m = self.matrix("MORE", arcs=network("ABC"))
        for i, kw in enumerate(
            [
                dict(length=9, width=1, height=1),
                dict(volume=33),
                dict(weight=9100),
                dict(configuration="flat"),
            ]
        ):
            bad = self.move(f"ORD{i}", **kw)
            self.assertFalse(self.solve(m, [bad], [team])[0]["values"])
        loc = self.add("road-places", point("X", clearance=3))
        bad = self.move("APPT", target=loc)
        self.assertIn("场所限高", str(self.solve(m, [bad], [team])))

    def test_breaks_waiting_and_stale_versions(self):
        duty = self.plan(drive=200, end=self.t(350))
        m = self.matrix(arcs=network("AB", drive=65))
        order = self.move(due_from=self.t(100), due=self.t(200))
        team = self.team(duty)
        option = self.solve(m, [order], [team])[0]
        self.act(self.b, "close", dict(start=self.at(4), end=self.at(4), **self.proof))
        self.reserve(option, 409)
        new = self.solve(m, [order], [team])[0]
        plan = self.reserve(new)
        run = RoadRun.objects.get()
        self.assertEqual(run.drive, 130)
        self.assertEqual(run.pause, 30)
        self.assertEqual(run.waiting, 19)
        self.assertEqual(run.stops.get(kind="base").pause, 30)
        self.act(m, "revoke", self.proof)
        self.assertEqual(self.extra(plan)["state"], "warning")
        self.act(plan, "withdraw", self.proof)
        self.assertEqual(self.extra(order)["state"], "open")

    def test_intersect_temperature_limits_and_sparse_transfer_network(self):
        from .road import asset_data, scope

        cold = scope(cats=("cold",))
        reefer = self.add(
            "road-assets",
            asset_data(self.fleet, "FROST", configuration="reefer", low="-22", high="9"),
        )
        for target, kind in [
            (self.fleet, "operator"),
            (self.fleet, "insurance"),
            (self.driver, ""),
            (reefer, ""),
        ]:
            self.permit(target, kind, reference=target["number"] + kind + "C", **cold)
        duty = self.plan(power=reefer["id"], **cold)
        m = self.matrix(arcs=network("AB"), categories=cold["categories"])
        args = dict(
            configuration="reefer",
            category="cold",
            clearances="Operator memo",
            low="-19",
            high="-12",
        )
        o1 = self.move("F1", **args)
        o2 = self.move("F2", **dict(args, low="0", high="4"))
        o3 = self.move("F3", **dict(args, low="-14", high="-9"))
        team = self.team(duty)
        mismatch = self.solve(m, [o1, o2], [team])[0]
        self.assertIn("1/2", mismatch["title"][0])
        compatible = self.solve(m, [o1, o3], [team])[0]
        self.assertIn("2/2", compatible["title"][0])

    def test_sparse_matrix_accepts_only_connected_tour_and_checks_samples(self):
        m = self.matrix(arcs=[edge(), edge("B", "C"), edge("C", "D")])
        team = self.team(self.plan(), destination=self.d)
        orders = [self.move(target=self.c), self.move("MORE", source=self.b, target=self.d)]
        option = self.solve(m, orders, [team])[0]
        self.assertIn("2/2", option["title"][0])
        self.reserve(option)
        self.assertEqual(
            [s.place.code for s in RoadStop.objects.order_by("sequence")], ["A", "B", "C", "D", "D"]
        )
        self.assertEqual(RoadRun.objects.get().empty, 0)
        self.assertEqual(RoadStop.objects.get(sequence=2).details["drive_samples"], 0)

    def test_bounded_search_handles_twenty_four_jobs_and_replays(self):
        m = self.matrix()
        duty = self.plan()
        orders = [self.move(f"S-{i}", pallets=0, load_time=1, unload_time=1) for i in range(24)]
        option = self.solve(m, orders, [self.team(duty)])[0]
        self.assertIn("24/24", option["title"][0])
        plan = self.reserve(option)
        self.assertEqual(self.extra(plan)["count"], 24)
        self.assertTrue(RoadPlan.objects.get().summary["clipped"])
        self.assertEqual(RoadStop.objects.count(), 49)

    def test_expired_automatic_departure_is_not_reserved_at_the_next_mark(self):
        from ops.road.solver import next_time

        duty, matrix, order = self.plan(), self.matrix(), self.move()
        team = self.team(duty)
        team.pop("depart")
        tick = next_time(self.base)
        with patch("ops.road.solver.timezone.now", return_value=tick - timedelta(seconds=1)):
            early = self.solve(matrix, [order], [team])[0]
        self.assertTrue(early["values"])
        with patch("ops.road.solver.timezone.now", return_value=tick + timedelta(seconds=1)):
            self.reserve(early, 409)
            self.assertFalse(RoadRun.objects.exists())
            refreshed = self.solve(matrix, [order], [team])[0]
            self.reserve(refreshed)
        self.assertEqual(RoadRun.objects.get().start, tick + timedelta(minutes=5))
