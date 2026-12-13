# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from .boards import BoardCase


class SupplyCase(BoardCase):
    extensions = ("supply",)

    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.clock = timezone.now().replace(microsecond=0)
        self.client_org = self.create("customers", {"name": "Seagull Ltd"})
        self.vendor = self.create("customers", {"name": "Supply Ltd"})
        self.product = self.item("LAMP-1")
        self.template = dict(
            buyer=self.client_org["id"],
            seller=self.vendor["id"],
            kind="purchase",
            channel="Factory",
            incoterm="FCA",
            currency="USD",
            origin="CNSHA",
            destination="DEHAM",
            placed=self.date(-5),
            ready=self.date(),
            due=self.date(30),
            evidence="Contract 345",
        )
        self.planning = dict(
            mode="ocean",
            equipment="LCL",
            direction="export",
            units=1,
            max_weight=160,
            max_volume="4",
            planned=self.date(2),
        )
        self.seq = 0

    def date(self, n=0):
        return str(self.day + timedelta(days=n))

    def when(self, n=0):
        return (self.clock + timedelta(hours=n)).isoformat()

    def item(self, sku, **kw):
        return self.add(
            "products",
            {
                "sku": sku,
                "owner": self.client_org["id"],
                "name": "Test lamp " + sku,
                "country": "CN",
                "weight": 2,
                "volume": "0.05",
                "multiple": 10,
                **kw,
            },
        )

    def lines(self, n, product=None):
        return [dict(product=(product or self.product)["id"], quantity=n, line="L1", price="18.75")]

    def order(self, n=100, **kw):
        self.seq += 1
        return self.add(
            "orders",
            {**self.template, "reference": f"Order-{self.seq}", "items": self.lines(n), **kw},
        )

    def confirm(self, r):
        for party in ("buyer", "seller"):
            self.answer(r, party)

    def answer(self, r, party, reply="accepted", code=200, **kw):
        return self.act(
            r,
            "respond",
            {"party": party, "decision": reply, "evidence": "Reference " + party, **kw},
            code,
        )

    def progress(self, r, phase="produced", n=100, code=200, **kw):
        self.seq += 1
        return self.act(
            r,
            "production",
            {
                "line": self.extra(r)["lines"][0]["id"],
                "phase": phase,
                "quantity": n,
                "at": self.when(-1),
                "reference": "Production " + str(self.seq),
                **kw,
            },
            code,
        )

    def ready(self, n=100, **kw):
        r = self.order(n, **kw)
        self.confirm(r)
        for phase in ("produced", "ready", "handed"):
            self.progress(r, phase, n)
        return r

    def suggest(self, r, **kw):
        preview = self.act(r, "plan", {**self.planning, **kw})["preview"]
        return preview["options"][0]["values"]

    def allocate(self, r, **kw):
        return self.act(r, "dispatch", {**self.suggest(r, **kw), "evidence": "Approved batch"})

    def line(self, r):
        return self.extra(r)["lines"][0]
