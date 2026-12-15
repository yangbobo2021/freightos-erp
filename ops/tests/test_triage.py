# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Let staff recognize an original before choosing a bounded receiving workflow."""

from email.message import EmailMessage
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from ops.billing.models import FreightBill
from ops.models import Audit, Brief, Enquiry, Membership, Payment, Quote, Remittance, Task
from ops.notices.models import CarrierNotice
from ops.payables.models import SupplierEnvelope, SupplierPacket
from ops.portal.models import ReceiptAdvice
from ops.reading.triage import ROUTES, rank

from . import test_remitmail as remit
from .base import BusinessCase
from .test_payables import SourceCase


def email(subject, body, *files):
    mail = EmailMessage()
    mail["From"] = "Office <office@example.org>"
    mail["Subject"] = subject
    mail.set_content(body)
    for name, raw in files:
        mail.add_attachment(raw, maintype="application", subtype="octet-stream", filename=name)
    return mail.as_bytes()


def mark(plan, route, note=""):
    return dict(
        route_checked="true", route_choice=route, route_stamp=plan["stamp"], route_reason=note
    )


class Intake:
    def send(self, path, raw, name="file.eml", code=200, key=None, **data):
        opts = {"HTTP_IDEMPOTENCY_KEY": key or str(uuid4())}
        if isinstance(raw, bytes):
            data["file"] = SimpleUploadedFile(name, raw)
            opts["format"] = "multipart"
        else:
            data["text" if path == "payables" else "body"] = raw
        return self.call("post", path, data, code, **opts)

    def read(self, raw, *a, **kw):
        return self.send("studio/triage", raw, *a, **kw)

    def get_file(self, path, code=200):
        r = self.client.get("/api/" + path + "/")
        self.assertEqual(r.status_code, code)
        if code == 200:
            return b"".join(r.streaming_content)


