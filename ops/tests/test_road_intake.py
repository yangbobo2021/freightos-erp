# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
from email.message import EmailMessage

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from ops.models import Customer
from ops.road.models import RoadOrder
from ops.road.reading import Sites, clock, scan

from .cartage import point
from .road import RoadCase


class IntakeTests(RoadCase):
    def setUp(self):
        super().setUp()
        self.west = self.add(
            "road-places",
            point("WEST", name="Cardinal Distribution Centre", address="201 Peacock Way"),
        )
        self.east = self.add(
            "road-places", point("EAST", 51.55, -0.23, name="North Depot", address="5 Swan Street")
        )

    def message(self, source="WEST", ref="LINE-1", target="EAST"):
        day = self.at(3)
        return f"""客户委托号：{ref}
运输要求：零担
阶段：干线
提货点：{source}
交付点：{target}
提货时间：{day} 08:00–10:00
交付时间：{day} 13:00–18:00
品名：图书
货类：普货
件数：6
毛重：250 kg
体积：1.25 m³
"""

    def suggest(self, code=200, **kw):
        data = dict({"customer": self.customer["id"]}, **kw)
        response = self.add("road-orders", data, code, "interpret")
        if code != 200:
            return
        return response["preview"]["options"][0]

    def confirm(self, data, code=201, **kw):
        return self.add(
            "road-orders", {**data, **self.proof, "confirmed": True, **kw}, code, "adopt"
        )

    def test_chinese_fields_provenance_time_and_digest(self):
        message = self.message()
        opt = self.suggest(message=message)
        d = opt["values"]
        self.assertEqual((d["kind"], d["purpose"]), ("ltl", "main"))
        self.assertEqual(d["loading"], self.west["id"])
        self.assertEqual(d["unloading"], self.east["id"])
        self.assertEqual(d["weight"], "250")
        self.assertEqual(d["volume"], "1.25")
        self.assertEqual(d["packages"], 6)
        self.assertRegex(d["ready"], r"T08:00:00\+0[01]:00$")
        self.assertEqual(RoadOrder.objects.count(), 0)
        self.confirm(d, 400, confirmed=False)
        self.confirm(d, 409, snapshot="0" * 64)
        wrong = self.add(
            "road-places",
            point("SW", "37.77", "-122.38", place="USSFO", zone="America/Los_Angeles"),
        )
        self.confirm(d, 400, loading=wrong["id"])
        order = self.confirm(d, packages=7)
        self.assertIn("原文", str(self.view(order)))
        self.assertEqual(RoadOrder.objects.get().source["changes"]["packages"], [6, 7])
        self.suggest(409, message=message)
        self.confirm(d, 409, reference="DUP")
        self.act(order, "void", self.proof)
        self.suggest(message=message)

    def test_email_workbook_disagreement_and_stale_preview_block_posting(self):
        mail = EmailMessage()
        mail["From"] = "jobs@example.test"
        mail["Subject"] = "Dispatch request"
        mail.set_content(self.message())
        wb = Workbook()
        wb.active.append(["Packages", 8])
        wb.active.append(["Gross weight", "250 kg"])
        stream = io.BytesIO()
        wb.save(stream)
        mail.add_attachment(
            stream.getvalue(), maintype="application", subtype="octet-stream", filename="final.xlsx"
        )
        r = self.client.post(
            "/api/inbox/",
            {"file": SimpleUploadedFile("dispatch.eml", mail.as_bytes())},
            format="multipart",
        )
        self.assertEqual(r.status_code, 201, r.data)
        m = r.json()
        opt = self.suggest(mail=m["id"])
        self.assertIn("final.xlsx", str(opt["sections"]))
        vals = opt["values"]
        self.assertNotIn("packages", vals)
        self.confirm(vals, 400, packages=8)
        path = f"inbox/{m['id']}/review"
        review = dict(
            fields={"packages": "8"}, customer=self.customer["id"], confirmed=["packages"]
        )
        updated = self.call("post", path, review, 200, m["version"])
        self.confirm(vals, 409, packages=8, resolution="Approved")
        new = self.suggest(mail=m["id"])["values"]
        job = self.confirm(new, packages=8, resolution="Confirmed against attachment")
        self.assertEqual(self.extra(job)["state"], "open")
        self.suggest(409, mail=m["id"])
        other = self.create("customers", {"name": "Other"})
        self.call("post", path, dict(review, customer=other["id"]), 400, updated["version"])

    def test_reviewed_alias_customer_direction_and_withdrawal(self):
        msg = self.message("Seventh platform")
        vals = self.suggest(message=msg)["values"]
        self.assertNotIn("loading", vals)
        self.assertNotIn("ready", vals)
        order = self.confirm(
            vals,
            loading=self.west["id"],
            ready=self.at(3) + "T08:00:00Z",
            collect_by=self.at(3) + "T10:00:00Z",
            resolution="Confirmed with the customer",
        )
        d = dict(direction="loading", alias="Seventh platform", code="WEST", **self.proof)
        self.act(order, "teach", d, 400)
        self.party(self.supervisor)
        self.act(order, "teach", dict(d, code="EAST"), 400)
        alias = self.act(order, "teach", d)
        second = self.message("Seventh platform", ref="LINE-2")
        vals = self.suggest(message=second)["values"]
        self.assertEqual(vals["loading"], self.west["id"])
        org = self.create("customers", {"name": "Different"})
        self.assertNotIn("loading", self.suggest(message=second, customer=org["id"])["values"])
        self.assertNotIn(
            "unloading",
            self.suggest(message=self.message("EAST", "LINE-3", "Seventh platform"))["values"],
        )
        self.act(alias, "revoke", self.proof)
        self.confirm(vals, 409)
        self.assertNotIn("loading", self.suggest(message=second)["values"])

    def test_address_similarity_time_and_unsupported_units(self):
        index = Sites(Customer.objects.get(pk=self.customer["id"]))
        self.assertIsNone(index.resolve("loading", "202 Peacock Way")[0])
        loc, method, score = index.resolve("loading", "Cardinal Distribution Center")
        self.assertEqual(method, "similar")
        self.assertGreater(score, 70)
        self.assertFalse(clock("2026-03-29T01:15", loc))
        self.assertFalse(clock("2026-10-25T01:15", loc))
        self.assertTrue(clock("2026-10-25T01:15+01:00", loc))
        self.assertEqual(scan("weight: 72 lb")["weight"], [""])
        self.assertEqual(scan("6 pallets, 200 kg, 2.5 cbm")["pallets"], ["6"])
        self.assertEqual(scan("Gross Weight: 1,250 KG")["weight"], ["1250"])
        self.assertEqual(
            scan("Pickup: Customer A; Delivery: Customer B")["unloading"], ["Customer B"]
        )
