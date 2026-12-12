# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from .sea import SeaCase


class BoxCase(SeaCase):
    def atday(self, n):
        return str(timezone.localdate(self.now + timedelta(hours=n)))

    def box(self, r, code="CSQU3054383", status=200, **kw):
        return self.act(
            r,
            "unit",
            dict(
                {
                    "code": code,
                    "tare": 2000,
                    "gross_limit": 30000,
                    "cube_limit": 32,
                    "at": self.when(-22),
                    "evidence": "EIR",
                },
                **kw,
            ),
            status,
        )

    def plan(self, box, split=True):
        return self.act(box, "plan", dict(split=split))["preview"]["options"]

    def fill(self, unit, choice=0, **kw):
        p = self.plan(unit)[choice]["values"]
        self.act(unit, "pack", dict(p, at=self.when(-21), evidence="CFS sheet", **kw))

    def seal(self, unit):
        self.act(unit, "seal", dict(at=self.when(-20), seal="SEAL-01", evidence="Packing report"))

    def weigh(self, unit, kg, status=200, **kw):
        return self.act(
            unit,
            "mass",
            dict(
                {
                    "method": "sum",
                    "kg": kg,
                    "measured": self.when(-19),
                    "signed_by": "Authorized person",
                    "provider": "Scale",
                    "authorization": "Certificate",
                    "evidence": "VGM report",
                },
                **kw,
            ),
            status,
        )

    def acknowledgments(self, unit, status=200, **kw):
        self.act(
            unit,
            "mass-receipts",
            dict(
                {
                    "carrier_ref": "Carrier",
                    "terminal_ref": "Terminal",
                    "carrier_at": self.when(-18),
                    "terminal_at": self.when(-18),
                },
                **kw,
            ),
            status,
        )

    def move(self, unit, stage, n, status=200, **kw):
        return self.act(
            unit,
            stage,
            dict({"at": self.when(n), "station": "Quay", "evidence": stage + " receipt"}, **kw),
            status,
        )

    def ready_unit(self, r, **kw):
        u = self.box(r, **kw)
        self.fill(u)
        self.seal(u)
        kg = int(self.extra(u)["total"]["weight"]) + 2000
        self.weigh(u, kg)
        self.acknowledgments(u)
        self.move(u, "gate", -16)
        return u

    def sailed(self, unit, jobs):
        for j in jobs:
            self.advance(j, "loaded")
            self.advance(j, "cleared")
        self.move(unit, "board", -13)
        for j in jobs:
            self.advance(j, "departed")

    def arrived(self, unit, jobs):
        self.move(unit, "land", 0)
        for j in jobs:
            self.advance(j, "arrived")
        self.move(unit, "out", 0)

    def tally(self, unit, **kw):
        items = self.extra(unit)["items"]
        return self.act(
            unit,
            "receive",
            dict(
                at=self.when(),
                items=[
                    dict(row=i, received=5, damaged=0, discharge="Dest tally") | kw for i in items
                ],
                evidence="CFS tally",
            ),
        )
