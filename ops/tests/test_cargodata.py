# SPDX-FileCopyrightText: 2026 yangbobo2021
"""All identifiers and entries are synthetic and carry no regulatory meaning."""

import json
from datetime import timedelta
from hashlib import sha256
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.continuity.handback import build
from ops.controls.cargo import HEADER
from ops.controls.models import CargoEdition
from ops.dossiers.declaration import checkpoint
from ops.dossiers.models import CertificateVersion, Handover
from ops.models import Membership, Role, Shipment, Task

from .air import GroundCase
from .containers import BoxCase
from .trade import TradeCase

ROW = "TEST-1,DEMO-A,FICTION,Test article,TEST,Office page 1"
FILE = HEADER + "\n" + ROW + "\n"
AUTHORIZE = dict(decision="accept", evidence="Confirmed with source owner")


class CargoCase(TradeCase):
    def edition(
        self, mode="ocean", jurisdiction="", data=FILE, approve=True, status=201, **changes
    ):
        body = dict(
            mode=mode,
            jurisdiction=jurisdiction,
            data=data,
            as_of=self.date(-10),
            review_by=self.date(30),
            publisher="Training source",
            evidence="Office review only",
            edition="V" + self.serial(),
        )
        row = self.add("cargo-editions", dict(body, **changes), status)
        if status == 201 and approve:
            self.activate(row)
        return row

    def activate(self, r, code=200):
        self.login(self.manager)
        self.act(r, "review", AUTHORIZE, code)
        self.login()

    def shipment(self, mode="ocean", area="DE", **changes):
        lane = dict(mode=mode, category="hazardous", goods="Test articles")
        if mode == "air":
            lane.update(origin="CNPVG", destination="DEFRA", equipment="LOOSE", direction="import")
        elif mode == "road":
            a, b = {"CN": ("CNSHA", "CNSZX"), "AU": ("AUSYD", "AUMEL"), "US": ("USLAX", "USNYC")}[
                area
            ]
            lane.update(origin=a, destination=b, equipment="LTL", direction="domestic")
        j = self.job(**dict(lane, **changes))
        self.line = self.cargo(j, clearance_ref="Recorded external review", net=220, marks="ST-1")
        return j

    def declaration(self, j, area="DE"):
        return self.certificate(j, kind="declaration", country="", jurisdiction=area)

    def supplied(self, j, positions=None, *, doc=None, **kw):
        doc = doc or self.document(j)
        line = self.line["id"]
        return dict(
            dict(
                original=doc["id"],
                travel=self.date(),
                reference="Training statement, authorized source",
                records=[
                    dict(
                        position=part + "-" + str(line),
                        key="TEST-1",
                        identifier="DEMO-A",
                        classification="FICTION",
                        group="TEST",
                        invoice="p1/row1",
                        basis="Confirmed original",
                    )
                    for part in positions or ["1-DE"]
                ],
            ),
            **kw,
        )

    def preview(self, c, d, status=200):
        result = self.act(c, "draft-declaration", d, status)
        if status == 200:
            row = result["preview"]["options"][0]
            self.assertIn("Test article", str(row["sections"]))
            return dict(row["values"], evidence="Permission to prepare")

    def approved(self, c, d):
        self.act(c, "prepare-declaration", self.preview(c, d))
        self.assertFalse(self.view(c)["content"]["prints"])
        self.act(c, "review", AUTHORIZE, 400)
        self.login(self.manager)
        self.act(c, "review", AUTHORIZE)
        self.login()

    def verified(self, j, c, d):
        self.approved(c, d)
        self.act(c, "file", dict(at=self.when(-5), reference="Filed", evidence="Receipt"))
        self.issued(c, self.document(j))
        self.verify(c)


