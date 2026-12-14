# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A remittance letter records a claim. Only reviewed bank evidence affects open items."""

import json
from decimal import Decimal
from email.message import EmailMessage
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from openpyxl import Workbook

from ops.billing.models import CollectionAction
from ops.models import Payment, Remittance, Role
from ops.portal.models import AdviceBill, BillDelivery, ReceiptAdvice
from ops.portal.remit_source import read

from . import test_remitnotice as portal
from .test_clientbills import BillingClient


class PayerLanguage(SimpleTestCase):
    def test_quoted_reply_and_provisional_or_conflicting_receipts(self):
        result = read(
            [
                (
                    "body",
                    "付款人：青岚物流\n汇款流水号: HZ-702\n付款日期: 2026年03月18日\n"
                    "付款金额: CNY 1,230.12\n账单 A-01 1100\n账单 B-02 130.12\n"
                    "> 账单 Z-99 CNY 39.00\n-----原始邮件-----\n付款金额: USD 500",
                )
            ]
        )
        data = result["suggested"]
        self.assertEqual(
            (data["sender"], data["paid_on"], data["reference"], data["amount"], data["currency"]),
            ("青岚物流", "2026-03-18", "HZ-702", "1230.12", "CNY"),
        )
        self.assertEqual(
            data["items"],
            [dict(reference="A-01", amount="1100"), dict(reference="B-02", amount="130.12")],
        )
        self.assertEqual(result["warnings"], ["quoted"])
        self.assertEqual([m["line"] for m in result["marks"] if m["key"] == "items"], [5, 6])
        bad = read(
            [
                (
                    "body",
                    "Payer: Aster\nPayment ref: A1\nPaid on: 03/04/2026\nTotal: USD 30\n"
                    "Payment ref: A2\nInvoice: AB-100 EUR 20.00\nInvoice: ab-100 2.00\n"
                    "will pay soon\nInvoice: lost 13,10",
                ),
                ("proof.png", ""),
            ]
        )
        self.assertEqual(bad["suggested"]["currency"], "")
        self.assertEqual(bad["suggested"]["reference"], "")
        self.assertEqual(bad["suggested"]["paid_on"], "")
        for code in (
            "conflict",
            "total",
            "duplicate",
            "unread",
            "uncertain",
            "unread_line",
            "date",
            "missing",
        ):
            self.assertIn(code, bad["warnings"])
        self.assertEqual(
            [m["value"] for m in bad["marks"] if m["key"] == "reference"], ["A1", "A2"]
        )


