# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
import hashlib
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook

from ops.air.guards import waybill_code
from ops.air.models import AirAdvice, AirBooking, AirFile, Flight, Hop
from ops.models import Charge, Consol, Shipment

from .test_airservice import AirTargetCase

HEADER = "customer,hawb,kind,shipper,consignee,pieces,weight,volume,goods,category,equipment,quantity,shipment"


class AdviceCase(AirTargetCase):
    def setUp(self):
        super().setUp()
        self.route["direction"] = "import"

    def manifest(self, house="PA-770", **changes):
        fields = [
            "Mirasol Air",
            house,
            "house" if house else "direct",
            "Ship",
            "Luce",
            "12",
            "120",
            "1.200",
            "Books",
            "general",
            "LOOSE",
            "1",
            "",
        ]
        row = {**dict(zip(HEADER.split(","), fields, strict=True)), **changes}
        return HEADER + "\n" + ",".join(row.values())

    def sector(self, code="PN201", start="PVG", end="FRA", depart=6, arrive=19):
        return dict(
            code=code,
            origin=start,
            destination=end,
            depart=self.t(depart),
            arrive=self.t(arrive),
            carrier="Pine Air",
        )

    def data(self, n=1, **kw):
        return dict(
            dict(
                mawb=waybill_code("905", 800 + n),
                carrier="Pine Air",
                prealert=f"AD-{n}",
                origin_agent="PVG Agent",
                destination_agent="FRA Agent",
                pieces=12,
                weight="120",
                volume="1.2",
                manifest=self.manifest("PA-" + str(n)),
                sectors=[self.sector()],
                confirmation="Confirmed allocations",
            ),
            **kw,
        )

    def read(self, code=200, **kw):
        return self.add("air-files", self.data(**kw), code, "read-advice")

    def receipt(self, **kw):
        return dict(
            self.read(**kw)["preview"]["options"][0]["values"], evidence="Manifest verified"
        )

    def accept(self, values, code=201, key=None):
        return self.add(
            "air-files", values, code, "import-advice", HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )


