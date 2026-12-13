# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Role

from .boards import BoardCase

EVIDENCE = dict(evidence="Verified dispatch office record")
SUPPORT = [
    "box",
    "full",
    "part",
    "train",
    "empty",
    "road",
    "water",
    "transfer",
    "border",
    "interchange",
]


def station_data(operator, code, place, gauges=(1435,), services=SUPPORT, **kw):
    return dict(
        dict(
            network="EX",
            code=code,
            name=code + " freight terminal",
            operator=operator["id"],
            place=place,
            zone="Europe/Berlin",
            address=code + " rail address",
            transfer=30,
            services=[dict(service=x) for x in services],
            gauges=[dict(gauge=n) for n in gauges],
            **EVIDENCE,
        ),
        **kw,
    )


class RailCase(BoardCase):
    extensions = ("rail",)

    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(microsecond=0)
        self.today = timezone.localdate()
        self.lead = self.member(Role.MANAGER)
        self.carrier = self.create("customers", dict(name="Railway A"))
        self.vendor = self.create("customers", dict(name="Wagon leasing"))
        self.client_org = self.create("customers", dict(name="Arcadia goods"))
        self.proof = EVIDENCE
        self.accept = dict(decision="accept", **EVIDENCE)

    def at(self, hours=0):
        return (self.now + timedelta(hours=hours)).isoformat()

    def date(self, days=0):
        return str(self.today + timedelta(days=days))

    def trace(self, n=0, ref="MOVE", **kw):
        return dict(
            dict(at=self.at(n), reference=ref, counterparty="Carrier operations", **EVIDENCE), **kw
        )

    def party(self, user=None, ws=None):
        self.use(user or self.owner, ws or self.workspace)

    def review(self, r, code=200, verb="review", **kwargs):
        self.party(self.lead)
        res = self.act(r, verb, dict(self.accept, **kwargs), code)
        self.party()
        return res

    def station(self, key="BER", place="DEBER", **kw):
        r = self.add("rail-stations", station_data(self.carrier, key, place, **kw))
        self.review(r)
        return r

    def line(self):
        self.a = self.station()
        self.b = self.station("HAM", "DEHAM", gauges=(1435, 1520))
        self.c = self.station("BRV", "DEBRV")
        self.d = self.station("POZ", "PLPOZ", gauges=(1520, 1435))

    def card(self, serial="EX1", status=201, **kw):
        return self.add(
            "rail-wagons",
            dict(
                dict(
                    scheme="local",
                    serial=serial,
                    authority="EX",
                    owner=self.vendor["id"],
                    tenure="lease",
                    kind="van",
                    model="TEST",
                    tare=15000,
                    payload=40000,
                    length=18,
                    volume=85,
                    gauge=1435,
                    start=self.date(-150),
                    end=self.date(60),
                    inspection=self.date(40),
                    reference="C1",
                    **EVIDENCE,
                ),
                **kw,
            ),
            status,
        )

    def wagon(self, serial="EX1", site=None, received=-180, **kw):
        r = self.card(serial, **kw)
        self.review(r)
        self.act(r, "receive", self.trace(received, "ENTER", station=(site or self.a)["id"]))
        return r

    def train_data(
        self,
        *path,
        reference="R1",
        service="EX10",
        start=6,
        step=5,
        gauge=1435,
        gross=400000,
        length=220,
        positions=12,
        **kw,
    ):
        stops = []
        path = path or (self.a, self.b)
        for i, s in enumerate(path):
            n = start + i * step
            row = dict(station=s["id"], start=self.at(n), end=self.at(n + 1), drop=bool(i))
            if i < len(path) - 1:
                row.update(
                    km=100, gross=gross, length=length, positions=positions, cutoff=self.at(n - 1)
                )
            stops.append(row)
        return dict(
            dict(
                calls=stops,
                reference=reference,
                service=service,
                carrier=self.carrier["id"],
                gauge=gauge,
                **self.proof,
            ),
            **kw,
        )

    def train(self, *path, **kwargs):
        r = self.add("rail-trains", self.train_data(*path, **kwargs))
        self.review(r)
        return r

    def slot(self, w, position=1, first=1, last=2, reserve=0):
        return dict(wagon=w["id"], position=position, first=first, last=last, reserve=reserve)

    def place(self, r, *rows, code=200):
        return self.act(r, "assign", dict(rows=list(rows), **self.proof), code)

    def ask(self, r, *requests, goal="fit", code=200):
        return self.act(
            r,
            "recommend",
            dict(requests=[dict(dict(position=1), **v) for v in requests], goal=goal),
            code,
        )

    def idea(self, r, *requests, goal="fit"):
        return self.ask(r, *requests, goal=goal)["preview"]["options"][0]["values"] | self.proof

    def job(
        self, tag="J1", mode="rail", origin="DEBER", destination="DEHAM", direction="domestic", **kw
    ):
        lane = dict(mode=mode, origin=origin, destination=destination, direction=direction)
        master = self.create(
            "consols",
            dict(
                lane,
                carrier="Railway A",
                vessel="Freight",
                voyage=tag,
                mbl="MB-" + tag,
                etd=self.date(-5),
                eta=self.date(8),
            ),
        )
        return self.create(
            "shipments",
            dict(
                dict(
                    lane,
                    consol=master["id"],
                    customer=self.client_org["id"],
                    equipment="WAGON",
                    quantity=1,
                    hbl="HB-" + tag,
                    shipper="Shipper",
                    consignee="Buyer",
                    booking="BOOK-" + tag,
                    goods="Coils",
                    weight=24000,
                    packages=12,
                    volume=12,
                ),
                **kw,
            ),
        )

    def leg(self, job, n, mode, start, end, dep, arr):
        return self.create(
            "legs",
            dict(
                shipment=job["id"],
                sequence=n,
                mode=mode,
                origin=start,
                destination=end,
                carrier="Provider",
                service="L" + str(n),
                depart_at=self.at(dep),
                arrive_at=self.at(arr),
            ),
        )

    def step_job(self, job, stage, code=200, day=-5):
        path = f"shipments/{job['id']}"
        return self.call(
            "post",
            path + "/advance",
            dict(stage=stage, occurred_on=self.date(day), **self.proof),
            code,
            self.call("get", path)["version"],
        )

    def booking(self, job, ref="RO1", code=201, **kw):
        return self.add(
            "rail-orders",
            dict(
                dict(
                    shipment=job["id"],
                    operator=self.carrier["id"],
                    reference=ref,
                    service="full",
                    origin=self.a["id"],
                    destination=self.b["id"],
                    ready=self.at(1),
                    deadline=self.at(22),
                    **self.proof,
                ),
                **kw,
            ),
            code,
        )

    def portion(self, pieces=12, kg=24000, cube=12, source=None):
        return dict(
            cargo=source["id"] if source else None,
            packing="PK",
            packages=pieces,
            weight=kg,
            volume=cube,
        )

    def lot(self, r, mark="LOT", items=None, code=200, **kw):
        return self.act(
            r,
            "lot",
            dict(dict(mark=mark, items=items or [self.portion()], **self.proof), **kw),
            code,
        )

    def booked(self, r, number="K1", at=-160, ref="REQ"):
        self.act(r, "submit", self.trace(at - 1, ref))
        self.act(r, "reply", self.trace(at, number, decision="confirm"))
        return r

    def routes(self, r, trains=(), **kw):
        return self.act(r, "routes", dict(trains=[dict(train=run["id"]) for run in trains], **kw))[
            "preview"
        ]

    def path(self, r, trains=(), **kw):
        result = self.routes(r, trains, **kw)
        self.assertTrue(result["options"], result)
        return result["options"][0]["values"] | self.proof

    def allocate(self, r, trains=(), **kw):
        return self.act(r, "allocate", self.path(r, trains, **kw))

    def planned(self, tag="J1", start=6, step=5, **kw):
        r = self.train(start=start, step=step, reference="RUN" + tag)
        w = self.wagon("W" + tag)
        self.place(r, self.slot(w))
        job = self.job(tag)
        booking = self.booking(job, tag, ready=self.at(-130), deadline=self.at(40), **kw)
        self.lot(booking)
        self.booked(booking, tag + "K")
        self.allocate(booking, [r])
        return job, booking, r, w

    def paper(self, r, profile="local", **kw):
        return self.act(r, "papers", dict(profile=profile, **kw))["preview"]["options"][0]["values"]

    def prepare(self, r, data, profile="local", ref="WB", status=200, **kw):
        body = dict(
            reference=ref,
            medium="electronic",
            place="Test office",
            issued=self.date(-6),
            takeover=self.date(-5),
            consignor_address="One Road",
            consignee_address="Two Road",
            carrier_address="Railway House",
            terms="Per contract 28",
            payment="Consignor under contract 28",
            scope_authority="Authority verified",
            attachments_statement="List per receipt",
            **self.proof,
        )
        if profile in ("cim", "joint"):
            body.update(clause="Approved wording, clause 4")
        if profile in ("smgs", "joint"):
            body.update(
                border="Frontier stations confirmed",
                weight_method="Weight record",
                provider="Carrier",
                language="Carrier language",
                contracted=self.date(-6),
            )
        if profile == "joint":
            body.update(transition="to_smgs", participants="Contract parties")
        if profile == "cn":
            body.update(
                agent="Agent",
                agent_contact="Desk 1",
                consignor_contact="Desk 2",
                consignee_contact="Desk 3",
            )
        if profile == "na":
            body.update(routing="Carrier routing agreed")
        body.update(data)
        for v in body.get("codes", []):
            v["code"] = "0123456"
        return self.act(r, "prepare-" + profile, body | kw, status)

    def signed(self, n, at=-110, status=200, ref="CERT"):
        self.review(n)
        self.act(
            n,
            "accept",
            self.trace(at, ref, signature="Receipt verification", original="Custodian vault"),
            status,
        )
        return n

    def ready_train(self, tag="J1", start=-82):
        j, r, t, w = self.planned(tag, start)
        n = self.signed(self.prepare(r, self.paper(r), ref="WB" + tag))
        self.launch_job(j)
        return j, r, t, w, n

    def launch_job(self, j):
        self.step_job(j, "booked")
        if j["direction"] != "import":
            self.step_job(j, "loaded")
            if j["direction"] != "domestic":
                self.step_job(j, "cleared")
        self.step_job(j, "departed")

    def hop(self, r, seq=1):
        from ops.rail.models import RailHop

        return RailHop.objects.get(
            plan__order_id=r["id"], seq=seq, plan__state__in=("active", "moving", "done")
        )

    def train_event(self, t, key, n, code=200, wagons=1, **kw):
        attrs = {"wagons": wagons} if key in ("couple", "depart", "arrive", "detach") else {}
        return self.act(t, key, self.trace(n, key + str(n), **(attrs | kw)), code)

    def board_hop(self, t, r, n, seq=1, key="load", code=200, **kw):
        return self.train_event(
            t, key, n, code, **dict(dict(hop=self.hop(r, seq).pk, packages=12, weight=24000), **kw)
        )

    def train_out(self, t, r, start=-82, seq=1):
        self.train_event(t, "activate", start)
        self.train_event(t, "couple", start + 0.25)
        self.board_hop(t, r, start + 0.5, seq)
        self.train_event(t, "depart", start + 1)

    def train_in(self, t, r, at=-77, seq=1):
        self.train_event(t, "arrive", at)
        self.board_hop(t, r, at + 0.25, seq, key="unload")
        self.train_event(t, "detach", at + 0.5)
        self.train_event(t, "finish", at + 1)

    def authority(self, t, r, n, kind, seq=1, code=200, **kw):
        key = "crossing" if kind in ("entry", "exit") else "transfer"
        return self.train_event(
            t, key, n, code, kind=kind, hop=self.hop(r, seq).pk, point="Carrier check", **kw
        )
