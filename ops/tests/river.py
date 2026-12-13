# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Role

from .boards import BoardCase

PROOF = dict(evidence="Carrier certificate filed")
LIMITS = dict(payload="900000", volume="1000", teu="80", plugs=8)
CARGO = [dict(category=c) for c in ("general", "bulk")]


class RiverCase(BoardCase):
    extensions = ("river",)

    def setUp(self):
        super().setUp()
        self.lead = self.member(Role.MANAGER)
        self.carrier = self.create("customers", dict(name="River Lines"))
        self.operator = self.create("customers", dict(name="Dock Company"))
        self.shipper = self.create("customers", dict(name="Continental Goods"))
        self.now = timezone.now().replace(second=0, microsecond=0)
        self.today = timezone.localdate()
        self.proof = PROOF
        self.accept = dict(decision="accept", **PROOF)

    def at(self, h=0):
        return (self.now + timedelta(hours=h)).isoformat()

    def date(self, n=0):
        return str(self.today + timedelta(days=n))

    def party(self, user=None, ws=None):
        self.use(user or self.owner, ws or self.workspace)

    def receipt(self, h=0, ref="DOCK-1", **kw):
        return dict(dict(at=self.at(h), reference=ref, **PROOF), **kw)

    def review(self, r, code=200, **kw):
        self.party(self.lead)
        result = self.act(r, "review", dict(self.accept, **kw), code)
        self.party()
        return result

    def site(self, code="RDM", place="NLRTM", **kw):
        return dict(
            dict(
                network="Delta",
                code=code,
                name=code + " inland terminal",
                operator=self.operator["id"],
                place=place,
                zone="Europe/Amsterdam",
                address="Dock 12",
                transfer=60,
                refresh=120,
                services=[
                    dict(service=s)
                    for s in ("box", "dry", "transfer", "ocean", "rail", "road", "depot")
                ],
                categories=CARGO,
                **PROOF,
            ),
            **kw,
        )

    def boat(self, serial="02345678", kind="self", **kw):
        d = dict(
            scheme="eni",
            authority="NL",
            serial=serial,
            name="Aster " + serial,
            flag="NL",
            owner=self.carrier["id"],
            tenure="lease",
            kind=kind,
            start=self.date(-60),
            end=self.date(60),
            inspection=self.date(59),
            reference="REF-" + serial,
            **PROOF,
        )
        if kind not in ("push", "tow"):
            d.update(
                services=[dict(service="box"), dict(service="dry")], categories=CARGO, **LIMITS
            )
        return dict(d, **kw)

    def craft(self, *args, **kw):
        return self.review(self.add("river-fleet", self.boat(*args, **kw)))

    def formation(self, vessel, *barges, **kw):
        return dict(
            dict(
                name="Aster Group",
                operator=self.carrier["id"],
                lead=vessel["id"],
                barges=[dict(vessel=b["id"]) for b in barges],
                reference="CH-" + str(vessel["id"]),
                start=self.date(-45),
                end=self.date(45),
                **LIMITS,
                **PROOF,
            ),
            **kw,
        )

    def route(self):
        self.a = self.review(self.add("river-terminals", self.site()))
        self.b = self.review(
            self.add("river-terminals", self.site("ANT", "BEANR", zone="Europe/Brussels"))
        )
        self.c = self.review(
            self.add("river-terminals", self.site("DUI", "DEDUI", zone="Europe/Berlin"))
        )
        self.motor = self.craft("02000012", "push")
        self.barge = self.craft(kind="lighter")
        self.second = self.craft("02345679", "lighter")
        self.set = self.review(
            self.add(
                "river-sets",
                self.formation(
                    self.motor, self.barge, self.second, payload=1300000, teu=120, plugs=14
                ),
            )
        )

    def dock(self, site, lo=-96, hi=96, berth="Q1", **kw):
        return dict(
            dict(
                terminal=site["id"],
                berth=berth,
                start=self.at(lo),
                end=self.at(hi),
                setup=10,
                moves_hour=12,
                kg_hour=100000,
                reference="LEASE",
                **PROOF,
            ),
            **kw,
        )

    def window(self, *args, **kw):
        return self.review(self.add("river-windows", self.dock(*args, **kw)))

    def canal(self):
        self.route()
        self.wa, self.wb, self.wc = [self.window(t) for t in (self.a, self.b, self.c)]

    def intent(self, sites=None, voyage="VOY-1", h=-60, **kw):
        sites = sites or [self.a, self.b, self.c]
        return dict(
            dict(
                voyage=voyage,
                formation=self.set["id"],
                earliest=self.at(h),
                latest=self.at(h + 24),
                stops=[
                    dict(terminal=t["id"], sail=120 if i else 0, moves=10)
                    for i, t in enumerate(sites)
                ],
            ),
            **kw,
        )

    def propose(self, *args, **kw):
        return self.add("river-voyages", self.intent(*args, **kw), 200, "plan")["preview"]

    def reserve(self, *args, **kw):
        p = self.propose(*args, **kw)
        self.assertTrue(p["options"], p)
        return self.add("river-voyages", dict(p["options"][0]["values"], **PROOF))

    def answer(self, r, i, when=-68, **kw):
        x = self.extra(r)["calls"][i - 1]
        self.act(
            r,
            "reply",
            dict(
                self.receipt(
                    when,
                    f"REPLY-{i}",
                    seq=i,
                    visit=f"{r['id']}-V{i}",
                    response="accept",
                    start=x["start"],
                    end=x["end"],
                ),
                **kw,
            ),
        )

    def booked(self, *args, **kw):
        h = kw.get("h", -60)
        r = self.reserve(*args, **kw)
        self.act(r, "request", self.receipt(h - 10))
        for x in self.extra(r)["calls"]:
            self.answer(r, x["seq"], when=h - 8)
        self.assertEqual(self.extra(r)["state"], "booked")
        return r

    def job(
        self, tag="J1", mode="river", origin="NLRTM", destination="DEDUI", direction="export", **kw
    ):
        lane = dict(mode=mode, origin=origin, destination=destination, direction=direction)
        master = self.create(
            "consols",
            dict(
                lane,
                carrier="River Lines",
                vessel="Aster",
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
                    customer=self.shipper["id"],
                    equipment="BULK",
                    quantity=1,
                    hbl="HB-" + tag,
                    shipper="Delta",
                    consignee="Rhine",
                    booking="BOOK-" + tag,
                    goods="Pellets",
                    weight=24000,
                    packages=12,
                    volume=12,
                ),
                **kw,
            ),
        )

    def leg(self, j, seq, mode, origin, destination, h1, h2):
        return self.create(
            "legs",
            dict(
                shipment=j["id"],
                sequence=seq,
                mode=mode,
                origin=origin,
                destination=destination,
                carrier="Provider",
                service=f"Leg{seq}",
                depart_at=self.at(h1),
                arrive_at=self.at(h2),
            ),
        )

    def step_job(self, j, stage, code=200, day=-5):
        path = f"shipments/{j['id']}"
        return self.call(
            "post",
            path + "/advance",
            dict(stage=stage, occurred_on=self.date(day), **PROOF),
            code,
            self.call("get", path)["version"],
        )

    def terms(self, ref="IW1", **kw):
        return dict(
            dict(
                operator=self.carrier["id"],
                reference=ref,
                origin=self.a["id"],
                destination=self.c["id"],
                ready=self.at(-85),
                deadline=self.at(32),
                **PROOF,
            ),
            **kw,
        )

    def order(self, j, ref="IW1", code=201, **kw):
        return self.add(
            "river-orders", dict(dict(self.terms(ref), shipment=j["id"], service="dry"), **kw), code
        )

    def reposition(self, ref="E1", **kw):
        return self.add(
            "river-orders", dict(self.terms(ref, **kw), customer=self.shipper["id"]), 201, "empty"
        )

    def box(self, j, number="CSQU3054383", seal="SEA-95"):
        return self.create("containers", dict(shipment=j["id"], code=number, seal=seal))

    def unit(self, r, number="CSQU3054383", code=200, **kw):
        return self.act(
            r,
            "unit",
            dict(
                dict(
                    mark="M-" + number,
                    code=number,
                    equipment="40HQ",
                    tare=2500,
                    gross_limit=30000,
                    owner=self.operator["id"],
                    **PROOF,
                ),
                **kw,
            ),
            code,
        )

    def pack(self, r, mark="LOT"):
        return self.act(r, "remaining", dict(mark=mark))["preview"]["options"][0]["values"]

    def lot(self, r, box=None, code=200, mark="LOT", **kw):
        extra = (
            dict(box=box["id"], tare=2500, gross_limit=30000, owner=self.operator["id"])
            if box
            else {}
        )
        data = dict(mark=mark, items=[dict(packages=12, weight=24000, volume=12)], **extra, **PROOF)
        return self.act(r, "lot", dict(data, **kw), code)

    def contract(self, r, h=-110):
        self.act(r, "submit", self.receipt(h - 1, "S" + r["number"]))
        return self.act(r, "accept", self.receipt(h, "A" + r["number"]))

    def choices(self, r, **kw):
        return self.act(r, "routes", kw)["preview"]

    def allocate(self, r, **kw):
        p = self.choices(r, **kw)
        self.assertTrue(p["options"], p)
        return self.act(r, "assign", dict(p["options"][0]["values"], **PROOF))

    def dry_run(self, sites=None, h=-60, voyage="VOY-1", loose=50000, **kw):
        sites = sites or [self.a, self.b, self.c]
        stops = [
            dict(terminal=t["id"], moves=0, loose=loose, sail=120 if i else 0)
            for i, t in enumerate(sites)
        ]
        return self.booked(sites, h=h, voyage=voyage, stops=stops, **kw)

    def dry_order(self, tag="J1", origin="NLRTM", destination="DEDUI", **kw):
        job = self.job(tag, origin=origin, destination=destination)
        order = self.order(job, "ORDER-" + tag, **kw)
        self.lot(order)
        self.contract(order)
        return job, order

    def notices(self, r):
        from ops.river.models import RiverNotice

        return [
            dict(
                link=f"/work/river-notices/{x.pk}",
                id=x.pk,
                number=x.number,
                box=x.load.lot.code,
                visit=x.call.visit,
                seq=x.call.seq,
                side=x.side,
                version=x.version,
            )
            for x in RiverNotice.objects.filter(load__lot__order_id=r["id"], load__active=True)
            .select_related("load__lot", "call")
            .order_by("load__hop__seq", "pk")
        ]

    def nt(self, n, kind, at, ref, code=200, **kw):
        return self.act(
            n, kind, dict(self.receipt(at, ref, box=n["box"], visit=n["visit"]), **kw), code
        )

    def nominate(self, n, h=-72):
        self.nt(
            n,
            "nominate",
            h,
            "AUTH",
            carrier=self.carrier["number"],
            issuer="customer",
            until=self.at(40),
        )

    def status(self, n, h, tag="S", value="ready", **kw):
        self.nt(n, "query", h - 0.1, "Q" + tag)
        self.nt(n, "status", h, tag, correlates="Q" + tag, status=value, **kw)

    def admit(self, n, h=-60):
        self.nominate(n, h - 4)
        self.status(n, h - 0.3)
        self.nt(n, "send", h - 0.2, "MSG")
        self.nt(
            n,
            "accept",
            h - 0.1,
            "OK",
            correlates="MSG",
            valid_from=self.at(h - 1),
            until=self.at(h + 2),
        )

    def motion(self, run, seq, kind, h, order=None, code=200, mark=None, **kw):
        from ops.river.models import RiverLoad, RiverVoyage

        rv = RiverVoyage.objects.get(pk=run["id"])
        stop = rv.calls.get(seq=seq, revision=rv.revision)
        data = self.receipt(
            h, f"EV{seq}-{kind}", seq=seq, visit=stop.visit, counterparty="Quay operator"
        )
        if order:
            q = RiverLoad.objects.filter(hop__run=rv, active=True, lot__order_id=order["id"])
            x = q.get(lot__mark=mark) if mark else q.get()
            data.update(
                load=x.pk,
                serial=x.vessel.serial,
                box=x.lot.code,
                seal=x.lot.seal,
                packages=x.lot.packages,
                weight=str(x.lot.gross),
            )
        else:
            data.update(lead=rv.formation.lead.serial)
        return self.act(run, kind, dict(data, **kw), code)

    def shipped(self, j, day=-5):
        for stage in j.get("itinerary", ["draft", "booked", "loaded", "cleared", "departed"])[1:]:
            self.step_job(j, stage, day=day)
            if stage == "departed":
                break

    def signed(self, r, h=-10, ref="POD", code=200, **kw):
        from ops.river.models import RiverLot

        lines = [
            dict(lot=x.pk, seal=x.seal, weight=str(x.gross), packages=x.packages)
            for x in RiverLot.objects.filter(order_id=r["id"], reason="", receipt_line__isnull=True)
        ]
        body = self.receipt(
            h, ref, lines=lines, counterparty="Buyer", authority="Order 47", place="Destination"
        )
        return self.act(r, "signoff", dict(body, **kw), code)

    def shift(self, run, at, earliest, latest=24, ref="CHANGE"):
        d = dict(notified=self.at(at), earliest=self.at(earliest), latest=self.at(latest))
        options = self.act(run, "shift", d)["preview"]["options"]
        self.assertTrue(options)
        return self.act(
            run, "propose_shift", dict(options[0]["values"], reference=ref, **self.proof)
        )

    def approve_shift(self, r, at, code=200, **kw):
        visits = self.extra(r)["after"]
        replies = [
            dict(seq=x["seq"], visit=x["visit"], reference=f"REPLY-{i}")
            for i, x in enumerate(visits, 1)
        ]
        return self.review(r, code, **dict(dict(at=self.at(at), confirmations=replies), **kw))