class AdviceTests(AdviceCase):
    def test_csv_reuse_quoted_job_plus_new_house_without_inventory_or_uplift(self):
        a = self.quoted()
        manifest = (
            self.manifest("HA-200", consignee="Mirasol Air", shipment=a["number"])
            + "\n"
            + self.manifest("HC-3").splitlines()[1]
        )
        choice = self.receipt(manifest=manifest, pieces=24, weight="240", volume="2.4")
        self.assertFalse(AirFile.objects.exists())
        self.assertFalse(Consol.objects.exists())
        self.assertFalse(Flight.objects.exists())
        key = str(uuid4())
        answer = self.accept(choice, key=key)
        self.assertEqual(self.accept(choice, key=key), answer)
        self.assertEqual(Charge.objects.count(), 2)
        self.assertEqual(Shipment.objects.count(), 2)
        job = Shipment.objects.get(pk=a["id"])
        self.assertEqual((job.hbl, job.packages, job.shipper), ("HA-200", 12, "Ship"))
        self.assertEqual(Shipment.objects.filter(stage="draft").count(), 2)
        self.assertFalse(Flight.objects.get().inventory)
        self.assertEqual(Flight.objects.get().weight, 0)
        self.assertTrue(Hop.objects.get().partner)
        self.assertIsNone(Hop.objects.get().depart)
        self.assertEqual(AirBooking.objects.get().state, "confirmed")
        self.assertEqual(
            AirAdvice.objects.get().checksum, hashlib.sha256(manifest.encode()).hexdigest()
        )
        self.assertEqual([r["new"] for r in AirAdvice.objects.get().rows], [False, True])
        self.assertEqual(
            self.call("get", "shipments/" + str(job.pk))["air_plan"]["eta"], self.day(19)
        )
        self.assertEqual(
            self.call("get", "performance", dict(report="air", group="booked_by"))["groups"][0][
                "key"
            ],
            "partner",
        )
        self.assertEqual(self.view(answer)["downloads"][0]["key"], "manifest")
        next_actions = self.call("get", "decisions", dict(group="air"))["results"]
        self.assertTrue(any("代理" in r["label"][0] for r in next_actions))
        self.read(400)

    def test_xlsx_direct_chinese_manifest_original_scope_and_integrity(self):
        book = Workbook()
        book.active.append(
            "客户 分单号 运单类型 发货人 收货人 件数 毛重 体积 品名 货类 装载单元 单元数量".split()
        )
        book.active.append(
            [
                self.customer["number"],
                None,
                "直单",
                "安泰",
                "李氏",
                12,
                120,
                1.2,
                "纺织品",
                "普货",
                "LOOSE",
                1,
            ]
        )
        binary = BytesIO()
        book.save(binary)
        book.close()
        source = "xlsx:" + base64.b64encode(binary.getvalue()).decode()
        choice = self.receipt(manifest=source)
        file = self.accept(choice)
        job = Shipment.objects.get()
        self.assertEqual((job.mode, job.direction, job.equipment), ("air", "import", "LOOSE"))
        self.assertTrue(job.direct)
        self.assertEqual(job.hbl, "")
        self.assertEqual(job.customer_id, self.customer["id"])
        self.assertEqual((job.packages, job.weight, job.volume), (12, 120, Decimal("1.2")))
        self.assertEqual(job.consol.mbl, self.data()["mawb"])
        self.assertEqual((job.shipper, job.consignee), ("安泰", "李氏"))
        self.assertEqual(AirAdvice.objects.get().rows[0]["waybill"], self.data()["mawb"])
        url = "/api" + file["link"] + "/download/manifest/?version=1"
        reply = self.client.get(url)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.content, binary.getvalue())
        self.use(self.member("sales"), self.workspace)
        self.assertFalse(self.view(file)["downloads"])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.use(self.owner, self.workspace)
        AirAdvice.objects.update(source=b"changed")
        self.assertEqual(self.client.get(url).status_code, 409)
        self.use(self.owner, self.remote)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_existing_house_reuse_and_row_conflicts_never_replace_data(self):
        c = self.create(
            "shipments",
            dict(
                **self.route,
                customer=self.customer["id"],
                equipment="LOOSE",
                quantity=1,
                hbl="PA-770",
                shipper="Ship",
                consignee="Luce",
                goods="Books",
                weight="120",
                volume="1.2",
                packages=12,
            ),
        )
        for attrs in (
            dict(weight="119"),
            dict(shipper="Unknown"),
            dict(customer="Unlisted"),
            dict(shipment="S-999"),
            dict(category="fresh"),
            dict(quantity="2"),
        ):
            err = self.read(400, manifest=self.manifest(**attrs))
            self.assertIn("第 2 行", str(err))
        self.read(400, pieces=34)
        self.assertFalse(AirAdvice.objects.exists())
        self.assertEqual(Shipment.objects.get().shipper, "Ship")
        self.accept(self.receipt(manifest=self.manifest()))
        self.assertEqual(Shipment.objects.get().pk, c["id"])

    def test_source_lock_same_name_duplicate_proposal_and_change(self):
        a = self.update(self.quoted(), packages=12)
        checked = self.read()
        self.assertIn(a["number"], str(checked["preview"]["options"][0]["sections"]))
        choice = self.receipt()
        self.accept(dict(choice, manifest=self.manifest("H2")), 409)
        self.use(self.member("ops"), self.workspace)
        self.accept(choice, 400)
        self.use(self.owner, self.workspace)
        self.call("patch", "customers/" + str(self.customer["id"]), dict(contact="Changed"), 200, 1)
        self.accept(choice, 409)
        self.assertEqual(Shipment.objects.count(), 1)
        self.assertFalse(Flight.objects.exists())

    def test_multi_sector_prealert_reuses_local_flight_without_spending_its_capacity(self):
        first = self.flight("PN205", "PVG", "DOH", 4, 13)
        second = self.sector("PN335", "DOH", "FRA", 22, 32)
        self.read(
            400, sectors=[dict(flight=first["id"]), self.sector("PN335", "DOH", "FRA", 14, 25)]
        )
        self.read(400, sectors=[dict(flight=first["id"], **self.sector())])
        self.read(400, sectors=[self.sector("PN205", "PVG", "DOH", 4, 14)])
        self.accept(self.receipt(sectors=[dict(flight=first["id"]), second]))
        self.assertEqual(self.extra(first)["remaining"]["pieces"], 24)
        self.assertEqual(Flight.objects.count(), 2)
        self.assertEqual(AirBooking.objects.get().hops.count(), 2)
        new = self.act(
            first, "impact", dict(operation="reschedule", arrive=self.t(16), evidence="Delay")
        )["preview"]["options"][0]
        self.assertNotIn("需改配", str(new))
        self.act(first, "apply", new["values"])
        b = AirBooking.objects.get()
        self.assertTrue(b.review)
        booking = dict(link="/work/air-bookings/" + str(b.pk))
        self.act(booking, "check", dict(evidence="Agent confirmed"))
        self.act(booking, "cancel", dict(evidence="Taken back"))
        self.assertEqual(self.extra(first)["remaining"]["pieces"], 24)
        self.assertFalse(Hop.objects.filter(active=True).exists())

    def test_tracking_only_flight_never_offered_or_reused_as_capacity(self):
        self.accept(self.receipt(manifest=self.manifest("")))
        f = Flight.objects.get()
        only = dict(link="/work/flights/" + str(f.pk))
        self.assertFalse(self.extra(only)["inventory"])
        self.assertNotIn("capacity", [v["code"] for v in self.view(only)["commands"]])
        self.setup_file()
        picks = self.act(self.file, "plan", self.routing())["preview"]["options"]
        self.assertEqual(picks, [])
        self.act(self.file, "request", self.book_data([dict(id=f.pk)]), 400)
        self.accept(self.receipt(n=2, manifest=self.manifest("AD-902")))
        self.assertEqual(Flight.objects.count(), 1)
        self.assertEqual(AirBooking.objects.count(), 2)

    def test_mismatch_rows_and_foreign_master_do_not_write(self):
        self.read(400, manifest="xlsx:not-a-valid-sheet")
        self.read(400, manifest=self.manifest(category="medical"))
        self.read(400, manifest=self.manifest(goods="=125"))
        self.read(400, manifest=self.manifest("") + "\n" + self.manifest("ZZ").splitlines()[1])
        self.read(400, manifest=self.manifest() + "\n" + self.manifest().splitlines()[1])
        self.read(400, mawb="917-99999999")
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(AirFile.objects.exists())

    def test_independent_allotment_after_prealert_and_agent_rerouting(self):
        self.accept(self.receipt())
        f = Flight.objects.get()
        row = dict(link=f"/work/flights/{f.pk}")
        booked = AirBooking.objects.get()
        partner = dict(link=f"/work/air-bookings/{booked.pk}")
        self.act(
            row,
            "allot",
            dict(
                pieces=12,
                weight="120",
                volume="1.2",
                aircraft="A330",
                reference="Separate allocation",
                cutoff=self.t(4),
            ),
        )
        self.assertTrue(self.extra(row)["inventory"])
        self.assertEqual(self.extra(row)["remaining"]["pieces"], 12)
        self.setup_file(direct=True)
        local = self.book([dict(id=f.pk)])
        self.assertEqual(self.extra(row)["remaining"]["pieces"], 0)
        reschedule = self.act(row, "impact", dict(operation="cancel", evidence="Flight cancelled"))[
            "preview"
        ]["options"][0]
        self.act(row, "apply", reschedule["values"])
        self.assertTrue(self.extra(local)["review"])
        self.assertTrue(self.extra(partner)["review"])
        affected = self.call("get", f"flight-recovery/{f.pk}")["waiting"]
        self.assertEqual(
            {i["id"]: i["blocked"] for i in affected}, {local["id"]: "", booked.pk: "partner"}
        )
        old = self.act(
            partner,
            "agent-change",
            dict(prealert="New", sectors=[self.sector("PN191")], evidence="Agent confirmed"),
        )["preview"]["options"][0]["values"]
        self.flight("PN191", at=6, eta=19)
        self.act(partner, "agent-apply", old, 409)
        new = self.act(
            partner,
            "agent-change",
            dict(prealert="Update 2", sectors=[self.sector("PN191")], evidence="Agent confirmed"),
        )["preview"]["options"][0]["values"]
        self.act(partner, "agent-apply", new)
        self.assertFalse(self.extra(partner)["review"])
        self.assertTrue(self.extra(local)["review"])
        replacement = Flight.objects.get(code="PN191")
        self.assertEqual(
            self.extra(dict(link=f"/work/flights/{replacement.pk}"))["remaining"]["pieces"], 24
        )
        self.assertTrue(Hop.objects.get(booking=booked, active=True).partner)
        self.assertEqual(AirAdvice.objects.get().route[0]["code"], "PN201")
        self.assertNotIn("agent-change", {item["code"] for item in self.view(local)["commands"]})

    def test_exact_house_import_creates_draft_rule_once_and_leaves_limits_intact(self):
        from ops.models import Rule, Task

        rule = Rule.objects.create(
            workspace=self.workspace, title="Check airwaybill", stage="draft"
        )
        inputs = self.receipt(manifest=self.manifest(""))
        key = str(uuid4())
        self.accept(inputs, key=key)
        self.accept(inputs, key=key)
        self.assertEqual(Task.objects.filter(source=f"rule-{rule.pk}").count(), 1)
        j = Shipment.objects.get()
        self.assertEqual(j.stage, "draft")
        self.advance("departed", {"id": j.pk}, 400)
        self.advance("booked", {"id": j.pk})
        self.advance("departed", {"id": j.pk}, 400)
