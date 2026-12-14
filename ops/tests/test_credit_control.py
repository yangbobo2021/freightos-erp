# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.air.models import AirBooking
from ops.billing.models import CreditControl
from ops.models import Milestone, Shipment
from ops.sea.models import CarrierRequest

from .air import AirCase
from .sea import SeaCase
from .test_funds import FundsCase


class Control:
    def credit_day(self, n=0):
        return str(timezone.localdate() + timedelta(days=n))

    def proposal(self, customer=None, **kw):
        return dict(
            dict(
                customer=(customer or self.customer)["id"],
                currency="USD",
                kind="limit",
                ceiling="100.00",
                grace_days=15,
                expires=self.credit_day(90),
                evidence="Review 404",
                reason="Updated terms",
            ),
            **kw,
        )

    def revision(self, o, action, status=200, **params):
        return self.call(
            "post", f"credit-controls/{o['id']}/{action}", params, status, o["version"]
        )

    def decide(self, o, status=200, accept=True):
        self.use(self.reviewer, self.workspace)
        result = self.revision(o, "decide", status, approve=accept, opinion="Checked")
        self.use(self.owner, self.workspace)
        return result

    def live(self, customer=None, **kw):
        return self.decide(self.create("credit-controls", self.proposal(customer, **kw)))

    def temporary(self, o, job, gate="booking", status=201):
        return self.revision(
            o,
            "exception",
            status,
            shipment=job["id"],
            gate=gate,
            expires=self.credit_day(2),
            reason="Guarantee",
            evidence="Bank confirmation",
        )

    def check_job(self, job):
        return self.call("get", f"shipments/{job['id']}/credit")


