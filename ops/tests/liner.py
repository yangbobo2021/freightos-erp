# SPDX-FileCopyrightText: 2026 yangbobo2021
from .containers import BoxCase


class LinerCase(BoxCase):
    extensions = ("liner",)

    def rotation(self, delay=0):
        def call(port, arrival, zone):
            h = arrival + delay
            return dict(
                port=port,
                zone=zone,
                terminal="Outer quay",
                agent=self.other["id"],
                cutoff=self.when(h - 12),
                eta=self.when(h),
                etd=self.when(h + 10),
            )

        return [
            call("CNSHA", -192, "Asia/Shanghai"),
            call("SGSIN", -130, "Asia/Singapore"),
            call("DEHAM", -60, "Europe/Berlin"),
        ]

    def vessel(self, **kw):
        return dict(
            dict(
                principal=self.other["id"],
                line="Test Line",
                schedule="NE2",
                vessel="VJ",
                registry="REG001",
                voyage="Q27",
                calls=self.rotation(),
                teu=4,
                kg=20000,
                cube=400,
                plugs=2,
                area=40,
                overbook=50,
                evidence="Appointed",
            ),
            **kw,
        )

    def publish(self, v):
        return self.act(v, "publish", dict(evidence="Agent approved"))

    def liner(self, **kw):
        v = self.add("liner-voyages", self.vessel(**kw))
        return self.publish(v)

    def space(self, v, start=1, end=3, status=200, **kw):
        points = self.extra(v)["calls"]
        data = dict(
            source=self.serial(),
            principal=self.other["id"],
            customer=self.owner_org["id"],
            origin=points[start - 1],
            destination=points[end - 1],
            ready=self.when(-230),
            kind="box",
            equipment="20GP",
            quantity=1,
            goods="Fixtures",
            kg=2000,
            cube=9,
            teu=1,
            evidence="Order",
        )
        return self.act(v, "request", dict(data, **kw), status)

    def firm(self, req, status=200, **kw):
        return self.act(
            req,
            "confirm",
            dict(dict(reference="B" + self.serial(), evidence="Line authority"), **kw),
            status,
        )

    def cancel_lot(self, r, status=200):
        self.act(r, "release", dict(action="void", evidence="Released"), status)

    def plan_slots(self, v, method):
        res = self.act(v, "recommend", dict(method=method))["preview"]
        selected = res["options"][0]["values"]
        for row in selected["items"]:
            row["reference"] = "A" + self.serial()
        return dict(selected, evidence="Allocation confirmed")

    def amend(self, v, n, rows=None):
        self.act(v, "amend", dict(calls=rows or self.rotation(n), evidence="Update"))
