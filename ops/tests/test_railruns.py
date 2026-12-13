# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from ops.models import Role, Task
from ops.rail.models import RailTrain, TrainWagon

from .rail import RailCase


class RailRunTests(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def test_timetable_station_scope_repeat_visits_utc_and_review(self):
        path = (self.a, self.b, self.a)

        def add(data, code=400):
            return self.add("rail-trains", data, code)

        add(self.train_data(self.a))
        add(self.train_data(*path, gauge=1520))
        for i, row in [
            (0, dict(drop=True)),
            (1, dict(start=self.at(6.7))),
            (2, dict(km=1)),
            (1, dict(cutoff=self.at(15))),
            (0, dict(length="")),
            (2, dict(start="2030-07-20 12:00")),
        ]:
            data = self.train_data(*path)
            data["calls"][i].update(row)
            add(data)
        r = add(self.train_data(*path), 201)
        self.act(r, "review", self.accept, 400)
        self.act(self.a, "withdraw", self.proof, 400)
        self.review(r)
        self.assertEqual(self.extra(r)["state"], "open")
        add(self.train_data(*path), 409)
        self.assertEqual(
            self.call("get", "work/rail-trains", dict(station=self.a["id"]))["count"], 1
        )
        self.party(self.member(Role.OPS))
        self.act(r, "assign", {}, 403)
        self.party(ws=self.remote)
        self.call("get", r["link"][1:], status=404)

    def test_segments_reuse_positions_only_after_detach_and_limit_decimal_weight(self):
        r = self.train(self.a, self.b, self.c, positions=2, gross="59000.001", length="36")
        w1, w2, w3, w4 = (
            self.wagon(),
            self.wagon("EX2", self.b),
            self.wagon("EX3"),
            self.wagon("EX4", length="18.001"),
        )
        self.place(r, self.slot(w1, reserve=29000), self.slot(w2, first=2, last=3))
        for x in [
            self.slot(w1, 2),
            self.slot(w3, 1),
            self.slot(w4, 2),
            self.slot(w3, 2, reserve=".002"),
            self.slot(w3, 2, first=2, last=3),
            self.slot(w3, 2, last=4),
            self.slot(w3, 2, last=1),
        ]:
            self.place(r, x, code=400)
        self.place(r, self.slot(w3, 2, reserve=".001", last=3))
        self.assertEqual(
            self.extra(r)["available"],
            [
                dict(positions=0, gross="0", length="0"),
                dict(positions=0, gross="29000", length="0"),
            ],
        )
        self.assertEqual(TrainWagon.objects.count(), 3)
        first = self.extra(r)["slots"][0]["id"]
        self.act(r, "remove", dict(rows=[dict(slot=first)], **self.proof))
        self.assertEqual(self.extra(r)["available"][0]["gross"], "44000")
        self.act(r, "remove", dict(rows=[dict(slot=first)], **self.proof), 400)
        self.place(r, self.slot(w1))

    def test_solver_saves_unique_qualified_wagon_for_restricted_slot_and_rechecks(self):
        r = self.train(positions=2, gross=91000)
        large = self.wagon("L", payload=45000, shared=True)
        small = self.wagon("S", payload=30000)
        self.wagon("T", payload=25000, tare=26000)
        self.wagon("X", payload=20000, site=self.c)
        requests = [dict(reserve=20000), dict(position=2, reserve=40000, shared=True)]
        proposal = self.idea(r, *requests)
        self.assertFalse(TrainWagon.objects.exists())
        self.act(r, "accept", dict(proposal, snapshot=proposal["snapshot"] + "Z"), 400)
        self.party(self.lead)
        self.act(r, "accept", proposal, 400)
        self.party()
        self.act(large, "hold", self.trace(-2))
        self.act(r, "accept", proposal, 400)
        self.party(self.lead)
        self.act(large, "resume", self.trace(-1))
        self.party()
        self.act(r, "accept", proposal, 400)
        proposal = self.idea(r, *requests)
        self.act(r, "accept", proposal)
        self.assertEqual([x["wagon"] for x in self.extra(r)["slots"]], [small["id"], large["id"]])
        self.assertEqual(self.extra(r)["available"][0]["gross"], "1000")
        self.act(r, "accept", proposal, 400)

    def test_solver_explains_constraints_layouts_and_goal(self):
        r = self.train()
        self.wagon("L", kind="well", patterns=[dict(pattern="20GP+20GP")])
        self.ask(r, dict(kind="well", pattern="20GP"), code=400)
        self.ask(r, dict(kind="well", pattern="20GP+20GP", quantity=2), code=400)
        for v in [dict(quantity=2), dict(volume=99), dict(reserve=42000), dict(kind="auto")]:
            self.ask(r, v, code=400)
        short = self.wagon("S", length=11, payload=50000)
        self.wagon("U", length=18, payload=40000, tare=12000)
        with patch("ops.rail.marshalling.optimize", return_value=(None, "timeout")):
            self.ask(r, dict(), code=400)
        proposal = self.idea(
            r, dict(), dict(position=2, kind="well", pattern="20GP+20GP"), goal="compact"
        )
        self.act(r, "accept", proposal)
        self.assertEqual(self.extra(r)["slots"][0]["wagon"], short["id"])

    def test_changes_preserve_handoffs_reservations_and_remember_previous_timetable(self):
        w = self.wagon()
        a = self.train()
        b = self.train(self.b, self.c, start=12.5, reference="R2")
        self.place(a, self.slot(w))
        e = self.train(self.b, self.c, start=12.49, reference="R3")
        self.place(e, self.slot(w), code=400)
        self.place(b, self.slot(w))
        d = dict(reference="shift", first=1, minutes=1, **self.proof)
        self.act(a, "change", d, 400)
        self.act(b, "change", dict(d, minutes=10))
        self.act(a, "change", dict(d, minutes=10))
        self.act(a, "change", dict(d, minutes=-1), 409)
        self.act(a, "change", dict(d, minutes=-600, first=2, reference="second"), 400)
        self.act(b, "change", dict(d, minutes=43200, reference="other"))
        self.act(b, "change", dict(d, minutes=43200, reference="late"), 400)
        train = RailTrain.objects.get(pk=a["id"])
        self.assertEqual(train.changes.get().original[0]["end"], self.at(7))
        self.act(a, "cancel", dict(reference="stop", **self.proof), 400)
        self.act(w, "release", self.trace(), 400)
        self.act(w, "hold", self.trace(-1))
        self.assertEqual(Task.objects.filter(source="rail-hold", completed_at=None).count(), 2)
        self.act(b, "cancel", dict(reference="stop", **self.proof))
        self.act(a, "cancel", dict(reference="stop", **self.proof))
        self.assertFalse(Task.objects.filter(source="rail-hold", completed_at=None).exists())
        self.act(w, "release", self.trace())
