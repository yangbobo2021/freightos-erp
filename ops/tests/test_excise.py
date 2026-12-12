# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from rest_framework.exceptions import ValidationError

from ops.excise.models import ExciseEvent, ExciseReturn
from ops.excise.service import guard_step
from ops.models import Role, Shipment, Stage, Task

from .duty import NoticeCase


class ExciseTests(NoticeCase):
    def setUp(self):
        super().setUp()
        start = str(self.today - timedelta(days=2))
        scope = dict(holder="CENTRE-1", jurisdiction="GB", currency="GBP", facility="Site P")
        self.goods = dict(cargo=self.cargo0["id"], product="TRAIN", unit="PCS", quantity=4)
        self.control = dict(
            **scope,
            shipment=self.job0["id"],
            kind="suspended",
            gate="departure",
            receiver="School",
            destination="Port",
            license="Registry evidence",
            valid_from=start,
            valid_until=self.expiry,
            guarantee="Guarantee receipt",
            planned=self.when(-21),
            deadline=self.expiry,
            items=[self.goods],
            **self.note,
        )
        self.scope = dict(**scope, start=start, end=self.date, due=self.expiry)

    def receipt(self, mins, **other):
        return {**self.note, "at": self.when(mins), "reference": "Ref-" + str(mins), **other}

    def transit(self, **d):
        r = self.add("excise-moves", dict(self.control, **d))
        self.review(r)
        self.act(r, "submit", self.receipt(-30))
        self.act(r, "validate", self.receipt(-25, decision="accept", arc="SAMPLE-ARC"))
        self.act(r, "dispatch", self.receipt(-20))
        return r

    def goods_id(self, r):
        return str(self.extra(r)["lines"][0]["id"])

    def discharge(self, r):
        k = self.goods_id(r)
        self.act(r, "receive", self.receipt(-5, items=[dict(line=k, received=4, accepted=4)]))
        self.act(r, "report", self.receipt(-4))
        self.act(
            r,
            "finish",
            self.receipt(
                0, duty_date=self.date, items=[dict(line=k, taxable=4, levy="5", basis="Decision")]
            ),
        )

    def period_values(self, **kw):
        p = self.add("excise-returns", dict(self.scope, **kw), 200, "compile")
        return dict(p["preview"]["options"][0]["values"], **self.note)

    def filed(self, docref, decision="accept", **kw):
        r = self.add("excise-returns", self.period_values(**kw))
        self.review(r)
        self.act(r, "file", dict(at=self.when(), channel="Authorized channel", receipt=docref))
        self.act(
            r, "reply", dict(at=self.when(), authority="Decision", decision=decision, **self.note)
        )
        return r

    def test_validation_short_receipt_diversion_and_discharge(self):
        r = self.add("excise-moves", self.control)
        j = Shipment.objects.get(pk=self.job0["id"])
        with self.assertRaises(ValidationError):
            guard_step(j, Stage.DEPARTED)
        self.act(r, "review", self.ok, 400)
        self.review(r)
        self.act(r, "submit", self.receipt(-32))
        self.act(r, "dispatch", self.receipt(-22), 400)
        self.act(r, "validate", self.receipt(-30, decision="accept"), 400)
        self.act(r, "validate", self.receipt(-31, decision="accept", arc="SAMPLE-01"))
        self.act(r, "dispatch", self.receipt(-23), 400)
        self.act(r, "dispatch", self.receipt(-20))
        guard_step(j, Stage.DEPARTED)
        with self.assertRaises(ValidationError):
            guard_step(j, Stage.DELIVERED)
        self.act(r, "void", self.receipt(-19), 400)
        self.add("excise-moves", self.control, 400)
        k = self.goods_id(r)
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.act(r, "receive", self.receipt(-18, items=[dict(line=k, received=4, accepted=2)]), 400)
        self.act(
            r,
            "receive",
            self.receipt(
                -18, items=[dict(line=k, received=4, accepted=2, difference="Two refused")]
            ),
        )
        self.use(self.owner, self.workspace)
        self.act(r, "report", self.receipt(-17))
        self.act(r, "return", self.receipt(-16))
        self.act(r, "report", self.receipt(-15))
        self.act(
            r,
            "redirect",
            self.receipt(-13, receiver="Other", destination="Airport", deadline=self.expiry),
        )
        self.act(r, "receive", self.receipt(-8, items=[dict(line=k, received=2, accepted=2)]))
        self.act(r, "report", self.receipt(-4))
        self.act(
            r,
            "finish",
            self.receipt(
                -5, duty_date=self.date, items=[dict(line=k, taxable=4, levy=5, basis="Assessment")]
            ),
            400,
        )
        self.act(
            r,
            "finish",
            self.receipt(
                0, duty_date=self.date, items=[dict(line=k, taxable=4, levy=5, basis="Assessment")]
            ),
        )
        self.assertIn("Two refused", str(self.view(r)))
        self.assertEqual(self.extra(r)["state"], "done")
        self.assertEqual(self.extra(r)["lines"][0]["accepted"], "4")
        self.assertEqual(ExciseEvent.objects.filter(kind="receive").count(), 2)
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        guard_step(j, Stage.DELIVERED, self.today)

    def test_paid_excise_existing_notice_credit_cannot_be_reversed(self):
        n = self.notice()
        self.act(n, "post", self.payment)
        ap = self.extra(n)["payable"]
        d = dict(notice=n["id"], kind="paid", items=[dict(self.goods, credit="2")])
        self.add("excise-moves", dict(self.control, **d), 400)
        settled = self.pay(ap)
        self.add(
            "excise-moves",
            dict(self.control, notice=n["id"], kind="paid", items=[dict(self.goods, credit=3)]),
            400,
        )
        r = self.transit(**d)
        self.action(ap, "reverse", dict(payment=settled["payments"][0]["id"], reason="Cancel"), 400)
        self.act(n, "void", self.note, 400)
        self.discharge(r)
        self.add("excise-moves", dict(self.control, **d), 409)
        draft = self.add("excise-returns", self.period_values())
        self.assertEqual(self.extra(draft)["balance"], "3.00")

    def test_late_discharge_supersedes_preview_and_nil_review_needs_reason(self):
        r = self.transit()
        data = self.period_values()
        report = self.add("excise-returns", data)
        self.assertEqual(self.extra(report)["pending"], 1)
        self.review(report, 400)
        self.discharge(r)
        self.assertIn("新增核销", str(self.view(report)))
        self.review(report, 409)
        self.act(report, "void", self.note)
        self.add("excise-returns", data, 409)
        new = self.add("excise-returns", self.period_values())
        self.assertEqual(self.extra(new)["rows"], 1)
        self.add("excise-returns", self.scope, 400, "compile")
        self.review(new)
        self.act(new, "file", dict(at=self.when(), channel="Portal", receipt="ACTUAL"))

    def test_return_resubmission_payment_and_credit_amendment(self):
        self.discharge(self.transit())
        first = self.filed("FIRST", "decline")
        self.assertEqual(self.extra(first)["state"], "returned")
        again = self.filed("SECOND", prior=first["id"], basis="Authority clarification")
        settle = dict(paid_on=self.date, direction="AP", amount="5", settlement="Bank", **self.note)
        self.act(again, "settle", dict(settle, amount=4), 400)
        self.act(again, "settle", settle)
        amended = self.filed(
            "FINAL", prior=again["id"], adjustment="-1.25", basis="Credit note based on correction"
        )
        self.assertEqual(self.extra(amended)["balance"], "-1.25")
        self.act(amended, "settle", dict(settle, amount="1.25", settlement="Credit"), 400)
        self.act(
            amended, "settle", dict(settle, direction="AR", amount="1.25", settlement="Credit")
        )
        self.assertEqual(ExciseReturn.objects.get(pk=amended["id"]).data["paid"], "5.00")
        self.assertFalse(Task.objects.filter(source="excise-report", completed_at=None).exists())