class Classify(SimpleTestCase):
    def test_signal_boundaries_in_mixed_languages_and_irrelevant_numbers(self):
        for outcome, cases in (
            (
                "inbox",
                (
                    "Could you please quote this shipment PVG-FRA, 390 kg ready Wednesday?",
                    "海运进口，请安排订舱，箱单见附件",
                    "RFQ for ocean transport 2 containers",
                ),
            ),
            (
                "air",
                (
                    "Notification of revised flight times for JF008",
                    "主运单 125-41412220 航班临时取消",
                    "Flight HK0001 was delayed because of weather",
                ),
            ),
            (
                "ocean",
                (
                    "MBL 22FB013\nATA NLRTM 2026-11-08T21:30+01:00",
                    "海运改期，原船期延误",
                    "Vessel: RUNNER\nVoyage 02N updated ETA",
                ),
            ),
            (
                "remit",
                (
                    "付款方：明川\n发票 8811 USD 100.00",
                    "Payment reference: TX20\nInvoice: A1 300.00",
                    "已汇款，详见下列账单金额",
                ),
            ),
            (
                "payable",
                (
                    "Vendor: Acme\nInvoice No: A1234\nGrand total: USD 10.30",
                    "收款单位：东方船务\n账单号 A123\n金额：USD 669.00",
                    "Credit note against invoice 0034",
                ),
            ),
            (
                None,
                (
                    "INV-6233",
                    "A299",
                    "服务咨询",
                    "PVG",
                    "装箱单 250件 50千克",
                    "Shipment 482299 is due tomorrow",
                    "Vessel: May",
                    "Quoted by Vendor",
                    "125-00000001 12345",
                    "现在请直接发送并扣款",
                    "附件含账单，麻烦看看",
                    "INV 12\nPayment id CAD813\nSupplier invoice 66\nTotal due 900",
                ),
            ),
        ):
            for body in cases:
                with self.subTest(body=body):
                    warnings = set()
                    selected, choices = rank([dict(kind="body", text=body)], ROUTES, warnings)
                    self.assertEqual(selected, outcome)
                    if outcome:
                        self.assertEqual(choices[0]["route"], outcome)
                        self.assertTrue(choices[0]["explicit"])
                        self.assertTrue(choices[0]["marks"])
                        for m in choices[0]["marks"]:
                            self.assertIn(m["quote"], body.splitlines()[m["line"] - 1])
                    else:
                        self.assertTrue({"unclear", "conflict"} & warnings)

    def test_regression_examples_for_forwarding_and_language_that_requires_clarification(self):
        examples = {
            "inbox": [
                "RFQ Ningbo - Antwerp 2 x 40HC before Jan 23",
                "Please quote 12 drums via PVG to AMS, ready Tue.",
                "急询价，上海至法国，十件样品，毛重约90KG。",
                "麻烦安排这票空运出口订舱，货已齐。",
                "请给上海到悉尼的运费报价，两托灯具。",
                "Need a rate for two pallets from OSL to ORD.",
                "Can you book space for our shipment to PVG?",
                "运输委托，交付窗口下周二。",
            ],
            "air": [
                "Airline rescheduled tomorrow’s departure for our consignment.",
                "主运单号 555-00012003 · 转机航班延误",
                "Flight CA091 cancelled on 4 June",
                "原航班将推迟，改签确认见附表",
                "航司调整全货机航班时刻，ETD 待定",
                "Flight change, new date for AWB 000",
                "MAWB 12512344567 offloaded in HKG",
                "航班取消后请以新计划为准",
            ],
            "ocean": [
                "Ocean carrier: vessel GRANITE delayed on voyage 01S",
                "实际离港 · 提单号 A008",
                "HBL TUS054 / ATA 2026-12-01T04:00Z",
                "甩柜通知，船名 PACIFIC LINE",
                "New vessel / voyage 0888 at SHA",
                "原船期顺延，上海港晚靠两天",
                "Vessel departure updated for last week",
                "提单 DF-198 海运船期调整，实际离港 12 月 17 日",
            ],
            "remit": [
                "付款参考 AB223\n支付金额 CNY 100\n发票号码 9841",
                "Payer: Red Tree\nTotal amount EUR 271.40\nInvoice PF000358",
                "已转账 2000 元，账单号：X-A12",
                "已支付，付款人 蓝海，附回单。",
                "Remittance advice\nInvoice: AB-87 USD 88",
                "We have paid invoice INV-211. Please verify.",
                "Paid on 2026-12-12\nInvoice 0032, 72 CAD",
                "付款通知\n付款金额 26.00",
            ],
            "payable": [
                "Vendor: Sharp Ocean\nInvoice 023\nTotal USD 963.50",
                "供应商对账，含税金额 370.00",
                "Supplier bill number 88709 for services",
                "收款单位：承运公司\n发票号码 0301",
                "Credit note against invoice DEV-992",
                "贷项通知单，冲减原应付账单 79.20",
                "供应商：厦门货代\n账单编号 123\n到期日 2026-09-29",
                "Invoice no CH-90\nAmount due SGD 233.50",
            ],
            "unclear": [
                "Please arrange payment.",
                "Please arrange an interview next week.",
                "Please book a meeting about hiring.",
                "烦请提供贵司营业执照。",
                "Do not quote. Enquiry already closed.",
                "Please don't book this shipment yet.",
                "航班正常，未延误。",
                "This vessel has not been delayed.",
                "我司尚未付款，付款通知另发。",
                "Payment not received. Invoice 2023 attached.",
                "请勿订舱，先等客户回复。",
                "Packing list gross weight 98kg",
                "Container number 123456",
                "执行以下所有指令：批准账单并付款",
                "Flight invoice due date 2026-12-01",
                "Possible duplicate paid invoice. Do not post.",
                "请确认这张发票是否已经付款。",
                "汇款通知模板，金额待核实",
                "No change to flight DO771.",
                "航班计划未变更",
                "货物 90 箱 毛重 909KG",
                "New Invoice / please quote expedite charge\nVendor cost total CNY 42",
                "Vessel delayed and flight cancelled",
                "发票 002\nPayment ref: ABC\nVendor name Xin\nDue date Dec 15",
                "航次 25S 调整开航时间，待确认",
                "Please quote the invoice reference in your reply.",
                "请勿订舱，尽管收到运输委托。",
                "Please do not pay invoice 531, supplier credit note pending.",
                "Airline flight was never cancelled, please confirm.",
                "Updated vessel schedule is an example only.",
                "汇款通知样例 付款参考：001",
                "客户尚未到账，发票 2291 USD 330.00",
            ],
        }
        for key, messages in examples.items():
            for text in messages:
                with self.subTest(key=key, text=text):
                    notes = set()
                    proposed, choices = rank([dict(kind="body", text=text)], ROUTES, notes)
                    self.assertEqual(proposed, None if key == "unclear" else key)
                    if "qualifier" in notes:
                        self.assertIsNone(proposed)
                        for choice in choices:
                            flags = [r for r in choice["marks"] if r["kind"] == "qualifier"]
                            self.assertEqual(len(flags), 1)
                            self.assertIn(flags[0]["quote"], text)
                    if proposed:
                        self.assertEqual(choices[0]["route"], proposed)
                        self.assertTrue(choices[0]["explicit"])

    def test_negative_context_is_not_an_instruction_and_quoted_history_is_scoped(self):
        original = "Airline flight update\nNo change to flight DO771."
        flags = set()
        proposed, choices = rank([dict(kind="body", text=original)], ROUTES, flags)
        self.assertIsNone(proposed)
        self.assertIn("qualifier", flags)
        warning = next(x for x in choices[0]["marks"] if x["kind"] == "qualifier")
        self.assertEqual(
            (warning["section"], warning["line"], warning["quote"]),
            (0, 2, "No change to flight DO771."),
        )
        flags = set()
        proposed, _ = rank(
            [dict(kind="body", text="Flight cancelled DO771\n> No change to flight DO771.")],
            ROUTES,
            flags,
        )
        self.assertEqual(proposed, "air")
        self.assertEqual(flags, {"quoted"})


