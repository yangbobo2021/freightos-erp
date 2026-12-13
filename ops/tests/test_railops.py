# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Leg, Role, Task
from ops.rail.models import RailAuthority, RailEvent, RailTrain, WagonEvent

from .rail import RailCase


class RailOperations(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def test_terminal_custody_load_acceptance_rollback_and_milestone_gates(self):
        j, r, t, w = self.planned(start=-82)
        self.step_job(j, "booked")
        self.step_job(j, "loaded")
        self.step_job(j, "departed", 400)
        self.train_event(t, "activate", -82)
        self.board_hop(t, r, -82, code=400)
        self.train_event(t, "couple", -81.8, wagons=2, code=400)
        self.train_event(t, "couple", -81.8)
        self.board_hop(t, r, -81.7, code=400)
        n = self.signed(self.prepare(r, self.paper(r)))
        self.board_hop(t, r, -81.6, code=400, packages=11)
        self.train_event(t, "depart", -81.5, 400)
        self.board_hop(t, r, -81.5)
        self.act(n, "revoke", self.trace(-81), 400)
        self.train_event(t, "depart", -81, 400)
        self.assertEqual(self.extra(w)["station"], self.a["id"])
        self.assertFalse(RailEvent.objects.filter(kind="depart").exists())
        self.step_job(j, "departed")
        self.train_event(t, "depart", -81)
        self.assertIsNone(self.extra(w)["station"])
        self.act(w, "receive", self.trace(-80, station=self.b["id"]), 400)
        self.act(w, "withdraw", self.proof, 400)
        self.train_event(t, "arrive", -82, 400)
        self.act(w, "hold", self.trace(-80))
        self.train_event(t, "arrive", -77)
        self.assertEqual(self.extra(w)["station"], self.b["id"])
        self.train_event(t, "detach", -76, 400)
        self.step_job(j, "arrived", 400, day=-1)
        self.board_hop(t, r, -76, key="unload")
        self.train_event(t, "finish", -75, 400)
        self.train_event(t, "detach", -75)
        self.train_event(t, "finish", -74)
        self.assertEqual(self.extra(t)["state"], "finished")
        self.assertEqual(self.extra(r)["state"], "arrived")
        self.step_job(j, "arrived", 400, day=-5)
        self.step_job(j, "arrived", day=-1)
        self.step_job(j, "delivered", 400, day=-1)
        self.assertTrue(Task.objects.filter(source="rail-pickup", completed_at=None).exists())
        self.assertEqual(
            list(WagonEvent.objects.order_by("pk").values_list("kind", flat=True)),
            ["receive", "couple", "departure", "hold", "arrival", "detach"],
        )

    def test_crossing_controls_actual_arrival_independent_of_import_permission(self):
        t = self.train(self.a, self.b, self.d, start=-82)
        w = self.wagon()
        self.place(t, self.slot(w, last=3))
        j = self.job(destination="PLPOZ", direction="export")
        r = self.booking(j, destination=self.d["id"], ready=self.at(-100))
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        self.signed(self.prepare(r, self.paper(r, "joint", boundary=self.b["id"]), "joint"))
        self.launch_job(j)
        self.train_out(t, r)
        self.train_event(t, "arrive", -76)
        self.authority(t, r, -75, "entry", code=400)
        self.party(self.member(Role.OPS))
        self.authority(t, r, -75, "exit", code=403)
        self.authority(t, r, -75, "transition")
        self.party()
        self.train_event(t, "depart", -74, 400)
        self.authority(t, r, -74, "exit")
        permit = RailAuthority.objects.get(kind="exit")
        self.act(t, "undo_authority", dict(authority=permit.pk, at=self.at(-73), **self.proof))
        self.train_event(t, "depart", -72, 400)
        self.authority(t, r, -72, "exit", effect="exempt")
        self.train_event(t, "depart", -71)
        self.train_event(t, "arrive", -68)
        self.assertEqual(self.extra(w)["station"], self.d["id"])
        self.assertEqual(self.hop(r).state, "arrived")
        self.board_hop(t, r, -67, key="unload", code=400)
        self.party(self.member(Role.CUSTOMS))
        self.authority(t, r, -65, "entry")
        self.party()
        self.board_hop(t, r, -66, key="unload", code=400)
        self.board_hop(t, r, -65, key="unload")
        self.train_event(t, "detach", -64)
        self.train_event(t, "finish", -63)
        self.assertFalse(Task.objects.filter(source="rail-clear", completed_at=None).exists())
        self.assertEqual(RailAuthority.objects.count(), 4)

    def test_carrier_interchange_transfer_and_new_document_are_separate(self):
        first = self.train(start=-82)
        last = self.train(self.b, self.c, reference="R2", start=-74, carrier=self.vendor["id"])
        self.place(first, self.slot(self.wagon()))
        self.place(last, self.slot(self.wagon("EX2", self.b)))
        j = self.job(destination="DEBRV")
        r = self.booking(j, destination=self.c["id"], transfers=1, reload=True, ready=self.at(-90))
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        n = self.signed(self.prepare(r, self.paper(r, last=1)))
        self.signed(self.prepare(r, self.paper(r, first=2, prior=n["id"]), ref="WB2"), at=-105)
        self.launch_job(j)
        self.train_out(first, r)
        self.train_event(last, "activate", -74)
        self.train_event(last, "couple", -73.8)
        self.authority(last, r, -73.7, "carrier", seq=2, code=400)
        self.train_in(first, r)
        self.authority(last, r, -73.7, "carrier", seq=2)
        self.authority(last, r, -73.6, "reload", seq=2)
        self.board_hop(last, r, -73.3, seq=2, code=400)
        self.authority(last, r, -73.2, "reissue", seq=2)
        self.board_hop(last, r, -73.1, seq=2)
        self.train_event(last, "depart", -73)
        self.train_in(last, r, -69, seq=2)
        self.assertEqual(self.extra(r)["state"], "arrived")
        self.assertEqual(RailTrain.objects.filter(state="finished").count(), 2)

    def test_previous_leg_and_rail_event_write_through_block_manual_duplicates(self):
        j = self.job(mode="multimodal", origin="DEBRV")
        prev = self.leg(j, 1, "road", "DEBRV", "DEBER", -96, -90)
        leg = self.leg(j, 2, "rail", "DEBER", "DEHAM", -81, -76)
        r = self.booking(j, sequence=2, ready=self.at(-88))
        self.lot(r)
        self.booked(r)
        t = self.train(start=-82)
        self.place(t, self.slot(self.wagon()))
        self.allocate(r)
        self.signed(self.prepare(r, self.paper(r)))
        self.launch_job(j)
        self.train_event(t, "activate", -82)
        self.train_event(t, "couple", -81.9)
        self.board_hop(t, r, -81.8, code=400)
        for i, (kind, n) in enumerate([("depart", -96), ("arrive", -90)]):
            self.call(
                "post",
                f"legs/{prev['id']}/event",
                dict(when=self.at(n), kind=kind, **self.proof),
                200,
                i + 1,
            )
        self.board_hop(t, r, -81.8)
        self.train_event(t, "depart", -81)
        row = Leg.objects.get(pk=leg["id"])
        self.assertEqual(row.departed_at.isoformat(), self.at(-81))
        self.call(
            "post",
            f"legs/{leg['id']}/event",
            dict(when=self.at(-77), kind="arrive", **self.proof),
            400,
            row.version,
        )
        self.train_in(t, r)
        row.refresh_from_db()
        self.assertEqual(row.arrived_at.isoformat(), self.at(-76.75))
        self.step_job(j, "arrived", day=-1)

    def test_actual_container_pair_requires_approved_combination_and_both_seal_receipts(self):
        t = self.train(start=-82)
        self.place(
            t, self.slot(self.wagon(kind="flat", patterns=[dict(pattern="20GP+20GP")], shared=True))
        )
        jobs = []
        for i in range(2):
            j = self.job(f"J{i}", equipment="20GP", weight=12000)
            box = self.create(
                "containers", dict(shipment=j["id"], code=f"ABCU123456{i}", seal=f"S{i}")
            )
            r = self.booking(j, "B" + str(i), ready=self.at(-100), service="box", pool="PX")
            self.lot(r, kind="flat", box=box["id"], tare=2000, items=[self.portion(12, 12000, 12)])
            self.booked(r, "CF" + str(i))
            self.allocate(r)
            self.signed(self.prepare(r, self.paper(r), ref=f"WB{i}"))
            self.launch_job(j)
            jobs.append((r, box))
            if i == 0:
                self.train_event(t, "activate", -82, 400)
        self.train_event(t, "activate", -82)
        self.train_event(t, "couple", -81.9)
        for order, box in jobs:
            self.board_hop(t, order, -81.5, code=400, weight=12000)
            self.board_hop(
                t, order, -81.5, weight=12000, seals=[dict(box=box["code"], seal=box["seal"])]
            )
        self.train_event(t, "depart", -81)
        self.train_event(t, "arrive", -77)
        for order, box in jobs:
            self.board_hop(
                t,
                order,
                -76.5,
                key="unload",
                weight=12000,
                seals=[dict(box=box["code"], seal=box["seal"])],
            )
