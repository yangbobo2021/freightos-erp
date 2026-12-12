# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from .boards import BoardCase


class SeaCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.now = timezone.now().replace(microsecond=0)
        self.owner_org = self.create("customers", {"name": "Bell Trading"})
        self.other = self.create("customers", {"name": "Meridian Forwarding"})
        self.seq = 0
        self.lane = {"origin": "CNSHA", "destination": "DEHAM", "direction": "export"}
        self.service = self.sailing()

    def date(self, n=0):
        return str(self.day + timedelta(days=n))

    def when(self, n=0):
        return (self.now + timedelta(hours=n)).isoformat()

    def serial(self):
        self.seq += 1
        return f"{self.seq:03d}"

    def sailing(self, **kw):
        return self.create(
            "consols",
            {
                **self.lane,
                "carrier": "Test Line",
                "voyage": "Q27",
                "vessel": "VJ",
                "mbl": "MBL-" + self.serial(),
                "etd": self.date(1),
                "eta": self.date(13),
                "cutoff": self.date(),
                **kw,
            },
        )

    def params(self, **kw):
        return dict(
            {
                "consol": self.service["id"],
                "service_ref": "Request-" + self.serial(),
                "shipper": "Forwarding CN",
                "consignee": "Forwarding DE",
                "max_weight": 1000,
                "max_volume": 20,
                "equipment": "20GP",
                "service": "lcl",
                "terms": "Customer request",
            },
            **kw,
        )

    def booking(self, **kw):
        return self.add("ocean-bookings", self.params(**kw))

    def job(self, n=5, **kw):
        return self.create(
            "shipments",
            {
                **self.lane,
                "goods": "Lamps",
                "volume": n,
                "weight": n * 50,
                "packages": n,
                "ready_on": self.date(-2),
                "hbl": "H-" + self.serial(),
                "quantity": 1,
                "equipment": "LCL",
                "customer": self.owner_org["id"],
                "shipper": "Factory",
                "consignee": "Consignee",
                **kw,
            },
        )

    def refresh(self, j):
        return self.call("get", f"shipments/{j['id']}")

    def patch(self, j, code=200, **kw):
        return self.call("patch", f"shipments/{j['id']}", kw, code, self.refresh(j)["version"])

    def attach(self, r, *jobs, code=200, **kw):
        return self.act(
            r,
            "attach",
            dict(
                {"items": [{"shipment": j["id"]} for j in jobs], "evidence": "Space allocated"},
                **kw,
            ),
            code,
        )

    def response(self, r, reply="accept", code=200, **kw):
        return self.act(
            r,
            "reply",
            dict(
                {
                    "reply": reply,
                    "at": self.when(-24),
                    "reference": "BKG-" + self.serial(),
                    "evidence": "Line response",
                },
                **kw,
            ),
            code,
        )

    def request(self, r, code=200, **kw):
        return self.act(
            r, "request", dict({"at": self.when(-26), "evidence": "Transmitted"}, **kw), code
        )

    def advance(self, j, stage, code=200, **kw):
        return self.call(
            "post",
            f"shipments/{j['id']}/advance",
            dict({"evidence": "Event " + stage, "occurred_on": self.date(), "stage": stage}, **kw),
            code,
            self.refresh(j)["version"],
        )

    def confirmed(self, *jobs, **kw):
        r = self.booking(**kw)
        self.attach(r, *jobs)
        self.request(r)
        self.response(r)
        for j in jobs:
            self.advance(j, "booked")
        return r