class MailReview(BillingClient):
    act_on = portal.PaymentNotices.act_on
    submit = portal.PaymentNotices.submit
    line = portal.PaymentNotices.line

    def source(self, b, amount="30.00", ref="BP-9"):
        return (
            f"Payment reference: {ref}\nPaid on: {self.date()}\nPayer: Aster Finance\nTotal: USD {amount}\n"
            f"Invoice: {b['reference']} USD {amount}"
        )

    def inspect(self, action, raw, selection=None, code=200, key=None, **extra):
        fields = {}
        if selection is not None:
            fields["selection"] = selection
        options = {}
        if isinstance(raw, bytes):
            options["format"] = "multipart"
            fields["file"] = SimpleUploadedFile("pay.eml", raw)
            if selection is not None:
                fields["selection"] = json.dumps(selection)
        else:
            fields["body"] = raw
        return self.call(
            "post",
            "receipts/" + action,
            {**fields, **extra},
            code,
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
            **options,
        )

    def form(self, raw):
        return dict(
            self.inspect("extract", raw)["suggested"], evidence="Checked against sender letter"
        )

    def confirm(self, raw, data, proposal, code=201, key=None, **extra):
        return self.inspect(
            "register",
            raw,
            data,
            code,
            key,
            **dict(
                dict(
                    checked="true" if isinstance(raw, bytes) else True,
                    signature=proposal["signature"],
                ),
                **extra,
            ),
        )

    def test_workbook_cites_each_row_and_subject_only_email_does_not_invent_a_body(self):
        b = self.approved()
        msg = EmailMessage()
        msg["Subject"] = "Invoice: " + b["number"] + " USD 12.50"
        msg.set_content("")
        raw = msg.as_bytes()
        parsed = self.inspect("extract", raw)
        self.assertEqual([x["name"] for x in parsed["sections"]], ["subject", "body"])
        self.assertEqual(parsed["sections"][1]["text"], "")
        self.assertEqual(
            parsed["suggested"]["items"], [dict(reference=b["number"], amount="12.50")]
        )
        self.assertEqual(parsed["marks"][-1]["section"], 0)
        self.assertIn("missing", parsed["warnings"])
        self.assertIn("unread", parsed["warnings"])
        self.assertNotIn("duplicate", parsed["warnings"])
        self.assertEqual(
            read([("body", "付款日期：2026年3月8日")])["suggested"]["paid_on"], "2026-03-08"
        )
        book = Workbook()
        book.active.append(["账单号", "币种", "金额"])
        book.active.append([b["number"], "USD", 12.50])
        buf = BytesIO()
        book.save(buf)
        book.close()
        letter = EmailMessage()
        letter["Subject"] = "Payment ref: CHQ-221"
        letter.set_content("Payer: Aster Finance\nPaid on: " + self.date() + "\nTotal: USD 12.50")
        letter.add_attachment(
            buf.getvalue(),
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename="split.xlsx",
        )
        message = letter.as_bytes()
        found = self.inspect("extract", message)
        self.assertEqual(found["warnings"], ["pages"])
        self.assertEqual(found["suggested"]["items"], [dict(reference=b["number"], amount="12.5")])
        (row,) = [x for x in found["marks"] if x["key"] == "items"]
        self.assertEqual((row["section"], row["line"]), (2, 2))
        data = self.form(message)
        preview = self.inspect("assess", message, data)
        self.assertEqual(preview["plan"]["changes"], [])
        saved = self.confirm(message, data, preview)
        self.assertEqual(bytes(ReceiptAdvice.objects.get(pk=saved["id"]).data), message)
        self.assertFalse(Remittance.objects.exists())

    def test_attachment_allocation_then_posting_rechecks_collection_and_reversals(self):
        lines = [self.charge(), self.charge(1), self.charge()]
        first = self.approved(lines[:2], issue_on=self.date(-13), due_on=self.date(-5))
        second = self.approved(lines[2:], issue_on=self.date(-10), due_on=self.date(-2))
        old = self.create("briefs", dict(bill=second["id"]))
        self.assertEqual(old["brief"]["actions"][0]["key"], "contact")
        mail = EmailMessage()
        mail["From"] = "payments@example.org"
        mail["Subject"] = "Remittance"
        mail.set_content(
            f"Payer: Aster Finance\nPayment ref: BP-9\nPaid on: {self.date()}\nTotal: USD 211.10\n"
            "> Payment ref: OLD\n> Invoice CN222 USD 300"
        )
        mail.add_attachment(
            f"Invoice,Currency,Amount\n{first['reference']},USD,190.00\n{second['reference']},USD,21.10",
            filename="remit.csv",
        )
        raw = mail.as_bytes()
        data = self.form(raw)
        self.assertEqual(data["amount"], "211.10")
        review = self.inspect("assess", raw, data)
        plan = review["plan"]
        self.assertEqual(plan["warnings"], ["quoted"])
        self.assertEqual(plan["changes"], [])
        self.assertEqual(plan["customer"]["number"], self.customer["number"])
        self.assertEqual([x["bill"] for x in plan["items"]], [first["id"], second["id"]])
        self.assertEqual([x["amount"] for x in plan["items"]], ["190.00", "21.10"])
        self.assertEqual([x["balance"] for x in plan["items"]], ["331.56", "165.78"])
        self.assertEqual(
            [j["number"] for j in plan["items"][0]["jobs"]], [j["number"] for j in self.jobs]
        )
        self.assertEqual([j["number"] for j in plan["items"][1]["jobs"]], [self.jobs[0]["number"]])
        self.assertEqual(
            [
                (plan["sections"][x["section"]], x["line"], x["ref"], x["value"])
                for x in plan["marks"]
                if x["key"] == "items"
            ],
            [
                ("remit.csv", 2, first["reference"], "190.00"),
                ("remit.csv", 3, second["reference"], "21.10"),
            ],
        )
        self.assertEqual(
            (plan["adopted"]["reference"], plan["source"], plan["evidence"]),
            ("BP-9", sha256(raw).hexdigest(), "Checked against sender letter"),
        )
        self.assertFalse(ReceiptAdvice.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.confirm(raw, data, review, 409, checked="false")
        key = str(uuid4())
        added = self.confirm(raw, data, review, key=key)
        self.assertEqual(added, self.confirm(raw, data, review, key=key))
        self.confirm(raw, data, review, 409)
        self.assertEqual(ReceiptAdvice.objects.count(), 1)
        self.assertEqual(AdviceBill.objects.count(), 2)
        self.assertFalse(BillDelivery.objects.exists())
        self.assertFalse(Payment.objects.exists())
        path = f"receipts/{added['id']}"
        task = self.call("get", path)
        self.assertEqual(
            (task["state"], task["channel"], task["effective"]), ("pending", "inbox", "0.00")
        )
        self.assertEqual(task["capture"]["plan"], plan)
        registered = ReceiptAdvice.objects.get()
        self.assertEqual(
            (bytes(registered.data), registered.reference, registered.checksum),
            (raw, "BP-9", sha256(raw).hexdigest()),
        )
        self.assertEqual(registered.capture["plan"]["evidence"], "Checked against sender letter")
        self.assertEqual(task["contact"], self.owner.username)
        self.assertEqual(
            [
                (x["charge"], x["bill"], x["job"], x["amount"], x["after"])
                for x in task["plan"]["items"]
            ],
            [
                (lines[0]["charge"], first["id"], self.jobs[0]["number"], "165.78", "0.00"),
                (lines[1]["charge"], first["id"], self.jobs[1]["number"], "24.22", "141.56"),
                (lines[2]["charge"], second["id"], self.jobs[0]["number"], "21.10", "144.68"),
            ],
        )
        self.assertEqual(self.bill(first)["balance"], "331.56")
        self.assertEqual(self.bill(second)["balance"], "165.78")
        for lookup in (
            dict(bill=first["id"]),
            dict(bill=second["id"]),
            dict(customer=self.customer["id"]),
            dict(q=first["number"]),
            dict(q=self.party),
        ):
            self.assertEqual(
                self.call("get", "receipts", dict(**lookup, view="pending"))["count"], 1
            )
        self.assertIn("receipt_advice", str(self.call("get", "decisions", dict(group="money"))))
        self.assertFalse(CollectionAction.objects.exists())
        self.call(
            "post",
            f"briefs/{old['id']}/execute",
            dict(choice="contact", channel="email", contacted=True),
            409,
            old["version"],
        )
        self.assertFalse(CollectionAction.objects.exists())
        now = self.create("briefs", dict(bill=second["id"]))
        self.assertEqual(now["brief"]["actions"][0]["key"], "reconcile")
        self.assertCountEqual(
            [
                (v["bill"], v["amount"], v["number"], v["id"], v["reference"])
                for v in now["brief"]["reports"]
            ],
            [
                (b["number"], amount, registered.number, registered.pk, "BP-9")
                for b, amount in ((first, "190.00"), (second, "21.10"))
            ],
        )
        self.assertFalse(now["brief"]["account"]["draft"])
        self.act_on(path, status=400, evidence="")
        self.assertFalse(Remittance.objects.exists() or Payment.objects.exists())
        self.assertEqual(
            (self.bill(first)["balance"], self.bill(second)["balance"]), ("331.56", "165.78")
        )
        self.assertEqual(self.call("get", path)["state"], "pending")
        done = self.act_on(path)
        self.assertEqual((done["state"], done["effective"]), ("confirmed", "211.10"))
        self.assertEqual(Remittance.objects.get().amount, Decimal("211.10"))
        self.assertEqual(Remittance.objects.get().reference, "BP-9")
        self.assertEqual(
            (self.bill(first)["balance"], self.bill(second)["balance"]), ("141.56", "144.68")
        )
        part = Payment.objects.get(amount="21.10")
        self.call(
            "post",
            f"charges/{part.charge_id}/reverse",
            dict(payment=part.pk, reason="Recheck allocation"),
            version=part.charge.version,
        )
        result = self.call("get", path)
        self.assertEqual((result["state"], result["effective"]), ("partial", "190.00"))
        self.assertEqual(
            (self.bill(first)["balance"], self.bill(second)["balance"]), ("141.56", "165.78")
        )
        remittance = Remittance.objects.get()
        self.call(
            "post",
            f"remittances/{remittance.pk}/reverse",
            dict(reason="Bank correction"),
            version=remittance.version,
        )
        final = self.call("get", path)
        self.assertEqual((final["state"], final["effective"]), ("reversed", "0.00"))
        self.assertEqual(final["capture"], task["capture"])
        registered.refresh_from_db()
        self.assertEqual(
            (bytes(registered.data), registered.reference, registered.evidence),
            (raw, "BP-9", "Bank confirmed"),
        )
        self.assertEqual(
            (registered.capture["plan"]["source"], registered.capture["plan"]["evidence"]),
            (sha256(raw).hexdigest(), "Checked against sender letter"),
        )
        self.assertEqual(self.bill(first)["balance"], "331.56")
        self.assertEqual(self.bill(second)["balance"], "165.78")

    def test_office_actor_approval_and_stale_balance_and_source(self):
        b = self.approved()
        raw = self.source(b)
        form = self.form(raw)
        preview = self.inspect("assess", raw, form)
        self.confirm(raw, form, preview, 409, checked=False)
        self.confirm(raw + "\nMore text", form, preview, 409)
        self.confirm(raw, dict(form, evidence="Changed"), preview, 409)
        self.confirm(
            raw,
            dict(form, items=[dict(reference=b["number"], amount="50")], amount="50"),
            preview,
            409,
        )
        self.confirm(raw, form, preview, 409, signature="not-a-proof")
        self.use(self.peer, self.workspace)
        self.confirm(raw, form, preview, 409)
        for role in [Role.AUDITOR, Role.SALES, Role.OPS]:
            self.use(self.member(role), self.workspace)
            self.inspect("extract", raw, code=403)
            self.inspect("assess", raw, form, 403)
            self.confirm(raw, form, preview, 403)
        self.use(self.owner, self.remote)
        self.inspect("assess", raw, form, 400)
        self.confirm(raw, form, preview, 409)
        self.use(self.owner, self.workspace)
        self.create("remittances", self.bank(b["lines"], "5.00", "ADJUST-1"))
        self.confirm(raw, form, preview, 409)
        self.assertFalse(ReceiptAdvice.objects.exists())
        update = self.inspect("assess", raw, form)
        self.assertNotEqual(preview["signature"], update["signature"])
        self.assertEqual(update["plan"]["items"][0]["balance"], "160.78")
        posted = self.confirm(raw, form, update)
        self.assertEqual(self.bill(b)["balance"], "160.78")
        self.assertEqual(Remittance.objects.count(), 1)
        p = "receipts/" + str(posted["id"])
        self.use(self.owner, self.remote)
        self.call("get", p, status=404)
        self.call("get", p + "/original", status=404)
        self.assertEqual(self.call("get", "receipts")["count"], 0)

    def test_portal_cannot_see_internal_source_and_both_channels_detect_duplicates(self):
        self.access = self.grant(
            self.access,
            "change",
            scope="account",
            permissions=["billing", "remit"],
            until=self.expiry(),
        )
        b = self.approved()
        line = self.line(b)
        raw = self.source(b)
        data = self.form(raw)
        record = self.confirm(raw, data, self.inspect("assess", raw, data))
        p = f"receipts/{record['id']}"
        self.assertEqual(self.retrieve("receipts")["count"], 0)
        self.retrieve(p, 404)
        self.retrieve(p + "/file", 404)
        self.submit(line, reference="bp-9", code=400)
        self.submit(
            line, reference="ALT", code=400, file=SimpleUploadedFile("proof.txt", raw.encode())
        )
        self.inspect("assess", raw, dict(data, reference="ALT2"), 400)
        self.assertEqual(ReceiptAdvice.objects.count(), 1)
        self.act_on(p, "returned", reply="Customer to clarify")
        new = self.submit(line, file=SimpleUploadedFile("proof.txt", raw.encode()))
        self.assertEqual(self.retrieve("receipts")["count"], 1)
        self.assertNotEqual(new, p)
        self.inspect("assess", raw + "\nIncoming", data, 400)
        self.inspect("assess", raw, dict(data, reference="ALT4"), 400)
        self.assertEqual(
            self.call("get", "receipts", dict(view="pending", customer=self.customer["id"]))[
                "count"
            ],
            1,
        )
        self.assertEqual(self.call("get", new)["channel"], "portal")
        self.assertIsNone(self.call("get", new)["capture"])
        self.assertFalse(Remittance.objects.exists())

    def test_settled_receipt_links_only_to_the_existing_matching_allocation(self):
        b = self.approved()
        raw = self.source(b, "165.78")
        data = self.form(raw)
        entry = self.create("remittances", self.bank(b["lines"], "165.78", "BP-9"))
        review = self.inspect("assess", raw, data)
        self.assertTrue(review["plan"]["over"])
        self.assertEqual(
            [x["id"] for x in review["plan"]["matches"] if x["can_link"]], [entry["id"]]
        )
        record = self.confirm(raw, data, review)
        p = f"receipts/{record['id']}"
        self.act_on(p, status=400)
        self.act_on(p, "linked", 400, receipt=entry["id"] + 1)
        linked = self.act_on(p, "linked", receipt=entry["id"])
        self.assertEqual((linked["action"], linked["effective"]), ("linked", "165.78"))
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Remittance.objects.count(), 1)
        self.assertEqual(self.bill(b)["balance"], "0.00")
        self.inspect("assess", raw + "\nResent", dict(data, reference="SECOND"), 400)

    def test_manual_resolution_preserves_original_suggestions_and_never_guesses_money(self):
        b = self.approved()
        raw = self.source(b) + "\n付款参考: BP-10\nInvoice 9999 USD 22.00\nCurrency: CNY"
        form = self.form(raw)
        self.assertEqual(form["currency"], "")
        self.assertEqual(form["reference"], "")
        self.assertEqual(len(form["items"]), 2)
        self.inspect("assess", raw, form, 400)
        corrected = dict(
            form,
            currency="USD",
            reference="BP-10",
            items=[form["items"][0]],
            customer=self.customer["number"],
        )
        self.inspect("assess", raw, dict(corrected, evidence=""), 400)
        preview = self.inspect("assess", raw, corrected)
        self.assertIn("conflict", preview["plan"]["warnings"])
        self.assertIn("total", preview["plan"]["warnings"])
        self.assertEqual(
            set(preview["plan"]["changes"]), {"reference", "currency", "items", "customer"}
        )
        record = self.confirm(raw, corrected, preview)
        detail = self.call("get", f"receipts/{record['id']}")
        self.assertEqual(detail["text"], raw)
        self.assertEqual(detail["reference"], "BP-10")
        self.assertEqual(detail["amount"], "30.00")
        self.assertEqual(detail["capture"]["plan"]["suggested"]["items"][1]["reference"], "9999")
        self.assertEqual(detail["capture"]["plan"]["adopted"]["items"], corrected["items"])
        self.assertFalse(Payment.objects.exists())

    def test_invalid_bill_date_currency_quantity_or_duplicated_reference_blocks_all(self):
        first = self.approved(reference="ISS-01")
        other = self.approved([self.charge(1)], reference="ISS-02")
        raw = self.source(first)
        choice = self.form(raw)
        self.assertNotEqual(first["number"], first["reference"])

        def allocate(ref, money):
            return dict(reference=ref, amount=money)

        for change in [
            dict(paid_on=self.date(1)),
            dict(paid_on=self.date(-1)),
            dict(currency="EUR"),
            dict(currency="XYZ"),
            dict(amount="30.01"),
            dict(amount="0"),
            dict(customer="C-DOES-NOT-EXIST"),
            dict(amount="30.001", items=[allocate("ISS-01", "30.001")]),
            dict(amount="180.00", items=[allocate("ISS-01", "180.00")]),
            dict(items=[allocate("ISS-01", "15.00"), allocate(first["number"], "15.00")]),
            dict(items=[allocate("ISS-01", "15.00"), allocate("iss-01", "15.00")]),
            dict(items=[allocate(other["number"], "30.00")] * 101),
            dict(items=[allocate("ISS-01", "15.00"), allocate("UNKNOWN", "15.00")]),
            dict(items=[]),
        ]:
            with self.subTest(change=change):
                self.inspect("assess", raw, dict(choice, **change), 400)
        self.assertFalse(ReceiptAdvice.objects.exists())
        self.assertFalse(Payment.objects.exists())
        choice.update(items=[allocate("iss-01", "15.00"), allocate(other["number"], "15.00")])
        review = self.inspect("assess", raw, choice)
        self.assertEqual([v["reference"] for v in review["plan"]["items"]], ["ISS-01", "ISS-02"])
        self.inspect(
            "assess",
            raw,
            dict(choice, items=[allocate("ISS-01", "-10"), allocate("ISS-02", "40")]),
            400,
        )
        self.create("remittances", self.bank(first["lines"], "155.00", "OLD"))
        self.inspect("assess", raw, choice, 400)
        self.assertFalse(ReceiptAdvice.objects.exists())

    def test_resolve_reused_customer_invoice_number_and_refuse_another_payer_or_currency(self):
        b = self.approved(reference="REUSED")
        yen = self.approved([self.charge(1, currency="JPY", amount="900")], reference="YEN-01")
        c = self.create("customers", dict(name="Another payer"))
        j = self.create(
            "shipments",
            dict(
                origin="CNSHA", destination="NLRTM", customer=c["id"], equipment="20GP", quantity=1
            ),
        )
        second = self.approved([self.charge(party=c["name"], shipment=j["id"])], reference="REUSED")
        raw = self.source(b)
        data = self.form(raw)
        self.inspect("assess", raw, data, 400)
        for account, bill in [(self.customer, b), (c, second)]:
            selected = self.inspect("assess", raw, dict(data, customer=account["number"]))
            self.assertEqual(selected["plan"]["customer"]["id"], account["id"])
            self.assertEqual([i["bill"] for i in selected["plan"]["items"]], [bill["id"]])
        for pair in ((b, second), (b, yen)):
            grouped = dict(data, items=[dict(reference=x["number"], amount="15") for x in pair])
            self.inspect("assess", raw, grouped, 400)
        money = self.source(yen, "120").replace("USD", "JPY")
        draft = self.form(money)
        self.inspect(
            "assess",
            money,
            dict(draft, items=[dict(reference=yen["number"], amount="120.01")], amount="120.01"),
            400,
        )
        plan = self.inspect("assess", money, draft)
        self.assertEqual(plan["plan"]["items"][0]["amount"], "120")
        self.assertFalse(ReceiptAdvice.objects.exists())

    def test_order_of_per_bill_allocation_and_after_bank_change_require_fresh_review(self):
        b = self.approved()
        other = self.approved([self.charge(1)])
        raw = (
            self.source(b, "60").replace("USD 60\nInvoice", "USD 90\nInvoice")
            + f"\nInvoice: {other['reference']} 30.00"
        )
        data = self.form(raw)
        proposal = self.inspect("assess", raw, data)
        first, second = data["items"]
        changed = dict(data, items=[dict(first, amount="30.00"), dict(second, amount="60.00")])
        self.confirm(raw, changed, proposal, 409)
        row = self.confirm(raw, data, proposal)
        path = f"receipts/{row['id']}"
        before = self.call("get", path)
        same = self.create("remittances", self.bank(b["lines"], "90.00", "OTHER"))
        self.act_on(path, status=409, digest=before["plan"]["digest"])
        self.act_on(path, "linked", 400, receipt=same["id"])
        self.act_on(path, status=400)
        self.assertEqual(self.bill(other)["balance"], "165.78")
        self.assertEqual(Remittance.objects.count(), 1)
        confirmed = self.act_on(path, distinct=True, difference="Separate transfer verified")
        self.assertEqual(confirmed["effective"], "90.00")
        self.assertEqual(self.bill(b)["balance"], "15.78")
        self.assertEqual(self.bill(other)["balance"], "135.78")
        self.assertEqual(Remittance.objects.count(), 2)

    def test_byte_identical_export_and_invalidated_original(self):
        bill = self.approved()
        source = self.source(bill) + "\n中文记录"
        data = self.form(source)
        record = self.confirm(source, data, self.inspect("assess", source, data))
        path = f"receipts/{record['id']}"
        before = self.call("get", path)
        response = self.client.get(f"/api/{path}/original/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), source.encode())
        ReceiptAdvice.objects.filter(pk=record["id"]).update(data=b"other")
        self.call("get", path, status=409)
        self.call(
            "post",
            path + "/decide",
            dict(
                action="posted",
                digest=before["plan"]["digest"],
                paid_on=self.date(),
                reference="BP-9",
                evidence="Bank log",
            ),
            409,
            record["version"],
        )
        self.assertFalse(Remittance.objects.exists())
