# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Audit, Milestone, Rule, Shipment, Task

from .test_credit_control import Control
from .test_station import StationCase


class ProgressTests(Control, StationCase):
    def plan(self, **fields):
        return self.act(self.file, "progress", fields)["preview"]["options"][0]

    def post(self, pick, status=200, **kwargs):
        return self.act(
            self.file,
            "post-progress",
            dict(pick["values"], evidence="Checked against original handling records"),
            status,
            **kwargs,
        )

    def finish(self, start=-16, end=-4):
        self.handle("station", start - 1)
        self.handle("depart", start)
        self.handle("arrive", end)
        self.handle("handover")

    def test_inbound_several_jobs_one_review_stops_before_clearance_and_triggers_once(self):
        self.inbound(pair=True)
        self.review()
        self.finish()
        self.act(self.file, "reconcile", dict(received=self.t(-3), evidence="Tally"))
        rule = Rule.objects.create(
            workspace=self.workspace, stage="arrived", title="Clear arrived shipment", offset_days=1
        )
        self.assertIn("请填写已核实", str(self.plan()))
        self.assertEqual(self.plan()["values"], {})
        self.act(self.file, "progress", dict(booked_on=self.day(25)), 400)
        selection = self.plan(booked_on=self.day(-36))
        self.assertIn("6 个节点", str(selection))
        self.assertIn("清关", str(selection))
        self.assertFalse(Milestone.objects.exists())
        self.assertFalse(Task.objects.filter(source=f"rule-{rule.pk}").exists())
        key = str(uuid4())
        original = self.view(self.file)["version"]
        args = dict(version=original, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.post(selection, **args), self.post(selection, **args))
        self.assertEqual(Shipment.objects.filter(stage="arrived").count(), 2)
        for j in Shipment.objects.all():
            self.assertEqual(
                [(m.stage, str(m.occurred_on)) for m in j.milestones.order_by("id")],
                [("booked", self.day(-36)), ("departed", self.day(-16)), ("arrived", self.day(-4))],
            )
        self.assertEqual(Audit.objects.filter(action="air_progress").count(), 6)
        self.assertEqual(Task.objects.filter(source=f"rule-{rule.pk}").count(), 2)
        self.assertEqual(self.plan()["values"], {})
        self.post(selection, 400)

    def test_partner_changes_or_manual_progress_invalidate_previous_preview(self):
        self.inbound()
        original = self.view(self.file)["version"]
        plan = self.plan(booked_on=self.day(-20))
        change = self.act(
            self.order,
            "agent-change",
            dict(prealert="Rev96", sectors=[self.sector("PN923")], evidence="New confirmation"),
        )["preview"]["options"][0]["values"]
        self.act(self.order, "agent-apply", change)
        self.post(plan, 409, version=original)
        self.post(plan, 400)
        self.assertFalse(Milestone.objects.exists())
        updated = self.plan(booked_on=self.day(-20))
        self.assertIn("PN923", str(updated))
        self.use(self.member("ops"), self.workspace)
        self.post(updated, 400)
        self.use(self.owner, self.workspace)
        self.advance("booked", at=-20)
        self.post(updated, 409)
        self.assertEqual(Milestone.objects.count(), 1)

    def test_only_authorized_events_and_rollback_on_late_credit_restriction(self):
        self.inbound(pair=True)
        self.review()
        self.finish()
        self.reviewer = self.member("finance")
        self.use(self.member("dispatch"), self.workspace)
        self.assertEqual(self.plan(booked_on=self.day(-40))["values"], {})
        self.use(self.owner, self.workspace)
        selection = self.plan(booked_on=self.day(-40))
        policy = self.live(kind="hold")
        self.decide(self.temporary(policy, self.jobs[0]))
        self.assertIn("财务复核", str(self.post(selection, 400)))
        self.assertFalse(Milestone.objects.exists())
        self.assertEqual(Shipment.objects.filter(stage="draft").count(), 2)
        approved = self.plan(house=self.houses[0]["id"], booked_on=self.day(-40))
        self.post(approved)
        self.assertEqual(Milestone.objects.count(), 3)
        self.assertEqual(Shipment.objects.filter(stage="draft").count(), 1)

    def test_export_ground_role_can_apply_acceptance_but_not_booking_or_customs(self):
        self.route["direction"] = "export"
        self.setup_file()
        self.houses = self.extra(self.file)["houses"]
        self.review()
        self.order = self.book(
            [self.flight(at=-48, eta=-36)], recorded=True, confirmation="BR-1723"
        )
        self.handle("station", -50)
        self.assertIn("晚于整票收运", str(self.plan(booked_on=self.day(0))))
        self.advance("booked", at=-56)
        self.use(self.member("warehouse"), self.workspace)
        pick = self.plan()
        self.assertIn("全量收运", str(pick))
        self.assertIn("清关", str(pick))
        self.post(pick)
        self.assertEqual(Shipment.objects.get().stage, "loaded")
        self.assertEqual(self.plan()["values"], {})
        self.use(self.owner, self.workspace)
        self.advance("cleared", at=-49)
        self.handle("depart", -48)
        self.handle("arrive", -36)
        self.handle("handover")
        self.use(self.member("dispatch"), self.workspace)
        self.post(self.plan())
        self.assertEqual(Shipment.objects.get().stage, "arrived")

    def test_split_house_waits_for_final_batch_then_uses_latest_dates(self):
        self.setup_file()
        self.houses = self.extra(self.file)["houses"]
        self.review()
        half = dict(house=self.houses[0]["id"], pieces=6, weight="60", volume="0.6")

        def order(code, start, end):
            return self.book(
                [self.flight(code, at=start, eta=end)],
                ref=code,
                allocations=[half],
                recorded=True,
                confirmation=code,
            )

        self.order = order("PN79", -60, -39)
        self.assertEqual(self.plan(booked_on=self.day(-65))["values"], {})
        second = order("PN80", -22, -9)
        self.finish(-60, -39)
        pick = self.plan(booked_on=self.day(-65))
        self.assertIn("1 个节点", str(pick))
        self.post(pick)
        self.order = second
        self.assertEqual(self.plan()["values"], {})
        self.finish(-22, -9)
        self.post(self.plan())
        self.assertEqual(str(Milestone.objects.get(stage="departed").occurred_on), self.day(-22))
        self.assertEqual(str(Milestone.objects.get(stage="arrived").occurred_on), self.day(-9))
        self.assertTrue(
            all(len(e.changes["sources"]) == 2 for e in Audit.objects.filter(action="air_progress"))
        )
