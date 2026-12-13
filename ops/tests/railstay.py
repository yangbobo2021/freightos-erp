# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.rail.models import WagonEvent

from .rail import RailCase


class StationCase(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def freight(self, tag="J1"):
        self.j, self.r, self.t, self.w, self.n = self.ready_train(tag)
        self.train_out(self.t, self.r)
        self.train_event(self.t, "arrive", -77)

    def unload(self, at=-76):
        self.board_hop(self.t, self.r, at, key="unload")
        self.train_event(self.t, "detach", at + 0.25)
        self.train_event(self.t, "finish", at + 0.5)

    def cars(self):
        self.t = self.train(start=-82)
        self.w = self.wagon(kind="flat", patterns=[dict(pattern="20GP+20GP")], shared=True)
        self.place(self.t, self.slot(self.w))
        self.boxes = []
        for i in range(2):
            kg = 10000 + i * 2000
            j = self.job(f"J{i}", equipment="20GP", weight=kg)
            box = self.create(
                "containers", dict(shipment=j["id"], code=f"ABCU123456{i}", seal=f"S{i}")
            )
            r = self.booking(j, "B" + str(i), ready=self.at(-100), service="box", pool="PX")
            self.lot(r, kind="flat", box=box["id"], tare=2000, items=[self.portion(12, kg, 12)])
            self.booked(r, "CF" + str(i))
            self.allocate(r)
            self.signed(self.prepare(r, self.paper(r), ref=f"WB{i}"))
            self.launch_job(j)
            self.boxes.append((j, r, box, kg))
        self.train_event(self.t, "activate", -82)
        self.train_event(self.t, "couple", -81.9)
        for job, order, box, kg in self.boxes:
            self.board_hop(
                self.t, order, -81.5, weight=kg, seals=[dict(box=box["code"], seal=box["seal"])]
            )
        self.train_event(self.t, "depart", -81)
        self.train_event(self.t, "arrive", -77)
        for job, order, box, kg in self.boxes:
            self.board_hop(
                self.t,
                order,
                -76,
                key="unload",
                weight=kg,
                seals=[dict(box=box["code"], seal=box["seal"])],
            )
        self.train_event(self.t, "detach", -75.8)
        self.train_event(self.t, "finish", -75.6)

    def event(self, kind="arrival", w=None):
        return WagonEvent.objects.filter(kind=kind, wagon_id=(w or self.w)["id"]).latest("pk")

    def stay(
        self, ref="P1", placed=-77, purpose="unload", status=201, kind="arrival", w=None, **kw
    ):
        d = dict(
            event=self.event(kind, w).pk,
            operator=self.carrier["id"],
            purpose=purpose,
            reference=ref,
            location="North yard",
            region="BE",
            eta=self.at(placed - 3),
            placed=self.at(placed),
            **self.proof,
        )
        return self.add("rail-stays", d | kw, status)

    def released(self, s, at=-24):
        self.act(s, "release", self.trace(at, "END" + s["number"]))
        self.review(s)
        return s

    def empty(self, serial="EX", hour=-120, **kw):
        self.w = self.wagon(serial, received=hour - 1)
        return self.stay("P" + serial, hour, "empty", kind="receive", **kw)
