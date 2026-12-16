# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime, timedelta
from unittest.mock import patch

from django.utils import timezone

from ops.models import Milestone, Role, Shipment, Stage, Task
from ops.sea.models import OceanBill, SeaUnit, VoyageEvent

from .test_oceanadvice import OceanAdviceCase, box


class OceanProgressTests(OceanAdviceCase):
    def check(self, r, cmd="progress", status=200, **data):
        response = self.act(r, cmd, data, status)
        if status == 200:
            return response["preview"]["options"][0]["values"]

    def post(self, r, proposal, status=200):
        return self.act(r, "post-progress", dict(proposal, evidence="Operations check"), status)

    def loaded_import(self, docs=True):
        r = self.accept(
            manifest=self.source(self.row(), self.row("H-302", unit=1)),
            pieces=10,
            weight=500,
            volume=10,
        )
        jobs = [dict(id=i) for i in self.extra(r)["shipments"]]
        before = self.view(r)["version"]
        plan = self.check(r)
        self.assertFalse(Milestone.objects.exists())
        self.assertEqual(self.view(r)["version"], before)
        self.post(r, plan)
        for m in Milestone.objects.all():
            self.assertEqual(m.stage, Stage.BOOKED)
            self.assertEqual(str(m.occurred_on), self.atday(-400))
            self.assertIn("Agent release", m.evidence)
        self.board(r)
        if docs:
            self.papers(self.where(SeaUnit.objects.get()))
        return r, jobs

    def call_at(self, r, cmd="sailed", status=200, **kw):
        at = -341 if cmd == "sailed" else -8
        return self.check(
            r,
            cmd,
            status,
            **(dict(at=self.when(at), evidence="Vessel port call 248") | kw),
        )

    def test_actual_arrival_does_not_discharge_individual_boxes_or_clear_jobs(self):
        r, jobs = self.loaded_import()
        self.post(r, self.call_at(r))
        self.assertEqual(self.extra(r)["state"], "moving")
        self.assertEqual(VoyageEvent.objects.get().shipments, sorted(j["id"] for j in jobs))
        self.assertEqual(Shipment.objects.filter(stage="departed").count(), 2)
        self.call_at(r, "arrived", 400, at=self.when(-341))
        self.call_at(r, "arrived", 400, port="CNSHA")
        self.call_at(r, "arrived", 400, at=self.when(1))
        plan = self.call_at(r, "arrived")
        self.assertEqual(VoyageEvent.objects.count(), 1)
        self.post(r, plan)
        self.assertEqual(self.extra(r)["state"], "received")
        self.assertEqual(Shipment.objects.filter(stage="arrived").count(), 2)
        self.assertFalse(Milestone.objects.filter(stage=Stage.CLEARED).exists())
        unit = SeaUnit.objects.get()
        self.assertEqual(unit.state, "aboard")
        self.move(self.where(unit), "land", -9, 400)
        self.move(self.where(unit), "land", -7)
        self.assertEqual(SeaUnit.objects.get().state, "landed")

    def test_manual_departure_same_day_reused_different_day_blocks_batch(self):
        r, jobs = self.loaded_import()
        self.advance(jobs[0], "departed", occurred_on=self.atday(-341))
        self.call_at(r, status=400, at=self.when(-300))
        self.call_at(r, status=400, at=self.when(-345))
        self.call_at(r, status=400, voyage="NW40")
        self.call_at(r, status=400, vessel="Changed")
        self.call_at(r, status=400, port="DEHAM")
        self.assertFalse(VoyageEvent.objects.exists())
        self.post(r, self.call_at(r))
        self.assertEqual(Milestone.objects.filter(stage="departed").count(), 2)
        self.assertIn(
            "Event departed",
            Milestone.objects.get(stage="departed", shipment_id=jobs[0]["id"]).evidence,
        )
        self.move(self.where(SeaUnit.objects.get()), "land", -10)
        self.call_at(r, "arrived", 400)
        self.post(r, self.call_at(r, "arrived", at=self.when(-13)))
        self.assertEqual(VoyageEvent.objects.count(), 2)

    def test_no_implied_bill_or_partial_writes_when_a_house_missing(self):
        r, jobs = self.loaded_import(docs=False)
        for ref in ("master", self.extra(r)["references"][0]):
            b = self.draft(r, ref)
            self.proofed(b, flow="receive")
            self.issue(b, issued_at=self.when(-338))
        self.post(r, self.call_at(r), 400)
        self.assertEqual(Shipment.objects.filter(stage="booked").count(), len(jobs))
        self.assertEqual(self.extra(r)["state"], "confirmed")
        self.assertFalse(VoyageEvent.objects.exists())
        self.assertFalse(Milestone.objects.filter(stage="departed").exists())

    def test_plan_rechecks_actor_and_jobs_inside_unchanged_booking(self):
        r, jobs = self.loaded_import()
        plan = self.call_at(r)
        self.reviewer()
        self.post(r, plan, 400)
        self.author()
        self.act(
            r, "post-progress", dict(plan, snapshot=plan["snapshot"] + "!", evidence="Damaged"), 400
        )
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.call_at(r, status=403)
        self.author()
        self.advance(jobs[0], "departed", occurred_on=self.atday(-341))
        # Check arrival while the remaining house is still booked.
        self.call_at(r, "arrived", 400)
        new = self.call_at(r)
        self.advance(jobs[1], "departed", occurred_on=self.atday(-341))
        self.post(r, new, 409)
        self.assertFalse(VoyageEvent.objects.exists())
        self.post(r, self.call_at(r))
        self.assertEqual(Milestone.objects.filter(stage="departed").count(), 2)
        self.assertEqual(VoyageEvent.objects.count(), 1)

    def test_export_confirmation_uses_carrier_reply_and_last_complete_seal(self):
        self.lane["direction"] = "export"
        j = self.job(n=10)
        r = self.booking(slots=2, max_volume=6, max_weight=355)
        self.attach(r, j)
        self.request(r, at=self.when(-120))
        self.response(r, at=self.when(-110))
        warehouse = self.member(Role.WAREHOUSE)
        self.use(warehouse, self.workspace)
        self.assertFalse(self.check(r))
        self.author()
        self.post(r, self.check(r))
        m = Milestone.objects.get()
        self.assertEqual(str(m.occurred_on), self.atday(-110))
        self.assertIn("Line response", m.evidence)
        first = self.box(r, at=self.when(-100))
        second = self.box(r, box(3))
        plan = self.plan(first)[0]["values"]
        self.act(first, "pack", dict(plan, at=self.when(-99), evidence="CFS sheet"))
        self.act(first, "seal", dict(at=self.when(-98), seal="S1", evidence="First tally"))
        self.assertFalse(self.check(r))
        self.fill(second)
        self.assertFalse(self.check(r))
        self.seal(second)
        self.use(warehouse, self.workspace)
        self.post(r, self.check(r))
        m = Milestone.objects.get(stage="loaded")
        self.assertEqual(str(m.occurred_on), self.atday(-20))
        self.assertIn("Packing report", m.evidence)
        self.assertEqual(m.actor.role, Role.WAREHOUSE)
        self.assertEqual(Shipment.objects.get().stage, "loaded")
        self.assertLessEqual(m.occurred_on, timezone.localdate())
        self.assertEqual(Milestone.objects.count(), 2)

    def port(self, **options):
        return self.call("get", "performance", dict(report="porttime", **options))

    def test_port_waiting_and_elapsed_units_deduplicate_one_box_with_two_jobs(self):
        r, jobs = self.loaded_import()
        self.assertEqual(len(jobs), 2)
        facts = self.port()
        self.assertEqual(facts["current"]["count"], 1)
        values = facts["current"]["measures"]
        self.assertEqual(values["missing"]["value"], "1")
        self.assertEqual(values["unloading"]["value"], "0")
        self.assertIsNone(values["before_discharge"]["value"])
        self.assertFalse(self.port(by="arrival")["results"])
        self.post(r, self.call_at(r))
        self.post(r, self.call_at(r, "arrived", at=self.when(-30)))
        report = self.port(by="arrival", group="equipment")
        self.assertEqual(report["groups"][0]["key"], "40HQ")
        self.assertEqual(report["current"]["measures"]["unloading"]["value"], "1")
        u = SeaUnit.objects.get()
        row = report["results"][0]
        self.assertEqual(row["href"], self.where(u)["link"])
        self.assertEqual(row["day"], self.atday(-30))
        self.assertEqual(row["details"][0][2], r["link"])
        self.assertFalse(self.port(by="landed")["results"])
        self.move(self.where(u), "land", -15)
        after = self.port(by="landed", f_destination="DEHAM")["current"]["measures"]
        self.assertEqual(after["unloading"]["value"], "0")
        self.assertEqual(after["collecting"]["value"], "1")
        self.assertEqual(after["before_discharge"]["value"], "15.00")
        self.assertEqual(after["terminal"]["n"], 0)
        self.assertFalse(self.port(f_destination="USNYC")["results"])
        for job in jobs:
            self.advance(job, "cleared", occurred_on=self.atday(-14))
        self.move(self.where(u), "out", -2)
        waiting = self.port(by="out", q=u.code)["current"]["measures"]
        self.assertEqual(waiting["returning"]["value"], "1")
        self.assertEqual(waiting["terminal"]["value"], "13.00")
        self.assertEqual(waiting["arrival_out"]["value"], "28.00")
        self.assertIsNone(waiting["empty"]["value"])
        self.tally(self.where(u))
        self.move(self.where(u), "return", 0)
        final = self.port(by="returned")["current"]["measures"]
        self.assertEqual(final["returning"]["value"], "0")
        self.assertEqual(final["empty"]["value"], "2.00")

    def test_each_house_displays_its_share_and_the_next_real_handover(self):
        r, jobs = self.loaded_import()
        a, b = jobs
        unit = SeaUnit.objects.get()
        link = self.where(unit)
        detail = self.refresh(a)["sea_plan"]
        self.assertEqual(detail["number"], unit.booking.number)
        self.assertEqual([x["code"] for x in detail["units"]], [unit.code])
        self.assertEqual(detail["packed"], 5)
        self.assertEqual(detail["units"][0]["pieces"], 5)
        self.assertEqual(len(detail["papers"]), 2)
        self.assertIn(self.refresh(a)["hbl"], str(detail))
        self.assertNotIn(self.refresh(b)["hbl"], str(detail))
        self.assertFalse(detail["next"])
        self.post(r, self.call_at(r))
        self.assertEqual(self.refresh(a)["sea_plan"]["next"]["to"], r["link"])
        self.post(r, self.call_at(r, "arrived"))
        pending = Task.objects.filter(source="discharge", completed_at=None)
        self.assertEqual(pending.get().work_link, link["link"])
        self.assertEqual(set(self.refresh(a)["sea_plan"]["calls"]), {"departed", "arrived"})
        for job in jobs:
            self.advance(job, "cleared", occurred_on=self.atday(-5))
            self.assertEqual(self.refresh(job)["sea_plan"]["next"]["to"], link["link"])
        self.move(link, "land", -4)
        self.assertFalse(pending.exists())
        self.assertIn("提离", self.refresh(a)["sea_plan"]["next"]["title"][0])
        self.move(link, "out", -2)
        self.assertIn("点收", self.refresh(a)["sea_plan"]["next"]["title"][0])
        self.tally(link)
        self.assertFalse(self.refresh(a)["sea_plan"]["next"])
        self.advance(a, "delivered")
        self.assertIn("还箱", self.refresh(a)["sea_plan"]["next"]["title"][0])

    def test_skipped_hour_does_not_shorten_the_delivery_order_warning(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        self.now = datetime.fromisoformat("2026-03-08T06:00Z")
        with (
            timezone.override(self.workspace.time_zone),
            patch("django.utils.timezone.now", return_value=self.now),
        ):
            self.day = timezone.localdate()
            self.use(self.owner, self.workspace)
            _, jobs = self.loaded_import()
            for job, hours in zip(jobs, (5.5, 47.5), strict=True):
                OceanBill.objects.filter(part__shipment_id=job["id"]).update(
                    valid_until=self.now + timedelta(hours=hours)
                )
            rows = self.call("get", "decisions", dict(group="sea"))["results"]
        self.assertEqual(
            {
                r["shipment"]: r["priority"]
                for r in rows
                if r["kind"] == "sea_order" and r["shipment"]
            },
            {jobs[0]["id"]: 0, jobs[1]["id"]: 1},
        )

    def test_expiring_master_and_house_orders_follow_actual_collection_and_delivery(self):
        r, jobs = self.loaded_import()

        def alerts():
            rows = self.call("get", "decisions", dict(group="sea"))["results"]
            return {row["id"] for row in rows if row["kind"] == "sea_order"}

        self.assertEqual(alerts(), set(OceanBill.objects.values_list("pk", flat=True)))
        first = OceanBill.objects.get(part__shipment_id=jobs[0]["id"])
        record = dict(link=f"/work/ocean-bills/{first.pk}")
        self.act(record, "extend", self.proof(-2, valid_until=self.when(72)))
        self.assertNotIn(first.pk, alerts())
        second = OceanBill.objects.get(part__shipment_id=jobs[1]["id"])
        self.post(r, self.call_at(r))
        self.post(r, self.call_at(r, "arrived"))
        u = self.where(SeaUnit.objects.get())
        self.move(u, "land", -7)
        for j in jobs:
            self.advance(j, "cleared", occurred_on=self.atday(-4))
        self.move(u, "out", -1)
        self.assertEqual(alerts(), {second.pk})
        self.tally(u)
        self.advance(jobs[1], "delivered")
        self.assertFalse(alerts())
