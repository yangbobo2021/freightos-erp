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