class ReferenceTests(CargoCase):
    def test_authorized_import_independent_approval_and_review_baseline(self):
        a = self.edition(approve=False, data=FILE + ROW.replace("TEST-1", "TEST-2") + "\n")
        self.assertEqual(self.extra(a)["changes"], dict(added=2, removed=0, changed=0))
        self.act(a, "review", AUTHORIZE, 400)
        self.activate(a)
        data = (
            FILE.replace("Office page 1", "Office page 2") + ROW.replace("TEST-1", "TEST-3") + "\n"
        )
        b = self.edition(data=data, approve=False)
        self.assertEqual(self.extra(b)["checksum"], sha256(data.encode()).hexdigest())
        self.assertEqual(self.extra(b)["changes"], dict(added=1, removed=1, changed=1))
        lookup = self.act(b, "lookup", dict(key="test-1"))
        self.assertIn("Office page 1", str(lookup))
        self.assertIn("Office page 2", str(lookup))
        self.act(b, "lookup", dict(key="DUMMY"), 400)
        other = self.edition(approve=False)
        self.activate(b)
        self.activate(other, 400)
        self.assertEqual(CargoEdition.objects.get(pk=a["id"]).state, "superseded")
        self.assertEqual(CargoEdition.objects.get(state="active").pk, b["id"])
        self.assertEqual(self.extra(a)["changes"]["added"], 2)
        self.activate(self.edition(approve=False, as_of=self.date(-11)), 400)
        self.act(b, "withdraw", dict(evidence="No longer authorized"))
        self.assertFalse(CargoEdition.objects.filter(state="active").exists())

    def test_invalid_columns_duplicates_expired_dates_and_workspace_permissions(self):
        for data in (
            HEADER,
            ROW,
            FILE + ROW.lower(),
            FILE + "bad",
            FILE.replace("FICTION", ""),
            FILE.replace("TEST-1", "??"),
            FILE + "\x00",
            FILE + '"bad',
        ):
            self.edition(data=data, status=400)
        self.edition(review_by=self.date(-11), status=400)
        for kw in [dict(as_of=self.date(1)), dict(review_by=self.date(-1))]:
            self.activate(self.edition(approve=False, **kw), 400)
        edition = self.edition(edition="R1")
        self.edition(edition="r1", status=400)
        self.login(self.member(Role.AUDITOR))
        self.act(edition, "lookup", dict(key="TEST-1"))
        self.act(edition, "withdraw", dict(evidence="Not allowed"), 403)
        self.login(self.member(Role.SALES))
        self.call("get", edition["link"][1:], status=403)
        self.use(self.owner, self.remote)
        self.call("get", edition["link"][1:], status=404)


