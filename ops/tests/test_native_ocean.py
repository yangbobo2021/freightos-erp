# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A separately rated house in each direction, including recovery and return of its box."""

from hashlib import sha256
from uuid import uuid4

from ops.models import Shipment
from ops.sea.models import CarrierRequest, GrossMass, OceanAdvice, SeaClaim, SeaUnit, VoyageEvent

from .containers import BoxCase
from .journey import Forwarder
from .test_oceanadvice import OceanAdviceCase


class OceanJourneys(Forwarder, BoxCase):
    def sailing(self):
        # Both routes can see an outbound schedule. Import may not consume its space.
        return super().sailing(etd=self.date(3), eta=self.date(15), cutoff=self.date(2))

    def sync(self, event="progress", hours=None):
        facts = (
            dict(at=self.when(hours), evidence="Line report " + event) if hours is not None else {}
        )
        option = self.act(self.booking_row, event, facts)["preview"]["options"][0]
        self.assertTrue(option["values"], option)
        self.act(
            self.booking_row,
            "post-progress",
            dict(option["values"], evidence="Checked against manifest and receipts"),
        )

    def export(self, j):
        self.as_role("ops", 2)
        self.patch(j, hbl="H-300")
        self.booking_row = b = self.booking()
        self.attach(b, j, code=400)
        self.assertIsNone(self.job_record()["consol"])
        self.patch(j, ready_on=self.date(1))
        self.attach(b, j)
        self.request(b)
        self.response(b)
        self.sync()
        self.assertEqual(self.job_record()["stage"], "booked")
        self.as_role("warehouse")
        self.unit = self.ready_unit(b)
        self.assertEqual(GrossMass.objects.get().kg, 2250)
        self.as_role("ops")
        self.sync()
        self.as_role("customs")
        self.advance(j, "cleared", occurred_on=self.atday(-15))
        self.as_role("ops")
        self.move(self.unit, "board", -13)

    row = OceanAdviceCase.row
    source = OceanAdviceCase.source

    def arrival_notice(self, job):
        self.as_role("ops", 2)
        manifest = self.source(self.row(shipment=job["number"], shipper="Ship", consignee="Luce"))
        params = OceanAdviceCase.prealert(
            self,
            at=self.when(-24),
            received=self.when(-19),
            etd=self.date(3),
            eta=self.date(15),
            manifest=manifest,
        )
        preview = self.add("ocean-bookings", params, 200, "read-advice")["preview"]["options"][0]
        self.assertFalse(SeaUnit.objects.exists())
        key = str(uuid4())

        def attach():
            return self.add(
                "ocean-bookings",
                dict(preview["values"], evidence="Matched signed agent BL and container manifest"),
                201,
                "import-advice",
                HTTP_IDEMPOTENCY_KEY=key,
            )

        self.booking_row = b = attach()
        self.assertEqual(attach(), b)
        self.assertTrue(self.extra(b)["partner_space"])
        self.assertEqual(Shipment.objects.get().pk, self.pk)
        self.assertEqual(OceanAdvice.objects.get().checksum, sha256(manifest.encode()).hexdigest())
        self.sync()
        self.assertEqual(self.job_record()["stage"], "booked")
        box = SeaUnit.objects.get()
        self.assertEqual(box.state, "advised")
        self.unit = dict(id=box.pk, link=f"/work/sea-units/{box.pk}")
        confirmation = dict(
            at=self.when(-13), station="Shanghai terminal", evidence="Agent loading report"
        )
        row = dict(unit=str(box.pk), seal=box.seal, pieces=5, weight=250, volume=5)
        self.act(b, "origin", dict(confirmation, units=[dict(row, seal="WRONG")]), 400)
        self.act(b, "origin", dict(confirmation, units=[row]))
        self.assertFalse(CarrierRequest.objects.exists() or GrossMass.objects.exists())

    def ocean_delivery(self, inbound):
        b = self.booking_row
        (part,) = self.extra(b)["references"]
        master = self.draft(b)
        house = self.draft(b, part, issuer="Ocean Forwarding")
        for form in (master, house):
            self.act(form, "send", self.proof(-14, flow="receive" if inbound else "send"))
            self.as_role("manager")
            self.act(form, "review", self.proof(-14, decision="approve"))
            self.as_role("ops")
            self.issue(form)
        self.as_role("ops", 3)
        self.sync("sailed", -1)
        self.assertEqual(self.job_record()["stage"], "departed")
        self.as_role("ops", 16)
        self.sync("arrived", -11)
        self.assertEqual(self.job_record()["stage"], "arrived")
        self.assertEqual(SeaUnit.objects.get().state, "aboard")
        self.assertEqual(
            list(VoyageEvent.objects.order_by("at").values_list("shipments", flat=True)),
            [[self.pk], [self.pk]],
        )
        self.move(self.unit, "land", -10)
        if inbound:
            self.as_role("customs")
            self.advance(self.job_info, "cleared", occurred_on=self.atday(-9))
            self.as_role("ops")
        self.move(self.unit, "out", -7, 400)
        self.order(master, -8, code=403)
        self.as_role("manager")
        self.order(master, -8)
        # The master releases the shared box, not its individual houses.
        self.as_role("ops")
        self.move(self.unit, "out", -7)
        self.tally(
            self.unit, received=4, damaged=0, discharge="Hamburg warehouse, fifth piece missing"
        )
        issue = SeaClaim.objects.get()
        self.assertEqual((issue.item.received, issue.item.part.shipment_id), (4, self.pk))
        self.advance(self.job_info, "delivered", 400, occurred_on=self.date(16))
        self.move(self.unit, "return", 0, 400)
        claim = dict(link=f"/work/sea-claims/{issue.pk}")
        resolution = dict(
            action="recovered",
            recovered=1,
            at=self.when(),
            evidence="Spare carton found and rescanned",
        )
        self.act(claim, "resolve", resolution, 403)
        self.as_role("manager")
        self.act(claim, "resolve", resolution)
        issue.refresh_from_db()
        self.assertEqual((issue.item.received, issue.recovered), (4, 1))
        self.assertIsNotNone(issue.task.completed_at)
        self.advance(self.job_info, "delivered", 400, occurred_on=self.date(16))
        self.order(house, 0)
        self.move(self.unit, "return", 0)
        self.assertEqual(SeaUnit.objects.get().state, "returned")
        self.settle()

    def test_ocean_export(self):
        job = self.register(self.owner_org, "ocean", "export")
        self.export(job)
        self.ocean_delivery(False)

    def test_ocean_import(self):
        job = self.register(self.owner_org, "ocean", "import")
        self.arrival_notice(job)
        self.ocean_delivery(True)
