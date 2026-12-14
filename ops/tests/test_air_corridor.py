# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise one two-house movement through the export and destination offices."""

from datetime import timedelta

from django.utils import timezone

from ops.air.models import ULD, AirFile, Hop, House
from ops.handover.models import ExchangeHouse
from ops.models import Audit, Milestone, Shipment

from .air import GroundCase
from .corridor import PairedOffices
from .packets import ArrivalCase


class AirCorridor(PairedOffices, ArrivalCase, GroundCase):
    def transfer_source(self):
        self.route["destination"] = "USLAX"
        # Keep the flight crossing two local service days, independently of test run time.
        self.base = (timezone.now() - timedelta(days=1)).replace(
            hour=18, minute=0, second=0, microsecond=0
        )
        self.active_office = self.workspace
        self.master_row = master = self.create(
            "consols",
            dict(
                self.route,
                carrier="Pine Air",
                vessel="B777",
                voyage="PN277",
                etd=self.local_day(-48),
                eta=self.local_day(-35),
                mbl="911-12345675",
            ),
        )
        self.jobs = [
            self.job(
                master, hbl="PF-8309", goods="Books", packages=9, weight="83.375", volume="0.875"
            ),
            self.job(
                master,
                hbl="PF-1515",
                goods="Pencils",
                packages=15,
                weight="156.625",
                volume="1.525",
            ),
        ]
        self.file = self.add(
            "air-files", self.open_data(master, 2) | dict(destination_agent="LAX Desk")
        )
        self.allocations = [
            dict(h["remaining"], house=str(h["id"])) for h in self.extra(self.file)["houses"]
        ]
        return "consol", master["id"]

    def progress(self, file, booked=None):
        fields = dict(booked_on=self.local_day(booked)) if booked else {}
        choice = self.act(file, "progress", fields)["preview"]["options"][0]
        self.assertTrue(choice["values"], choice)
        self.act(file, "post-progress", dict(choice["values"], evidence="Checked each original"))

    def verify_houses(self, file):
        houses = self.extra(file)["houses"]
        self.assertCountEqual([h["label"] for h in houses], ["PF-8309", "PF-1515"])
        for h in houses:
            self.act(file, "review", dict(house=h["id"], evidence="Signed waybill " + h["label"]))
        return [h["shipment"] for h in houses]

    def deliver(self, file, jobs):
        ws = self.active_office
        self.desk(ws, "dispatch")
        houses = self.extra(file)["houses"]
        self.assertCountEqual([h["shipment"] for h in houses], jobs)
        pending = {h["shipment"] for h in houses}
        for h in houses:
            for job in sorted(pending):
                snapshot = self.call("get", f"shipments/{job}")
                self.assertIn("放货", str(self.event(job, "delivered", -10, 400)))
                self.assertEqual(
                    self.call("get", f"shipments/{job}")["version"], snapshot["version"]
                )
                self.assertFalse(
                    Milestone.objects.filter(
                        workspace=ws, shipment_id=job, stage="delivered"
                    ).exists()
                )
                self.assertIsNone(House.objects.get(workspace=ws, shipment_id=job).released_at)
            proof = dict(
                house=h["id"],
                release_to="Luce " + h["label"],
                at=self.t(-14),
                evidence=ws.code + " release " + h["label"],
            )
            self.act(file, "release", proof, 403)
            self.desk(ws, "customs")
            self.act(file, "release", proof)
            self.desk(ws, "dispatch")
            permitted = h["shipment"]
            pending.remove(permitted)
            self.assertEqual(self.event(permitted, "delivered", -10)["stage"], "delivered")
            self.assertEqual(House.objects.get(pk=h["id"]).shipment_id, permitted)
            self.assertEqual(
                set(
                    House.objects.filter(workspace=ws, released_at=None).values_list(
                        "shipment_id", flat=True
                    )
                ),
                pending,
            )
        self.assertFalse(pending)

    def test_export_to_import_preserves_both_house_waybills_and_settles_only_local_books(self):
        self.assertFalse(self.workspace.extensions or self.remote.extensions)
        touched, operators = self.queries
        self.desk(self.workspace, "ops")
        outbound = self.verify_houses(self.file)
        flight = self.flight("PN277", end="LAX", at=-48, eta=-35, aircraft="B777")
        order = self.history([flight], ref="PVG desk only")
        transfer = self.publish(self.draft())
        manifests = transfer["data"]
        self.assertEqual(manifests["master"]["mbl"], "911-12345675")
        (batch,) = manifests["master"]["air"]["batches"]
        self.assertEqual([f["code"] for f in batch["flights"]], ["PN277"])
        expected = [
            ("PF-8309", "Books", 9, "83.375", "0.875", "AKE14444AS", "S-0"),
            ("PF-1515", "Pencils", 15, "156.625", "1.525", "AKE21111ZZ", "S-1"),
        ]
        self.assertCountEqual(outbound, [j["id"] for j in self.jobs])
        self.assertCountEqual(
            [
                (h["number"], h["hbl"], h["goods"], h["pieces"], h["weight"], h["volume"])
                for h in manifests["houses"]
            ],
            [(j["number"], *x[:5]) for j, x in zip(self.jobs, expected, strict=True)],
        )
        self.assertCountEqual(
            [(a["job"], a["pieces"], a["weight"], a["volume"]) for a in batch["loads"]],
            [(j["number"], *x[2:5]) for j, x in zip(self.jobs, expected, strict=True)],
        )
        self.assertNotIn("PVG desk only", str(transfer))
        self.assertNotIn("Mirasol Air", str(transfer))
        rows = [self.map_row(1), self.map_row(2)]
        offer = self.read(transfer, rows, method="air")
        result = self.receive(transfer, offer, rows, method="air", checked=True)
        imported = AirFile.objects.get(workspace=self.remote)
        self.assertEqual(imported.pk, result["arrival"]["created"]["id"])
        arrival = dict(link=f"/work/air-files/{imported.pk}")
        arrival_order = dict(link=f"/work/air-bookings/{imported.bookings.get().pk}")
        self.assertTrue(imported.waybill.external)
        self.assertFalse(imported.bookings.get().hops.get().flight.inventory)
        links = ExchangeHouse.objects.filter(transfer_id=transfer["id"])
        local = [links.get(source_id=j["id"]).arrival_id for j in self.jobs]
        self.assertEqual(len(set(local)), 2)
        for source in outbound:
            self.call("get", f"shipments/{source}", status=404)
            self.call("get", f"shipments/{source}/air-trace", status=404)
        for job, x in zip(local, expected, strict=True):
            trace = self.call("get", f"shipments/{job}/air-trace")
            self.assertEqual(
                (
                    trace["shipment"],
                    trace["file"],
                    trace["direction"],
                    trace["label"],
                    trace["pieces"],
                ),
                (job, imported.pk, "import", x[0], x[2]),
            )
            self.assertIsNone(trace["totals"]["received"])
            self.assertIsNone(trace["breakdown"])
            self.assertIsNone(trace["released"])
            step = trace["batches"][0]["sectors"][0]
            self.assertTrue(step["partner"])
            for key in ("accepted", "depart", "arrive", "station", "tally"):
                self.assertIsNone(step[key])
            self.assertFalse(step["packing"])
        self.desk(self.workspace, "warehouse")
        units = [
            self.unit(flight, "AKE14444AS", gross_limit="180"),
            self.unit(flight, "AKE21111ZZ"),
        ]
        packing = self.act(order, "propose", {"loose": False})["preview"]["options"][0]["values"]
        self.assertEqual(len(packing["packing"]), 2)
        self.act(order, "pack", dict(packing, receipt="Build-up tally 1"))
        self.receipt(order, "receive", -50, evidence="PVG local receipt")
        self.desk(self.workspace, "ops")
        self.progress(self.file, -66)
        self.desk(self.workspace, "customs")
        for job in outbound:
            self.assertEqual(self.event(job, "cleared", -49)["stage"], "cleared")
        self.desk(self.workspace, "warehouse")
        self.receipt(order, "depart", -48, 403)
        self.desk(self.workspace, "dispatch")
        self.assertIn("封", str(self.receipt(order, "depart", -48, 400)))
        self.assertFalse(
            Hop.objects.filter(workspace=self.workspace, depart__isnull=False).exists()
        )
        for i, unit in enumerate(units):
            self.desk(self.workspace, "warehouse")
            self.act(unit, "seal", dict(seal=f"Test-{i}"))
            self.desk(self.workspace, "dispatch")
            self.assertEqual(ULD.objects.get(pk=unit["id"]).state, "sealed")
            self.assertEqual(ULD.objects.get(pk=units[1 - i]["id"]).state, "open")
            self.assertIn("封", str(self.receipt(order, "depart", -48, 400)))
            self.assertFalse(
                Hop.objects.filter(workspace=self.workspace, depart__isnull=False).exists()
            )
            self.desk(self.workspace, "warehouse")
            self.act(unit, "unseal", dict(evidence="Checked revised build-up"))
        for i, unit in enumerate(units):
            self.act(unit, "seal", dict(seal=f"S-{i}"))
        self.receipt(order, "depart", -48, 403)
        self.desk(self.workspace, "dispatch")
        self.receipt(order, "depart", -48)
        self.receipt(order, "arrive", -35)
        self.receipt(order, "handover", evidence="PVG terminal handover")
        for unit in units:
            self.receipt(unit, "return")
        self.desk(self.workspace, "dispatch")
        self.receipt(self.file, "reconcile", received=self.t(-32), evidence="PVG breakdown")
        self.progress(self.file)
        self.assertEqual(
            Shipment.objects.filter(workspace=self.workspace, stage="arrived").count(), 2
        )
        self.assertEqual(Shipment.objects.filter(workspace=self.remote, stage="draft").count(), 2)
        self.assertFalse(Hop.objects.filter(workspace=self.remote, depart__isnull=False).exists())
        self.assertFalse(ULD.objects.filter(workspace=self.remote).exists())

        self.desk(self.remote, "ops")
        inbound = self.verify_houses(arrival)
        self.assertCountEqual(inbound, local)
        for job in inbound:
            trace = self.call("get", f"shipments/{job}/air-trace")
            self.assertIsNone(trace["totals"]["received"])
            self.assertNotIn("PVG terminal handover", str(trace))
        self.receipt(
            arrival_order, "station", -50, agent="Export GHA", evidence="LAX agent receipt"
        )
        self.receipt(arrival_order, "depart", -48)
        self.receipt(arrival_order, "arrive", -35)
        self.receipt(arrival_order, "handover", evidence="LAX terminal handover")
        self.receipt(arrival, "reconcile", received=self.t(-32), evidence="LAX breakdown")
        self.progress(arrival, -66)
        for job in inbound:
            self.assertEqual(self.call("get", f"shipments/{job}")["stage"], "arrived")
        self.desk(self.remote, "customs")
        for job in inbound:
            self.event(job, "cleared", -20)
        self.deliver(arrival, inbound)
        self.account(inbound, currency="USD", sale="168.25", cost="51.13")
        self.desk(self.workspace, "ops")
        self.deliver(self.file, outbound)
        self.account(outbound, currency="CNY", sale="850.50", cost="340.20")
        self.assertEqual(Shipment.objects.filter(stage="closed").count(), 4)
        self.assertNotEqual(
            Milestone.objects.get(shipment_id=inbound[0], stage="departed").occurred_on,
            Milestone.objects.get(shipment_id=outbound[0], stage="departed").occurred_on,
        )
        for ws, jobs in [(self.remote, local), (self.workspace, [j["id"] for j in self.jobs])]:
            self.desk(ws, "manager")
            totals = self.call("get", "performance", dict(metric="kg", group="mode", f_mode="air"))
            self.assertEqual(totals["current"]["count"], 2)
            values = totals["current"]["measures"]
            self.assertEqual(values["pieces"]["value"], "24")
            self.assertEqual(values["kg"]["value"], "240.000")
            ws.refresh_from_db()
            self.assertEqual((ws.extensions, ws.retained_extensions), ([], []))
            incoming = ws == self.remote
            for job, x in zip(jobs, expected, strict=True):
                label, goods, count, kg, cube, unit, seal = x
                record = self.call("get", f"shipments/{job}")
                self.assertEqual(
                    (
                        record["id"],
                        record["direction"],
                        record["mode"],
                        record["stage"],
                        record["hbl"],
                        record["goods"],
                        record["packages"],
                        record["weight"],
                        record["volume"],
                    ),
                    (job, "import" if incoming else "export", "air", "closed", *x[:5]),
                )
                self.assertFalse(Shipment.objects.get(pk=job).containers.exists())
                trace = self.call("get", f"shipments/{job}/air-trace")
                self.assertEqual(
                    (
                        trace["shipment"],
                        trace["number"],
                        trace["mawb"],
                        trace["label"],
                        trace["direct"],
                    ),
                    (job, record["number"], "911-12345675", label, False),
                )
                self.assertEqual(trace["file"], imported.pk if incoming else self.file["id"])
                self.assertEqual(trace["house"], record["air_plan"]["house"])
                self.assertEqual(trace["review"], "Signed waybill " + label)
                self.assertEqual(trace["receipt"], ws.code + " release " + label)
                self.assertTrue(trace["released"])
                self.assertEqual(trace["recipient"], "Luce " + label)
                audit = Audit.objects.get(
                    workspace=ws, resource="shipment", target=job, action="air_release"
                )
                self.assertEqual(audit.user.username, f"{ws.code.lower()}_customs")
                self.assertEqual(
                    audit.changes,
                    dict(
                        pieces=count,
                        authority="",
                        master="911-12345675",
                        house=label,
                        recipient="Luce " + label,
                        evidence=ws.code + " release " + label,
                    ),
                )
                self.assertEqual(
                    trace["evidence"], "LAX breakdown" if incoming else "PVG breakdown"
                )
                self.assertEqual(
                    trace["totals"],
                    dict(
                        assigned=count,
                        untallied=0,
                        received=count,
                        recovered=0,
                        lost=0,
                        missing=0,
                        recorded=count,
                        open=0,
                    ),
                )
                self.assertFalse(trace["issues"])
                (load,) = trace["batches"]
                self.assertEqual(
                    load["id"], imported.bookings.get().pk if incoming else order["id"]
                )
                (leg,) = load["sectors"]
                freight = (count, kg, cube)
                for item in (trace, load):
                    self.assertEqual((item["pieces"], item["weight"], item["volume"]), freight)
                self.assertEqual(
                    (leg["code"], leg["origin"], leg["destination"], leg["partner"], leg["state"]),
                    ("PN277", "CNPVG", "USLAX", incoming, "completed"),
                )
                self.assertEqual(
                    leg["tally"], dict(expected=count, pieces=count, affected=0, condition="ok")
                )
                self.assertEqual(
                    leg["resolution"],
                    "LAX terminal handover" if incoming else "PVG terminal handover",
                )
                self.assertEqual(
                    leg["acceptance"], "LAX agent receipt" if incoming else "PVG local receipt"
                )
                if incoming:
                    self.assertFalse(leg["packing"])
                    self.assertEqual(
                        leg["station"],
                        dict(
                            agent="Export GHA",
                            reference="LAX agent receipt",
                            pieces=count,
                            weight=kg,
                            volume=cube,
                        ),
                    )
                    self.assertNotIn("PVG local receipt", str(trace))
                else:
                    self.assertIsNone(leg["station"])
                    (part,) = leg["packing"]
                    self.assertEqual((part["pieces"], part["weight"], part["volume"]), freight)
                    self.assertEqual(part["receipt"], "Build-up tally 1")
                    u = part["unit"]
                    self.assertEqual((u["code"], u["seal"], u["state"]), (unit, seal, "returned"))
                    self.assertNotIn("LAX agent receipt", str(trace))
                depart = Milestone.objects.get(shipment_id=job, stage="departed")
                self.assertEqual(str(depart.occurred_on), self.local_day(-48))
        self.assertTrue({"ops_shipment", "ops_milestone"} <= touched)
        self.assertFalse(touched & operators, touched & operators)