class CreditDecisions(Control, FundsCase):
    def setUp(self):
        super().setUp()
        self.reviewer = self.peer

    def test_limit_uses_contract_customer_even_after_name_change(self):
        a = self.charge(amount="83", party="Disbursing agent")
        self.charge(1, amount="54")
        self.charge(1, amount="70", direction="AP")
        self.record(self.approve(self.advance(direction="AR")))
        hold = self.live()
        self.assertEqual(hold["current"]["estimated"], "137.00")
        self.assertEqual(hold["current"]["open"], "0.00")
        self.assertEqual(hold["current"]["reasons"], ["limit"])
        self.assertEqual(self.call("get", f"credit-controls/{hold['id']}/charges")["count"], 2)
        self.call("patch", f"customers/{self.customer['id']}", dict(name="Aster II"), version=1)
        row = self.check_job(self.jobs[0])
        self.assertEqual(row["details"]["booking"][0]["job"], "83.00")
        row = self.call("get", "credit-controls", dict(live=1))
        self.assertEqual(row["results"][0]["current"]["free"], "-37.00")
        fee = f"charges/{a['charge']}"
        self.call(
            "post",
            fee + "/invoice",
            dict(invoice="I001", issue_on=self.credit_day(-21), due_on=self.credit_day(-18)),
            version=1,
        )
        self.call(
            "post",
            fee + "/pay",
            dict(amount="66", paid_on=self.credit_day(-8), reference="WIRE-9"),
            version=2,
        )
        current = self.check_job(self.jobs[0])["details"]["booking"][0]
        self.assertEqual(current["reasons"], ["arrears"])
        self.assertEqual((current["blocked"], current["used"]), ("17.00", "71.00"))
        self.call(
            "post",
            fee + "/pay",
            dict(amount="17", paid_on=self.credit_day(), reference="WIRE-10"),
            version=3,
        )
        self.assertEqual(self.check_job(self.jobs[0])["blocked"], [])
        other = self.create("customers", dict(name="Other entity"))
        self.call("patch", f"shipments/{self.jobs[0]['id']}", dict(customer=other["id"]), 400, 1)

    def test_waiver_scope_and_revision_are_checked_on_each_commitment(self):
        a = self.charge()
        b = self.charge(1)
        policy = self.live()
        one, other = self.jobs
        req = self.temporary(policy, one)
        self.revision(req, "decide", 403, approve=True, opinion="Self approval")
        self.charge(1, amount="33")
        self.decide(req, 409)
        self.revision(req, "cancel", reason="Out of date")
        waiver = self.decide(self.temporary(policy, one))
        self.assertEqual(self.check_job(one)["blocked"], ["release"])
        self.assertEqual(self.check_job(other)["blocked"], ["booking", "release"])
        self.charge(0, amount="2")
        self.assertIn("booking", self.check_job(one)["blocked"])
        new = self.live(previous=policy["id"], include_estimates=False)
        self.assertEqual(self.check_job(one)["blocked"], [])
        self.assertEqual(CreditControl.objects.get(pk=waiver["id"]).state, "superseded")
        self.call(
            "post",
            f"charges/{a['charge']}/invoice",
            dict(invoice="IN-A", due_on=self.credit_day(12)),
            version=1,
        )
        self.assertEqual(self.check_job(other)["blocked"], ["booking", "release"])
        self.assertEqual(self.check_job(one)["details"]["release"][0]["policy"], new["id"])
        self.call("post", f"charges/{b['charge']}/void", dict(reason="Extra"), version=1)

    def test_revisions_coverage_expiry_and_retirement(self):
        self.charge(currency="EUR")
        self.assertFalse(self.check_job(self.jobs[0])["controlled"])
        self.call("post", "credit-controls", self.proposal(currency="JPY", ceiling="33.33"), 400)
        self.call("post", "credit-controls", self.proposal(expires=self.credit_day(-1)), 400)
        pending = self.create("credit-controls", self.proposal())
        self.assertFalse(self.check_job(self.jobs[0])["controlled"])
        self.revision(pending, "decide", 403, approve=True, opinion="Mine")
        self.call("post", "credit-controls", self.proposal(), 409)
        active = self.decide(pending)
        self.assertIn("uncovered", self.check_job(self.jobs[0])["details"]["booking"][0]["reasons"])
        eur = self.live(currency="EUR", ceiling="200")
        self.assertEqual(self.check_job(self.jobs[0])["blocked"], [])
        CreditControl.objects.filter(pk=eur["id"]).update(expires=self.credit_day(-1))
        self.assertIn("expired", self.check_job(self.jobs[0])["details"]["booking"][0]["reasons"])
        changes = self.create("credit-controls", self.proposal(previous=active["id"], kind="hold"))
        self.decide(changes, accept=False)
        self.assertEqual(CreditControl.objects.get(pk=active["id"]).state, "active")
        self.live(kind="retire", previous=active["id"])
        self.live(currency="EUR", kind="retire", previous=eur["id"])
        self.assertFalse(self.check_job(self.jobs[0])["controlled"])

    def test_operations_see_only_the_gate_and_no_other_company(self):
        policy = self.live(kind="hold")
        self.use(self.member("ops"), self.workspace)
        self.assertEqual(
            self.check_job(self.jobs[0]),
            dict(controlled=True, blocked=["booking", "release"], details=None),
        )
        inspection = f"shipments/{self.jobs[0]['id']}/readiness"
        results = self.call("get", inspection)
        self.assertEqual(results["issues"][0]["key"], "credit")
        self.assertEqual(results["issues"][0]["to"], "")
        self.assertNotIn("USD", str(results))
        self.assertNotIn("Review 404", str(results))
        self.call("get", "credit-controls", status=403)
        self.use(self.member("sales"), self.workspace)
        sale = self.call("get", inspection)
        self.assertTrue(sale["issues"][0]["to"].startswith("/credit?customer="))
        self.assertFalse(sale["allowed"])
        self.revision(policy, "exception", 403)
        self.use(self.owner, self.remote)
        self.call("get", f"credit-controls/{policy['id']}", status=404)
        self.call("post", "credit-controls", self.proposal(), 400)

    def test_manual_booking_and_delivery_each_require_authority(self):
        job = self.jobs[0]
        url = f"shipments/{job['id']}"
        master = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="NLRTM",
                carrier="A",
                vessel="B",
                voyage="015",
                etd=self.credit_day(),
                eta=self.credit_day(),
            ),
        )
        self.call("patch", url, dict(consol=master["id"], booking="BOOK"), version=1)
        policy = self.live(kind="hold")

        def step(stage, status):
            return self.call(
                "post",
                url + "/advance",
                dict(stage=stage, occurred_on=self.credit_day(), evidence="Confirmed"),
                status,
                self.call("get", url)["version"],
            )

        step("booked", 400)
        self.decide(self.temporary(policy, job))
        step("booked", 200)
        Shipment.objects.filter(pk=job["id"]).update(stage="arrived")
        self.assertIsNone(self.call("get", url)["packages"])
        self.assertIn("财务复核", str(step("delivered", 400)))
        self.decide(self.temporary(policy, job, "release"))
        self.assertIsNone(step("delivered", 200)["delivery_variance"])
        evidence = self.call(
            "get", "performance", dict(report="service", by="deliver", metric="signed_pieces")
        )["current"]["measures"]
        self.assertEqual(evidence["unquantified"]["value"], "1")
        self.assertIsNone(evidence["signed_pieces"]["value"])
        self.assertTrue(Milestone.objects.filter(stage="delivered").exists())


class AirCredit(Control, AirCase):
    def test_air_house_hold_does_not_consume_capacity(self):
        self.reviewer = self.member("finance")
        self.setup_file(n=2)
        flight = self.flight()
        policy = self.live(kind="hold")
        self.decide(self.temporary(policy, self.jobs[0]))
        self.assertIn(
            "财务复核", str(self.act(self.file, "request", self.book_data([flight]), 400))
        )
        self.assertEqual(AirBooking.objects.count(), 0)
        self.assertEqual(self.extra(flight)["remaining"]["pieces"], 24)
        self.decide(self.temporary(policy, self.jobs[1]))
        self.book([flight])
        self.assertEqual(self.extra(flight)["remaining"]["pieces"], 0)


class SeaCredit(Control, SeaCase):
    def test_one_held_customer_stops_joint_sea_request_then_release(self):
        self.reviewer = self.member("finance")
        booking = self.booking()
        one = self.job()
        second = self.job(customer=self.other["id"])
        self.attach(booking, one, second)
        policy = self.live(self.owner_org, kind="hold")
        self.assertFalse(self.check_job(second)["controlled"])
        self.assertIn("财务复核", str(self.request(booking, 400)))
        self.assertEqual(CarrierRequest.objects.count(), 0)
        self.decide(self.temporary(policy, one))
        self.request(booking)
        self.response(booking)
        self.advance(one, "booked")
