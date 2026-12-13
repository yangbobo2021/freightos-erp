# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ops.models import Charge, Role
from ops.rail.models import RailBill, RailDebit, RailVoucher

from .railrate import RailRates

BILLS = "rail-settlements"
EXTRA = dict(code="W", kind="weigh", unit="car", rate="8.225")
BASIS = dict(authority="Authority per contract", evidence="Reviewed and compared source")


class RailStatements(RailRates):
    def settlement(self, t, status=200, **kw):
        stop = self.now.astimezone(ZoneInfo("Europe/Berlin")).date()
        args = dict(tariff=t["id"], start=str(stop - timedelta(days=12)), end=str(stop)) | kw
        result = self.add(BILLS, args, status, "calculate")
        if status == 200:
            return result["preview"]["options"][0]["values"]
        return result

    def submit(self, data, status=201, **kw):
        return self.add(BILLS, data | BASIS | kw, status)

    def issue(self, b, value, status=200, **kw):
        self.act(
            b,
            "issue",
            dict(amount=value, due=self.date(5), invoice="RD1", **self.proof) | kw,
            status,
        )

    def receipt(self, b):
        res = self.client.get(
            "/api" + b["link"] + "/download/statement/", dict(version=self.view(b)["version"])
        )
        self.assertEqual(res.status_code, 200)
        return json.loads(res.content)

    def service(self, r):
        return dict(
            stay=r["id"], issuer="RR", reference="R1", line="11", code="W", quantity=2, **self.proof
        )

    def dispute(self, b, ref="DIS"):
        self.act(b, "dispute", dict(reference=ref, **self.proof))

    def test_approved_credit_pool_service_receipts_and_nonshipment_charge(self):
        r = self.released(self.empty("E1", -80), -79)
        w = self.released(self.empty("E2", -70), -60)
        t = self.empty_rate(pool=True, charges=[EXTRA])
        self.settlement(t, 400, items=[dict(stay=w["id"])])
        x = self.service(w)
        self.settlement(t, 400, extras=[x, x])
        self.settlement(t, 400, extras=[dict(x, code="OTHER")])
        d = self.settlement(t, extras=[x])
        self.submit(d, 409, extras=[dict(x, quantity=1)])
        bill = self.submit(d)
        self.settlement(t, 400)
        self.act(r, "withdraw", self.proof, 400)
        self.pause(t, w, -69, -68, code=400)
        self.act(bill, "review", self.accept, 400)
        self.review(bill)
        self.issue(bill, "67.64", 400)
        self.issue(bill, "67.65")
        data = self.receipt(bill)["facts"]
        self.assertEqual(data["transfers"], [dict(source=r["number"], to=w["number"], units=2)])
        self.assertEqual(data["items"][1]["clock"]["units"], 5)
        self.assertEqual(data["items"][1]["extras"], "16.45")
        charge = Charge.objects.get()
        self.assertEqual(charge.amount, Decimal("67.65"))
        self.assertEqual(charge.service_customer_id, self.carrier["id"])
        self.assertIsNone(charge.shipment_id)
        self.assertTrue(RailVoucher.objects.get().active)
        other = self.empty_rate(service="hire", charges=[EXTRA])
        self.settlement(other, 400, extras=[x])
        self.settlement(other, extras=[dict(x, line="12")])

    def test_car_and_container_rates_split_to_actual_orders_at_currency_precision(self):
        self.cars()
        w = self.released(self.stay(), -70)
        t = self.rate(currency="JPY", tiers=[dict(rate="2.625")])
        bill = self.submit(self.settlement(t))
        self.review(bill)
        self.issue(bill, 11)
        self.assertEqual(
            list(Charge.objects.order_by("pk").values_list("amount", flat=True)),
            [Decimal(5), Decimal(6)],
        )
        data = self.receipt(bill)["facts"]
        self.assertEqual(
            [x["job"] for x in data["shares"]], [job["number"] for job, _, _, _ in self.boxes]
        )
        self.assertEqual(data["items"][0]["number"], w["number"])
        job, order, box, _ = self.boxes[1]
        self.released(self.stay("BX", box=box["id"]), -70)
        ar = self.rate(
            currency="KWD",
            equipment="box",
            service="storage",
            direction="AR",
            party=self.client_org["id"],
            tiers=[dict(rate="3.2228")],
        )
        receive = self.submit(self.settlement(ar))
        self.review(receive)
        self.issue(receive, "12.891")
        charge = Charge.objects.get(direction="AR")
        self.assertEqual((charge.amount, charge.shipment_id), (Decimal("12.891"), job["id"]))
        path = "charges/" + str(charge.pk)
        self.assertEqual(self.call("get", path)["origin"]["link"], receive["link"])
        self.call("post", path + "/void", dict(reason="Unapproved"), 400, charge.version)

    def test_dispute_payment_hold_reverse_and_rebill(self):
        self.freight()
        self.unload()
        r = self.released(self.stay(), -54)
        t = self.rate()
        bill = self.submit(self.settlement(t))
        self.review(bill)
        self.issue(bill, "231.20")
        charge = Charge.objects.get()
        url = "charges/" + str(charge.pk)

        def adjust(key, data, status=200):
            return self.call(
                "post", url + "/" + key, data, status, self.call("get", url)["version"]
            )

        payment = dict(amount="31.20", paid_on=self.date(), reference="BANK")
        adjust("pay", payment)
        self.dispute(bill)
        self.assertTrue(self.call("get", url)["origin"]["held"])
        adjust("pay", dict(payment, reference="OTHER"), 400)
        self.act(bill, "resolve", dict(decision="cancel", **self.proof), 400)
        self.review(bill, 400, "resolve", decision="cancel")
        self.assertEqual(self.extra(bill)["state"], "disputed")
        adjust("reverse", dict(payment=charge.payments.get().pk, reason="Confirmed reversal"))
        self.review(bill, verb="resolve", decision="cancel")
        charge.refresh_from_db()
        self.assertEqual(charge.state, "void")
        self.assertFalse(RailDebit.objects.get().active)
        self.assertEqual(self.extra(r)["state"], "closed")
        new = self.submit(self.settlement(t))
        self.review(new)
        self.issue(new, "231.20")
        self.dispute(new)
        self.review(new, verb="resolve", decision="uphold")
        self.assertEqual(self.extra(new)["state"], "issued")

    def test_pending_waiver_original_evidence_and_stated_amount(self):
        s = self.released(self.empty(), -99)
        t = self.empty_rate()
        preview = self.settlement(t)
        w = self.pause(t, s, -105, -101)
        self.settlement(t, 400)
        self.review(w)
        self.submit(preview, 409)
        changed = self.settlement(t, stated=1200)
        self.submit(changed, 400)
        b = self.submit(changed, explanation="Billing correction pending")
        self.act(w, "withdraw", self.proof, 400)
        self.act(t, "retire", self.proof, 400)
        self.review(b, decision="decline")
        self.act(w, "withdraw", self.proof)
        self.assertEqual(self.extra(b)["state"], "rejected")
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.receipt(b)["facts"]["warnings"], ["amount"])

    def test_calendar_updates_force_new_calculation_and_retirement_keeps_history(self):
        cal = self.add(
            "calendars",
            dict(
                code="ST",
                name="Terminal",
                weekdays="1234567",
                zone="Europe/Berlin",
                country="DE",
                **self.proof,
            ),
        )
        self.released(self.empty(), -40)
        t = self.empty_rate(
            method="local",
            step=None,
            calendar=cal["id"],
            free_days="working",
            charge_days="working",
            free=0,
        )
        b = self.submit(self.settlement(t))
        self.review(b)
        self.act(
            cal, "exceptions", dict(items=[dict(day=self.date(-3), working=False, reason="Stop")])
        )
        self.issue(b, 100, 409)
        self.act(b, "cancel", self.proof)
        updated = self.submit(self.settlement(t))
        self.review(updated)
        total = self.extra(updated)["total"]
        self.issue(updated, total)
        self.act(t, "retire", self.proof)
        self.assertEqual(self.receipt(updated)["facts"]["total"], total)

    def test_us_details_profile_and_zero_charge_evidence(self):
        self.a = self.station("CHI", "USCHI", zone="America/Chicago")
        self.w = self.wagon("TSTX123456", scheme="mark")
        self.released(self.stay("PUS", -82, "empty", kind="receive"), -81)
        t = self.empty_rate(service="demurrage")
        b = self.submit(self.settlement(t, profile="us", end=self.date(-1)))
        self.review(b)
        self.issue(b, "0")
        self.assertFalse(Charge.objects.exists())
        data = self.receipt(b)["facts"]
        self.assertEqual(data["items"][0]["events"]["wagon"], "TSTX123456")
        self.assertTrue(data["items"][0]["events"]["times"]["eta"])
        self.assertFalse(data["items"][0]["events"]["loaded"])
        self.assertEqual(data["items"][0]["clock"]["debits"], 0)
        self.assertEqual(RailBill.objects.get().amount, 0)
        self.party(self.member(Role.OPS))
        self.call("get", b["link"][1:], status=403)
        self.party(ws=self.remote)
        self.call("get", b["link"][1:], status=404)

    def test_pending_bill_blocks_closing_and_cross_period_double_count(self):
        self.freight()
        self.unload()
        self.released(self.stay(), -51)
        self.step_job(self.j, "arrived", day=-2)
        info = dict(place="Counter", authority="Release")
        self.act(self.r, "notify", self.trace(-32, "N", channel="mail", **info))
        self.act(
            self.r,
            "collect",
            self.trace(
                -20,
                "P",
                lines=[dict(lot=self.extra(self.r)["lots"][0]["id"], packages=12, damaged=0)],
                **info,
            ),
        )
        self.step_job(self.j, "delivered", day=0)
        t = self.rate()
        b = self.submit(self.settlement(t))
        self.step_job(self.j, "closed", 400, day=0)
        self.review(b)
        self.step_job(self.j, "closed", 400, day=0)
        other = self.rate(party=self.vendor["id"])
        self.settlement(other, 400)
        self.act(b, "cancel", self.proof)
        self.step_job(self.j, "closed", day=0)
        self.settlement(t, 400)

    def test_pool_rechecks_late_verified_releases_before_posting(self):
        self.released(self.empty("OLDA", -120), -90)
        t = self.empty_rate(pool=True)
        b = self.submit(self.settlement(t))
        self.review(b)
        self.released(self.empty("OLDB", -104), -103)
        self.issue(b, 315, 409)
        self.act(b, "cancel", self.proof)
        updated = self.submit(self.settlement(t))
        self.assertEqual(len(self.receipt(updated)["facts"]["items"]), 2)
        self.assertEqual(self.receipt(updated)["facts"]["transfers"][0]["units"], 2)
