# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.transit.coverage import COVER, FILES

from .customs import CustomsCase


def guarantee_input(now):
    return dict(
        reference="GRN-ONE",
        program="ncts",
        kind="general",
        issuer="Test Guarantor",
        authority="Test office",
        holder="Trader",
        holder_code="TRADER1",
        currency="GBP",
        limit="1000",
        countries=[dict(key=x) for x in ["GB", "FR", "BE"]],
        modes=[dict(key="road")],
        valid_from=str((now - timedelta(days=4)).date()),
        valid_until=str((now + timedelta(days=14)).date()),
        source="Authority letter",
        evidence="Verified original",
    )


def route_input(now):
    return dict(
        program="ncts",
        holder_code="TRADER1",
        mode="road",
        origin="GBLON",
        destination="FRPAR",
        stops=[dict(location="BEBRU", office="BE01")],
        start=(now - timedelta(hours=12)).isoformat(),
        arrival_due=(now + timedelta(hours=12)).isoformat(),
        currency="GBP",
        amount="700.10",
    )


def job_input(customer):
    return dict(
        customer=customer,
        origin="GBLON",
        destination="FRPAR",
        direction="transit",
        mode="road",
        shipper="North",
        consignee="Receiver",
        goods="Books",
        packages=10,
        weight="50",
        quantity=1,
        equipment="LTL",
        booking="B1",
        volume="2",
    )


def transit_input(now, g, jobs, ref="LRN1"):
    return dict(
        **route_input(now),
        guarantee=g["id"],
        reference=ref,
        phase="whole",
        procedure="T1",
        departure_office="GB01",
        destination_office="FR01",
        carrier="Transport",
        vehicle="R-1",
        seals="Seal 14",
        predecessor="D-1",
        loads=[dict(shipment=j["id"]) for j in jobs],
        basis="Verified duties at risk",
        evidence="Mandate",
    )


class TransitCase(CustomsCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(microsecond=0)
        self.index = 0

    def t(self, n):
        return (self.now + timedelta(hours=n)).isoformat()

    def guarantee(self, **kw):
        g = self.add(COVER, {**guarantee_input(self.now), **kw})
        self.review(g)
        return g

    def truck(self):
        self.index += 1
        suffix = str(self.index)
        master = self.create(
            "consols",
            dict(
                mode="road",
                direction="transit",
                origin="GBLON",
                destination="FRPAR",
                carrier="Transport",
                vessel="Truck",
                voyage="C" + suffix,
                mbl="M" + suffix,
                etd=self.date,
                eta=self.expiry,
            ),
        )
        j = self.job(**job_input(self.customer["id"]), hbl="HOUSE" + suffix, consol=master["id"])
        self.step(j, "booked", -24)
        return j

    def step(self, j, stage, hours=0, code=200):
        path = "shipments/" + str(j["id"])
        return self.call(
            "post",
            path + "/advance",
            dict(
                evidence="Physical",
                occurred_on=str(timezone.localdate(self.now + timedelta(hours=hours))),
                stage=stage,
            ),
            code,
            self.call("get", path)["version"],
        )

    def create_trip(self, **kw):
        self.g = self.guarantee()
        self.j = self.truck()
        self.r = self.add(FILES, {**transit_input(self.now, self.g, [self.j]), **kw})
        self.review(self.r)
        return self.r

    def act_at(self, k, t, peer=False, code=200, **kw):
        self.index += 1
        if peer:
            self.use(self.supervisor, self.workspace)
        d = dict(
            at=self.t(t),
            identifier="MSG" + str(self.index),
            evidence="External receipt " + str(self.index),
        )
        try:
            return self.act(self.r, k, {**d, **kw}, code)
        finally:
            self.use(self.owner, self.workspace)

    def tell(self, kind, t, office="GB01", reference="MRN-TEST", **kw):
        return self.act_at("event", t, kind=kind, reference=reference, office=office, **kw)

    def begin(self):
        self.tell("file", -18)
        self.tell("ack", -17)
        self.tell("accept", -16)
        self.tell("authorize", -15)
        self.act_at("verify", -14, peer=True)

    def transit(self):
        self.begin()
        self.tell("depart", -12)
        self.tell("cross", -10, "BE01")
        self.tell("arrive", -8, "FR01")
        self.tell("unload", -7, "FR01")

    def tally_data(self):
        return next(f for f in self.form(self.r, "tally")["fields"] if f["name"] == "items")[
            "default"
        ]
