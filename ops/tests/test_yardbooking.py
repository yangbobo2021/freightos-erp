# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils.dateparse import parse_datetime

from ops.models import Task
from ops.road.models import RoadStop
from ops.yard.models import YardPlan, YardSpan, YardVisit

from .trips import TripCase
from .yard import YardCase


class Appointments(YardCase):
    def setUp(self):
        super().setUp()
        self.lanes()

    def test_pair_weighing_uses_one_scale_but_exclusive_intervals(self):
        first = self.book(weighing="pair")
        rows = list(YardSpan.objects.order_by("sequence"))
        self.assertEqual([x.phase for x in rows], ["in", "weigh_in", "service", "weigh_out", "out"])
        self.assertEqual([x.point.code for x in rows], ["G1", "W1", "D1", "W1", "G2"])
        self.assertEqual(
            [(x.start - self.now).total_seconds() // 60 for x in rows],
            [-300, -290, -280, -245, -235],
        )
        self.assertEqual(rows[-1].end.isoformat(), self.at(-230))
        self.assertEqual(len(self.extra(first)["spans"]), 5)
        other = self.book("T2", weighing="pair")
        self.assertEqual(parse_datetime(self.extra(other)["start"]).isoformat(), self.at(-270))
        self.assertFalse(self.options("T3", span=69, weighing="pair"))

    def test_stale_choice_rolls_back_and_downtime_rechecks_current_slots(self):
        stale = self.pick_slot("B")
        y = self.book()
        self.add("yard-visits", stale, 400)
        self.assertEqual(YardVisit.objects.count(), 1)
        self.block(self.dock, -292, -272)
        self.assertEqual(self.extra(y)["state"], "risk")
        tasks = Task.objects.filter(work_link=y["link"], completed_at=None)
        self.assertEqual(tasks.count(), 1)
        self.reopen(self.dock)
        self.assertEqual(self.extra(y)["state"], "booked")
        self.assertFalse(tasks.exists())
        self.block(self.dock, -280, -250)
        request = self.alternative(y)
        competitor = self.book("C", -160)
        self.act(y, "change", request, 400)
        self.assertEqual(YardPlan.objects.get(visit_id=y["id"]).state, "current")
        self.assertTrue(YardSpan.objects.filter(held=True, plan__visit_id=y["id"]).exists())
        self.act(competitor, "cancel", self.receipt())
        self.act(y, "change", self.alternative(y))
        self.assertEqual(self.extra(y)["revision"], 2)
        self.assertFalse(YardSpan.objects.filter(held=True, plan__revision=1).exists())
        self.assertFalse(tasks.exists())

    def test_driver_plate_trailer_and_container_exclusive_across_yards(self):
        self.book(trailer="CH-11", box="CSQU3054383", equipment="40GP")
        other = self.site("Y2", self.location("EAST"))
        self.lanes(other)
        for kw in (
            dict(plate="PLt-1"),
            dict(driver="D T1"),
            dict(trailer="PLT1"),
            dict(plate="CH 11"),
            dict(box="CSQU3054383", equipment="40GP"),
        ):
            self.assertFalse(self.options("B", span=50, yard=other["id"], **kw), kw)
            self.assertTrue(self.options("B", m=-250, span=50, yard=other["id"], **kw))
        self.assertTrue(self.options("B", span=50, yard=other["id"]))

    def test_suspension_reopen_and_no_show_deadline(self):
        item = self.book()
        self.act(self.y, "suspend", self.proof)
        self.assertEqual(self.extra(item)["state"], "risk")
        self.act(self.y, "resume", self.proof)
        self.assertEqual(self.extra(item)["state"], "booked")
        self.act(self.entry, "suspend", self.proof)
        self.assertEqual(self.extra(item)["state"], "risk")
        self.act(self.entry, "resume", self.proof)
        self.act(item, "miss", self.receipt(-285), 400)
        self.act(item, "miss", self.receipt(-284))
        self.assertEqual(self.extra(item)["state"], "missed")
        self.assertFalse(YardSpan.objects.filter(held=True).exists())
        self.book()
        self.act(self.p, "block", self.proof)
        self.assertEqual(YardVisit.objects.order_by("-pk").first().state, "risk")

    def test_controls_booking_and_cross_workspace_guards(self):
        for kw in (
            dict(plate="---"),
            dict(plate="ABC", trailer="A-BC"),
            dict(earliest=self.at(220)),
            dict(driver="?!"),
            dict(powered=True),
            dict(box="XX", equipment="20GP"),
            dict(gross=2400),
            dict(service="both", weighing="pair"),
        ):
            self.add("yard-visits", self.request_data(**kw), 400, "slots")
        self.assertFalse(self.options(category="bulk"))
        self.assertFalse(self.options(gross=60000))
        self.assertFalse(self.options(powered=True, equipment="40RF"))
        self.facility("CD", "dock", equipment=[dict(equipment="40RF")], plugged=True)
        prepared = self.pick_slot(powered=True, equipment="40RF")
        self.party(self.gate)
        self.add("yard-visits", prepared, 403)
        self.party(self.dispatch)
        self.add("yard-visits", prepared, 400)
        self.party()
        item = self.add("yard-visits", prepared)
        self.party(ws=self.remote)
        self.call("get", item["link"].lstrip("/"), status=404)

    def test_load_balancing_chooses_free_dock_with_less_work(self):
        self.facility("D2", "dock", priority=200)
        self.book()
        fresh = self.book("B", m=-225, policy="spread")
        self.assertEqual(self.extra(fresh)["spans"][1]["code"], "D1")
        # Stagger a later service inside the next planning interval.
        self.book("C", m=-140)
        balanced = self.book("D", m=-210, span=210, policy="spread")
        self.assertEqual(self.extra(balanced)["spans"][1]["code"], "D2")

    def test_service_estimate_ignores_future_and_small_samples(self):
        data = self.book()
        base = YardVisit.objects.get(pk=data["id"])
        base.state = "done"
        base.measured = 30
        base.departed = self.now - timedelta(hours=8)
        base.save()
        YardSpan.objects.update(held=False)
        for i, t in enumerate((50, 44, 95, 65, 120)):
            base.pk = None
            base.reference = "ENTRY" + str(i)
            base.number = "YVS" + str(i)
            base.measured = t
            base.departed = self.now - timedelta(hours=7 if i < 4 else 1)
            base.save()
            if i == 2:
                prior = self.book("SHORT", m=-340, policy="steady")
                self.assertIsNone(YardPlan.objects.get(visit_id=prior["id"]).estimate)
                self.act(prior, "cancel", self.receipt())
        ticket = self.book("STEADY", m=-270, policy="steady")
        plan = YardPlan.objects.get(visit_id=ticket["id"])
        self.assertEqual((plan.samples, plan.estimate, plan.duration), (5, 65, 65))


class LinkedDispatch(TripCase):
    extensions = TripCase.extensions + ("yard",)

    def test_linked_appointment_must_fit_assigned_driver_and_stop(self):
        self.mount()
        stop = RoadStop.objects.get(order_id=self.order["id"], place_id=self.a["id"])
        y = self.add("yards", dict(code="Y1", site=self.a["id"], kind="multi", **self.proof))
        for facility in ("gate", "dock"):
            self.add(
                "yard-points",
                dict(
                    yard=y["id"], kind=facility, code=facility, area="A", gross=40000, **self.proof
                ),
            )
        data = dict(
            yard=y["id"],
            customer=self.customer["id"],
            reference="REF1",
            order=self.order["id"],
            plate="WEST TR1",
            driver="L1",
            vehicle="rigid",
            service="load",
            gross=12000,
            height="4",
            cargo=500,
            duration=10,
            earliest=(stop.work - timedelta(minutes=10)).isoformat(),
            latest=(stop.end + timedelta(minutes=12)).isoformat(),
        )
        for kw in (
            dict(driver="L2"),
            dict(service="unload"),
            dict(plate="WEST2"),
            dict(cargo=200),
            dict(height=3),
        ):
            self.add("yard-visits", dict(data, **kw), 400, "slots")
        options = self.add("yard-visits", data, 200, "slots")["preview"]["options"]
        self.assertTrue(options)
        yv = self.add("yard-visits", dict(options[0]["values"], **self.proof))
        self.act(self.schedule, "withdraw", self.proof)
        self.assertEqual(self.extra(yv)["state"], "risk")
