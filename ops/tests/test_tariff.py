# SPDX-FileCopyrightText: 2026 yangbobo2021
import gzip
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from rest_framework.exceptions import ValidationError

from ops.models import CargoLine, Role, Shipment, Stage, Task
from ops.ownership.models import DutySpan
from ops.tariff.decisions import validate
from ops.tariff.models import Classification, CodeBinding, TariffBook, TariffItem

from .customs import CustomsCase


class TariffTests(CustomsCase):
    def test_schedule_review_integrity_and_edition_order(self):
        for bad in [
            "",
            "a,b",
            self.source["data"] + "49.01,Other,,,0,\n",
            "code,description,hierarchy,unit,usable,note\n01,Parent,,,0,",
        ]:
            self.add("tariff-books", dict(self.source, data=bad), 400)
        self.assertEqual(TariffItem.objects.count(), 0)
        b = self.add("tariff-books", self.source)
        self.assertEqual(
            gzip.decompress(bytes(TariffBook.objects.get().archive.payload)).decode(),
            self.source["data"],
        )
        self.add("tariff-books", self.source, 400)
        self.add("tariff-books", dict(self.source, jurisdiction="JP", edition="S3"), 400)
        self.act(b, "review", self.ok, 400)
        self.assertNotIn("item", self.candidates()[0]["values"])
        newer = self.tariff(edition="S2")
        self.review(b, 400)
        self.assertEqual(self.call("get", "work/tariff-items", {"book": newer["id"]})["count"], 4)
        self.use(self.owner, self.remote)
        self.call("get", b["link"][1:], status=404)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", newer["link"][1:], status=403)

    def test_corrected_candidate_is_scoped_approved_and_learned(self):
        book = self.tariff()
        self.use(self.broker, self.workspace)
        options = self.candidates()
        d = {**options[0]["values"], **self.support}
        self.assertEqual(d["item"], self.item(book))
        other = self.item(book, "4901992200")
        self.add("classifications", dict(d, item=other), 400)
        c = self.add("classifications", dict(d, item=other, correction="Reviewed binding"))
        self.assertEqual(self.candidates()[0]["values"]["item"], d["item"])
        self.act(c, "review", self.ok, 403)
        self.review(c)
        self.add("classifications", d, 409)
        second = self.candidates(sku="REF-2")[0]
        self.assertEqual(second["values"]["item"], other)
        self.assertIn(c["number"], str(second))
        self.assertIn("kNN", self.extra(c)["algorithm"])
        another = self.create("customers", {"name": "Other"})
        isolated = self.candidates(owner=another["id"])
        self.assertEqual(isolated[0]["values"]["item"], d["item"])
        self.assertNotIn(c["number"], str(isolated))
        self.assertNotIn(
            "item",
            self.candidates(name="蓝宝石", material="陶土", purpose="观赏", sku="NEW")[0]["values"],
        )
        self.assertEqual(
            self.candidates(name="软质橡胶", material="橡胶", purpose="鞋材", sku="B")[0]["values"][
                "item"
            ],
            self.item(book, "4000113300"),
        )
        manual = {**d, "snapshot": "", "correction": "New specifications received"}
        new = self.add("classifications", manual)
        parallel = self.add("classifications", manual)
        self.act(new, "review", self.ok, 400)
        self.review(new)
        self.review(parallel, 400)
        self.review(parallel, result="decline")
        self.assertEqual(self.extra(c)["state"], "superseded")
        self.assertEqual(self.extra(new)["prior"], c["id"])

    def test_jurisdiction_suffix_direction_and_special_permits(self):
        b = self.tariff()
        c = self.classify()
        no_match = self.candidates(jurisdiction="US")[0]
        self.assertIn(c["number"], str(no_match))
        self.assertNotIn("item", no_match["values"])
        self.assertNotIn("HS differs", str(no_match))
        usa = self.tariff(
            code="OTHER", jurisdiction="US", data=self.source["data"].replace("1100", "1101")
        )
        options = self.candidates(jurisdiction="US")
        self.assertIn("National suffix differs", str(options[0]))
        self.assertEqual(options[0]["values"]["item"], self.item(usa, "4901991101"))
        d = {
            **self.goods,
            **self.support,
            "item": self.item(b),
            "valid_until": self.expiry,
            "sku": "REG",
        }
        for diff in [
            dict(flow="export"),
            dict(item=self.item(b, "4901")),
            dict(jurisdiction="US"),
            dict(category="bonded"),
            dict(kind="ruling"),
            dict(valid_until="2099-01-01"),
        ]:
            self.add("classifications", dict(d, **diff), 400)
        v = self.add(
            "classifications",
            dict(
                d,
                category="bonded",
                permits="Facility reference",
                kind="ruling",
                reference="Official test notice",
            ),
        )
        self.review(v)
        row = Classification.objects.get(pk=v["id"])
        with self.assertRaises(ValidationError):
            validate(
                row, row.owner, "GB", "import", self.today.replace(year=self.today.year + 2, day=1)
            )

    def test_bind_locked_cargo_and_recall_open_jobs(self):
        self.tariff()
        c = self.classify()
        other = self.create("customers", {"name": "Other"})
        self.bind(c, self.cargo(self.job(customer=other["id"])), code=400)
        self.bind(c, self.cargo(self.job(), sku="OTHER"), code=400)
        self.bind(c, self.cargo(self.job(destination="USJFK")), code=400)
        job = self.job()
        cargo = self.cargo(job)
        self.bind(c, cargo, True)
        self.bind(c, cargo, True, 400)
        entry = CodeBinding.objects.get()
        self.assertEqual(entry.previous, "490199")
        self.assertEqual(entry.cargo.hs_code, "4901991100")
        self.assertEqual(entry.cargo_version, entry.cargo.version)
        locked = self.job()
        target = self.cargo(locked)
        Shipment.objects.filter(pk=locked["id"]).update(stage=Stage.ARRIVED)
        self.bind(c, target, True, 400)
        self.bind(c, target, False)
        self.assertEqual(CargoLine.objects.get(pk=target["id"]).hs_code, "490199")
        self.tariff(edition="S2")
        self.assertEqual(self.extra(c)["state"], "expired")
        self.bind(c, target, False, 400)
        tasks = Task.objects.filter(work_link=c["link"], managed=True, completed_at=None)
        self.assertEqual(tasks.count(), 2)
        replacement = self.classify()
        self.bind(replacement, cargo)
        self.assertEqual(tasks.count(), 1)
        link = CodeBinding.objects.get(cargo_id=target["id"])
        self.act(c, "release", dict(binding=link.pk, evidence="Agent to replace"))
        self.assertFalse(tasks.exists())

    def test_official_response_formats_explicit_sources_and_failures(self):
        args = [
            "--workspace",
            str(self.workspace.pk),
            "--actor",
            self.broker.username,
            "--edition",
            "v1",
            "--flow",
            "import",
            "--valid-from",
            self.date,
            "--valid-until",
            self.expiry,
            "--evidence",
            "Official source tested",
        ]

        def run(*extra):
            call_command("sync_tariff", *args, *extra, stdout=io.StringIO())

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.json"
            opts = ["--hts-json", str(path), "--source", "Test archive"]
            for raw in ["xxx", "{}", '[{"indent":1}]']:
                path.write_text(raw)
                with self.assertRaises(CommandError):
                    run(*opts)
            path.write_text(
                json.dumps(
                    [
                        dict(indent="0", htsno="4901", description="<b>Books</b>", units=[]),
                        dict(indent=1, htsno="", description="Subheading", units=[]),
                        dict(
                            indent=2,
                            htsno="4901.99.22.00",
                            description="Other",
                            units=["kg"],
                            footnotes=[{}],
                        ),
                    ]
                )
            )
            run(*opts)
            entry = TariffItem.objects.get(usable=True)
            self.assertEqual(entry.hierarchy, "Books / Subheading")
            self.assertEqual(entry.book.jurisdiction, "US")
            duty = DutySpan.objects.get(
                workspace=self.workspace, resource="tariffbook", target=entry.book.pk, until=None
            )
            self.assertIn(duty.capacity, ("review", "dispatch"))
            if duty.capacity == "review":
                self.assertNotEqual(duty.owner_id, entry.book.author_id)
            self.assertEqual(entry.code, "4901992200")
            self.assertEqual(entry.detail["notes"], 1)
        attrs = dict(
            goods_nomenclature_item_id="4901991100", description="Printed", declarable=True
        )
        links = dict(
            chapter=dict(data=None),
            heading=dict(data={"type": "heading", "id": "99"}),
            ancestors=dict(data=[]),
            import_measures=dict(data=[{"type": "measure", "id": "m"}]),
        )
        payload = dict(
            data=dict(id="test", attributes=attrs, relationships=links),
            included=[
                dict(type="heading", id="99", attributes={"description": "Test heading"}),
                dict(
                    type="measure",
                    id="m",
                    relationships=dict(measure_type=dict(data=dict(type="kind", id="T"))),
                ),
                dict(type="kind", id="T", attributes=dict(description="Test measure")),
            ],
        )
        with patch(
            "ops.management.commands.sync_tariff.read_uk", return_value=json.dumps(payload).encode()
        ):
            with self.assertRaises(CommandError):
                run("--uk-code", "4901991101")
            run("--uk-code", "4901991100")
        item = TariffItem.objects.get(book__jurisdiction="GB")
        self.assertEqual(item.book.state, "draft")
        self.assertEqual(item.detail["measures"], {"T": "Test measure"})
        self.assertIn("Test measure", str(self.call("get", f"work/tariff-items/{item.pk}")))
