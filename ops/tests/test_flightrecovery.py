# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare coordinated choices with exhaustive searches and actual booking operations."""

from datetime import timedelta
from decimal import Decimal
from itertools import product
from random import Random
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.air.allocation import Route, allocate, capacity_for
from ops.air.models import AirRecovery, Hop
from ops.models import Task
from ops.quantities import Amount
from ops.supply.models import Dispatch

from .air import GroundCase


def amount(p, w, v):
    return Amount(p, Decimal(str(w)), Decimal(str(v)))


class Assignment(SimpleTestCase):
    def test_plan_beats_first_come_first_served_on_shared_capacity(self):
        size = amount(3, 50, 2)
        free = {2: size, 3: size}
        paths = {
            1: [Route((2,), (2,), size, False, 4, 1), Route((3,), (3,), size, False, 7, 1)],
            2: [Route((2,), (2,), size, True, 6, 1)],
        }
        selection, status = allocate(paths, free, "deadline")
        self.assertEqual(status, "optimal")
        self.assertEqual(selection, {1: 1, 2: 0})
        self.assertEqual(capacity_for(paths, selection), free)

    def test_separate_constraints_and_existing_allocations(self):
        size = amount(5, "500.001", "0.701")
        paths = {
            1: [Route((1, 2), (2,), size, False, 6, 1)],
            2: [Route((2,), (2,), size, True, 8, 1)],
        }
        first = Amount()
        for allowance in (
            amount(9, "1000.002", "1.402"),
            amount(10, "1000.001", "1.402"),
            amount(10, "1000.002", "1.401"),
        ):
            selection, _ = allocate(paths, {1: first, 2: allowance}, "deadline")
            self.assertEqual(selection, {2: 0})
            selection, _ = allocate(paths, {1: first, 2: allowance}, "arrival")
            self.assertEqual(selection, {1: 0})
        selection, _ = allocate(paths, {1: first, 2: size + size}, "deadline")
        self.assertEqual(selection, {1: 0, 2: 0})

    def test_solver_matches_small_exhaustive_optima_for_all_preferences(self):
        rng = Random(6791)

        def sample():
            return amount(rng.randint(1, 6), rng.randint(1, 7), Decimal(rng.randint(1, 10)) / 1000)

        for _ in range(36):
            pool = {i: sample() + sample() for i in range(5)}
            paths = {}
            for job in range(4):
                options = []
                freight = sample()
                for _ in range(rng.randint(0, 3)):
                    ids = tuple(rng.sample(list(pool), rng.randint(1, 4)))
                    wants = ids[rng.randint(0, 1) :]
                    options.append(
                        Route(
                            ids,
                            wants,
                            freight,
                            rng.choice([True, False]),
                            rng.randint(30, 8000),
                            len(wants),
                        )
                    )
                paths[job] = options
            feasible = []
            for candidate in product(*[[None, *v] for v in paths.values()]):
                chosen = [r for r in candidate if r]
                if all(
                    Amount.total([r.load for r in chosen if code in r.additional]).fits(opening)
                    for code, opening in pool.items()
                ):
                    feasible.append(chosen)
            for policy in ("deadline", "arrival", "continuity"):

                def score(choices, policy=policy):
                    early = -sum(r.end for r in choices)
                    same = -sum(r.changes for r in choices)
                    tail = {
                        "deadline": (sum(r.on_time for r in choices), early, same),
                        "arrival": (early, same),
                        "continuity": (same, early),
                    }[policy]
                    return len(choices), *tail

                result, status = allocate(paths, pool, policy)
                self.assertEqual(status, "optimal")
                picked = [paths[j][i] for j, i in result.items()]
                self.assertEqual(score(picked), max(map(score, feasible)))
                self.assertTrue(
                    all(d.fits(pool[f]) for f, d in capacity_for(paths, result).items())
                )

    def test_no_proof_of_feasibility_is_distinct_from_no_route(self):
        size = amount(3, 4, 1)
        with patch("ops.air.allocation.optimize", return_value=(None, "timeout")):
            self.assertEqual(
                allocate({1: [Route((1,), (1,), size, True, 5, 1)]}, {1: size}, "arrival"),
                ({}, "timeout"),
            )
            self.assertEqual(allocate({1: []}, {1: size}, "arrival"), ({}, "optimal"))