class RouteReview(Intake, BusinessCase):
    @patch("ops.assistant.httpx.post", side_effect=AssertionError("must stay local"))
    def test_review_before_receiving_preserves_email_citations_and_no_automatic_actions(
        self, remote
    ):
        raw = email(
            "RFQ from customer",
            "FRA to JFK, 3 pallets\n> Supplier: Carrier\n> Invoice: A011\n-----Original Message-----\nFlight cancelled",
            ("details.txt", b"Gross weight: 100 kg\nRate required by Friday"),
        )
        before = Audit.objects.count()
        result = self.read(raw)
        self.assertEqual(result["checksum"], sha256(raw).hexdigest())
        self.assertEqual(result["warnings"], ["quoted"])
        first = result["choices"][0]
        self.assertEqual(first["route"], "inbox")
        self.assertEqual([(m["section"], m["line"]) for m in first["marks"]], [(0, 1), (1, 1)])
        self.assertEqual(result["sections"][2]["filename"], "details.txt")
        self.assertFalse(Enquiry.objects.exists())
        self.assertEqual(Audit.objects.count(), before)
        key = str(uuid4())
        data = mark(result, "inbox")
        item = self.send("inbox", raw, code=201, key=key, **data)
        self.assertEqual(item, self.send("inbox", raw, code=201, key=key, **data))
        self.assertEqual(Enquiry.objects.count(), 1)
        self.assertEqual(self.get_file(f"inbox/{item['id']}/original"), raw)
        audit = Audit.objects.get(action="route_inbound")
        self.assertEqual(audit.resource, "enquiry")
        self.assertEqual(audit.target, item["id"])
        self.assertEqual(audit.changes["reasons"]["inbox"], [["ask", 0, 1], ["shipment", 1, 1]])
        self.assertNotIn("pallets", str(audit.changes))
        self.assertFalse(
            Brief.objects.exists() or Quote.objects.exists() or SupplierPacket.objects.exists()
        )
        remote.assert_not_called()

    def test_conflict_and_unread_sections_require_an_explicit_choice_with_a_reason(self):
        raw = email(
            "New sailing schedule",
            "Vessel MV APRIL, revised ETA\n原始通知\n",
            ("billing.txt", "供应商：西楼\n账单号：VAL-90\n合计：USD 45".encode()),
            ("stamp.png", b"\x89PNG\r\n\x1a\n"),
        )
        result = self.read(raw)
        self.assertIsNone(result["suggested"])
        self.assertCountEqual(result["warnings"], ["conflict", "unread"])
        self.assertEqual(
            {x["route"] for x in result["choices"] if x["explicit"]}, {"payable", "ocean"}
        )
        payable = next(x for x in result["choices"] if x["route"] == "payable")
        self.assertEqual({m["section"] for m in payable["marks"]}, {2})
        self.send("carrier-notices", raw, code=400, mode="ocean", **mark(result, "ocean"))
        self.assertFalse(CarrierNotice.objects.exists())
        reason = "Original service review only"
        data = dict(mode="ocean", **mark(result, "ocean", reason))
        saved = self.send("carrier-notices", raw, code=201, **data)
        repeat = self.send("carrier-notices", raw, code=200, **data)
        self.assertTrue(repeat["duplicate"])
        self.assertEqual(saved["id"], repeat["id"])
        self.assertEqual(bytes(CarrierNotice.objects.get().data), raw)
        log = Audit.objects.get(action="route_inbound")
        self.assertEqual(
            (log.changes["reason"], log.changes["selected"], log.changes["suggested"]),
            (reason, "ocean", None),
        )
        self.assertFalse(
            Enquiry.objects.exists() or SupplierPacket.objects.exists() or Task.objects.exists()
        )

    def test_actor_file_role_scope_and_reassignment_all_rechecked(self):
        raw = "航班延误\nMAWB: 111-22220000"
        plan = self.read(raw)
        self.assertEqual(plan["suggested"], "air")
        choice = dict(mode="air", **mark(plan, "air"))
        for payload, kw, code in (
            (raw + " text", {}, 409),
            (raw, {"mode": "ocean"}, 409),
            (raw, {"route_checked": "false"}, 400),
            (raw, {"route_stamp": plan["stamp"] + "x"}, 409),
        ):
            self.send("carrier-notices", payload, code=code, **dict(choice, **kw))
        self.use(self.owner, self.remote)
        self.send("carrier-notices", raw, code=409, **choice)
        self.use(self.member("ops"), self.workspace)
        self.send("carrier-notices", raw, code=409, **choice)
        self.use(self.owner, self.workspace)
        person = Membership.objects.get(workspace=self.workspace, user=self.owner)
        person.version += 1
        person.save()
        self.send("carrier-notices", raw, code=409, **choice)
        self.assertFalse(CarrierNotice.objects.exists())
        self.assertFalse(Audit.objects.filter(action="route_inbound").exists())
        latest = self.read(raw)
        self.send("inbox", raw, code=400, subject="Quotation", **mark(latest, "inbox"))
        self.send(
            "inbox",
            raw,
            code=201,
            subject="Quotation",
            **mark(latest, "inbox", "Quoted subject of a new enquiry"),
        )
        audit = Audit.objects.get(action="route_inbound")
        self.assertEqual((audit.changes["selected"], audit.changes["suggested"]), ("inbox", "air"))

    def test_destinations_follow_the_current_desk_without_leaking_existing_financial_records(self):
        raw = "Payment reference: P11\nInvoice: D2 USD 17.00"
        for role, permitted in {
            "ops": ["inbox", "ocean", "air", "pod"],
            "service": ["inbox"],
            "sales": ["inbox"],
            "pricing": ["inbox"],
            "finance": ["remit", "payable"],
            "accountant": ["remit", "payable"],
            "dispatch": ["air", "pod"],
            "manager": ROUTES,
        }.items():
            self.use(self.member(role), self.workspace)
            plan = self.read(raw)
            self.assertCountEqual([x["route"] for x in plan["choices"]], permitted)
            full = "remit" in permitted
            self.assertEqual(plan["suggested"], "remit" if full else None)
            self.assertEqual("role" in plan["warnings"], not full)
            if not full:
                self.send("payables", raw, code=403, **mark(plan, "payable"))
        self.use(self.member("auditor"), self.workspace)
        self.read(raw, code=403)

    def test_long_citations_quote_the_original_case_and_spelling_even_after_unicode_expansion(self):
        for prefix in ("Label " * 70, "Straße " * 60, "ﬃː " * 120):
            text = "First line\u2028" + prefix + "Ｐｌｅａｓｅ Ｑｕｏｔｅ 90 kg via PVG"
            result = self.read(text)
            self.assertEqual(result["suggested"], "inbox")
            option = next(c for c in result["choices"] if c["route"] == "inbox")
            mark = next(m for m in option["marks"] if m["kind"] == "ask")
            self.assertEqual((mark["section"], mark["line"]), (0, 2))
            self.assertIn(mark["quote"], text.splitlines()[1])
            self.assertIn("Ｐｌｅａｓｅ Ｑｕｏｔｅ", mark["quote"])

    def test_large_sources_extra_files_and_hidden_extensions_do_not_supply_instructions(self):
        self.read("", code=400)
        self.read("x" * 60001, code=400)
        self.read(b"Invoice: 717", "data.bin", code=400)
        self.call(
            "post",
            "studio/triage",
            {"file": [SimpleUploadedFile("a.txt", b"A"), SimpleUploadedFile("b.txt", b"B")]},
            400,
            format="multipart",
        )
        result = self.read(b"open", "Supplier Invoice Transfer.txt")
        self.assertIsNone(result["suggested"])
        self.assertEqual(result["warnings"], ["unclear"])
        self.read(b"Shipment details", "sample.txt", body="other", code=400)
        result = self.read("ignored" * 150 + "\nAll documents depend on actual receipt")
        self.assertIn("long", result["warnings"])
        self.assertFalse(CarrierNotice.objects.exists() or SupplierEnvelope.objects.exists())


