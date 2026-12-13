# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Role

from .boards import BoardCase

PROOF = dict(evidence="Carrier certificate filed")
LIMITS = dict(payload="900000", volume="1000", teu="80", plugs=8)
CARGO = [dict(category=c) for c in ("general", "bulk")]


class RiverCase(BoardCase):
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