class FlightCase(GroundCase):
    def raw(self, f):
        return f"flight-recovery/{f['id']}"

    def current(self, f, status=200, **kw):
        return self.call("get", self.raw(f), kw, status)

    def preview(self, f, status=200, **d):
        row = self.current(f)
        fields = {"ids": [r["id"] for r in row["waiting"]], **d}
        return self.call("post", self.raw(f) + "/preview", fields, status, row["flight"]["version"])

    def confirm(self, f, p, status=201, key=None, **data):
        approvals = [
            {
                "booking": r["id"],
                "operation": r["choice"]["operation"],
                "evidence": "Carrier " + r["number"],
            }
            for r in p["proposal"]["rows"]
            if r.get("choice")
        ]
        return self.call(
            "post",
            self.raw(f),
            dict({"ticket": p["ticket"], "approvals": approvals, "checked": True}, **data),
            status,
            p["proposal"]["flight"]["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def changed(self, f, **d):
        data = dict(
            operation="reschedule" if d else "cancel", evidence="Airline schedule notice", **d
        )
        choice = self.act(f, "impact", data)["preview"]["options"][0]
        self.act(f, "apply", choice["values"])

    def bookings(self):
        self.setup_file(2)
        f = self.flight("MR128", "PVG", "FRA", 8, 20)
        orders = [
            self.book([f], ref="MR" + str(i), allocations=[a])
            for i, a in enumerate(self.allocations)
        ]
        for order in orders:
            self.act(order, "accept", dict(evidence="Customer committed"))
        return f, orders

    def alternative(self, code, depart, arrive, **kw):
        return self.flight(
            code, "PVG", "FRA", depart, arrive, pieces=12, weight="120", volume="1.2", **kw
        )

    def deadline(self, index, day):
        return Dispatch.objects.create(
            workspace=self.workspace,
            number="DP-" + str(index),
            shipment_id=self.jobs[index]["id"],
            owner_id=self.customer["id"],
            deadline=day,
            evidence="Buyer agreement",
        )


class Coordination(FlightCase):
    def test_competing_bookings_use_earlier_space_for_deadline_with_separate_receipts(self):
        f, orders = self.bookings()
        quick = self.alternative("MR201", 11, 22)
        later = self.alternative("MR202", 50, 68)
        self.deadline(
            1, timezone.localdate(self.base + timedelta(hours=22), timezone.get_fixed_timezone(120))
        )
        self.changed(f)
        p = self.preview(f)
        plan = p["proposal"]
        self.assertEqual(plan["status"], "optimal")
        self.assertEqual(plan["proposed"], 2)
        self.assertEqual(
            [r["choice"]["flights"] for r in plan["rows"]], [[later["id"]], [quick["id"]]]
        )
        self.assertEqual({row["after"]["pieces"] for row in plan["manifest"]}, {0})
        self.assertTrue(all(self.extra(order)["review"] for order in orders))
        self.assertEqual(self.extra(quick)["remaining"]["pieces"], 12)
        self.confirm(f, p, 400, checked=False)
        self.confirm(f, p, 409, ticket="invalid")
        self.confirm(f, p, 400, approvals=[])
        self.confirm(
            f, p, 400, approvals=[dict(booking=orders[0]["id"], operation="replace", evidence="")]
        )
        self.assertFalse(AirRecovery.objects.exists())
        key = str(uuid4())
        result = self.confirm(f, p, key=key)
        self.assertEqual(self.confirm(f, p, key=key), result)
        self.confirm(f, p, 409)
        self.assertEqual(self.extra(quick)["remaining"]["pieces"], 0)
        self.assertEqual(self.extra(later)["remaining"]["pieces"], 0)
        self.assertFalse(self.current(f)["waiting"])
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.assertEqual(Hop.objects.filter(flight_id=f["id"], active=False).count(), 2)
        for i, order in enumerate(orders):
            current = self.extra(order)
            self.assertFalse(current["review"])
            self.assertEqual(current["segments"][0]["flight"], [later, quick][i]["id"])
        case = self.current(f, record=result["id"])
        self.assertEqual(case["proposal"], plan)
        self.assertEqual(case["actor"], self.owner.username)
        self.assertEqual(
            {r["evidence"] for r in case["decisions"]}, {"Carrier " + r["number"] for r in orders}
        )
        self.assertEqual(AirRecovery.objects.count(), 1)

    def test_capacity_conflict_explained_and_selected_subset_leaves_the_other_open(self):
        f, orders = self.bookings()
        quick = self.alternative("MR201", 11, 22)
        self.changed(f)
        plan = self.preview(f)
        eligible = [r for r in plan["proposal"]["rows"] if r["blocked"] == "capacity"]
        self.assertEqual(len(eligible), 1)
        self.assertEqual(eligible[0]["shared"], [quick["id"]])
        self.confirm(
            f,
            plan,
            409,
            approvals=[
                dict(booking=eligible[0]["id"], operation="replace", evidence="Not selected")
            ],
        )
        self.alternative("MR202", 44, 55)
        self.confirm(f, plan, 409)
        new = self.preview(f)
        self.confirm(
            f,
            new,
            approvals=[dict(booking=orders[1]["id"], operation="replace", evidence="Slot on hold")],
        )
        self.assertEqual(self.current(f)["waiting"][0]["id"], orders[0]["id"])
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 1)
        self.assertTrue(self.extra(orders[0])["review"])
        self.confirm(f, new, 409)
        self.confirm(f, self.preview(f))
        self.assertFalse(self.current(f)["waiting"])
        self.assertEqual(self.current(f)["total"], 2)

    def test_keeps_unaffected_valid_itinerary_and_rechecks_shared_plans_atomically(self):
        f, orders = self.bookings()
        self.alternative("MR301", 3, 12)
        self.changed(f, arrive=self.t(23))
        plan = self.preview(f)
        rows = plan["proposal"]["rows"]
        self.assertEqual([r["choice"]["operation"] for r in rows], ["check", "check"])
        self.assertEqual(plan["proposal"]["manifest"][0]["additional"]["pieces"], 0)
        from ops.air.recovery_views import apply_line

        def fail_on_second(board, row, entry):
            if row["id"] == rows[-1]["id"]:
                raise ValidationError("Hold")
            return apply_line(board, row, entry)

        with patch("ops.air.recovery_views.apply_line", side_effect=fail_on_second):
            self.confirm(f, plan, 400)
        self.assertTrue(all(self.extra(o)["review"] for o in orders))
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 2)
        self.assertFalse(AirRecovery.objects.exists())
        self.confirm(f, plan)
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.assertEqual(Hop.objects.filter(active=True).count(), 2)
        self.assertFalse(Hop.objects.filter(active=False).exists())

    def test_stale_cutoff_ready_and_delivery_guards_and_new_carrier_require_express_acceptance(
        self,
    ):
        from ops.models import Shipment

        self.setup_file()
        f = self.flight("JG845")
        order = self.book([f])
        other = self.alternative("RC304", 50, 68, carrier="Rose Air")
        self.deadline(0, timezone.localdate())
        self.changed(f)
        default = self.preview(f)
        self.assertEqual(default["proposal"]["rows"][0]["blocked"], "routes")
        self.assertFalse(default["ticket"])
        narrow = self.preview(f, same_carrier=False, days=1)
        self.assertFalse(narrow["ticket"])
        permission = self.preview(f, same_carrier=False)
        selected = permission["proposal"]["rows"][0]["choice"]
        self.assertEqual(selected["flights"], [other["id"]])
        self.assertGreater(selected["late_days"], 0)
        self.assertTrue(selected["new_carrier"])
        base = dict(
            operation="replace",
            booking=order["id"],
            evidence="New request and client delivery amendment",
        )
        self.confirm(f, permission, 400)
        self.confirm(f, permission, 400, approvals=[dict(base, accept_late=True)])
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(
            ready_on=timezone.localdate() + timedelta(days=5)
        )
        complete = [dict(base, accept_late=True, accept_carrier=True)]
        self.confirm(f, permission, 409, approvals=complete)
        blocked = self.preview(f, same_carrier=False)
        self.assertEqual(blocked["proposal"]["rows"][0]["excluded"]["ready"], 1)
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(ready_on=None, version=11)
        latest = self.preview(f, same_carrier=False)
        with patch("ops.air.recovery.timezone") as clock:
            clock.now.return_value = self.base + timedelta(hours=52)
            self.confirm(f, latest, 409, approvals=complete)
        self.confirm(f, latest, approvals=complete)
        self.assertEqual(self.extra(order)["state"], "requested")
        self.assertFalse(self.extra(order)["review"])

    def test_inbound_change_reuses_held_first_flight_but_never_replaces_packed_cargo(self):
        self.setup_file()
        first = self.flight("RG601", "PVG", "DOH", 4, 12, pieces=12)
        step = self.flight("RG602", "DOH", "FRA", 15, 23)
        alt = self.flight("RG603", "DOH", "FRA", 19, 29)
        order = self.book([first, step])
        self.act(order, "accept", dict(evidence="Confirmed plan"))
        self.changed(first, arrive=self.t(14))
        report = self.preview(first)
        move = report["proposal"]["rows"][0]["choice"]
        self.assertEqual(move["flights"], [first["id"], alt["id"]])
        self.assertEqual(move["added"], [alt["id"]])
        self.assertEqual(move["spare"], 210)
        first_cap = next(r for r in report["proposal"]["manifest"] if r["id"] == first["id"])
        self.assertEqual(first_cap["available"]["pieces"], 0)
        self.assertEqual(first_cap["additional"]["pieces"], 0)
        self.confirm(first, report)
        self.packed(order)
        self.changed(first)
        entry = self.preview(first)
        self.assertEqual(entry["proposal"]["rows"][0]["blocked"], "physical")
        self.assertFalse(entry["ticket"])
        self.assertTrue(self.extra(order)["review"])

    def test_actual_misconnection_keeps_completed_legs_and_moves_only_remaining_space(self):
        self.setup_file(direct=True)
        self.review()
        first = self.flight("LD111", "PVG", "DOH", -32, -24)
        next_f = self.flight("LD112", "DOH", "FRA", -20, -13)
        option = self.flight("LD113", "DOH", "FRA", 5, 13)
        order = self.history([first, next_f])
        self.finish(order, -32, -21)
        old = self.extra(order)["segments"][0]
        self.assertEqual(self.current(first)["waiting"], [])
        plan = self.preview(next_f)
        (row,) = plan["proposal"]["rows"]
        self.assertTrue(row["tasks"][0]["actual"])
        self.assertEqual(row["flown"], 1)
        self.assertEqual(row["origin"], "QADOH")
        self.assertEqual(row["choice"]["added"], [option["id"]])
        self.confirm(next_f, plan)
        changed = self.extra(order)
        self.assertEqual(changed["segments"][0], old)
        self.assertEqual(changed["segments"][1]["flight"], option["id"])
        self.assertFalse(changed["review"])

    def test_only_current_planners_may_review_and_commit_their_own_office_selection(self):
        f, orders = self.bookings()
        self.changed(f)
        self.alternative("MR221", 12, 22)
        self.preview(f, 400, ids=[orders[0]["id"]] * 2)
        self.preview(f, 400, ids=[])
        self.preview(f, 409, ids=[999999])
        self.preview(f, 400, days=15)
        plan = self.preview(f)
        self.use(self.member("sales"), self.workspace)
        self.current(f, 403)
        self.confirm(f, plan, 403)
        self.use(self.member("dispatch"), self.workspace)
        self.confirm(f, plan, 409)
        self.assertFalse(AirRecovery.objects.exists())
        result = self.confirm(f, self.preview(f))
        self.use(self.owner, self.remote)
        self.current(f, 404)
        self.current(f, 404, record=result["id"])
