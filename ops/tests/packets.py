# SPDX-FileCopyrightText: 2026 yangbobo2021
from .partner import PartnerCase


class TransferCase(PartnerCase):
    def setUp(self):
        super().setUp()
        self.activate()
        self.issuing_lead = self.member("manager", "issuing_lead")
        self.operator = self.member("ops")
        self.use(self.owner, self.remote)
        self.branch = self.create("customers", dict(name="Local buyer"))
        self.use(self.owner, self.workspace)
        self.client_org = self.create(
            "customers", dict(name="Private buyer", notes="Internal price 200")
        )
        kind, source = self.transfer_source()
        self.spec = {
            "link": self.link["id"],
            "kind": kind,
            "source": source,
            "fields": ["master", "parties", "references", "progress"],
        }

    def transfer_source(self):
        self.lane = {
            "mode": "ocean",
            "direction": "export",
            "origin": "CNSHA",
            "destination": "USLAX",
        }
        self.master = self.create(
            "consols",
            dict(
                self.lane,
                carrier="Relay Line",
                vessel="M/V Fleet",
                voyage="220E",
                mbl="MA-1987",
                etd="2027-02-10",
                eta="2027-03-04",
                notes="Internal master memo",
            ),
        )
        self.job = self.source_job("HO-101")
        return "shipment", self.job["id"]

    def source_job(self, hbl="HO-102", **kw):
        data = dict(
            self.lane,
            customer=self.client_org["id"],
            consol=self.master["id"],
            hbl=hbl,
            goods="Textiles",
            shipper="Supplier A",
            consignee="Distributor B",
            packages=20,
            weight="278.90",
            volume="5.13",
            equipment="40HQ",
            quantity=1,
            reference="PO-444",
            notes="Private margin 57%",
            booking="BK-2084",
        )
        return self.create("shipments", data | kw)

    def draft(self, **kw):
        return self.create("transfers", self.spec | kw)

    def act_on(self, x, action, status=200, **kw):
        return self.call(
            "post",
            "transfers/" + str(x["id"]) + "/" + action,
            self.proof | {"digest": x["digest"]} | kw,
            status,
            x["version"],
        )

    def publish(self, x):
        self.use(self.issuing_lead, self.workspace)
        result = self.act_on(x, "publish")
        self.use(self.owner, self.remote)
        return self.call("get", f"transfers/{result['id']}")


class ArrivalCase(TransferCase):
    def map_row(self, position=1, **kw):
        return dict(position=position, customer=self.branch["id"]) | kw

    def read(self, x, rows=None, status=200, **kw):
        return self.act_on(
            x, "preview", status, **(dict(direction="import", rows=rows or [self.map_row()]) | kw)
        )

    def receive(self, x, p, rows=None, status=200, **kw):
        return self.act_on(
            x,
            "receive",
            status,
            **(
                dict(snapshot=p["snapshot"], direction="import", rows=rows or [self.map_row()]) | kw
            ),
        )

    def existing(self, **kw):
        return self.create(
            "shipments",
            dict(
                self.lane,
                customer=self.branch["id"],
                direction="import",
                quantity=1,
                equipment="40HQ",
            )
            | kw,
        )
