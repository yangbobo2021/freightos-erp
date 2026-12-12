# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from ops.models import Charge, Task
from ops.warehouse.audit import audit

from .warehouse import ago
from .waves import WaveCase


def rate(code="RENT", service="closing", basis="unit", price="1", **kw):
    return dict(code=code, service=service, basis=basis, rate=price, **kw)


class RentTests(WaveCase):
    def setUp(self):
        super().setUp()
        self.zone = ZoneInfo("Europe/London")
        self.end = timezone.localdate(timezone=self.zone) - timedelta(days=2)
        self.start = self.end - timedelta(days=3)
        self.rule = dict(
            reference="W1",
            contract=self.contract["id"],
            currency="GBP",
            start=str(self.start - timedelta(days=20)),
            end=str(self.end + timedelta(days=30)),
            **self.proof,
        )

    def at(self, i, h=10):
        return datetime.combine(self.start + timedelta(days=i), time(h), self.zone).isoformat()

    def price(self, *items, **kw):
        r = self.add("storage-prices", dict(self.rule, items=items or [rate()], **kw))
        self.review(r)
        return r

    def plan(self, card, code=200, **kw):
        data = dict(tariff=card["id"], start=str(self.start), end=str(self.end))
        r = self.add("storage-bills", dict(data, **kw), code, "calculate")
        if code == 200:
            return r["preview"]["options"][0]["values"]

    def draft(self, card, **kw):
        return self.add("storage-bills", dict(self.plan(card, **kw), **self.proof))

    def post(self, r, ref="BILL-I", code=200):
        self.act(
            r, "issue", dict(invoice=ref, due=str(self.end + timedelta(days=1)), **self.proof), code
        )
        return self.extra(r)

    def issued(self, card, **kw):
        r = self.draft(card, **kw)
        self.review(r)
        self.post(r)
        return r

    def adjustment(self, prev, id):
        data = self.act(prev, "reprice")["preview"]["options"][0]["values"]
        r = self.act(prev, "adjust", dict(data, **self.proof))
        self.review(r)
        self.post(r, id)
        return r

    def pay(self, path, amount, code=200, ref="PAY-1"):
        return self.call(
            "post",
            path + "/pay",
            dict(amount=amount, reference=ref, paid_on=self.date),
            code,
            self.call("get", path)["version"],
        )

    def detail(self, r):
        return self.call(
            "get", r["link"][1:] + "/download/detail", dict(version=self.view(r)["version"])
        )["facts"]

    def test_review_period_overlap_roles_and_currency_checks(self):
        for item in [
            rate(basis="events"),
            rate(threshold=2),
            rate(service="ship", free_days=1),
            rate(service="base"),
            rate(floor="1.231"),
        ]:
            self.add("storage-prices", dict(self.rule, items=[item]), 400)
        r = self.add("storage-prices", dict(self.rule, items=[rate()]))
        self.act(r, "review", self.ok, 400)
        self.review(r)
        other = self.add("storage-prices", dict(self.rule, reference="NEXT", items=[rate()]))
        self.review(other, 400)
        self.plan(r, 400, end=self.date)
        self.plan(r, 400, start=self.date)
        self.use(self.keeper, self.workspace)
        self.call("get", "work/storage-prices", status=403)
        self.call("get", "work/storage-bills", status=403)

    def test_local_free_days_peak_labels_and_atomic_moves(self):
        self.opening(self.row(7, plate="L"), self.row(3, plate="L"), at=self.at(-1))
        target = self.bin("A02")
        source = self.position(quantity=7)
        self.act(
            source,
            "move",
            dict(
                scan="REF",
                source="A01",
                destination=target["id"],
                target="A02",
                at=self.at(1),
                quantity=4,
                plate="M",
                **self.proof,
            ),
        )
        self.act(
            self.position(plate="M"),
            "move",
            dict(
                scan="REF",
                source="A02",
                destination=self.rack["id"],
                target="A01",
                at=self.at(1, 15),
                quantity=4,
                plate="L",
                **self.proof,
            ),
        )
        card = self.price(
            rate(free_days=2),
            rate("PEAK", "peak"),
            rate("LABEL", "closing", "labels"),
            rate("BINS", "peak", "bins"),
            rate("WORK", "move", "kg", price="0.25"),
            rate("CNT", "move", "events"),
            rate("VOL", "closing", "m3", price="1.25"),
        )
        r = self.draft(card)
        self.assertEqual(
            self.extra(r)["subtotal"],
            dict(
                RENT="30.00",
                PEAK="40.00",
                LABEL="4.00",
                BINS="5.00",
                WORK="2.00",
                CNT="2.00",
                VOL="5.00",
            ),
        )
        data = self.detail(r)
        self.assertEqual(data["zone"], "Europe/London")
        self.assertEqual(len(data["opening"]), 2)
        self.assertEqual(data["total"], "88.00")
        self.assertEqual(sum(x["peak_at"] == "opening" for x in data["lines"]), 7)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_increment_overage_and_currency_floor(self):
        self.opening(self.row(11), at=self.at(1))
        card = self.price(
            rate(price="1.125", allowance=1, step=3, threshold=2, excess="0.5625"),
            rate("MIN", "peak", "m3", price="0.01", floor="1.5"),
            rate("FIX", "base", "flat", price="2.125"),
            minimum=20,
        )
        r = self.draft(card)
        data = self.detail(r)
        self.assertEqual(data["subtotal"], dict(RENT="10.14", MIN="4.50", FIX="2.13"))
        self.assertEqual(data["top_up"], "3.23")
        self.assertEqual(self.extra(r)["total"], "20.00")

    def test_stale_calculation_and_late_positive_supplement(self):
        self.opening(self.row(5), at=self.at(0))
        card = self.price()
        old = self.plan(card)
        self.opening(self.row(1), at=self.at(2), ref="LATE-A")
        self.add("storage-bills", dict(old, **self.proof), 409)
        r = self.draft(card)
        self.plan(card, 400)
        self.review(r)
        self.opening(self.row(3), at=self.at(3), ref="LATE-B")
        self.post(r, code=409)
        self.act(r, "cancel", self.proof)
        bill = self.issued(card)
        self.assertEqual(self.extra(bill)["amount"], "25.00")
        self.plan(card, 400)
        self.opening(self.row(2), at=self.at(1), ref="LATE-C")
        self.assertTrue(self.extra(bill)["recheck"])
        self.pay("charges/" + str(self.extra(bill)["charge"]), 1, 400)
        revised = self.adjustment(bill, "PLUS-1")
        self.assertEqual(self.extra(revised)["amount"], "6.00")
        self.assertEqual(self.extra(revised)["total"], "31.00")
        self.assertEqual(self.extra(bill)["total"], "25.00")
        self.assertFalse(self.extra(bill)["current"])
        self.assertFalse(Task.objects.filter(source="rent-late", completed_at=None).exists())
        self.assertEqual(sum(x.amount for x in Charge.objects.all()), 31)

    def test_external_warehouse_ar_dispute_aging_partial_receipt_and_reversal(self):
        self.opening(self.row(3), at=self.at(0))
        r = self.issued(self.price())
        url = "charges/" + str(self.extra(r)["charge"])
        charge = self.call("get", url)
        self.assertEqual(charge["origin"]["link"], r["link"])
        self.assertIsNone(charge["shipment"])
        self.assertEqual(charge["amount"], "12.00")
        self.call(
            "post",
            "charges",
            dict(
                service_customer=self.customer["id"],
                currency="GBP",
                direction="AR",
                party="A",
                amount="2",
                item="Fee",
            ),
            400,
        )
        self.call("post", url + "/void", dict(reason="Wrong path"), 400, charge["version"])
        self.act(r, "dispute", dict(reference="D1", **self.proof))
        self.pay(url, 1, 400)
        self.act(r, "resolve", dict(decision="uphold", **self.proof), 400)
        self.review(r, result="uphold", action="resolve")
        paid = self.pay(url, "2.50")
        self.assertEqual(paid["outstanding"], "9.50")
        aging = self.call("get", "aging", dict(party="River College", currency="GBP"))
        self.assertEqual(aging["lines"][0]["balance"], "9.50")
        data = self.call("get", "analytics")
        self.assertEqual(data["customers"][0]["shipment__customer_id"], self.customer["id"])
        self.assertEqual(data["customers"][0]["ar"], "12.00")
        done = self.pay(url, "9.50", ref="PAY-2")
        self.assertEqual(done["state"], "paid")
        reversed = self.call(
            "post",
            url + "/reverse",
            dict(payment=paid["payments"][0]["id"], reason="Bank correction"),
            200,
            done["version"],
        )
        self.assertEqual(reversed["outstanding"], "2.50")

    def test_pick_reversal_reprices_original_period_as_refund(self):
        self.opening(self.row(10), at=self.at(-1))
        r = self.reserve(self.release())
        w = self.wave()
        self.scan(w, 10, tote="C1", at=self.at(2))
        card = self.price(rate("PICK", "pick", "unit", price="0.515"))
        bill = self.issued(card)
        self.assertEqual(self.extra(bill)["amount"], "5.15")
        receipt = self.extra(w)["scans"][0]
        row = dict(
            receipt=receipt["id"],
            tote="C1",
            scan="REF",
            quantity=10,
            target=self.rack["id"],
            bin="A01",
        )
        self.act(r, "unpick", dict(at=ago(), items=[row], **self.proof))
        self.assertTrue(self.extra(bill)["recheck"])
        adjustment = self.adjustment(bill, "NEG-1")
        self.assertEqual(self.extra(adjustment)["total"], "0.00")
        self.assertEqual(self.extra(adjustment)["amount"], "-5.15")
        self.assertEqual(Charge.objects.get(direction="AP").amount, Decimal("5.15"))
        self.assertEqual(self.call("get", "analytics")["all"]["GBP"]["margin"], "0.00")