class DeclarationTests(CargoCase):
    def test_air_import_requires_current_edition_exact_entry_and_independent_original(self):
        from .boundary import watch_operations

        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        touched, operators = watch_operations(self)
        j = self.shipment("air")
        c = self.declaration(j)
        original = self.document(j)
        d = self.supplied(j, doc=original)
        self.act(c, "plan", {}, 400)
        self.act(c, "prepare", {}, 400)
        self.preview(c, d, 400)
        self.edition("air")
        for key, value in (
            ("key", "MISSING"),
            ("group", ""),
            ("identifier", "other"),
            ("classification", "unknown"),
        ):
            self.preview(c, dict(d, records=[dict(d["records"][0], **{key: value})]), 400)
        self.preview(c, dict(d, travel=self.date(31)), 400)
        self.preview(c, dict(d, original=self.document(j, verified=False)["id"]), 400)
        self.preview(c, dict(d, original=self.document(self.job())["id"]), 400)
        data = self.preview(c, d)
        self.act(c, "prepare-declaration", dict(data, reference="Another statement"), 409)
        self.approved(c, d)
        self.assertIn("航空托运人声明", str(self.view(c)["content"]["prints"]))
        self.act(c, "file", dict(at=self.when(-5), reference="F-1", evidence="Filed"))
        self.act(
            c,
            "reply",
            dict(
                at=self.when(-4),
                decision="issue",
                document=original["id"],
                reference="Same",
                issued=self.date(-1),
                effective=self.date(-1),
                signatory="Signer",
                evidence="Source reused",
            ),
            400,
        )
        self.issued(c, self.document(j))
        self.verify(c)
        self.assertTrue(self.extra(c)["fresh"])
        self.call(
            "post",
            f"documents/{original['id']}/archive",
            dict(reason="Replaced"),
            200,
            original["version"],
        )
        self.assertFalse(self.extra(c)["fresh"])
        self.assertEqual(self.extra(c)["state"], "recheck")
        self.assertFalse(self.view(c)["content"]["prints"])
        self.act(c, "withdraw", dict(evidence="Confirmed disposition"))
        self.assertEqual(self.extra(c)["state"], "revoked")
        self.assertIn("ops_certificate", touched)
        self.assertFalse(touched & operators, touched & operators)

    def test_sea_replacement_reopens_an_accepted_packet_and_preserves_issued_evidence(self):
        j = self.shipment(consol=self.service["id"], booking="Reserved")
        c = self.declaration(j)
        first = self.edition()
        d = self.supplied(j)
        self.verified(j, c, d)
        cert = CertificateVersion.objects.get()
        self.assertEqual(cert.catalogues.get().pk, first["id"])
        p = self.packet(j, purpose="carrier", gate="booked")
        row = next(x for x in self.suggest(p)["items"] if x["kind"] == "declaration")
        self.assertEqual(row["certificate"], c["id"])
        self.act(p, "list", dict(items=[row], evidence="Instruction"))
        self.submit(p)
        self.advance(j, "booked", 400)
        self.send(p, -2)
        self.answer(p, (self.extra(p)["items"][0]["id"], "accepted"), hours=-1)
        self.assertEqual(self.extra(p)["state"], "complete")
        job = Shipment.objects.get(pk=j["id"])
        with self.assertRaises(ValidationError):
            checkpoint(job, self.now - timedelta(minutes=65))
        checkpoint(job, self.now)
        self.advance(j, "booked")
        self.edition(data=FILE.replace("Test article", "Revised description"))
        self.assertEqual(self.extra(p)["state"], "change")
        self.assertEqual(self.extra(c)["state"], "recheck")
        self.assertFalse(self.extra(c)["fresh"])
        self.assertTrue(Task.objects.filter(work_link=c["link"], completed_at=None).exists())
        self.assertTrue(Handover.objects.get().receipts)
        self.assertEqual(CertificateVersion.objects.get().response, cert.response)
        self.bundle(p, 404)
        with self.assertRaises(ValidationError):
            checkpoint(job, self.now, depart=True)

    def test_cargo_change_after_preview_replaces_unsigned_version_and_disables_stale_print(self):
        j = self.shipment()
        self.edition()
        c = self.declaration(j)
        d = self.supplied(j)
        data = self.preview(c, d)
        line = self.line
        before = self.call(
            "patch", f"cargo/{line['id']}", dict(marks="Updated mark"), 200, line["version"]
        )
        self.act(c, "prepare-declaration", data, 409)
        self.approved(c, d)
        self.call("patch", f"cargo/{line['id']}", dict(net=210), 200, before["version"])
        self.assertEqual(self.extra(c)["state"], "change")
        self.assertFalse(self.view(c)["content"]["prints"])
        self.approved(c, d)
        self.assertEqual(self.extra(c)["revision"], 2)
        self.assertEqual(CertificateVersion.objects.count(), 2)
        self.login(self.member(Role.SALES))
        self.call("get", c["link"][1:], status=404)

    def test_road_declarations_use_local_references_for_china_usa_and_australia(self):
        self.edition("road")
        for area in ("AU", "CN", "US"):
            j = self.shipment("road", area)
            c = self.declaration(j, area)
            d = self.supplied(j, ["1-" + area])
            self.preview(c, d, 400)
            d["local_" + area] = "Area evidence " + area
            self.preview(c, d, 400)
            catalog = self.edition("road", area)
            self.approved(c, d)
            proof = self.view(c)["content"]["prints"]
            self.assertIn("Area evidence " + area, str(proof))
            self.assertIn("ROAD-" + area, str(proof))
            self.act(catalog, "withdraw", dict(evidence="Source withdrawn"))
            self.assertFalse(self.extra(c)["fresh"])
            self.preview(c, d, 400)

    def test_inland_rail_and_ocean_legs_preserve_local_versions_and_coverage(self):
        j = self.shipment("multimodal")
        points = ["CNSHA", "CNNGB", "NLRTM", "DEHAM"]
        positions = ["1-CN", "2-DE", "3-NL", "3-DE"]
        editions = []
        expected = {}
        for index, mode in enumerate(["rail", "ocean", "river"]):
            self.create(
                "legs",
                dict(
                    shipment=j["id"],
                    mode=mode,
                    sequence=index + 1,
                    origin=points[index],
                    destination=points[index + 1],
                    carrier="Synthetic",
                    service="Run",
                    depart_at=self.when(index * 2 + 2),
                    arrive_at=self.when(index * 2 + 3),
                ),
            )
            revision = f"Series {index + 1}"
            issued = self.edition(mode, edition=revision)
            editions.append(issued["id"])
            for position in positions:
                number, region = position.split("-")
                if int(number) == index + 1:
                    expected[position] = (
                        f"{number} · {points[index]} → {points[index + 1]}",
                        region,
                        f"{issued['number']} · {mode.upper()}-ALL · {revision}",
                    )
        c = self.declaration(j)
        d = self.supplied(
            j, positions, travel=str(timezone.localdate(self.now + timedelta(hours=2)))
        )
        self.preview(c, dict(d, records=d["records"][:-1]), 400)
        self.preview(c, dict(d, records=[*d["records"], d["records"][2]]), 400)
        self.preview(c, dict(d, travel=self.date(-1)), 400)
        self.approved(c, d)
        prints = self.view(c)["content"]["prints"]
        self.assertEqual(len(prints), 5)
        self.assertCountEqual(
            CertificateVersion.objects.get().catalogues.values_list("id", flat=True), editions
        )

        def versions(document):
            result = []
            for section in document["sections"]:
                facts = {label[1]: value for label, value in section.get("facts", [])}
                if "Edition" in facts:
                    result.append((facts["Leg"], facts["Jurisdiction"], facts["Edition"]))
            return result

        self.assertCountEqual(versions(prints[0]), expected.values())
        for position, sheet in zip(positions, prints[1:], strict=True):
            for title in sheet["title"]:
                self.assertTrue(title.endswith(" · " + position), title)
            self.assertEqual(versions(sheet), [expected[position]])
        self.assertIn("联运声明汇总", str(prints[0]))
        self.assertIn("铁路运输文件", str(prints[1]))
        self.assertIn("内河运输文件", str(prints[3]))
        self.assertIn("3-DE", str(prints[-1]))

    def test_handback_has_only_the_local_original_and_verified_reference_links(self):
        j = self.shipment()
        here = self.edition()
        c = self.declaration(j)
        self.approved(c, self.supplied(j))
        v = CertificateVersion.objects.get()
        self.use(self.owner, self.remote)
        there = self.edition(data=FILE.replace("Test article", "Overseas only"), approve=False)
        self.login()

        def export(space):
            member = Membership.objects.get(user=self.owner, workspace=space)
            with NamedTemporaryFile() as output:
                build(output, space.pk, space.name, member.pk, "Authorized return")
                with ZipFile(output) as archive:
                    entries = [
                        json.loads(row)
                        for row in archive.read("records/cargoedition.jsonl").splitlines()
                    ]
                    self.assertEqual(len(entries), 1)
                    content = archive.read(entries[0]["payload"]["path"])
                    links = [
                        json.loads(row)
                        for row in archive.read(
                            "records/certificateversion_catalogues.jsonl"
                        ).splitlines()
                    ]
                    return entries[0]["id"], content, links

        first, raw, linked = export(self.workspace)
        self.assertEqual(first, here["id"])
        self.assertEqual(raw, FILE.encode())
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["cargoedition_id"], first)
        self.assertEqual(linked[0]["certificateversion_id"], v.pk)
        other, data, links = export(self.remote)
        self.assertEqual(other, there["id"])
        self.assertIn(b"Overseas only", data)
        self.assertFalse(links)
        v.catalogues.add(there["id"])
        with self.assertRaisesRegex(CommandError, "Invalid office reference"):
            export(self.workspace)
        v.catalogues.remove(there["id"])
        CargoEdition.objects.filter(pk=here["id"]).update(payload=b"broken data")
        with self.assertRaisesRegex(CommandError, "Original checksum"):
            export(self.workspace)

    def test_new_jurisdiction_overrides_global_and_original_master_is_historical(self):
        j = self.shipment(consol=self.service["id"])
        self.edition()
        c = self.declaration(j)
        d = self.supplied(j)
        self.approved(c, d)
        self.edition("ocean", "US")
        self.assertTrue(self.extra(c)["fresh"])
        self.edition("ocean", "DE")
        self.assertFalse(self.extra(c)["fresh"])
        self.assertEqual(self.extra(c)["state"], "change")
        self.approved(c, d)
        revised = self.view(c)["content"]["prints"]
        self.assertIn("OCEAN-DE", str(revised))
        self.call(
            "patch",
            f"consols/{self.service['id']}",
            dict(mbl="MBL-CHANGED"),
            200,
            self.service["version"],
        )
        self.assertFalse(self.extra(c)["fresh"])
        self.assertEqual(self.extra(c)["state"], "change")
        previous = self.act(c, "compare-revision", dict(revision="1"))
        self.assertIn("OCEAN-ALL", str(previous))
        self.assertIn(self.service["mbl"], str(previous))
        self.assertNotIn("MBL-CHANGED", str(previous))
        self.approved(c, d)
        self.assertIn("MBL-CHANGED", str(self.view(c)["content"]["prints"]))

    def test_two_lines_aggregate_quantities_and_verify_both_keys_without_using_the_same_line_twice(
        self,
    ):
        self.edition(data=FILE + ROW.replace("TEST-1", "TEST-2").replace("DEMO-A", "DEMO-B") + "\n")
        j = self.job(category="hazardous")
        self.line = self.cargo(j, packages=2, weight=100, volume=2, clearance_ref="Statement A")
        other = self.cargo(
            j, packages=3, weight=150, volume=3, sku="LOT-B", clearance_ref="Statement B"
        )
        c = self.declaration(j)
        d = self.supplied(j)
        self.preview(c, d, 400)
        extra = dict(d["records"][0], key="TEST-2", identifier="DEMO-B", invoice="p1/row2")
        d["records"].append(extra)
        self.preview(c, d, 400)
        extra["position"] = "1-DE-" + str(other["id"])
        self.approved(c, d)
        self.assertEqual(len(self.extra(c)["items"]), 2)
        self.assertIn("DEMO-B", str(self.view(c)["content"]["prints"]))
        self.patch(j, consignee="Revised consignee")
        self.assertEqual(self.extra(c)["state"], "change")
        original = self.act(c, "compare-revision", dict(revision="1"))
        self.assertNotIn("Revised consignee", str(original))


