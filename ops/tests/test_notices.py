# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.duty import reconcile
from ops.duty.models import DutyNotice
from ops.models import Charge, Role, Task

from .duty import NoticeCase


class AssessmentTests(NoticeCase):
    def test_invoice_dispute_advance_recovery_and_controlled_reversal(self):
        n = self.notice()
        self.act(self.run0, "retire", self.note, 400)
        self.use(self.broker, self.workspace)
        self.act(n, "post", self.payment, 403)
        self.use(self.owner, self.workspace)
        self.act(n, "post", self.note, 400)
        self.act(n, "post", self.payment)
        v = self.extra(n)
        self.assertEqual(v["state"], "issued")
        self.assertEqual(Charge.objects.filter(pass_through=True).count(), 2)
        ap, ar = v["payable"], v["recovery"]
        self.assertEqual(self.call("get", f"charges/{ap}")["origin"]["link"], n["link"])
        self.action(ar, "void", dict(reason="Wrong"), 400)
        self.action(ap, "invoice", dict(invoice="Edited", due_on=self.expiry), 400)
        self.act(n, "dispute", dict(evidence="Query registered"))
        self.pay(ap, code=400)
        self.assertTrue(self.call("get", f"charges/{ar}")["origin"]["held"])
        self.assertTrue(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        self.act(n, "resolve", self.note)
        a = self.pay(ap)
        b = self.pay(ar, "4.80")
        self.assertEqual(self.extra(n)["advance"], "30.00")
        self.act(n, "void", self.note, 400)
        self.action(ap, "reverse", dict(payment=a["payments"][0]["id"], reason="Refund"))
        self.act(n, "void", self.note, 400)
        self.assertEqual(Charge.objects.get(pk=ap).state, "invoiced")
        self.action(ar, "reverse", dict(payment=b["payments"][0]["id"], reason="Refund"))
        self.act(n, "void", self.note)
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.assertEqual(self.extra(n)["advance"], "0.00")
        self.assertFalse(Task.objects.filter(work_link=n["link"], completed_at=None).exists())

    def test_original_conflict_direct_customer_payment_and_actual_landed(self):
        doc = self.doc(kind="other", raw=self.text.replace("22.80,11.4", "24.00,12"))
        d = self.proposal(doc, method="direct", total="36")
        self.assertEqual(d["items"][2]["amount"], "24.00")
        self.add("duty-notices", d, 400)
        n = self.add("duty-notices", dict(d, variance="Actual tax notice"))
        self.assertEqual(self.extra(n)["totals"]["landed"], "127.00")
        self.assertEqual(DutyNotice.objects.get().difference, Decimal("1.20"))
        self.review(n, 400)
        self.use(self.supervisor, self.workspace)
        self.act(n, "review", dict(self.ok, changes=True))
        self.act(n, "post", self.payment, 400)
        self.act(n, "post", dict(evidence="Customer receipt"))
        self.assertFalse(Charge.objects.exists())
        self.use(self.owner, self.workspace)
        self.call(
            "post", f"documents/{doc['id']}/archive", dict(reason="Replace"), 400, doc["version"]
        )
        self.add("duty-notices", dict(d, variance="Duplicate"), 400)
        self.use(self.member(Role.SALES), self.workspace)
        self.call("get", n["link"][1:], status=403)

    def test_equal_totals_do_not_hide_item_differences_or_stale_documents(self):
        doc = self.doc(kind="other", raw=self.text)
        data = self.proposal(doc)
        self.add("duty-notices", dict(data, items=data["items"][:2]), 400)
        self.add("duty-notices", dict(data, currency="USD"), 400)
        self.add("duty-notices", dict(data, items=[*data["items"], data["items"][0]]), 400)
        self.add("duty-notices", dict(data, method="defer"), 400)
        data["items"][0]["amount"] = "11"
        data["items"][1]["amount"] = "1"
        self.add("duty-notices", data, 400)
        self.redo(doc)
        self.add("duty-notices", dict(data, variance="Notice annotation"), 409)
        d = self.proposal(doc, method="defer", account="Deferred-1")
        n = self.add("duty-notices", d)
        self.redo(self.call("get", f"documents/{doc['id']}"))
        self.review(n, 400)
        self.review(n, result="decline")
        n = self.notice(notice_doc=doc, method="defer", account="Deferred-1")
        self.act(n, "post", self.payment)
        self.assertEqual(Charge.objects.get(direction="AP").invoice, "ASSESS-61")

    def test_empty_document_match_abstains_and_history_flags_only_with_support(self):
        other = self.doc(kind="other", raw="Original statement. Review manually.")
        d = self.proposal(other)
        self.assertNotIn("amount", d["items"][0])
        self.add("duty-notices", d, 400)
        self.assertEqual(reconcile.signal([("A", Decimal(0)), ("B", Decimal(0))], 25), {})
        profile = reconcile.signal([("A", Decimal(0)), ("B", Decimal(0)), ("C", Decimal(1))], 25)
        self.assertTrue(profile["shift"])
        self.assertEqual(profile["changed"], 1)
        self.assertEqual(profile["median"], "0.00")
        self.add(
            "duty-notices",
            dict(
                run=self.run0["id"],
                document=self.doc(self.job(), raw=self.text, kind="other")["id"],
            ),
            400,
            "match",
        )
