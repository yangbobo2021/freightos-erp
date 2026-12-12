# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.warehouse.common import today
from ops.warehouse.models import Warehouse

from .cartons import CartonCase
from .warehouse import ago


class ShippingCase(CartonCase):
    def setUp(self):
        super().setUp()
        self.stagebin = self.bin("D1", "stage")
        self.vehicle = "VAN-3"
        self.pod = dict(
            day=str(today(Warehouse.objects.get(pk=self.site["id"]))), signer="Reader", **self.proof
        )
        self.truck = dict(vehicle=self.vehicle, handover="PTY", at=ago(4), **self.proof)

    def planned(self, n=4, **kwargs):
        self.box()
        self.rule()
        r = self.picked(n, **kwargs)
        return r, self.accept_plan(r)

    def fill_data(self, b, index=0):
        item = self.extra(b)["layout"]["parts"][index]
        return dict(
            item=item["id"],
            carton=b["number"],
            quantity=item["quantity"],
            at=ago(18),
            tote=item["tote"],
            scan=item["sku"],
            station="P1",
            **self.proof,
        )

    def seal_data(self, b):
        return dict(
            carton=b["number"],
            seal="SS" + str(b["id"]),
            actual=self.extra(b)["expected"],
            at=ago(16),
            **self.proof,
        )

    def stage_data(self, b):
        return dict(
            carton=b["number"],
            seal="SS" + str(b["id"]),
            stage=self.stagebin["id"],
            source="P1",
            target="D1",
            at=ago(14),
            **self.proof,
        )

    def stage_boxes(self, boxes):
        for b in boxes:
            for i in range(len(self.extra(b)["layout"]["parts"])):
                self.act(b, "fill", self.fill_data(b, i))
        for b in boxes:
            self.act(b, "seal", self.seal_data(b))
        for b in boxes:
            self.act(b, "stage", self.stage_data(b))

    def staged(self, n=4, **kwargs):
        r, boxes = self.planned(n, **kwargs)
        self.stage_boxes(boxes)
        return r, boxes

    def review_data(self, boxes):
        return dict(
            at=ago(12),
            vehicle=self.vehicle,
            weight=str(sum(float(self.extra(b)["actual"]) for b in boxes)),
            packages=len(boxes),
            decision="approve",
            **self.proof,
        )

    def release_boxes(self, r, boxes):
        self.use(self.supervisor, self.workspace)
        self.act(r, "review", self.review_data(boxes))
        self.use(self.owner, self.workspace)

    def loading(self, b, **kw):
        return dict(
            dict(
                carton=b["number"],
                seal="SS" + str(b["id"]),
                source="D1",
                vehicle=self.vehicle,
                at=ago(9),
                **self.proof,
            ),
            **kw,
        )

    def ship(self, r, boxes):
        self.release_boxes(r, boxes)
        for b in boxes:
            self.act(b, "load", self.loading(b))
        return self.act(r, "ship", self.truck)
