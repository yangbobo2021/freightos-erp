# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.models import Task
from ops.rail.models import RailCall, RailEvent, RailIssue, RailNote, RailTrain, WagonEvent

from .rail import RailCase


class Recoveries(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def report(self, t, at, until, kind="hold", code=200, idx=(0,)):
        d = self.trace(
            at,
            kind + str(at),
            kind=kind,
            place="Agent station",
            circumstances="Carrier custody",
            expected=self.at(until),
        )
        key = "interrupt"
        if kind in ("split", "miss"):
            key = "isolate"
            slots = self.extra(t)["slots"]
            d["slots"] = [dict(slot=slots[i]["id"]) for i in idx]
        return self.act(t, key, d, code)

    def onward(self, issue, t=None, code=200):
        result = self.act(issue, "alternatives", dict(train=t["id"]) if t else {}, code)
        if code == 200:
            return result["preview"]["options"][0]["values"]

    def reassign(self, issue, params, at=-75, code=200):
        return self.act(
            issue,
            "reassign",
            self.trace(at, "NEW", authority="Authority for amendment", **params),
            code,
        )

    def route(self, end="DEBRV", destination=None, units=1):
        t = self.train(self.a, self.b, destination or self.c, start=-82)
        w = self.wagon()
        other = self.wagon("EX2")
        self.place(t, self.slot(w, last=3), self.slot(other, 2, last=3))
        j = self.job(
            destination=end, direction="domestic" if end == "DEBRV" else "export", quantity=units
        )
        r = self.booking(
            j,
            destination=(destination or self.c)["id"],
            ready=self.at(-100),
            service="full" if units == 1 else "group",
        )
        for i in range(units):
            self.lot(r, "L" + str(i), [self.portion(12 // units, 24000 // units, 12 // units)])
        self.booked(r)
        self.allocate(r)
        profile = "joint" if end != "DEBRV" else "local"
        scope = dict(boundary=self.b["id"]) if profile == "joint" else {}
        consent = dict(group_authority="Through train order 43") if units > 1 else {}
        n = self.signed(self.prepare(r, self.paper(r, profile, **scope), profile, **consent))
        self.launch_job(j)
        self.train_event(t, "activate", -82)
        self.train_event(t, "couple", -81.8, wagons=2)
        self.board_hop(t, r, -81.5)
        self.train_event(t, "depart", -81, wagons=2)
        self.train_event(t, "arrive", -77, wagons=2)
        return j, r, t, n

    def affected(self, t, r):
        chosen = self.hop(r).loads.get().slot_id
        return next(i for i, x in enumerate(self.extra(t)["slots"]) if x["id"] == chosen)

    def test_split_preserves_contract_and_capacity_while_original_finishes(self):
        job, r, t, n = self.route()
        facts = RailNote.objects.get().facts
        before = self.extra(t)["available"]
        issue = self.report(t, -76.9, -76, "split", idx=(self.affected(t, r),))
        self.assertEqual(self.hop(r).state, "held")
        self.assertEqual(self.extra(t)["available"][0], before[0])
        wagon = self.hop(r).loads.get().slot.wagon
        self.assertEqual(wagon.station_id, self.b["id"])
        ref = dict(link=f"/work/rail-wagons/{wagon.pk}")
        self.act(ref, "release", self.trace(-76), 400)
        self.train_event(t, "depart", -76, wagons=2, code=400)
        self.train_event(t, "depart", -76)
        self.train_event(t, "arrive", -72)
        self.train_event(t, "detach", -71)
        self.train_event(t, "finish", -70)
        self.assertEqual(self.extra(t)["state"], "finished")
        self.step_job(job, "arrived", 400, day=-1)
        self.assertEqual(self.extra(ref)["station"], self.b["id"])
        self.onward(issue, code=400)
        relief = self.train(self.b, self.c, start=-68, reference="RT2")
        self.place(relief, self.slot(dict(id=wagon.pk)), code=400)
        self.party(self.lead)
        self.reassign(issue, self.onward(issue), at=-69.5)
        self.party()
        self.assertEqual(self.extra(issue)["alternative"], relief["id"])
        self.assertEqual(self.extra(t)["available"][0], before[0])
        self.assertEqual(self.hop(r).train_id, relief["id"])
        self.assertEqual(RailNote.objects.get().facts, facts)
        self.train_event(relief, "activate", -68)
        self.train_event(relief, "couple", -67.9)
        self.train_event(relief, "depart", -67)
        self.train_in(relief, r, -63)
        self.step_job(job, "arrived", day=-1)
        self.assertEqual(RailEvent.objects.filter(kind="load").count(), 1)
        self.assertTrue(WagonEvent.objects.filter(wagon=wagon, kind="isolate").exists())
        self.assertFalse(Task.objects.filter(source="rail-recovery", completed_at=None).exists())

    def test_miss_avoids_unsupported_trains_and_rechecks_preview(self):
        j, r, t, w, n = self.ready_train()
        self.train_event(t, "activate", -82)
        issue = self.report(t, -81, -80, "miss")
        self.train_event(t, "depart", -80.8, wagons=0)
        self.train_event(t, "arrive", -75, wagons=0)
        self.train_event(t, "finish", -74)
        wrong = self.train(self.a, self.c, start=-77, reference="Wrong")
        small = self.train(start=-77, reference="Small", gross=10000)
        self.onward(issue, wrong, 400)
        self.onward(issue, small, 400)
        new = self.train(start=-73, reference="Allow", service="ALT")
        self.assertFalse(self.act(issue, "alternatives", {})["preview"]["next"])
        self.reassign(issue, self.onward(issue), code=400)
        self.party(self.lead)
        params = self.onward(issue, new)
        self.act(new, "change", dict(first=1, minutes=5, reference="ADD", **self.proof))
        self.reassign(issue, params, code=400)
        self.assertEqual(self.hop(r).state, "held")
        params = self.onward(issue, new)
        self.reassign(issue, params, at=-73.2, code=400)
        self.reassign(issue, params)
        self.party()
        self.train_out(new, r, -73)
        self.train_in(new, r, -67)
        self.assertEqual(self.extra(r)["state"], "arrived")

    def test_hold_allows_actual_arrival_but_requires_second_person_to_finish(self):
        j, r, t, w, n = self.ready_train()
        self.train_out(t, r)
        issue = self.report(t, -80, 50)
        self.assertLess(self.extra(issue)["impact"]["bookings"][0]["buffer"], 0)
        self.act(issue, "update", self.trace(-79, "ETA1", expected=self.at(-70)))
        self.train_event(t, "arrive", -77)
        self.board_hop(t, r, -76, key="unload")
        self.train_event(t, "detach", -75)
        self.train_event(t, "finish", -74, 400)
        self.act(issue, "clear", self.trace(-74), 400)
        self.party(self.lead)
        self.act(issue, "clear", self.trace(-76), 400)
        self.act(issue, "clear", self.trace(-74))
        self.train_event(t, "finish", -73)
        self.assertEqual(RailIssue.objects.get().updates.count(), 1)

    def test_whole_group_and_crossing_controls_are_rechecked_on_replacement(self):
        j, r, t, n = self.route("PLPOZ", self.d, 2)
        self.report(t, -76.9, -76, "split", 400)
        self.assertEqual(self.hop(r).state, "moving")
        self.assertEqual(RailIssue.objects.count(), 0)
        issue = self.report(t, -76.9, -76, "split", idx=(0, 1))
        alt = self.train(self.b, self.d, start=-70, reference="REL")
        self.party(self.lead)
        self.reassign(issue, self.onward(issue, alt))
        self.train_event(alt, "activate", -70)
        self.train_event(alt, "couple", -69.9, wagons=2)
        self.train_event(alt, "depart", -69.5, 400, wagons=2)
        self.authority(alt, r, -69.6, "transition")
        self.authority(alt, r, -69.5, "exit")
        self.train_event(alt, "depart", -69, wagons=2)
        self.train_event(alt, "arrive", -65, wagons=2)
        self.board_hop(alt, r, -64, key="unload", code=400)
        self.authority(alt, r, -64, "entry")
        self.board_hop(alt, r, -63, key="unload")

    def test_restore_origin_preserves_evidence_and_requires_actual_quantities(self):
        j, r, t, w, n = self.ready_train()
        self.train_event(t, "activate", -82)
        self.train_event(t, "couple", -81)
        self.board_hop(t, r, -80)
        self.act(t, "reverse", self.trace(-79, wagons=1, orders=0), 400)
        self.act(t, "reverse", self.trace(-79, wagons=1, orders=1))
        self.assertEqual(self.extra(t)["state"], "open")
        self.assertEqual(self.hop(r).state, "planned")
        self.assertEqual(RailNote.objects.get().state, "accepted")
        self.assertTrue(WagonEvent.objects.filter(kind="reverse").exists())
        self.train_event(t, "activate", -80, 400)
        self.train_event(t, "activate", -78.9)
        self.train_event(t, "couple", -78.8, 400)
        self.train_event(t, "couple", -78.4)
        self.board_hop(t, r, -78)
        self.train_event(t, "depart", -77)

    def test_later_consignment_after_movement_and_missed_connection(self):
        first = self.train(start=-82)
        last = self.train(self.b, self.c, start=-74, reference="Continue")
        self.place(first, self.slot(self.wagon()))
        self.place(last, self.slot(self.wagon("EX2", self.b)))
        j = self.job(destination="DEBRV")
        r = self.booking(j, ready=self.at(-100), destination=self.c["id"], transfers=1, reload=True)
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        n = self.signed(self.prepare(r, self.paper(r, last=1)))
        self.launch_job(j)
        self.train_out(first, r)
        self.train_event(last, "activate", -74)
        issue = self.report(last, -73, -65, "miss")
        relief = self.train(self.b, self.c, start=-61, reference="Rebook")
        self.onward(issue, relief, 400)
        self.train_in(first, r, at=-70)
        self.party(self.lead)
        self.reassign(issue, self.onward(issue), at=-66)
        self.party()
        self.signed(self.prepare(r, self.paper(r, first=2, prior=n["id"]), ref="WB2"), at=-65)
        self.train_event(relief, "activate", -61)
        self.train_event(relief, "couple", -60.9)
        self.authority(relief, r, -60.8, "reload", seq=2)
        self.authority(relief, r, -60.7, "reissue", seq=2)
        self.board_hop(relief, r, -60.5, seq=2)
        self.train_event(relief, "depart", -60)
        self.train_in(relief, r, -56, seq=2)
        self.assertEqual(self.extra(r)["state"], "arrived")

    def test_historic_delay_reorders_recovery_under_tight_deadline(self):
        j, r, t, w, n = self.ready_train()
        self.train_event(t, "activate", -82)
        issue = self.report(t, -81, -80, "miss")
        for i in range(5):
            for service, minutes in (("AX", 500), ("BX", 6)):
                old = self.train(start=-500 - 24 * i, reference=f"{service}{i}", service=service)
                call = RailCall.objects.get(train_id=old["id"], seq=2)
                call.inbound = call.start + timedelta(minutes=minutes)
                call.save()
                RailTrain.objects.filter(pk=old["id"]).update(state="finished")
        self.train(reference="A", service="AX", start=32)
        self.train(reference="B", service="BX", start=33)
        self.party(self.lead)
        result = self.onward(issue)
        self.reassign(issue, result)
        plan = self.extra(issue)["plan"]
        self.assertEqual(plan["service"], "BX")
        self.assertEqual(plan["projection"][0]["p80"], 6)

    def test_border_entry_precedes_separation_and_hold_prevents_an_early_restart(self):
        t = self.train(self.a, self.d, self.b, start=-82)
        w = self.wagon()
        self.place(t, self.slot(w, last=3))
        j = self.job()
        r = self.booking(j, ready=self.at(-110))
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        self.signed(self.prepare(r, self.paper(r)))
        self.launch_job(j)
        self.train_event(t, "activate", -82)
        self.train_event(t, "couple", -81.9)
        self.board_hop(t, r, -81.8)
        self.authority(t, r, -81.7, "exit")
        self.train_event(t, "depart", -81)
        self.train_event(t, "arrive", -77)
        self.report(t, -76.95, -76, "split", 400)
        self.authority(t, r, -76.9, "entry")
        hold = self.report(t, -76.7, -76.5)
        self.train_event(t, "depart", -76.6, 400)
        issue = self.report(t, -76.5, -76, "split")
        new = self.train(self.d, self.b, start=-69, reference="New")
        self.onward(issue, new, 400)
        self.party(self.lead)
        self.act(hold, "clear", self.trace(-75.5))
        self.reassign(issue, self.onward(issue, new))
        self.train_event(new, "activate", -69)
        self.train_event(new, "couple", -68.9)
        self.train_event(new, "depart", -68, 400)
        self.authority(new, r, -68.5, "exit")
        self.train_event(new, "depart", -68)
