# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.models import Charge, Role, Task
from ops.road.models import RoadBill, RoadReceipt, RoadVoucher

from .haul import HaulCase, rule
from .routing import network

BILLS = "road-settlements"


class RoadSettlementTests(HaulCase):
    voucher = dict(
        kind="toll", issuer="River", reference="X25", amount="1.55", evidence="Toll receipt"
    )

    def quote(self, code=200, **kw):
        args = dict(run=self.trip["id"], selection="customer")
        result = self.add(BILLS, dict(args, **kw), code, "calculate")
        if code == 200:
            return result["preview"]

    def submit(self, values, code=201, **kw):
        return self.add(BILLS, dict(values, **self.proof, **kw), code)

    def draft(self, **kw):
        q = self.quote(**kw)
        self.assertEqual(q["next"], "new")
        return self.submit(q["options"][0]["values"])

    def issue(self, r, number="ROAD-1", code=200, **kw):
        self.act(
            r, "issue", dict(dict(invoice=number, due=self.tomorrow, **self.proof), **kw), code
        )

    def issued(self, **kw):
        r = self.draft(**kw)
        self.review(r)
        self.issue(r)
        return r

    def pay(self, url, amount, code=200, ref="BANK-1"):
        return self.call(
            "post",
            url + "/pay",
            dict(amount=amount, reference=ref, paid_on=self.at(0)),
            code,
            self.call("get", url)["version"],
        )

    def resolve(self, r, decision="uphold", code=200):
        self.party(self.supervisor)
        self.act(r, "resolve", dict(decision=decision, **self.proof), code)
        self.party()

    def amend(self):
        old = RoadReceipt.objects.filter(state="active", event__stop__kind="drop").first()
        return self.act(
            dict(link=f"/work/road-receipts/{old.pk}"),
            "amend",
            dict(reference="AMEND-01", witness="Revised receiver", **self.proof),
        )

    def test_proof_holds_price_revalidation_rejection_and_reuse_after_cancellation(self):
        self.tariff()
        self.mount()
        preliminary = self.quote()
        self.assertEqual(preliminary["next"], "")
        self.submit(preliminary["options"][0]["values"], 400)
        self.offer()
        self.start_run()
        self.delivered()
        self.quote(400, extras=[dict(self.voucher, amount="1.555")])
        self.quote(400, extras=[self.voucher, dict(self.voucher, issuer="RIVER")])
        stale = self.quote()["options"][0]["values"]
        self.submit(stale, 409, extras=[self.voucher])
        r = self.draft(extras=[self.voucher])
        self.act(r, "review", self.agree, 400)
        self.quote(400)
        self.assertEqual(self.extra(r)["amount"], "41.55")
        self.assertFalse(Charge.objects.exists())
        self.assertTrue(RoadVoucher.objects.get().active)
        self.review(r)
        change = self.amend()
        self.issue(r, code=409)
        self.act(r, "cancel", self.proof)
        self.assertFalse(RoadVoucher.objects.get().active)
        self.assertFalse(self.quote()["next"])
        self.review(change)
        self.submit(stale, 409)
        r = self.draft(extras=[self.voucher])
        self.review(r, dict(decision="decline", **self.proof))
        self.assertFalse(RoadVoucher.objects.filter(active=True).exists())
        self.assertFalse(Task.objects.filter(source="haul-review", completed_at=None).exists())
        self.tariff("SIGNED", priority=200, documents="signature")
        proposal = self.quote()
        self.assertIn("缺签名", str(proposal))
        self.submit(proposal["options"][0]["values"], 400)
        self.party(self.desk)
        self.call("get", "work/" + BILLS, status=403)
        self.party(self.member(Role.AUDITOR))
        self.assertEqual(self.call("get", "work/" + BILLS)["count"], 2)
        self.quote(403)

    def test_customer_job_tracks_disputes_and_new_receipt_holds_existing_postings(self):
        job = self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                goods="Books",
                origin="GBLHR",
                destination="DEHAM",
                quantity=1,
                equipment="40HQ",
                packages=5,
                weight=300,
                volume="1.2",
            ),
        )
        self.tariff()
        self.dispatched(shipment=job["id"])
        self.delivered()
        r = self.issued(extras=[self.voucher])
        self.assertEqual(self.call("get", "work/" + BILLS, dict(shipment=job["id"]))["count"], 1)
        url = "charges/" + str(self.extra(r)["charges"][0])
        charge = self.call("get", url)
        self.assertEqual(charge["direction"], "AR")
        self.assertEqual(charge["shipment"], job["id"])
        self.assertEqual(charge["origin"]["link"], r["link"])
        self.call("post", url + "/void", dict(reason="Outside source"), 400, charge["version"])
        self.assertEqual(self.pay(url, "10")["outstanding"], "31.55")
        self.act(r, "dispute", dict(reference="D1", **self.proof))
        self.pay(url, "1", 400, "BI")
        self.act(r, "resolve", dict(decision="uphold", **self.proof), 400)
        self.resolve(r, "cancel", 400)
        self.assertEqual(self.extra(r)["state"], "disputed")
        self.resolve(r)
        amendment = self.amend()
        self.assertTrue(self.extra(r)["recheck"])
        self.assertFalse(self.view(r)["content"]["prints"])
        self.pay(url, "1", 400, "BI")
        self.party(self.supervisor)
        self.act(r, "confirm", self.proof, 400)
        self.party()
        self.review(amendment)
        self.act(r, "confirm", self.proof, 400)
        self.party(self.supervisor)
        self.act(r, "confirm", self.proof)
        self.party()
        data = self.call(
            "get", r["link"][1:] + "/download/detail", dict(version=self.view(r)["version"])
        )
        self.assertIn("AMEND-01", str(data["checks"]))
        self.assertNotIn("AMEND-01", str(data["facts"]))
        self.assertTrue(self.view(r)["content"]["prints"])
        self.assertNotIn(self.proof["evidence"], str(self.view(r)["content"]["prints"]))
        self.assertEqual(self.pay(url, "31.55", ref="BI")["state"], "paid")

    def test_pooled_carrier_payables_reverse_together_and_vouchers_are_unique_per_side(self):
        self.contract_fleet()
        self.tariff(
            "CARRIER",
            side="carrier",
            party=self.vendor["id"],
            fleet=self.fleet["id"],
            terms=[rule("base", "100")],
        )
        self.tariff()
        first, second = self.pooled()
        carrier = self.issued(selection="carrier", extras=[self.voucher])
        ar = self.issued(order=first["id"], extras=[self.voucher])
        self.quote(400, order=second["id"], extras=[self.voucher])
        self.assertEqual(self.extra(ar)["amount"], "41.55")
        self.assertEqual(RoadVoucher.objects.filter(active=True).count(), 2)
        self.assertEqual(self.call("get", "work/" + BILLS, dict(q="X25"))["count"], 2)
        charges = list(Charge.objects.filter(direction="AP").order_by("pk"))
        self.assertEqual([x.amount for x in charges], [Decimal("33.85"), Decimal("67.70")])
        self.assertTrue(all(x.service_customer_id == self.vendor["id"] for x in charges))
        url = "charges/" + str(charges[-1].pk)
        posted = self.pay(url, 4)
        self.act(carrier, "dispute", dict(reference="D2", **self.proof))
        self.resolve(carrier, "cancel", 400)
        self.assertFalse(Charge.objects.filter(state="void").exists())
        self.call(
            "post",
            url + "/reverse",
            dict(payment=posted["payments"][0]["id"], reason="Returned"),
            200,
            self.call("get", url)["version"],
        )
        self.resolve(carrier, "cancel")
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.assertEqual(RoadVoucher.objects.filter(active=True).get().direction, "AR")
        self.assertEqual(self.extra(ar)["state"], "issued")
        self.issued(selection="carrier", extras=[self.voucher])

    def test_driver_pay_requires_closed_duty_and_uses_contracted_payee(self):
        vendor = self.create("customers", dict(name="Contract operator"))
        self.tariff(
            side="driver",
            party=vendor["id"],
            fleet=self.fleet["id"],
            driver=self.driver["id"],
            terms=[rule("drive", "1.55")],
        )
        self.dispatched()
        self.delivered()
        self.assertFalse(self.quote(selection="driver")["next"])
        self.finish(self.duty, km=32024)
        r = self.issued(selection="driver")
        self.assertEqual(self.extra(r)["amount"], "43.40")
        charge = Charge.objects.get()
        self.assertEqual(charge.direction, "AP")
        self.assertEqual(charge.service_customer_id, vendor["id"])
        self.assertEqual(charge.party, "Contract operator")
        self.party(self.member(Role.DRIVER))
        self.call("get", "work/" + BILLS, status=403)

    def test_recent_comparables_flag_a_material_change_and_retain_historical_basis(self):
        self.tariff()
        self.duty = self.plan()
        self.accept(self.duty)
        self.begin(self.duty)
        matrix = self.matrix(arcs=network("AB", drive=5))
        team = self.team(self.duty)
        for i in range(6):
            self.order = self.move(
                "RATE-" + str(i),
                ready=self.t(-180),
                due_from=self.t(-180),
                load_time=2,
                unload_time=2,
            )
            plan = self.reserve(self.solve(matrix, [self.order], [team])[0])
            key = self.extra(plan)["runs"][0]
            self.trip = dict(id=key, link=f"/work/road-runs/{key}")
            n = -170 + i * 28
            km = 32000 + i * 20
            self.do("offer", n - 3)
            self.do("respond", n - 2, decision="accept")
            self.do("begin", n, plate="WEST TR1", site="A", km=km)
            self.point("arrive", 1, n, km=km)
            self.point("work", 1, n)
            self.batch(1, n + 4)
            self.point("leave", 1, n + 5)
            self.point("arrive", 2, n + 13, km=km + 10)
            self.point("work", 2, n + 14)
            self.batch(2, n + 18)
            self.point("leave", 2, n + 19)
            self.point("arrive", 3, n + 25, km=km + 20)
            if i == 5:
                break
            r = self.draft()
            self.review(r)
            self.issue(r, "INV-" + str(i))
        q = self.quote(extras=[dict(self.voucher, amount="45")])
        self.assertIn("请核实差额", str(q))
        values = q["options"][0]["values"]
        self.submit(values, 400)
        r = self.submit(values, review_note="Airport terminal diversion confirmed")
        h = RoadBill.objects.get(pk=r["id"]).facts["history"]
        self.assertTrue(h["unusual"])
        self.assertEqual([h["middle"], h["mad"], len(h["sources"])], ["40.00", "0.00", 5])
        self.review(r)
        self.issue(r, "INV-1", 400)
        self.issue(r, "INV-6")

    def posted_for_driver(self):
        vendor = self.create("customers", dict(name="A driver payee"))
        self.tariff(
            side="driver",
            party=vendor["id"],
            fleet=self.fleet["id"],
            driver=self.driver["id"],
            terms=[rule("base", "122.51")],
        )
        self.tariff("CONFIDENTIAL", terms=[rule("base", "2030.15")])
        user = self.bind()
        self.mount()
        self.party(user)
        self.accept(self.duty)
        self.party()
        self.do("offer", -186)
        self.party(user)
        self.start_run()
        self.delivered()
        self.finish(self.duty, km=32024)
        self.party()
        customer = self.issued()
        pay = self.issued(selection="driver")
        return user, pay, customer

    def test_authorized_driver_statement_excludes_other_services_and_rebinding(self):
        user, bill, other = self.posted_for_driver()
        stranger = self.member(Role.DRIVER, "later_driver")
        data = dict(username=user.username, evidence="Internal contract permission")
        self.act(other, "publish", data, 400)
        self.act(bill, "publish", dict(data, username=stranger.username), 400)
        self.act(bill, "publish", data)
        self.act(bill, "publish", data, 400)
        self.party(user)
        listing = self.call("get", "work/driver-statements")
        self.assertEqual(listing["count"], 1)
        pk = listing["rows"][0]["id"]
        item = dict(link=f"/work/driver-statements/{pk}")
        self.assertEqual(self.extra(item)["balance"], "122.51")
        doc = str(self.view(item))
        for hidden in [
            "2030.15",
            "CONFIDENTIAL",
            self.proof["evidence"],
            data["evidence"],
            other["number"],
            "Greenhouse Books",
        ]:
            self.assertNotIn(hidden, doc)
        self.act(item, "acknowledge", dict(evidence="Seen"))
        self.act(item, "acknowledge", dict(evidence="Repeated"), 400)
        self.assertTrue(self.extra(item)["confirmed"])
        self.assertEqual(self.extra(item)["balance"], "122.51")
        self.party(stranger)
        self.call("get", item["link"][1:], status=404)
        self.party()
        self.call("get", item["link"][1:], status=403)
        self.act(bill, "recall", self.proof)
        self.party(user)
        self.call("get", item["link"][1:], status=404)
        self.party()
        self.act(bill, "publish", data)
        self.act(self.driver, "bind", self.proof)
        self.bind(stranger)
        for actor in [user, stranger]:
            self.party(actor)
            self.assertEqual(self.call("get", "work/driver-statements")["count"], 0)
        self.party()
        self.act(bill, "recall", self.proof)
        self.act(bill, "publish", dict(data, username=stranger.username), 400)

    def test_driver_dispute_controls_payments_and_shows_reversal_without_internal_notes(self):
        user, bill, _ = self.posted_for_driver()
        self.act(bill, "publish", dict(username=user.username, **self.proof))
        url = "charges/" + str(self.extra(bill)["charges"][0])
        self.pay(url, "10")
        self.party(user)
        item = dict(
            link="/work/driver-statements/"
            + str(self.call("get", "work/driver-statements")["rows"][0]["id"])
        )
        self.assertEqual(self.extra(item)["balance"], "112.51")
        self.act(item, "object", dict(reference="X44", evidence="Duration missing"))
        self.assertEqual(self.extra(item)["state"], "disputed")
        self.party()
        self.assertIn("Duration missing", str(self.view(bill)))
        self.pay(url, 1, 400, "B2")
        self.resolve(bill)
        self.party(user)
        self.assertIn("维持原单", str(self.view(item)))
        self.assertNotIn(self.proof["evidence"], str(self.view(item)))
        self.act(item, "object", dict(reference="X44", evidence="Reused"), 400)
        self.act(item, "object", dict(reference="X45", evidence="Unresolved"))
        self.party()
        c = self.call("get", url)
        self.call(
            "post",
            url + "/reverse",
            dict(payment=c["payments"][0]["id"], reason="Correction"),
            200,
            c["version"],
        )
        self.resolve(bill, "cancel")
        self.party(user)
        self.assertEqual(self.extra(item)["balance"], "0.00")
        self.assertFalse(self.view(item)["commands"])
        self.assertFalse(self.view(item)["content"]["prints"])
