# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook

from ops.models import Container, Shipment
from ops.sea.loads import check_digit
from ops.sea.models import (
    Booking,
    CarrierRequest,
    GrossMass,
    OceanAdvice,
    SeaEvent,
    SeaPart,
    SeaUnit,
    Stuffing,
)

from .containers import BoxCase

HEADER = "customer,hbl,kind,unit,type,seal,pieces,weight,volume,shipper,consignee,goods,category,shipment,sku,marks"


def box(i):
    body = f"EELU{i:06d}"
    return body + check_digit(body)


class OceanAdviceCase(BoxCase):
    def setUp(self):
        super().setUp()
        self.lane["direction"] = "import"

    def row(self, label="H-300", unit=1, **kw):
        data = dict(
            customer=self.owner_org["number"],
            hbl=label,
            kind="house" if label else "direct",
            unit=box(unit),
            type="40HQ",
            seal=f"SL-{unit}",
            pieces=5,
            weight="250",
            volume=5,
            shipper="Factory",
            consignee="Consignee",
            goods="Lamps",
            category="general",
            marks="STR",
        )
        data.update(kw)
        return ",".join(str(data.get(k, "")) for k in HEADER.split(","))

    def source(self, *rows):
        return "\n".join([HEADER, *rows])

    def prealert(self, **changes):
        data = dict(
            partner=self.other["id"],
            mbl="BELL-M-301",
            service_ref="ADV-773",
            carrier="Test Line",
            vessel="Core",
            voyage="NW39",
            origin="CNSHA",
            destination="DEHAM",
            carrier_ref="BL-451",
            at=self.when(-400),
            received=self.when(-28),
            etd=self.date(-14),
            eta=self.date(-1),
            shipper="Pine",
            consignee="Office",
            pieces=5,
            weight="250",
            volume="5",
            confirmation="Agent release 2",
            manifest=self.source(self.row()),
        )
        return dict(data, **changes)

    def read(self, status=200, **kw):
        return self.add("ocean-bookings", self.prealert(**kw), status, "read-advice")

    def review(self, **kw):
        return dict(
            self.read(**kw)["preview"]["options"][0]["values"], evidence="Checked origin bill"
        )

    def accept(self, data=None, status=201, key=None, **kw):
        return self.add(
            "ocean-bookings",
            data or self.review(**kw),
            status,
            "import-advice",
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def where(self, u):
        return dict(id=u.pk, link=f"/work/sea-units/{u.pk}")

    def board(self, r, status=200, **kw):
        return self.act(
            r,
            "origin",
            dict(dict(at=self.when(-344), station="Terminal A", evidence="Loaded on board"), **kw),
            status,
        )


class OceanAdviceTests(OceanAdviceCase):
    def test_agent_lcl_split_and_shared_mixed_containers_without_local_events(self):
        existing = self.job(hbl="H-300")
        row1 = self.row(pieces=3, weight=150, volume=3, shipment=existing["number"])
        row2 = self.row(unit=2, pieces=2, weight=100, volume=2, type="20GP")
        row3 = self.row("H-301", unit=2, category="食品", goods="Tea", type="20GP")
        data = self.review(manifest=self.source(row1, row2, row3), pieces=10, weight=500, volume=10)
        self.assertEqual(Shipment.objects.count(), 1)
        self.assertFalse(SeaUnit.objects.exists())
        key = str(uuid4())
        r = self.accept(data, key=key)
        self.assertEqual(self.accept(data, key=key), r)
        obj = Booking.objects.get()
        self.assertEqual((obj.equipment, obj.category, obj.slots), ("MIXED", "MIXED", 2))
        self.assertTrue(obj.partner_space)
        self.assertIsNone(obj.max_weight)
        self.assertFalse(CarrierRequest.objects.exists())
        self.assertEqual(Shipment.objects.filter(stage="draft", booking="BL-451").count(), 2)
        self.assertFalse(Container.objects.exists())
        self.assertFalse(GrossMass.objects.exists())
        self.assertFalse(SeaEvent.objects.exists())
        self.assertEqual(SeaUnit.objects.filter(state="advised").count(), 2)
        self.assertEqual(Stuffing.objects.count(), 3)
        self.assertFalse(self.extra(r)["changed"])
        self.assertTrue(self.extra(r)["partner_space"])
        self.assertIn("H-301", str(self.view(r)))
        self.assertFalse(
            {"unit", "request", "cancel", "attach", "plan"}
            & {v["code"] for v in self.view(r)["commands"]}
        )
        for u in SeaUnit.objects.all():
            detail = self.view(self.where(u))
            self.assertIn("代理清单", str(detail))
            self.assertIsNone(u.tare)
            self.assertFalse(
                {"pack", "seal", "mass", "gate", "board", "land"}
                & {v["code"] for v in detail["commands"]}
            )

    def test_original_xlsx_direct_and_fcl_recovers_assigned_boxes(self):
        existing = self.job(hbl="", direct=True, equipment="40HQ", quantity=2)
        assigned = self.create("containers", dict(shipment=existing["id"], code=box(1)))
        workbook = Workbook()
        for row in [
            HEADER,
            self.row("", 1, pieces=2, volume=2, weight=100, shipment=existing["number"]),
            self.row("", 2, pieces=3, volume=3, weight=150, shipment=existing["number"]),
        ]:
            workbook.active.append(row.split(","))
        original = BytesIO()
        workbook.save(original)
        workbook.close()
        r = self.accept(
            service="fcl", manifest="xlsx:" + base64.b64encode(original.getvalue()).decode()
        )
        self.assertEqual(SeaPart.objects.get().shipment_id, existing["id"])
        self.assertEqual(Container.objects.filter(returned=False).count(), 2)
        self.assertTrue(
            SeaUnit.objects.filter(container_id=assigned["id"], created_box=False).exists()
        )
        self.assertTrue(SeaUnit.objects.filter(code=box(2), created_box=True).exists())
        self.assertEqual(Container.objects.get(pk=assigned["id"]).seal, "SL-1")
        self.assertEqual(self.extra(r)["shipments"], [existing["id"]])
        url = f"/api{r['link']}/download/manifest/?version=1"
        self.assertEqual(self.client.get(url).content, original.getvalue())
        self.assertEqual(
            OceanAdvice.objects.get().checksum, sha256(original.getvalue()).hexdigest()
        )
        self.use(self.member("sales"), self.workspace)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(self.view(r)["downloads"])
        self.use(self.owner, self.remote)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.use(self.owner, self.workspace)
        OceanAdvice.objects.update(source=b"different")
        self.assertEqual(self.client.get(url).status_code, 409)

    def test_differences_update_and_stale_input_do_not_change_existing_records(self):
        j = self.job(hbl="H-300")
        preview = self.review()
        self.patch(j, reference="Revised")
        self.accept(preview, 409)
        choice = self.review()
        self.accept(dict(choice, manifest=self.source(self.row(marks="Updated"))), 409)
        self.assertFalse(Booking.objects.exists())
        self.assertFalse(Shipment.objects.exclude(consol=None).exists())
        self.read(400, at=self.when(1))
        self.read(400, mbl=self.service["mbl"])
        self.read(400, manifest=self.source(self.row(unit=2, seal="")))
        self.read(400, manifest=self.source(self.row(type="LCL")))
        self.read(400, manifest=self.source(self.row(customer=self.other["id"])))
        self.read(
            400,
            manifest=self.source(self.row(), self.row("H-301", seal="Changed")),
            pieces=10,
            weight=500,
            volume=10,
        )
        self.read(
            400,
            service="fcl",
            manifest=self.source(self.row("H-302"), self.row("H-301")),
            pieces=10,
            weight=500,
            volume=10,
        )
        self.read(400, manifest=self.source(self.row("H-302", sku="No item")))
        self.assertFalse(OceanAdvice.objects.exists())
        self.assertFalse(SeaUnit.objects.exists())

    def test_declared_zero_volume_is_only_for_a_non_container_lot(self):
        for service in ("lcl", "fcl"):
            self.read(400, service=service, manifest=self.source(self.row(volume=0)), volume=0)
        data = self.source(self.row(type="BREAK", seal="", volume=0).replace(box(1), "LOT-A18"))
        self.accept(service="loose", manifest=data, volume=0)
        self.assertEqual(Stuffing.objects.get().volume, 0)

    def test_non_container_lot_is_distinct_from_local_packing(self):
        row = self.row("HC", type="BREAK", seal="")
        data = self.source(row.replace(box(1), "LOT-719"))
        r = self.accept(service="loose", manifest=data)
        self.assertFalse(self.extra(r)["changed"])
        self.assertEqual(SeaUnit.objects.get().equipment, "BREAK")
        self.assertEqual(Shipment.objects.get().equipment, "BREAK")
        self.read(
            400, service="loose", mbl="M2", service_ref="P2", manifest=data.replace("HC", "HC-1")
        )

    def test_each_unit_reconciles_real_origin_evidence_and_protects_order_of_events(self):
        data = self.review(
            manifest=self.source(self.row(), self.row("H-305", unit=2)),
            pieces=10,
            weight=500,
            volume=10,
        )
        r = self.accept(data)
        self.board(r, 400)
        jobs = [dict(id=pk) for pk in self.extra(r)["shipments"]]
        for j in jobs:
            self.advance(j, "booked", occurred_on=self.atday(-400))
        self.board(r, 400, vessel="Different")
        self.board(r, 400, voyage="Wrong")
        self.board(r, 400, ready_ref="Receipt only")
        self.board(r, 400, at=self.when(1))
        units = [
            dict(unit=str(u.pk), seal=u.seal, pieces=5, weight=250, volume=5)
            for u in SeaUnit.objects.order_by("pk")
        ]
        first, second = units
        self.board(r, 400, units=[first, first])
        self.board(r, 400, units=[first, dict(second, seal="Changed")])
        self.board(r, 400, units=[first, dict(second, volume=4)])
        self.assertFalse(SeaEvent.objects.exists())
        self.board(r, units=[first], ready=self.when(-360), ready_ref="Signed handover")
        self.assertEqual(SeaUnit.objects.filter(state="advised").count(), 1)
        self.assertEqual(SeaEvent.objects.filter(stage="origin").count(), 1)
        self.act(r, "withdraw-advice", dict(evidence="Not valid"), 400)
        self.board(r, 400, units=[first])
        self.advance(jobs[0], "departed", 400)
        self.board(r, units=[second])
        self.assertEqual(SeaUnit.objects.filter(state="aboard").count(), 2)
        self.assertFalse(GrossMass.objects.exists())
        self.assertFalse(SeaEvent.objects.filter(stage="gated").exists())
        for reference in ["master", *self.extra(r)["references"]]:
            bill = self.draft(r, reference)
            self.proofed(bill, flow="receive")
            self.issue(bill, issued_at=self.when(-338))
        for job in jobs:
            self.advance(job, "departed", occurred_on=self.atday(-342))
        for u in SeaUnit.objects.all():
            self.move(self.where(u), "land", -2)
        for job in jobs:
            self.advance(job, "arrived")
        self.assertEqual(self.extra(r)["state"], "received")
        self.assertFalse(CarrierRequest.objects.exists())

    def test_withdraw_before_execution_keeps_source_and_restores_existing_seals(self):
        j = self.job(hbl="HH", equipment="40HQ", quantity=2, booking="Old booking")
        assigned = self.create("containers", dict(shipment=j["id"], code=box(1)))
        source = self.source(
            self.row("HH", 1, pieces=3, weight=150, volume=3),
            self.row("HH", 2, pieces=2, weight=100, volume=2),
        )
        r = self.accept(service="fcl", manifest=source)
        self.use(self.member("ops"), self.workspace)
        self.act(r, "withdraw-advice", dict(evidence="Partner correction"), 403)
        self.author()
        self.act(r, "withdraw-advice", dict(evidence="Partner correction"))
        self.assertEqual(self.extra(r)["state"], "cancelled")
        self.assertFalse(SeaPart.objects.filter(active=True).exists())
        self.assertEqual(OceanAdvice.objects.get().withdrawn, "Partner correction")
        self.assertEqual(OceanAdvice.objects.get().source, source.encode())
        self.assertEqual(Container.objects.get(pk=assigned["id"]).seal, "")
        self.assertFalse(Container.objects.get(pk=assigned["id"]).returned)
        self.assertTrue(Container.objects.get(code=box(2)).returned)
        self.assertIsNone(self.refresh(j)["consol"])
        self.assertEqual(self.refresh(j)["booking"], "Old booking")
        fresh = self.accept(
            service="fcl", service_ref="NEW-105", manifest=source.replace("SL-1", "SV-102")
        )
        self.assertEqual(self.extra(fresh)["shipments"], [j["id"]])
        self.assertEqual(Container.objects.get(pk=assigned["id"]).seal, "SV-102")
        self.assertIn("BELL-M-301", str(self.view(r)))

    def test_recheck_sailing_change_against_original_manifest_before_handover(self):
        r = self.accept()
        j = dict(id=self.extra(r)["shipments"][0])
        self.advance(j, "booked", occurred_on=self.atday(-400))
        # A schedule update is stored separately and requires a fresh attestation.
        c = Booking.objects.get().consol
        update = dict(consol=c.pk, notice=f"ETA {self.date(2)}")
        preview = self.call("post", "schedule/preview", update, version=c.version)
        self.create("schedule", dict(update, signature=preview["signature"]), version=c.version)
        self.assertTrue(self.extra(r)["changed"])
        self.board(r, 400)
        self.act(r, "reconcile", dict(evidence="Confirmed change from agent"))
        self.assertEqual(CarrierRequest.objects.get().submitted_via, "verified")
        self.assertEqual(OceanAdvice.objects.get().snapshot["eta"], self.date(-1))
        self.assertIn("Agent release 2", str(self.view(r)))
        self.assertFalse(self.extra(r)["changed"])
        self.board(r)
        self.assertEqual(SeaEvent.objects.get().detail["voyage"], "NW39")

    def test_per_sku_matching_prevents_offsetting_differences(self):
        j = self.job(hbl="H-300")
        for sku, n in [("Amber", 3), ("Ruby", 2)]:
            self.create(
                "cargo",
                dict(
                    shipment=j["id"],
                    sku=sku,
                    goods="Lamps",
                    country="CN",
                    package_type="ctn",
                    packages=n,
                    weight=50 * n,
                    volume=n,
                ),
            )
        self.read(400)
        self.read(
            400,
            manifest=self.source(
                self.row(sku="Ruby", pieces=3, weight=150, volume=3),
                self.row(sku="Amber", pieces=2, weight=100, volume=2),
            ),
        )
        self.accept(
            manifest=self.source(
                self.row(sku="Amber", pieces=3, weight=150, volume=3),
                self.row(sku="Ruby", pieces=2, weight=100, volume=2),
            )
        )
        self.assertEqual(
            set(Stuffing.objects.values_list("line__sku", flat=True)), {"Amber", "Ruby"}
        )
