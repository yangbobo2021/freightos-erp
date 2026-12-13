# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
import csv
import io
from datetime import timedelta
from unittest.mock import patch

from lxml import etree as ET
from openpyxl import load_workbook

from ops.models import Role
from ops.rail.models import RailNote
from ops.railnet import eurasia, mainland
from ops.railnet.models import RailOriginal

from .rail import RailCase


class ElectronicRail(RailCase):
    def arrange(self, profile="cn", through=False):
        self.profile = profile
        domestic = profile == "cn"
        start, end = ("CNSHA", "CNBJS") if domestic else ("DEBER", "PLPOZ")
        self.a = self.station("O0002", start)
        self.b = self.station("D0007", end)
        w = self.wagon("000023")
        self.jobfile = self.job(
            origin=start, destination=end, direction="domestic" if domestic else "export"
        )
        if through:
            self.center = self.station("F0212", "DEHAM")
            t = self.train(self.a, self.center)
            second = self.train(self.center, self.b, reference="Leg 2", start=13)
        else:
            t = self.train()
        self.place(t, self.slot(w))
        if through:
            self.place(second, self.slot(w))
        order = self.booking(self.jobfile, transfers=1 if through else 0)
        self.lot(order)
        self.booked(order)
        self.allocate(order)
        self.order = order

    def document(self, text):
        doc = self.create("documents", dict(shipment=self.jobfile["id"], kind="other", text=text))
        return self.call(
            "post",
            f"documents/{doc['id']}/review",
            dict(fields={}, note="Checked"),
            200,
            doc["version"],
        )

    def papered(self, profile="cn", through=False, **kw):
        self.arrange(profile, through)
        args = {"boundary": self.center["id"]} if profile == "joint" else {}
        draft = self.paper(self.order, profile, **args)
        self.note = self.prepare(self.order, draft, profile, "WB0041", **kw)
        self.review(self.note)
        return self.note

    def present(self, status=200, **kw):
        n = RailNote.objects.get(pk=self.note["id"])
        action = "domestic" if n.profile == "cn" else "international"
        d = dict(
            channel="95306",
            partner=self.carrier["id"],
            agreement="Record 42",
            mandate="Authorised signatory",
            **self.proof,
        )
        if action == "international":
            d.update(
                issuer_code="X123",
                channel="border",
                services=[
                    dict(seq=i, code="C" + str(i), abbreviation="IR", payer="P10")
                    for i in range(n.first, n.last + 1)
                ],
            )
            if n.profile == "cim":
                d.update(contracted=self.date(-6))
        with patch("ops.railnet.handoff.timezone") as clock:
            clock.now.return_value = self.now - timedelta(hours=6)
            response = self.act(self.note, action, d | kw, status)
        if status == 200:
            self.h = response
        return response

    def file(self, r, key="data"):
        result = self.client.get(
            "/api" + r["link"] + "/download/" + key + "/", dict(version=self.view(r)["version"])
        )
        self.assertEqual(result.status_code, 200)
        return result.content

    def send(self):
        self.present()
        self.review(self.h)
        self.act(self.h, "send", self.trace(-5, "OUT1"))
        return self.h

    def reply(self, fmt="sheet", status=200, ref="R01", hour=-2, **values):
        return self.act(
            self.h,
            fmt,
            dict(
                received=self.at(hour),
                reference=ref,
                signature="Digital signature verified",
                counterparty="Carrier",
                custody="Carrier archive 42",
                **self.proof,
                **values,
            ),
            status,
        )

    def workbook(self, change=None, ref="R01", reorder=False):
        book = load_workbook(io.BytesIO(self.file(self.h)))
        sheet = book.active
        for row in sheet.iter_rows(min_row=2):
            key, title, value = row
            if key.value == mainland.REPLY:
                value.value = ref
            if change and key.value in change:
                value.value = change[key.value]
        if reorder:
            row = list(sheet.values)[1]
            sheet.delete_rows(2)
            sheet.append(row)
        out = io.BytesIO()
        book.save(out)
        return "xlsx:" + base64.b64encode(out.getvalue()).decode()

    def sign(self, reply, hour=-3, status=200):
        return self.act(reply, "adopt", dict(at=self.at(hour), **self.proof), status)

    def test_domestic_return_preserves_identifier_and_blocks_direct_signature(self):
        self.papered(consignor_contact="001200", agent="李昕", cover="Seal 902", payment="=2*3")
        self.present(400, partner=self.vendor["id"])
        self.present()
        self.act(self.h, "review", self.accept, 400)
        self.assertFalse(self.view(self.h)["downloads"])
        self.review(self.h)
        book = load_workbook(io.BytesIO(self.file(self.h)))
        values = {r[0].value: r[2] for r in list(book.active.rows)[1:]}
        self.assertEqual(values["agent"].value, "李昕")
        self.assertEqual(values["payment"].data_type, "s")
        self.assertEqual(values["consignor_contact"].value, "001200")
        self.assertEqual(values["wagon.1.vehicle"].value, "000023")
        self.assertEqual(values["goods.1.kg"].value, "24000")
        self.act(self.h, "send", self.trace(-7), 400)
        self.act(self.h, "send", self.trace(-5, "OUT1"))
        self.act(self.note, "accept", self.trace(-3, signature="Self", original="Archive"), 400)
        self.act(self.note, "revoke", self.trace(-2), 400)
        self.reply(status=400, hour=-6, input=self.workbook())
        r = self.reply(input=self.workbook({"goods.1.kg": "24000.00"}, reorder=True))
        self.assertFalse(self.extra(r)["blocked"])
        self.sign(r, status=400)
        self.review(r)
        self.sign(r, hour=-1, status=400)
        self.sign(r)
        self.assertEqual(self.extra(self.note)["state"], "accepted")
        self.assertEqual(self.extra(r)["state"], "accepted")
        self.assertEqual(RailNote.objects.get(pk=self.note["id"]).receipt, "R01")
        self.act(self.note, "revoke", self.trace(-2.5), 400)
        self.act(self.note, "revoke", self.trace(-1))
        self.assertEqual(self.extra(r)["state"], "void")
        self.assertEqual(self.extra(self.h)["state"], "void")

    def test_corrupt_or_incomplete_worksheet_and_replacement(self):
        self.papered()
        self.send()
        self.reply(status=400, input="xlsx:broken")
        self.reply(status=400, input=self.workbook({"shipper": "=1+2"}))
        row = self.reply(
            input=self.workbook(
                {"shipper": "Another", "goods.1.pieces": "14", "wagon.1.vehicle": "23"}
            )
        )
        self.assertEqual(self.extra(row)["counts"]["different"], 3)
        self.assertEqual(self.extra(self.h)["state"], "disputed")
        self.review(row, 400)
        self.review(row, decision="decline")
        h = RailOriginal.objects.get(pk=row["id"]).handover
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(mainland.COLUMNS)
        writer.writerows(h.coverage[:-1])
        bad = self.reply(ref="R02", input=out.getvalue())
        self.assertEqual(self.extra(bad)["counts"]["missing"], 1)
        self.review(bad, decision="decline")
        writer.writerow([mainland.REPLY, "回件编号（承运方填写）", "R03"])
        r = self.reply(ref="R03", input=out.getvalue())
        self.assertFalse(self.extra(r)["blocked"])
        self.assertEqual(h.originals.count(), 3)
        self.review(r)
        self.sign(r)

    def test_document_reference_conflict_and_custody_protection(self):
        self.papered()
        self.send()
        bad = self.document("运单号：WB0041\n运单号：WB0052\n总毛重：25,000 kg")
        other = self.reply("original", document=bad["id"])
        self.assertEqual(self.extra(other)["counts"]["different"], 2)
        self.review(other, 400, supplement="Checked by supervisor")
        self.review(other, decision="decline")
        correct = self.document(
            "运单号：WB0041\n托运人：Shipper\n总毛重：24,000 kg\n总件数：12 件\n车号：000023\n回件号：R05"
        )
        r = self.reply("original", document=correct["id"], ref="R05")
        self.assertGreater(self.extra(r)["counts"]["verify"], 0)
        self.assertFalse(self.extra(r)["blocked"])
        self.assertEqual(RailOriginal.objects.get(pk=r["id"]).findings["trace"][0]["line"], 1)
        self.review(r, 400)
        self.review(r, supplement="Names, route and signer verified with original file")
        self.sign(r)
        p = "documents/" + str(correct["id"]) + "/archive"
        self.call("post", p, dict(reason="Withdrawal"), 400, correct["version"])
        self.act(self.note, "revoke", self.trace(-1))
        self.call("post", p, dict(reason="Withdrawal"), 200, correct["version"])

    def test_common_note_xml_and_carrier_sections(self):
        self.papered("joint", through=True)
        self.present(400, services=[dict(seq=1, code="OR", abbreviation="OR", payer="P")])
        self.send()
        transfer = self.file(self.h)
        root = ET.fromstring(transfer)
        self.assertEqual(root.tag, "CIM-SMGSConsignmentNote")
        self.assertEqual(root.findtext("ReconsignmentPoint/StationCode"), "F0212")
        self.assertEqual(len(root.findall("CommercialSpecification/AuthorizedCarriers")), 2)
        self.assertEqual(len(root.findall("Wagon")), 1)
        self.assertEqual(root.findtext("Goods/NHMCode"), "0123456")
        self.reply("xml", 400, input=transfer.decode())
        message = ET.fromstring(self.file(self.h, "template"))
        message[0].text = "R01"
        msg = ET.tostring(message, encoding="unicode")
        self.reply("xml", 400, input=msg.replace("R01", "ZZ1"))
        self.reply("xml", 400, input=msg.replace(message[1].text, "0" * 64))
        self.reply("xml", 400, input=msg.replace("CIM-SMGSConsignmentNote", "SMGSConsignmentNote"))
        self.reply("xml", 400, input="<!DOCTYPE r>" + msg)
        r = self.reply("xml", input=msg.replace("F0212", "BAD"))
        self.assertTrue(self.extra(r)["blocked"])
        self.review(r, 400)
        self.review(r, decision="decline")
        message[0].text = "R02"
        r = self.reply("xml", ref="R02", input=ET.tostring(message, encoding="unicode"))
        self.review(r)
        self.sign(r)
        self.assertEqual(self.extra(self.note)["state"], "accepted")

    def test_reconsignment_links_original_across_two_profiles(self):
        self.arrange("cim", True)
        first = self.prepare(self.order, self.paper(self.order, "cim", last=1), "cim")
        self.note = first
        self.review(first)
        self.send()
        self.assertEqual(ET.fromstring(self.file(self.h)).tag, "CIM")
        receipt = ET.fromstring(self.file(self.h, "template"))
        receipt[0].text = "RC1"
        r = self.reply("xml", input=ET.tostring(receipt, encoding="unicode"), ref="RC1")
        self.review(r)
        self.sign(r)
        second = self.prepare(
            self.order, self.paper(self.order, "smgs", first=2, prior=first["id"]), "smgs", "X-204"
        )
        self.note = second
        self.review(second)
        self.present()
        self.review(self.h)
        data = ET.fromstring(self.file(self.h))
        self.assertEqual(data.tag, eurasia.ROOTS["smgs"])
        self.assertIn("PRIOR WB", data.findtext("Consignor/ConsignorRemarks"))
        self.assertEqual(data.findtext("AcceptancePoint/PointCode"), "F0212")
        self.act(first, "revoke", self.trace(-1), 400)

    def test_cancellation_and_isolation(self):
        self.papered()
        h = self.send()
        r = self.reply(input=self.workbook())
        self.party(ws=self.remote)
        self.call("get", h["link"][1:], status=404)
        self.party(self.member(Role.WAREHOUSE))
        self.call("get", r["link"][1:], status=403)
        self.party()
        self.act(r, "review", self.accept, 400)
        self.review(r)
        self.act(h, "cancel", self.trace(-1), 400)
        self.party(self.lead)
        self.act(h, "cancel", self.trace(-4), 400)
        self.act(h, "cancel", self.trace(-1))
        self.party()
        self.assertEqual(self.extra(r)["state"], "void")
        self.sign(r, status=400)
        self.present()
        self.assertNotEqual(self.h["id"], h["id"])
