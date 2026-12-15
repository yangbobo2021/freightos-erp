# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Independent export and import files. No handover fixture supplies the destination job."""

from uuid import uuid4

from ops.air.models import AirAdvice, AirBooking
from ops.models import Shipment

from .air import GroundCase
from .journey import Forwarder


class AirJourneys(Forwarder, GroundCase):
    def sync(self, **kw):
        option = self.act(self.file, "progress", kw)["preview"]["options"][0]
        self.assertTrue(option["values"], option)
        self.act(
            self.file,
            "post-progress",
            dict(option["values"], evidence="Checked movement against original sector proofs"),
        )

    def verify_house(self):
        (row,) = self.extra(self.file)["houses"]
        self.assertEqual((row["shipment"], row["label"]), (self.pk, "PF-0770"))
        self.house = row["id"]
        self.allocations = [dict(row["remaining"], house=str(self.house))]
        self.review(evidence="Reviewed signed house waybill PF-0770")

    def papers(self):
        master, manifest, house, label = self.view(self.file)["content"]["prints"]
        self.assertEqual(label["marks"]["pieces"], 12)
        for copy in (master, manifest, house):
            self.assertIn("PN277", str(copy))
        self.assertIn("PF-0770", str(house))
        self.assertIn("911-12345675", str(master))

    def depart_local(self, job):
        master = self.create(
            "consols",
            dict(
                self.route,
                carrier="Pine Air",
                mbl="911-12345675",
                vessel="A330",
                voyage="PN277",
                etd=self.day_on(1),
                eta=self.day_on(2),
            ),
        )
        self.call(
            "patch", self.url, dict(consol=master["id"], hbl="PF-0770"), version=job["version"]
        )
        self.file = self.add("air-files", self.open_data(master))
        self.verify_house()
        flight = self.flight("PN277", at=30, eta=42)
        self.order = self.book([flight], ref="Request PVG-77")
        self.act(self.order, "accept", dict(evidence="Space accepted by Pine Air"))
        self.papers()
        self.sync(booked_on=self.day_on())
        self.assertEqual(self.job_record()["stage"], "booked")
        self.as_role("warehouse", 2)
        self.uld = self.unit(flight)
        packing = self.act(self.order, "propose", dict(loose=False))["preview"]["options"][0][
            "values"
        ]
        self.act(self.order, "pack", dict(packing, receipt="Build-up count 12"))
        self.receipt(self.order, "receive", 27, evidence="PVG signed ramp receipt")
        self.act(self.uld, "seal", dict(seal="PVG-077"))
        self.sync()
        self.as_role("customs")
        self.advance("cleared", job, at=28)
        self.as_role("dispatch")
        self.receipt(self.order, "depart", 30, evidence="Manifest PN277")

    def import_prealert(self, job):
        manifest = (
            "customer,hawb,kind,shipper,consignee,pieces,weight,volume,goods,category,equipment,quantity,shipment\n"
            + f"Mirasol Air,PF-0770,house,Ship,Luce,12,120,1.2,Books,general,LOOSE,1,{job['number']}"
        )
        payload = dict(
            mawb="911-12345675",
            carrier="Pine Air",
            prealert="PRE-77",
            origin_agent="PVG Office",
            destination_agent="FRA Station",
            pieces=12,
            weight="120",
            volume="1.2",
            manifest=manifest,
            sectors=[
                dict(
                    code="PN277",
                    origin="PVG",
                    destination="FRA",
                    depart=self.t(30),
                    arrive=self.t(42),
                    carrier="Pine Air",
                )
            ],
            confirmation="Partner space confirmed",
        )
        values = self.add("air-files", payload, 200, "read-advice")["preview"]["options"][0][
            "values"
        ]
        args = dict(values, evidence="Checked partner manifest against accepted quote")
        key = str(uuid4())

        def apply():
            return self.add("air-files", args, 201, "import-advice", HTTP_IDEMPOTENCY_KEY=key)

        self.file = apply()
        self.assertEqual(apply(), self.file)
        self.assertEqual(Shipment.objects.get().pk, self.pk)
        self.assertFalse(AirAdvice.objects.get().rows[0]["new"])
        self.verify_house()
        booking = AirBooking.objects.get()
        self.order = dict(link=f"/work/air-bookings/{booking.pk}", id=booking.pk)
        self.assertTrue(booking.hops.get().partner)
        self.papers()
        self.as_role("ops", 2)
        self.receipt(self.order, "station", 27, agent="Pine Air", evidence="Station receipt")
        self.receipt(self.order, "depart", 30, evidence="Partner uplift PN277")

    def recover_and_release(self, inbound):
        self.as_role("dispatch", 2)
        (load,) = self.extra(self.order)["loads"]
        self.receipt(
            self.order,
            "arrive",
            42,
            tallies=[dict(load=load["id"], pieces=10)],
            evidence="Breakdown 10 of 12 at FRA",
        )

        def trace():
            return self.call("get", self.url + "/air-trace")

        short = trace()
        self.assertEqual(short["totals"]["missing"], 2)
        (case,) = short["issues"]
        self.assertEqual((case["kind"], case["booking"]), ("short", self.order["id"]))
        incident = dict(link=f"/work/air-incidents/{case['id']}")
        self.receipt(self.order, "handover", code=400)
        self.receipt(incident, "recover", 43, pieces=1, evidence="Second trolley, 1 carton")
        self.assertEqual(trace()["totals"]["missing"], 1)
        self.receipt(self.order, "handover", code=400)
        self.receipt(incident, "recover", 44, pieces=1, evidence="Last carton from adjacent bay")
        self.receipt(self.order, "handover", evidence="Handed over all 12")
        if not inbound:
            self.receipt(self.uld, "return")
        self.receipt(self.file, "reconcile", received=self.t(45), evidence="FRA reconciliation")
        self.as_role("ops")
        self.sync(**(dict(booked_on=self.day_on()) if inbound else {}))
        self.assertEqual(self.job_record()["stage"], "arrived")
        self.as_role("customs")
        if inbound:
            self.advance("cleared", self.job_info, at=46)
        self.as_role("dispatch")
        self.advance("delivered", self.job_info, code=400, at=47)
        data = dict(house=self.house, release_to="Luce", at=self.t(47), evidence="Release 0770")
        self.act(self.file, "release", data, 403)
        self.as_role("customs")
        self.act(self.file, "release", data)
        final = trace()
        self.assertTrue(final["released"])
        self.assertEqual(
            (
                final["totals"]["received"],
                final["totals"]["recovered"],
                final["totals"]["recorded"],
            ),
            (10, 2, 12),
        )
        self.assertEqual(len(final["issues"][0]["history"]), 2)
        self.assertTrue(final["issues"][0]["task"]["completed"])
        self.assertEqual(final["batches"][0]["sectors"][0]["partner"], inbound)

    def test_air_export(self):
        job = self.register(self.customer, "air", "export")
        self.depart_local(job)
        self.recover_and_release(False)
        self.settle()

    def test_air_import(self):
        job = self.register(self.customer, "air", "import")
        self.import_prealert(job)
        self.recover_and_release(True)
        self.settle()
