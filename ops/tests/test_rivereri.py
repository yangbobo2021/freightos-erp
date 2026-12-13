# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, tag
from django.utils import timezone
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ops.models import Task
from ops.river import eri_schema as xsd
from ops.river import eri_xml
from ops.river.models import RiverReport, RiverTerminal

from .river import RiverCase

VERIFIED = all((xsd.folder() / (key + ".xsd")).exists() for key in xsd.DIGESTS)
HOW = "Install the CESNI files with manage.py eri_schemas --install"


@tag("operator")
class Catalogue(SimpleTestCase):
    def test_refuse_wrong_schema_and_untrusted_document(self):
        with TemporaryDirectory() as tmp, self.settings(ERI_CATALOGUE=tmp):
            with self.assertRaises(ValidationError):
                xsd.schema("erinot")
            with self.assertRaises(ValidationError):
                xsd.compile_one("erivoy", b"<Unknown/>")
            for key in xsd.DIGESTS:
                Path(tmp, key + ".xsd").write_bytes(b"<Unknown/>")
            with self.assertRaises(CommandError):
                call_command("eri_schemas", source=tmp)
            self.assertFalse(xsd.folder().exists())
            with self.assertRaises(ValidationError):
                xsd.validate("erirsp", "<!DOCTYPE test><ERIRSP/>")

    @skipUnless(VERIFIED, HOW)
    def test_offline_install_verifies_all_and_detects_corruption(self):
        path = xsd.folder()
        with TemporaryDirectory() as tmp, self.settings(ERI_CATALOGUE=tmp):
            call_command("eri_schemas", source=str(path))
            p = xsd.folder() / "erirsp.xsd"
            p.write_bytes(p.read_bytes() + b" ")
            with self.assertRaises(ValidationError):
                xsd.schema("erirsp")


def utc():
    return timezone.now().isoformat()


def reply(r, outcome="AP", ref="ACK1", why=None, **kw):
    root = ET.Element(
        "ERIRSP", nsmap={None: xsd.namespace("erirsp")}, VersionMajor="1", VersionMinor="4"
    )
    values = dict(
        SenderId=r.receiver,
        ReceiverId=r.sender,
        GenerationDateTime=utc(),
        TestIndicator="1" if r.usage == "test" else "",
        MessageType="CAR",
        MessageNo=ref,
        MessageFunction="9",
        CommonDenominator=r.common,
        ResponseType=outcome,
    )
    values.update(kw)
    h = ET.SubElement(root, "MessageId")
    for k, v in values.items():
        if v:
            ET.SubElement(h, k).text = v
    edi = ET.SubElement(root, "EDIMapping")
    for k, v in zip(
        "Syntax SyntaxVersion MessageType MessageVersion MessageRelease MessageControllingAgency AssociationAssignedCode".split(),
        ["UNOA", "2", "APERAK", "D", "98B", "UN", "ERI14"],
        strict=True,
    ):
        ET.SubElement(edi, k).text = v
    ET.SubElement(root, "MessageRef").text = r.number
    if why:
        info = ET.SubElement(root, "ErrorInformation")
        ET.SubElement(info, "ErrorCode").text = "C19"
        ET.SubElement(info, "ErrorDescription").text = why
    name = ET.SubElement(ET.SubElement(root, "NamesAddresses"), "NameAddress")
    ET.SubElement(name, "PartyFunction").text = "MS"
    ET.SubElement(name, "PartyName").text = "Test bureau"
    return ET.tostring(root, encoding="unicode")