def pending(case, j, gate):
    request = case.add(
        "dossiers",
        dict(
            shipment=j["id"],
            recipient="Partner",
            due=str(timezone.localdate()),
            instruction="Approvals before handover",
            gate=gate,
        ),
    )
    case.act(
        request,
        "list",
        dict(items=[dict(kind="declaration", name="Declaration")], evidence="Special agreement"),
    )
    return request


class OceanGate(BoxCase):
    def test_ocean_load_requires_appointed_recipient_answer_even_before_the_shipment_milestone(
        self,
    ):
        j = self.job()
        r = self.confirmed(j)
        unit = self.box(r)
        p = pending(self, j, "loaded")
        data = dict(self.plan(unit)[0]["values"], at=self.when(-21), evidence="Terminal")
        blocked = self.act(unit, "pack", data, 400)
        self.assertIn(p["number"], str(blocked))
        self.act(p, "void", dict(evidence="Written cancellation"))
        self.act(unit, "pack", data)
        self.assertEqual(self.extra(unit)["total"]["packages"], 5)


class AirGate(GroundCase):
    def test_air_receipt_and_departure_respect_their_own_declared_conditions(self):
        self.setup_file()
        self.review()
        order = self.history([self.flight(at=-10, eta=-2)])
        self.packed(order)
        loading = pending(self, self.jobs[0], "loaded")
        taking_off = pending(self, self.jobs[0], "departed")
        self.assertIn(loading["number"], str(self.receipt(order, "receive", -14, 400)))
        self.act(loading, "void", dict(evidence="Recipient changed instructions"))
        self.receipt(order, "receive", -14)
        self.assertIn(taking_off["number"], str(self.receipt(order, "depart", -10, 400)))
        self.act(taking_off, "void", dict(evidence="Recipient confirmed cancellation"))
        self.receipt(order, "depart", -10)
