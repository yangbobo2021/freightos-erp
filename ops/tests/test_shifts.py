# SPDX-FileCopyrightText: 2026 yangbobo2021

from ops.models import Task
from ops.road.models import FleetService

from .road import ShiftCase, asset_data, driver_data, scope


class DutyTests(ShiftCase):
    def test_policy_approval_validity_span_breaks_and_revocation(self):
        self.add("shift-rules", self.rule_data("BAD", drive=1000), 400)
        rule = self.add("shift-rules", self.rule_data("SECOND"))
        self.act(rule, "review", self.agree, 400)
        self.plan(400, rule=rule["id"])
        self.review(rule)
        self.plan(400, drive=490)
        self.plan(400, start=self.t(45), end=self.t(250), drive=180)
        self.plan(400, **scope(("GB", "FR")))
        self.plan(400, **scope(cats=("medical",)))
        self.plan(400, km=5000)
        self.plan(400, start=self.t(0), end=self.t(721))
        duty = self.plan(rule=rule["id"])
        self.accept(duty)
        self.act(rule, "revoke", self.proof)
        self.assertTrue(self.extra(duty)["flagged"])
        self.begin(duty, 400)
        self.act(duty, "cancel", self.proof)
        self.assertEqual(self.extra(duty)["state"], "void")
        self.assertFalse(Task.objects.filter(work_link=duty["link"], completed_at=None).exists())
        self.plan()

    def test_reverse_insertion_relief_rest_and_rolling_window(self):
        extra = self.add("drivers", driver_data(self.fleet, "L2"))
        second = self.add("road-assets", asset_data(self.fleet, "TR2"))
        self.permit(extra, types=[dict(type="rigid")])
        self.permit(second)
        rule = self.rule("TIGHT", window_span=760, window_drive=510)
        r = self.plan(
            rule=rule["id"], partner=extra["id"], start=self.t(1500), end=self.t(1900), drive=300
        )
        self.plan(400, partner=self.driver["id"])
        self.plan(400, start=self.t(1300), end=self.t(1600), driver=extra["id"], power=second["id"])
        self.plan(400, start=self.t(600), end=self.t(950), driver=extra["id"], power=second["id"])
        self.plan(400, start=self.t(300), end=self.t(750), driver=extra["id"], power=second["id"])
        self.plan(400, start=self.t(400), end=self.t(720), drive=220)
        self.plan(start=self.t(300), end=self.t(600), driver=extra["id"], power=second["id"])
        self.assertFalse(self.extra(r)["flagged"])

    def test_outside_work_changes_upcoming_shift_and_prevents_release(self):
        duty = self.plan()
        self.accept(duty)
        args = dict(
            driver=self.driver["id"], start=self.t(-850), end=self.t(-600), drive=100, **self.proof
        )
        overtime = self.add("outside-hours", args)
        self.assertTrue(self.extra(duty)["flagged"])
        self.begin(duty, 400)
        self.review(duty, self.proof, 400)
        self.add("outside-hours", args, 400)
        self.act(overtime, "void", self.proof)
        self.review(duty, self.proof)
        self.begin(duty)
        self.assertEqual(self.extra(duty)["state"], "active")

    def test_driver_assignment_preflight_activities_and_close(self):
        user = self.bind()
        duty = self.plan()
        self.act(self.driver, "bind", self.proof, 400)
        self.accept(duty, 400)
        self.party(user)
        directory = self.call("get", "work")
        self.assertCountEqual(
            [x["slug"] for m in directory for x in m["boards"]],
            ["driver-duties", "road-runs", "driver-statements"],
        )
        for url in (
            "work/drivers",
            "work/fleet-services",
            "work/shift-rules",
            "work/driver-duties/0/new",
            "team",
            "overview",
            "audit",
            "customers",
        ):
            self.call("get", url, status=403)
        self.assertNotIn("FILE-L1", str(self.view(duty)))
        self.assertFalse(self.view(duty)["downloads"])
        self.accept(duty)
        self.begin(duty, 400, power="OTHER")
        self.begin(duty, 400, check_0_1=False)
        self.begin(duty)
        self.activity(duty, -170, "drive", "driver")
        self.activity(duty, -171, "rest", code=400)
        self.activity(duty, -70, "rest")
        self.activity(duty, -40, "drive", "driver")
        self.finish(duty)
        res = self.extra(duty)
        self.assertEqual(res["elapsed"], dict(driven=140, paused=30, peak=100, span=180, shared=0))
        self.assertFalse(res["flagged"])
        self.assertEqual(res["state"], "ended")
        self.party()
        self.assertEqual(self.extra(self.asset)["km"], "32120")
        self.act(self.driver, "bind", self.proof)
        self.party(user)
        self.call("get", duty["link"][1:], status=404)

    def test_two_drivers_must_confirm_separately_and_not_submit_for_each_other(self):
        second = self.add("drivers", driver_data(self.fleet, "L2"))
        self.permit(second, types=[dict(type="rigid")])
        user = self.bind()
        duty = self.plan(partner=second["id"])
        self.party(user)
        self.accept(duty)
        self.assertEqual(self.extra(duty)["state"], "pending")
        self.accept(duty, 400, person="partner")
        self.party()
        self.accept(duty, person="partner")
        self.party(user)
        self.begin(duty)
        self.activity(duty, -120, "drive", "driver")
        self.activity(duty, -60, "drive", "partner", 400)
        self.party()
        self.activity(duty, -60, "drive", "partner")
        self.party(user)
        self.finish(duty)
        self.assertEqual(self.extra(duty)["elapsed"]["shared"], 60)
        self.assertEqual(self.extra(duty)["elapsed"]["driven"], 60)

    def test_defect_and_withdrawn_papers_suspend_existing_offers(self):
        duty = self.plan()
        self.accept(duty)
        self.act(
            duty,
            "defect",
            dict(
                at=self.t(-187),
                asset="power",
                topic="Inspection",
                responsible="Depot",
                **self.proof,
            ),
        )
        self.assertEqual(FleetService.objects.get().state, "open")
        self.assertTrue(self.extra(duty)["flagged"])
        self.begin(duty, 400)
        self.act(self.licence, "revoke", self.proof)
        self.assertIn("资质发生变化", str(self.view(duty)))
        self.act(duty, "cancel", self.proof)
        self.plan(400)

    def test_overrun_recorded_then_future_duties_need_independent_review(self):
        duty = self.plan()
        self.accept(duty)
        self.begin(duty)
        self.activity(duty, -160, "drive", "driver")
        self.activity(duty, -30, "rest")
        self.assertTrue(self.extra(duty)["flagged"])
        self.activity(duty, -15, "drive", "driver", 400)
        self.finish(duty, km=32250)
        self.assertEqual(self.extra(duty)["state"], "ended")
        self.plan(400, start=self.t(700), end=self.t(1100))
        self.act(duty, "review", self.proof, 400)
        self.review(duty, self.proof)
        self.plan(400, start=self.t(400), end=self.t(750))
        self.plan(start=self.t(700), end=self.t(1100))

    def test_tractor_trailer_lock_and_towed_odometer(self):
        self.permit(self.driver, types=[dict(type="tractor")], reference="A")
        for code, kind in (("A", "tractor"), ("B", "tractor"), ("H", "chassis")):
            x = self.add("road-assets", asset_data(self.fleet, code, kind))
            self.permit(x)
        tractor, other, trailer = [
            dict(id=x.pk, link=f"/work/road-assets/{x.pk}")
            for x in self.objects()[0].assets.exclude(code="TR1").order_by("pk")
        ]
        self.plan(400, power=tractor["id"])
        self.plan(400, trailer=trailer["id"])
        r = self.plan(power=tractor["id"], trailer=trailer["id"])
        driver = self.add("drivers", driver_data(self.fleet, "Z"))
        self.permit(driver, types=[dict(type="tractor")])
        self.plan(400, power=other["id"], driver=driver["id"], trailer=trailer["id"])
        self.accept(r)
        self.begin(r, power="WEST A", trailer="WEST H", check_1_0=True, check_1_1=True)
        self.finish(r)
        self.assertEqual(self.extra(trailer)["km"], "32120")

    def test_equipment_overrun_and_unknown_driving_are_not_silently_cleared(self):
        duty = self.plan()
        self.accept(duty)
        self.begin(duty)
        self.finish(duty)
        self.assertTrue(self.extra(duty)["flagged"])
        self.assertIn("里程与驾驶记录不一致", str(self.view(duty)))
        self.review(duty, self.proof)
        self.plan(start=self.t(720), end=self.t(1080))

    def test_consecutive_shifts_cannot_cross_meter_or_scheduled_service(self):
        r = self.plan(km=3600)
        self.plan(400, start=self.t(900), end=self.t(1300), km=1400)
        self.add(
            "fleet-services",
            dict(
                asset=self.asset["id"],
                kind="service",
                start=self.t(60),
                end=self.t(120),
                topic="inspection",
                responsible="garage",
                **self.proof,
            ),
        )
        self.assertTrue(self.extra(r)["flagged"])
        self.accept(r, 400)
        self.accept(r, decision="decline")
        self.assertEqual(self.extra(r)["state"], "declined")