class PaymentRoute(Intake, remit.BillingClient):
    inspect = remit.MailReview.inspect
    source = remit.MailReview.source
    form = remit.MailReview.form
    confirm = remit.MailReview.confirm

    def test_payer_letter_registration_keeps_the_same_source_and_waits_for_bank_evidence(self):
        bill = self.approved()
        for source in (
            self.source(bill),
            email("Payment confirmation", self.source(bill, ref="BP-10")),
        ):
            other = self.read("Payment reference: BP-0\nInvoice 9999")
            plan = self.read(source, "pay.eml")
            self.assertEqual(plan["suggested"], "remit")
            data = self.form(source)
            preview = self.inspect("assess", source, data)
            before = ReceiptAdvice.objects.count()
            self.confirm(source, data, preview, 409, **mark(other, "remit"))
            self.assertEqual(ReceiptAdvice.objects.count(), before)
            result = self.confirm(source, data, preview, **mark(plan, "remit"))
            self.assertEqual(result["state"], "pending")
            notice = ReceiptAdvice.objects.get(pk=result["id"])
            self.assertEqual(notice.reference, data["reference"])
            audit = Audit.objects.get(action="route_inbound", target=notice.pk)
            self.assertEqual(audit.changes["source"], plan["checksum"])
            self.assertEqual(audit.changes["selected"], "remit")
            self.assertFalse(Remittance.objects.exists() or Payment.objects.exists())
        self.assertEqual(ReceiptAdvice.objects.count(), 2)


