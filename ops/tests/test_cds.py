# SPDX-FileCopyrightText: 2026 yangbobo2021
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import override_settings

from ops.borders.models import Filing
from ops.cds import schemas
from ops.cds.compare import compare
from ops.cds.declaration import basis, build
from ops.cds.models import CDSTransmission

from .cds import CDSCase, offline_contract


class ContractTests(CDSCase):
    def test_generate_import_xml_and_reject_wrong_declaration_values(self):
        self.ready()
        d = {**self.preview(), **self.note}
        for original, other in (
            ("98.5</Item", "98.55</Item"),
            ("49019911", "49019999"),
            ("GB123456789001", "GB123456789003"),
            ("AA17", "AA16"),
            ("9.55</Net", "5.5</Net"),
            ("IMA</Type", "EXA</Type"),
            ("CN</Country", "DE</Country"),
            ("000</Current", "EEE</Current"),
        ):
            with self.subTest(field=original):
                self.assertIn(original, d["xml"])
                self.add("cds-transmissions", dict(d, xml=d["xml"].replace(original, other)), 400)
        self.add("cds-transmissions", dict(d, api_version="2.0"), 400)
        self.add("cds-transmissions", dict(d, xml="<MetaData/>"), 400)
        m = self.add("cds-transmissions", d)
        old = self.extra(m)
        self.assertEqual(old["facts"]["items"], 1)
        self.assertEqual(old["environment"], "production")
        self.assertEqual(old["facts"]["trader"], "GB123456789001")
        self.assertEqual(self.view(self.f)["downloads"], [])
        self.send(self.f, code=400)
        self.act(self.f, "abandon", self.note, 400)
        self.add("cds-transmissions", d, 400)
        self.act(m, "review", self.post, 400)
        self.approve(m, 400, confirmed=False)
        self.approve(m)
        self.assertEqual(self.extra(m)["state"], "approved")
        self.act(m, "recall", self.note)
        self.assertEqual(self.extra(m)["state"], "withdrawn")
        self.assertTrue(self.view(self.f)["downloads"])
        self.assertEqual(self.extra(self.f)["state"], "approved")

    def test_export_draft_checks_exporter_and_direction(self):
        self.ready()
        e, h, goods = basis(Filing.objects.get())
        e["flow"] = "export"
        goods[0]["procedure"] = "1000"
        h["DECL"] = "EX"
        body = build(e, h, goods)
        self.assertIn("<Exporter>", body)
        self.assertNotIn("<Importer>", body)
        tree = schemas.parse(body)
        schemas.validate(tree, "1.0")
        self.assertEqual(compare(tree, e, h, goods)["type_code"], "EXA")

    def test_schema_missing_or_changed_evidence_blocks_processing(self):
        self.ready()
        d = {**self.preview(), **self.note}
        with (
            TemporaryDirectory() as folder,
            override_settings(CDS_SCHEMAS=Path(folder)),
            patch(
                "ops.cds.schemas.schema",
                side_effect=lambda v, n: schemas.compile_schema(Path(folder), v, n),
            ),
        ):
            self.add("cds-transmissions", d, 400)
        m = self.add("cds-transmissions", d)
        CDSTransmission.objects.filter(pk=m["id"]).update(checksum="0" * 64)
        self.approve(m, 409)
        self.act(self.p, "withdraw", self.note)
        self.approve(m, 400)

    def test_training_isolated_from_production(self):
        self.training()
        if self.active_schema and not (schemas.directory() / "2.0" / "schemas").is_dir():
            with patch("ops.cds.schemas.schema", return_value=offline_contract()):
                m = self.stage("2.0", True)
        else:
            m = self.stage("2.0", True)
        self.assertEqual(self.extra(m)["environment"], "sandbox")
        self.assertEqual(self.extra(m)["state"], "approved")