@skipUnless(VERIFIED, HOW)
class ERI(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()
        for site in RiverTerminal.objects.all():
            site.ris = site.place + "00001ABCDE00001"
            site.save()
        self.run = self.dry_run([self.a, self.b, self.c])
        self.j, self.r = self.dry_order()
        self.allocate(self.r)
        self.header = dict(sender="OPER", receiver="BUREAU", message="erinot", section=1)
        self.dim = dict(length=9750, width=1130, draught=300, tonnage=1200)
        self.extra_data = dict(
            scenario="E2E01", name="Harbour Operator", means="8230", **self.proof
        )

    def prepare(self, code=200, **kw):
        data = self.act(self.run, "eri", dict(self.header, **kw), code)
        if code == 200:
            return data["preview"]["options"][0]["values"]

    def compose(self, code=200, values=None, fields=None, **kw):
        args = values or self.prepare(**kw)
        data = dict(args, **self.extra_data)
        if data["usage"] == "live":
            data.pop("scenario")
        dim = self.dim if data["message"] == "erinot" else {}
        data.update(dim)
        data["vessels"] = [
            dict(x, kind="8400" if not i else "8500", **dim) for i, x in enumerate(args["vessels"])
        ]
        return self.act(self.run, "compose_eri", dict(data, **(fields or {})), code)

    def send(self, item):
        self.review(item)
        data = dict(
            at=utc(),
            reference="PORT-" + item["number"],
            checksum=self.extra(item)["checksum"],
            **self.proof,
        )
        self.act(item, "handoff", data)
        return RiverReport.objects.get(pk=item["id"])

    def acknowledge(self, r, raw, code=200):
        return self.act(r, "response", dict(response=raw, at=utc(), **self.proof), code)

    def test_erinot_generation_for_goods_and_external_acceptance(self):
        r = self.compose()
        self.assertEqual(self.extra(r)["state"], "draft")
        current = self.send(r)
        doc = xsd.validate("erinot", current.original)

        def find(tag):
            return doc.findtext(".//{*}" + tag)

        self.assertEqual(find("MessageType"), "CAR")
        self.assertEqual(find("TestScenarioRef"), "E2E01")
        self.assertEqual(find("Weight"), "24000")
        self.assertEqual(find("GoodsName"), "Pellets")
        self.assertEqual(find("Locode"), "NLRTM")
        self.assertEqual(len(doc.findall(".//{*}Barge")), 3)
        self.assertEqual(
            eri_xml.read(doc, "Transport/TransportLocations/PortOfDestination/Locode"), "BEANR"
        )
        raw = reply(current)
        self.acknowledge(r, raw)
        self.assertEqual(self.extra(r)["state"], "accepted")
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        got = self.client.get(
            "/api" + r["link"] + "/download/response/", {"version": self.view(r)["version"]}
        )
        self.assertEqual(got.content, raw.encode())

    def test_voyage_plan_requires_isrs_and_separate_ack(self):
        site = RiverTerminal.objects.get(pk=self.a["id"])
        keep = site.ris
        site.ris = ""
        site.save()
        self.prepare(400, message="erivoy")
        site.ris = keep
        site.save()
        r = self.compose(message="erivoy")
        current = self.send(r)
        doc = xsd.validate("erivoy", current.original)
        self.assertEqual(
            [x.text[:5] for x in doc.findall(".//{*}ISRS")], ["NLRTM", "BEANR", "DEDUI"]
        )
        self.acknowledge(r, reply(current), 400)
        d = dict(
            usage="test",
            at=utc(),
            reference="ACK",
            party="Bureau",
            outcome="AP",
            receiver=current.receiver,
            correlates=current.number,
            **self.proof,
        )
        self.act(r, "ack", dict(d, usage="live"), 400)
        self.act(r, "ack", d)
        self.assertEqual(self.extra(r)["outcome"], "AP")
        kill = self.act(r, "cancel", self.proof)
        self.assertIn(">CAN<", self.send(kill).original)
        self.act(kill, "ack", dict(d, reference="KILL", correlates=kill["number"], at=utc()))
        self.assertEqual(self.extra(r)["state"], "cancelled")

    def test_response_linkage_scope_dates_and_schema(self):
        r = self.compose()
        current = self.send(r)
        for kw in (
            dict(SenderId="OTHER"),
            dict(ReceiverId="OTHER"),
            dict(TestIndicator=""),
            dict(CommonDenominator="Other"),
            dict(MessageType="VES"),
            dict(MessageFunction="1"),
            dict(GenerationDateTime=self.at(-1)),
            dict(GenerationDateTime=(timezone.now() + timedelta(days=1)).isoformat()),
        ):
            self.acknowledge(r, reply(current, **kw), 400)
        raw = reply(current)
        for altered in (
            raw.replace(current.number, "WRONG"),
            raw.replace('VersionMinor="4"', 'VersionMinor="3"'),
            raw.replace("ERIRSP/1.4", "ERIRSP/1.3"),
            raw.replace("APERAK", "OTHER"),
            raw.replace("<MessageNo>", "<Unknown>").replace("</MessageNo>", "</Unknown>"),
            reply(current, why="Contradiction"),
            reply(current, "RE"),
        ):
            self.acknowledge(r, altered, 400)
        self.assertEqual(self.extra(r)["state"], "sent")
        self.acknowledge(r, raw)
        self.acknowledge(r, raw, 400)

    def test_rejection_replacement_and_cancellation_keep_accepted_version_until_ack(self):
        first = self.compose()
        xml = self.send(first)
        self.acknowledge(first, reply(xml))
        self.prepare(400)
        self.prepare(400, function="5", sender="OTHER")
        _, second = self.dry_order("J2")
        self.allocate(second)
        substitute = self.prepare(function="5")
        self.assertNotIn("draught", substitute)
        self.assertNotIn("draught", substitute["vessels"][0])
        self.assertEqual(substitute["length"], 9750)
        update = self.compose(values=substitute)
        self.prepare(400, function="5")
        change = self.send(update)
        self.assertEqual([x["seq"] for x in change.facts["lots"]], [1, 2])
        self.assertIn("<MessageRef>" + first["number"] + "</MessageRef>", change.original)
        self.acknowledge(update, reply(change), 400)
        self.acknowledge(update, reply(change, "RE", "ACK2", why="Data mismatch"))
        self.assertEqual(self.extra(first)["state"], "accepted")
        self.assertEqual(self.extra(update)["state"], "rejected")
        self.assertTrue(Task.objects.filter(work_link=update["link"], completed_at=None).exists())
        new = self.compose(function="5")
        third = self.send(new)
        self.acknowledge(new, reply(third, ref="ACK3"))
        self.assertEqual(self.extra(first)["state"], "superseded")
        self.assertEqual(self.extra(new)["state"], "accepted")
        self.assertFalse(Task.objects.filter(work_link=update["link"], completed_at=None).exists())
        self.act(new, "cancel", self.proof, 400)
        kill = self.act(
            new, "cancel", dict(reason_code="CAO", reason_text="Cancelled by carrier", **self.proof)
        )
        revoke = self.send(kill)
        self.assertEqual(revoke.function, "1")
        self.assertEqual(self.extra(new)["state"], "accepted")
        self.acknowledge(kill, reply(revoke, ref="ACK4"))
        self.assertEqual(self.extra(new)["state"], "cancelled")
        self.assertFalse(RiverReport.objects.filter(state="accepted").exists())

    def test_manifest_changes_invalidate_preview_review_and_dispatch(self):
        initial = self.prepare()
        _, other = self.dry_order("J2")
        self.allocate(other)
        self.compose(400, values=initial)
        r = self.compose()
        self.act(r, "review", self.accept, 400)
        self.act(other, "unplan", self.proof)
        self.review(r, 400)
        self.review(r, decision="decline")
        newer = self.compose()
        self.review(newer)
        send = dict(at=utc(), reference="NET", checksum=self.extra(newer)["checksum"], **self.proof)
        self.act(newer, "handoff", dict(send, checksum="0" * 64), 400)
        self.allocate(other)
        self.act(newer, "handoff", send, 400)
        self.act(newer, "withdraw", self.proof)
        self.assertEqual(self.extra(newer)["state"], "withdrawn")

    def test_live_receipt_cannot_acknowledge_test_and_wrong_edition_never_publishes(self):
        self.compose(400, fields=dict(means="XX"))
        self.compose(400, fields=dict(draught=None))
        self.prepare(400, section=3)
        self.compose(400, fields=dict(length=None))
        r = self.compose(usage="live")
        current = self.send(r)
        self.assertNotIn("TestIndicator", current.original)
        self.assertNotIn("TestScenarioRef", current.original)
        self.acknowledge(r, reply(current, TestIndicator="1"), 400)
        self.acknowledge(r, reply(current))
        with self.settings(ERI_CATALOGUE="/definitely-not-available-in-tests"):
            self.prepare(400)
        self.workspace.training = True
        self.workspace.save(update_fields=["training"])
        self.prepare(400, usage="live", receiver="OTHER")

    def test_loaded_and_empty_boxes_reconcile_positions_and_individual_weights(self):
        self.run = self.booked([self.a, self.c], voyage="CONTAINERS", h=-34)
        j = self.job("J3", equipment="40GP", direction="import")
        r = self.order(j, service="box")
        self.lot(r, self.box(j))
        self.contract(r)
        self.allocate(r, run=self.run["id"])
        empty = self.reposition()
        self.unit(empty, number="MSCU6639870")
        self.contract(empty)
        self.allocate(empty, run=self.run["id"])
        p = self.prepare()
        self.assertEqual(len(p["boxes"]), 2)
        data = [
            dict(x, slot="001020" + str(i), iso="42G1" if i == 1 else "45G1")
            for i, x in enumerate(p["boxes"], 1)
        ]
        self.compose(400, fields=dict(boxes=data[:1]))
        ticket = self.compose(values=p, fields=dict(boxes=data))
        report = self.send(ticket)
        doc = xsd.validate("erinot", report.original)
        self.assertEqual([x.text for x in doc.findall(".//{*}ContStatus")], ["4", "5"])
        self.assertEqual(
            [x.text for x in doc.findall(".//{*}ContainerStowage/{*}Weight")], ["24000", "0"]
        )
        self.assertEqual(
            [x.text for x in doc.findall(".//{*}SplitGoodsPlacement/{*}Weight")], ["26500", "2500"]
        )