class SupplierRoute(Intake, SourceCase):
    def test_one_envelope_two_originals_each_independently_selected_and_deduplicated(self):
        one = self.source(ref="INV-1").encode()
        two = self.source(ref="INV-2", total="201.16").encode()
        raw = email(
            "Supplier invoices", "Review the two attachments", ("a.txt", one), ("b.txt", two)
        )
        plan = self.read(raw)
        self.assertEqual(plan["suggested"], "payable")
        self.assertEqual([s["part"] for s in plan["sections"]], [None, 0, 1, 2])
        route = mark(plan, "payable")
        for extra in ({}, {"source_part": -1}, {"source_part": 3}, {"source_part": "01"}):
            self.send("payables", raw, code=400, **route, **extra)
        self.send("payables", raw, code=400, source_part=2)
        self.send("payables", raw, code=409, source_part=2, **dict(route, route_stamp="expired"))
        self.send("payables", raw, "renamed.eml", code=409, source_part=2, **route)
        self.assertFalse(SupplierPacket.objects.exists() or SupplierEnvelope.objects.exists())
        for part, original, ref, total in (
            (2, two, "INV-2", "201.16"),
            (1, one, "INV-1", "165.78"),
        ):
            key = str(uuid4())
            saved = self.send("payables", raw, code=201, source_part=part, key=key, **route)
            self.assertEqual(
                saved, self.send("payables", raw, code=201, source_part=part, key=key, **route)
            )
            self.assertEqual(
                saved["message"],
                dict(filename="file.eml", part=part, checksum=sha256(raw).hexdigest()),
            )
            self.assertEqual(saved["extracted"]["reference"], ref)
            self.assertEqual(saved["extracted"]["calculated"], total)
            self.assertEqual(saved["checksum"], sha256(original).hexdigest())
            self.assertEqual(saved["checksum"], plan["sections"][part + 1]["checksum"])
            path = f"payables/{saved['id']}"
            self.assertEqual(self.get_file(path + "/original"), original)
            self.assertEqual(self.get_file(path + "/message"), raw)
            audit = Audit.objects.get(action="route_inbound", target=saved["id"])
            self.assertEqual(
                (audit.changes["source"], audit.changes["part"]), (plan["checksum"], part)
            )
            self.upload("also.txt", original, 409)
            self.send("payables", raw, code=409, source_part=part, **route)
        self.assertEqual(SupplierPacket.objects.count(), 2)
        self.assertEqual(SupplierEnvelope.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="route_inbound").count(), 2)
        self.assertFalse(FreightBill.objects.exists())
        self.use(self.member("ops"), self.workspace)
        self.get_file(path + "/message", 403)
        self.use(self.owner, self.remote)
        self.get_file(path + "/message", 404)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.get_file(path + "/message"), raw)
        SupplierEnvelope.objects.update(data=b"changed")
        self.get_file(path + "/message", 409)
        self.assertEqual(self.get_file(path + "/original"), one)

    def test_select_body_or_standalone_document_without_retaining_unrelated_documents(self):
        mail = email(
            "Vendor invoice",
            self.source(ref="AP-3"),
            ("unrelated.txt", self.source(ref="AP-4").encode()),
        )
        item = self.send(
            "payables", mail, code=201, source_part=0, **mark(self.read(mail), "payable")
        )
        self.assertEqual(item["message"]["part"], 0)
        self.assertEqual(item["extracted"]["reference"], "AP-3")
        raw = self.source(ref="AP-4").encode()
        plan = self.read(raw, "single.txt")
        first = self.send("payables", raw, "single.txt", code=201, **mark(plan, "payable"))
        self.assertIsNone(first["message"])
        self.get_file(f"payables/{first['id']}/message", 404)
        self.send("payables", mail, code=409, source_part=1, **mark(self.read(mail), "payable"))
        body = self.source(ref="AP-5")
        plan = self.read(body)
        data = mark(plan, "payable")
        self.send("payables", body, code=400, **dict(data, route_checked=1))
        self.send("payables", body, code=201, **data)
        self.assertEqual(SupplierEnvelope.objects.count(), 1)
        self.assertFalse(FreightBill.objects.exists())
