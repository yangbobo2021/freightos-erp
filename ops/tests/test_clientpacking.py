# SPDX-FileCopyrightText: 2026 yangbobo2021
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from ops.models import Audit, CargoLine, Shipment, Task
from ops.portal.models import ClientLoad, LoadEdition
from ops.teamwork.access import requirements

from .portal import PortalCase


class ClientPacking(PortalCase):
    def setUp(self):
        super().setUp()
        self.job1 = self.job(consol=self.service["id"], booking="Booking", quantity=2)
        self.advance(self.job1, "booked")
        self.enter(permissions=["track", "packing"], scope="selected", jobs=[self.job1["id"]])
        self.path = "packing/" + str(self.job1["id"])
        self.item = dict(
            unit=1,
            country="cn",
            goods="灯具",
            packages=2,
            weight="100",
            net="85",
            length_cm="100",
            width_cm="100",
            height_cm="100",
            package_type="箱",
            marks="K-1",
            sku="000081",
        )
        self.lines = [
            self.item,
            dict(
                unit=2,
                country="JP",
                goods="Glass",
                packages=3,
                weight="150",
                net="128",
                volume="3",
                serial="F910",
                package_type="Cartons",
                marks="K-2",
            ),
        ]

    def latest(self):
        return self.retrieve(self.path)

    def prepare(self, lines=None, action="submit", code=200, reference="PL-90001"):
        state = self.latest()
        data = dict(
            load_version=state["load_version"],
            reference=reference,
            lines=lines or self.lines,
            note="KEEP DRY",
            action=action,
        )
        facts = self.post(self.path + "/preview", data, code, version=state["version"])
        if code == 200:
            data["checksum"] = facts["checksum"]
        return facts, data, state["version"]

    def send(self, lines=None, action="submit", code=200):
        _, data, version = self.prepare(lines, action)
        return self.post(self.path, data, code, version=version)

    def desk(self):
        return dict(
            link="/work/packing-plans/" + str(ClientLoad.objects.get(access=self.grant_model).pk)
        )

    def review(self, use="adopt", code=200, **kw):
        d = dict(
            use=use,
            job_version=self.latest()["version"],
            answer="Checked and received",
            evidence="INTERNAL",
        )
        return self.act(self.desk(), "review", dict(d, **kw), code)

    def labels(self, code=200, **kw):
        r = self.latest()
        d = dict(
            action="labels", first=1, last=5, digest=r["digest"], load_version=r["load_version"]
        )
        return self.post(self.path, dict(d, **kw), code, version=r["version"])

    def test_totals_dimensions_sources_and_piece_ranges(self):
        f, d, version = self.prepare()
        self.assertEqual(f["differences"], [])
        m = f["manifest"]
        self.assertEqual(
            m["totals"], dict(weight="250.000", net="213.000", packages=5, volume="5.000")
        )
        self.assertEqual(m["groups"][0]["volume"], "2.000")
        self.assertEqual(m["lines"][1]["first"], 3)
        self.assertEqual(m["lines"][1]["last"], 5)
        self.assertNotIn(self.service["mbl"], str(m))
        for diff in [
            dict(unit=3),
            dict(weight="10"),
            dict(volume="1"),
            dict(length_cm=None),
            dict(country="K"),
            dict(serial="f910"),
            dict(category="cold"),
            dict(box="UNDISCLOSED"),
        ]:
            self.prepare([dict(self.item, **diff), self.lines[1]], code=400)
        self.post(self.path, dict(d, note="Stale"), 409, version=version)
        self.assertFalse(ClientLoad.objects.exists())
        self.send(action="save")
        self.assertEqual(self.retrieve("packing?q=H-")["count"], 1)
        self.assertEqual(self.latest()["draft"][0]["sku"], "000081")
        self.call("get", self.desk()["link"][1:], status=404)
        self.post(self.path, d, 409, version=version)
        self.assertFalse(Task.objects.filter(source="packing-plans").exists())

    def test_mismatch_correction_adoption_and_printing_preserve_actual_stage(self):
        self.send([dict(self.item, weight="120"), self.lines[1]])
        task = Task.objects.get(source="packing-plans")
        self.assertIn("ops", requirements(task).roles)
        self.assertEqual(self.extra(self.desk())["differences"], ["weight"])
        self.review(code=400)
        self.advance(self.job1, "loaded", 400)
        self.act(self.desk(), "return", dict(answer="Check 20 kg"))
        self.assertEqual(self.latest()["history"][0]["answer"], "Check 20 kg")
        self.send()
        self.review(code=409, job_version=500)
        self.review()
        r = self.latest()
        self.assertTrue(r["valid"])
        self.assertEqual(r["revision"], 2)
        self.assertEqual(
            self.retrieve(self.path + "/editions/1")["manifest"]["totals"]["weight"], "270.000"
        )
        self.assertNotIn("INTERNAL", str(r))
        self.assertEqual(CargoLine.objects.count(), 2)
        row = CargoLine.objects.order_by("pk").first()
        self.assertEqual((row.planned_unit, str(row.net), row.marks), (1, "85.000", "K-1"))
        self.assertEqual(Shipment.objects.get().stage, "booked")
        self.assertFalse(Task.objects.filter(source="packing-plans", completed_at=None).exists())
        self.labels(409, digest="wrong")
        self.labels(400, last=6)
        self.labels(400, first=4, last=3)
        self.labels(first=2, last=4)
        audit = Audit.objects.get(action="packing_labels")
        self.assertEqual(audit.changes["first"], 2)
        self.retrieve(self.path + "/download/1", 409)
        file = self.retrieve(self.path + "/download/2")
        book = load_workbook(BytesIO(file))
        self.assertEqual(len(book.sheetnames), 3)
        self.assertIn("000081", list(book.worksheets[0].values)[2])
        self.assertNotIn(self.service["mbl"], str(list(book.worksheets[2].values)))
        self.advance(self.job1, "loaded")
        self.assertTrue(self.latest()["valid"])
        self.assertFalse(self.latest()["editable"])

    def test_different_actor_scope_retraction_and_stale_facts(self):
        j = self.job()
        self.retrieve("packing/" + str(j["id"]), 404)
        self.send()
        original = self.access, self.visitor
        self.enter(username="peer@example.org", permissions=["track", "packing"])
        self.assertIsNone(self.latest()["current"])
        self.send(code=409)
        self.retrieve(self.path + "/editions/1", 400)
        self.access, self.visitor = original
        self.review()
        row = CargoLine.objects.first()
        self.call("patch", f"cargo/{row.pk}", dict(sku="corrected"), 200, row.version)
        self.assertFalse(self.latest()["valid"])
        self.labels(409)
        self.act(self.desk(), "revoke", dict(answer="Update sku"))
        self.send()
        self.review(code=400)
        self.review(use="keep")
        self.assertTrue(self.latest()["valid"])
        self.assertEqual(CargoLine.objects.count(), 2)
        current = self.refresh(self.job1)
        self.call(
            "patch", f"shipments/{current['id']}", dict(weight="270"), 200, current["version"]
        )
        self.labels(409)
        self.assertFalse(self.latest()["valid"])
        self.retrieve(self.path + "/download/2", 409)
        self.act(self.desk(), "revoke", dict(answer="Updated weight"))
        self.act(self.desk(), "void", dict(answer="Customer discontinued"))
        self.advance(self.job1, "cancelled")
        self.assertFalse(self.latest()["valid"])

    def test_template_and_workbook_import_is_readonly_and_preserves_identifiers(self):
        file = self.retrieve("packing/template?lang=en")
        wb = load_workbook(BytesIO(file))
        sheet = wb.active
        columns = [v.value for v in sheet[1]]

        def send(code=200):
            content = BytesIO()
            wb.save(content)
            body = dict(
                load_version="0", file=SimpleUploadedFile("packing.xlsx", content.getvalue())
            )
            return self.post(
                self.path + "/preview",
                body,
                code,
                version=self.latest()["version"],
                format="multipart",
            )

        for item in self.lines:
            sheet.append([item.get(k) for k in columns])
        records = send()
        self.assertEqual(records["lines"][0]["sku"], "000081")
        self.assertEqual(records["lines"][0]["volume"], "2.000")
        sheet.cell(2, 3, "=1+1")
        send(400)
        self.assertFalse(ClientLoad.objects.exists())

    def test_special_review_and_original_verification(self):
        self.send([dict(self.item, category="valuable"), self.lines[1]])
        self.review(code=400)
        self.review(review="C-194")
        self.assertEqual(CargoLine.objects.get(category="valuable").clearance_ref, "C-194")
        LoadEdition.objects.update(manifest={})
        self.retrieve(self.path, 409)

    def test_withdrawal_and_permission_checks(self):
        self.send()
        r = self.latest()
        self.post(
            self.path,
            dict(action="withdraw", load_version=r["load_version"], note="Recount"),
            200,
            version=r["version"],
        )
        self.assertEqual(self.latest()["state"], "withdrawn")
        self.assertFalse(Task.objects.filter(source="packing-plans", completed_at=None).exists())
        self.access = self.grant(
            self.access, "change", scope="account", permissions=["track"], until=self.date(2)
        )
        self.retrieve(self.path, 403)
        self.retrieve("packing/template", 403)
        self.grant(
            self.access, "change", 400, permissions=["packing"], scope="account", until=self.date(2)
        )

    def test_absolute_temperature_and_piece_volume_rechecked_before_submit(self):
        cold = dict(self.item, category="cold", temp_min="-1", temp_max="4")
        for change in [
            dict(temp_min="-273.16"),
            dict(temp_min="-500", temp_max="-400"),
            dict(volume="1.995"),
        ]:
            self.prepare([dict(cold, **change), self.lines[1]], code=400)
        self.assertFalse(ClientLoad.objects.exists())
        saved = self.send([dict(cold, volume="2.000"), self.lines[1]])
        self.assertTrue(saved)
        self.review(review="Review C-47")
        line = CargoLine.objects.get(category="cold")
        self.assertEqual(
            (str(line.temp_min), str(line.temp_max), str(line.volume)), ("-1.00", "4.00", "2.000")
        )
