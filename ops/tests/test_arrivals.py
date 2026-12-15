# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from rest_framework.exceptions import ValidationError

from ops.handover.models import OfficeArrival, OfficeTransfer
from ops.models import Customer, Shipment, Task

from .packets import ArrivalCase


class ArrivalTests(ArrivalCase):
    def test_receive_local_draft_with_task_once_and_no_metadata_echo(self):
        x = self.publish(self.draft())
        self.create("rules", dict(stage="draft", title="Local import check", offset_days=1))
        p = self.read(x)
        self.assertEqual(p["rows"][0]["action"], "create")
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        self.receive(x, p, direction="transit", status=409)
        self.receive(x, p, rows=[self.map_row(customer=self.client_org["id"])], status=400)
        result = self.receive(x, p)
        self.assertEqual(result["state"], "accepted")
        j = Shipment.objects.get(workspace=self.remote)
        self.assertEqual(
            (j.stage, j.hbl, j.consol_id, j.direction, j.customer_id),
            ("draft", "HO-101", None, "import", self.branch["id"]),
        )
        self.assertEqual(j.reference, "PO-444")
        self.assertFalse(j.notes or j.booking or j.quote_id)
        self.assertEqual(result["local"], [j.pk])
        self.assertTrue(Task.objects.filter(shipment=j, title="Local import check").exists())
        self.receive(x, p, status=409)
        self.assertEqual(OfficeArrival.objects.count(), 1)
        self.use(self.owner, self.workspace)
        origin = self.call("get", f"transfers/{x['id']}")
        self.assertEqual(origin["receipt"], result["receipt"])
        self.assertNotIn("arrival", origin)
        self.assertNotIn("Local buyer", str(origin))
        self.assertEqual(origin["local"], [self.job["id"]])

    def test_matching_hbl_and_local_party_supplement_only_missing_fields(self):
        x = self.publish(self.draft(fields=["master"]))
        match = self.existing(hbl="HO-101", goods="Textiles", consignee="Local company")
        hints = self.call("get", f"transfers/{x['id']}/matches")["hints"][0]
        self.assertEqual(hints["choices"][0]["signals"], ["house", "goods"])
        self.read(x, status=400)
        self.read(x, [self.map_row(shipment=match["id"])], 400)
        rows = [self.map_row(shipment=match["id"], shipper="Our supplier")]
        p = self.read(x, rows)
        self.assertEqual(p["rows"][0]["action"], "complete")
        self.assertNotIn("consignee", p["rows"][0]["adds"])
        Shipment.objects.filter(pk=match["id"]).update(version=5)
        self.receive(x, p, rows, 409)
        result = self.receive(x, self.read(x, rows), rows)
        self.assertEqual(result["local"], [match["id"]])
        j = Shipment.objects.get(pk=match["id"])
        self.assertEqual(
            (j.consignee, j.shipper, j.packages, j.reference),
            ("Local company", "Our supplier", 20, ""),
        )

    def test_actual_difference_cannot_overwrite_or_duplicate_existing_job(self):
        x = self.publish(self.draft())
        self.existing(reference="PO-444", goods="Samples", packages=90)
        p = self.read(x)
        self.assertTrue(p["confirmation"])
        self.receive(x, p, status=400)
        existing = self.existing(hbl="HO-101", weight=333)
        self.read(x, [self.map_row(shipment=existing["id"])], 400)
        self.receive(x, p, status=400, checked=True)
        self.assertEqual(Shipment.objects.get(pk=existing["id"]).weight, 333)

    def test_reception_is_atomic_and_requires_current_permission_and_person(self):
        self.source_job()
        x = self.publish(self.draft(kind="consol", source=self.master["id"]))
        rows = [self.map_row(), self.map_row(2)]
        self.read(x, status=400)
        self.read(x, [rows[0], rows[0]], 400)
        p = self.read(x, rows)
        with patch("ops.handover.arrival.associate", side_effect=ValidationError("Receipt failed")):
            self.receive(x, p, rows, 400)
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        self.assertEqual(OfficeTransfer.objects.get().state, "sent")
        from ops.models import Membership

        Membership.objects.create(user=self.operator, workspace=self.remote, role="ops")
        self.use(self.operator, self.remote)
        self.receive(x, p, rows, 400)
        self.use(self.owner, self.remote)
        Customer.objects.filter(pk=self.branch["id"]).update(version=3)
        self.receive(x, p, rows, 409)
        p = self.read(x, rows)
        self.call("post", self.endpoint + "/close", self.proof, version=3)
        self.receive(x, p, rows, 409)
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())

    def test_accepted_correction_compares_instead_of_replacing_existing_facts(self):
        other = self.source_job("HO-100", weight="88.5", reference="Separate")
        first = self.publish(self.draft(source=other["id"]))
        prior = self.receive(first, self.read(first))["local"][0]
        self.use(self.owner, self.workspace)
        x = self.publish(self.draft())
        accepted = self.receive(x, self.read(x))
        target = accepted["local"][0]
        self.assertNotEqual(prior, target)

        def facts():
            return list(
                Shipment.objects.filter(workspace=self.remote)
                .order_by("pk")
                .values_list("id", "hbl", "weight", "version")
            )

        self.call("patch", f"shipments/{target}", dict(weight="281.7"), version=1)
        before = facts()
        self.assertEqual(
            [(i, hbl, str(w), v) for i, hbl, w, v in before],
            [(prior, "HO-100", "88.500", 1), (target, "HO-101", "281.700", 2)],
        )
        self.use(self.owner, self.workspace)
        source = self.call("get", f"shipments/{self.job['id']}")
        self.call(
            "patch", f"shipments/{source['id']}", dict(weight="300"), version=source["version"]
        )
        new = self.publish(self.draft(previous=x["id"]))
        hints = self.call("get", f"transfers/{new['id']}/matches")["hints"][0]
        self.assertIn("previous", hints["choices"][0]["signals"])
        self.assertEqual(hints["choices"][0]["id"], target)
        self.read(new, status=400)
        self.read(new, [self.map_row(shipment=prior)], status=400)
        rows = [self.map_row(shipment=target)]
        p = self.read(new, rows)
        self.assertEqual(p["rows"][0]["differences"]["weight"], ["281.700", "300.000"])
        self.receive(new, p, rows, 400)
        self.assertEqual(facts(), before)
        corrected = self.receive(new, p, rows, checked=True)
        self.assertEqual(corrected["local"], [target])
        self.assertEqual(facts(), before)
        self.assertEqual(Shipment.objects.get(pk=prior).inbound_transfers.count(), 1)
        j = Shipment.objects.get(pk=target)
        self.assertEqual(j.inbound_transfers.count(), 2)

        # The first received job has never been edited locally.
        self.use(self.owner, self.workspace)
        old_source = self.call("get", f"shipments/{other['id']}")
        self.call(
            "patch", f"shipments/{other['id']}", dict(weight="93.25"), version=old_source["version"]
        )
        former = self.publish(self.draft(source=other["id"], previous=first["id"]))
        earlier_rows = [self.map_row(shipment=prior)]
        preview = self.read(former, earlier_rows)
        self.assertEqual(preview["rows"][0]["differences"]["weight"], ["88.500", "93.250"])
        self.assertEqual(facts(), before)
        agreed = self.receive(former, preview, earlier_rows, checked=True)
        self.assertEqual(agreed["local"], [prior])
        self.assertEqual(facts(), before)
        for pk, ids in ((prior, [first["id"], former["id"]]), (target, [x["id"], new["id"]])):
            self.assertEqual(
                list(
                    Shipment.objects.get(pk=pk)
                    .inbound_transfers.order_by("pk")
                    .values_list("transfer_id", flat=True)
                ),
                ids,
            )

    def test_special_cargo_requires_local_verification_before_matching(self):
        from ops.models import CargoLine

        source = Shipment.objects.get(pk=self.job["id"])
        source.category = "valuable"
        source.save()

        def evidence(j):
            CargoLine.objects.create(
                workspace=j.workspace,
                shipment=j,
                goods=j.goods,
                category="valuable",
                packages=20,
                weight="278.9",
                volume="5.13",
                clearance_ref="Local review",
            )

        evidence(source)
        x = self.publish(self.draft())
        self.read(x, status=400)
        match = self.existing(
            hbl="HO-101",
            goods=source.goods,
            shipper=source.shipper,
            consignee=source.consignee,
            category="valuable",
            packages=20,
            weight="278.9",
            volume="5.13",
        )
        rows = [self.map_row(shipment=match["id"])]
        self.read(x, rows, 400)
        evidence(Shipment.objects.get(pk=match["id"]))
        self.receive(x, self.read(x, rows), rows)

    def test_all_transport_modes_support_local_receipt_without_advancing_operations(self):
        for idx, (mode, unit) in enumerate(
            [
                ("ocean", "LCL"),
                ("air", "LOOSE"),
                ("rail", "WAGON"),
                ("river", "BREAK"),
                ("road", "LTL"),
                ("multimodal", "PALLET"),
                ("parcel", "BAG"),
            ]
        ):
            with self.subTest(mode=mode):
                self.use(self.owner, self.workspace)
                ports = {"origin": "PVG", "destination": "LAX"} if mode == "air" else {}
                source = self.source_job(
                    "", mode=mode, consol=None, equipment=unit, reference="RF-" + str(idx), **ports
                )
                x = self.publish(self.draft(source=source["id"], fields=["parties", "references"]))
                direction = ("import", "transit", "cross_trade")[idx % 3]
                p = self.read(x, direction=direction)
                result = self.receive(x, p, direction=direction)
                job = Shipment.objects.get(workspace=self.remote, pk=result["local"][0])
                self.assertEqual(
                    (job.equipment, job.mode, job.direction, job.stage),
                    (unit, mode, direction, "draft"),
                )
