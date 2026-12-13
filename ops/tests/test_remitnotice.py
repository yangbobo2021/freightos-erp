# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from decimal import Decimal
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile

from ops.models import Payment, Remittance

from .test_clientbills import BillingClient


class PaymentNotices(BillingClient):
    def setUp(self):
        super().setUp()
        self.access = self.grant(
            self.access,
            "change",
            scope="account",
            permissions=["billing", "remit"],
            until=self.expiry(),
        )

    def line(self, b, amount="30.00"):
        d = self.retrieve(self.deliver(b))
        return dict(delivery=d["id"], token=d["token"], amount=amount)

    def submit(self, *items, code=201, **kw):
        body = dict(
            items=list(items),
            reference="BP-9",
            currency="USD",
            paid_on=self.date(),
            amount=str(sum(Decimal(i["amount"]) for i in items)),
            sender="Aria",
            note="Freight remittance",
        )
        body.update(kw)
        options = {}
        if "file" in kw:
            body["items"] = json.dumps(body["items"])
            options["format"] = "multipart"
        r = self.post("receipts", body, code, **options)
        if code == 201:
            return "receipts/" + str(r["id"])

    def act_on(self, p, action="posted", status=200, **kw):
        current = self.call("get", p)
        data = dict(
            action=action,
            evidence="Bank confirmed",
            reply="Checked",
            paid_on=self.date(),
            reference="BP-9",
            digest=current["plan"].get("digest"),
        )
        return self.call("post", p + "/decide", dict(data, **kw), status, current["version"])

    def test_payer_evidence_across_two_bills_post_once_and_report_reversals(self):
        b = self.approved([self.charge(), self.charge(1)])
        other = self.approved()
        l1 = self.line(b, "190.00")
        l2 = self.line(other, "21.10")
        data = f"Paid USD 211.10\nBP-9\n{b['reference']} {other['reference']}".encode()
        path = self.submit(l1, l2, file=SimpleUploadedFile("advice.txt", data))
        self.assertEqual(self.retrieve(path + "/file"), data)
        self.assertEqual(self.retrieve(path)["state"], "pending")
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.bill(b)["balance"], "331.56")
        self.assertIn("receipt_advice", str(self.call("get", "decisions", dict(group="money"))))
        self.assertEqual(
            self.call("get", "receipts", dict(view="pending", bill=b["id"]))["count"], 1
        )
        d = self.call("get", path)
        plan = d["plan"]
        self.assertEqual([r["amount"] for r in plan["items"]], ["165.78", "24.22", "21.10"])
        self.assertTrue(all(plan["findings"].values()))
        self.assertEqual(plan["findings"]["bills"], [b["reference"], other["reference"]])
        self.act_on(path, status=409, digest="stale")
        result = self.act_on(path)
        self.assertEqual(result["state"], "confirmed")
        self.assertEqual(result["effective"], "211.10")
        self.act_on(path, status=400)
        self.assertEqual(Remittance.objects.count(), 1)
        self.assertEqual(self.bill(b)["balance"], "141.56")
        self.assertNotIn("Bank confirmed", str(self.retrieve(path)))
        p = Payment.objects.get(amount="21.1")
        self.call(
            "post",
            f"charges/{p.charge_id}/reverse",
            dict(payment=p.pk, reason="Different bill"),
            version=p.charge.version,
        )
        c = self.retrieve(path)
        self.assertEqual((c["state"], c["effective"]), ("partial", "190.00"))
        p.remittance.refresh_from_db()
        self.call(
            "post",
            f"remittances/{p.remittance_id}/reverse",
            dict(reason="Wrong payer"),
            version=p.remittance.version,
        )
        self.assertEqual(self.retrieve(path)["state"], "reversed")
        self.assertEqual(self.call("get", "receipts", dict(view="reversed"))["count"], 1)

    def test_only_exact_existing_receipt_qualifies_after_balances_change(self):
        b = self.approved()
        other = self.approved([self.charge(1)])
        first = self.line(b)
        second = self.line(other)
        path = self.submit(first, second)
        plan = self.call("get", path)["plan"]
        wrong = self.create("remittances", self.bank(b["lines"], "60", "OTHER"))
        self.act_on(path, status=409, digest=plan["digest"])
        self.assertFalse(self.call("get", path)["plan"]["links"])
        self.act_on(path, "linked", 400, receipt=wrong["id"])
        self.act_on(path, status=400)
        correct = self.create(
            "remittances", self.bank(self.bill(b)["lines"] + other["lines"], "30", "BP-9")
        )
        self.assertEqual(self.call("get", path)["plan"]["links"], [correct["id"]])
        self.act_on(path, status=400)
        self.act_on(path, "linked", receipt=correct["id"])
        self.assertEqual(Remittance.objects.count(), 2)
        self.assertEqual(self.bill(other)["balance"], "135.78")
        self.assertNotIn("OTHER", str(self.retrieve(path)))
        self.assertEqual(self.retrieve(path)["effective"], "60.00")

    def test_pending_receipt_withdrawal_return_reissue_and_grant_changes(self):
        field = self.line(self.approved())
        self.submit(field, field, code=400)
        self.submit(field, code=400, amount="30.01")
        self.submit(dict(field, amount="30.001"), code=400)
        self.submit(field, code=400, currency="CAD")
        self.submit(field, code=400, paid_on=self.date(1))
        source = b"Official remittance advice"
        path = self.submit(field, file=SimpleUploadedFile("receipt.txt", source))
        self.submit(field, reference="bp-9", code=400)
        self.submit(
            field, reference="Another", file=SimpleUploadedFile("duplicate.txt", source), code=400
        )
        key = str(uuid4())
        for _ in range(2):
            self.post(
                path, dict(action="withdraw", note="Incorrect amount"), 200, version=1, key=key
            )
        self.act_on(path, status=400)
        new = self.submit(field)
        self.act_on(new, "returned", reply="See charge number")
        self.assertEqual(self.retrieve(new)["reply"], "See charge number")
        self.assertFalse(Payment.objects.exists())
        self.enter(self.customer, permissions=["billing", "remit"], username="AP2@example.org")
        self.retrieve(new, 404)
        self.submit(field, code=400)
        self.grant(
            self.access, "change", scope="account", permissions=["billing"], until=self.expiry()
        )
        self.retrieve("receipts", 403)
        self.use(self.member("sales"), self.workspace)
        self.call("get", path, {}, 403)
        self.call("get", path + "/original", {}, 403)

    def test_dispute_or_removed_delivery_prevents_posting_and_forces_recheck(self):
        b = self.approved()
        field = self.line(b)
        path = self.submit(field)
        plan = self.call("get", path)["plan"]
        self.respond(self.retrieve("bills/" + str(field["delivery"])), "disputed", note="Check")
        self.act_on(path, status=409, digest=plan["digest"])
        self.act_on(path, status=400)
        self.assertIn("hold", self.call("get", path)["plan"]["blocks"])
        self.act(
            self.bill(b),
            "portal",
            action="hide",
            delivery=field["delivery"],
            delivery_version=1,
            reason="Stop access",
        )
        self.assertFalse(self.retrieve(path)["items"][0]["reference"])
        self.assertIn("scope", self.call("get", path)["plan"]["blocks"])
        self.assertFalse(Payment.objects.exists())

    def test_equal_installments_require_bank_evidence_and_separate_reference(self):
        b = self.approved()
        self.create("remittances", self.bank(b["lines"], ref="Initial"))
        path = self.submit(self.line(self.bill(b)))
        self.act_on(path, status=400, difference="Second instalment")
        self.act_on(path, status=400, distinct=True)
        self.act_on(path, distinct=True, difference="Second instalment")
        self.assertEqual(Remittance.objects.count(), 2)
        self.assertEqual(self.bill(b)["balance"], "105.78")

    def test_unverified_payer_advice_blocks_old_collection_and_does_not_replace_bank_proof(self):
        b = self.approved(issue_on=self.date(-10), due_on=self.date(-4))
        other = self.approved(issue_on=self.date(-10), due_on=self.date(-4))
        payment_line = self.line(b)
        old = self.create("briefs", dict(bill=other["id"]))
        self.assertEqual(old["brief"]["actions"][0]["key"], "contact")
        path = self.submit(payment_line)
        self.call(
            "post",
            f"briefs/{old['id']}/execute",
            dict(choice="contact", channel="email", contacted=True),
            409,
            old["version"],
        )
        now = self.create("briefs", dict(bill=other["id"]))
        self.assertEqual(now["brief"]["block"], "reported")
        self.assertEqual(now["brief"]["actions"][0]["key"], "reconcile")
        self.assertFalse(now["brief"]["account"]["draft"])
        self.assertEqual(now["brief"]["bill"]["balance"], "165.78")
        self.assertEqual(now["brief"]["reports"][0]["amount"], "30.00")
        self.assertFalse(Payment.objects.exists())
        self.act_on(path)
        fresh = self.create("briefs", dict(bill=b["id"]))
        self.assertEqual(fresh["brief"]["bill"]["balance"], "135.78")
        self.assertFalse(fresh["brief"]["reports"])
