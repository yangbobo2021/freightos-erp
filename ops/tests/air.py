# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.air.guards import waybill_code

from .boards import BoardCase


class AirCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "Mirasol Air"})
        self.base = timezone.now().replace(microsecond=0)
        self.route = {
            "mode": "air",
            "origin": "CNPVG",
            "destination": "DEFRA",
            "direction": "export",
        }
        self.serial = 0

    def t(self, hours):
        return (self.base + timedelta(hours=hours)).isoformat()

    def master(self, mbl=None):
        self.serial += 1
        return self.create(
            "consols",
            dict(
                self.route,
                carrier="Pine Air",
                vessel="A330",
                voyage="PN20",
                mbl=waybill_code("911", self.serial) if mbl is None else mbl,
                etd=self.t(1)[:10],
                eta=self.t(23)[:10],
            ),
        )

    def job(self, c, name="A", **extra):
        data = dict(
            self.route,
            customer=self.customer["id"],
            consol=c["id"],
            equipment="LOOSE",
            quantity=1,
            goods="Books",
            weight="120",
            volume="1.2",
            packages=12,
            shipper="Sail",
            consignee="Luce",
            direct=not name,
            hbl=f"PF{self.serial}{name}" if name else "",
        )
        return self.create("shipments", {**data, **extra})

    def open_data(self, c, n=1):
        return dict(
            consol=c["id"],
            origin_agent="PVG Office",
            destination_agent="FRA Hub",
            prealert="Alert of sending party",
            weight=120 * n,
            pieces=12 * n,
            volume=str(1.2 * n),
        )

    def setup_file(self, n=1, direct=False):
        self.master_row = c = self.master()
        self.jobs = [self.job(c, "" if direct else chr(65 + i)) for i in range(n)]
        self.file = self.add("air-files", self.open_data(c, n))
        self.allocations = [
            dict(h["remaining"], house=str(h["id"])) for h in self.extra(self.file)["houses"]
        ]
        return self.file

    def flight_data(self, code="PN001", start="PVG", end="FRA", at=12, eta=24, **extra):
        data = dict(
            code=code,
            carrier="Pine Air",
            aircraft="A330",
            origin=start,
            destination=end,
            reference="Carrier release",
            cutoff=self.t(at - 1),
            depart=self.t(at),
            arrive=self.t(eta),
            pieces=24,
            weight="240",
            volume="2.4",
        )
        return {**data, **extra}

    def flight(self, *args, **kwargs):
        return self.add("flights", self.flight_data(*args, **kwargs))

    def routing(self, **kw):
        return dict(
            {"allocations": self.allocations, "earliest": self.t(2), "latest": self.t(40)}, **kw
        )

    def book_data(self, flights, ref="REF 1", **kw):
        return dict(
            {
                "flights": [{"flight": flight["id"]} for flight in flights],
                "request_ref": ref,
                "allocations": self.allocations,
            },
            **kw,
        )

    def book(self, flights, ref="REF 1", **kw):
        return self.act(self.file, "request", self.book_data(flights, ref, **kw))

    def advance(self, stage, job=None, code=200, at=0):
        job = job or self.jobs[0]
        path = f"shipments/{job['id']}"
        return self.call(
            "post",
            path + "/advance",
            {
                "evidence": "EV 17",
                "occurred_on": str(timezone.localdate(self.base + timedelta(hours=at))),
                "stage": stage,
            },
            code,
            self.call("get", path)["version"],
        )
