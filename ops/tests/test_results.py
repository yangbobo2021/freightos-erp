# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Audit, Charge, DecisionReview, Membership, Milestone, Payment, Shipment

from .base import BusinessCase
from .test_offers import QuoteTools


class EvaluationSetup(QuoteTools):
    def setUp(self):
        super().setUp()
        self.best = self.create("rates", dict(self.base, valid_from=self.on(), transit_days=2))
        self.slower = self.create(
            "rates",
            dict(self.base, valid_from=self.on(), transit_days=3, carrier="Value Air", buy="1.30"),
        )
        self.instruction = (
            "Sunbeam Air freight export PVG-JFK\nGeneral cargo 1 x LOOSE\nGoods: Samples"
            "\nPackages: 12\nGross weight: 120 kg\nVolume: 1.12 CBM\nDeliver by " + self.on(3)
        )

    def request_plan(self, **kw):
        return self.create(
            "briefs", dict(text=self.instruction, customer=self.c["id"], strategy="cost") | kw
        )

    def execute(self, p, index=0, **kw):
        body = dict(choice=p["brief"]["actions"][index]["key"]) | kw
        return self.call("post", f"briefs/{p['id']}/execute", body, 200, p["version"])

    def quote(self, p):
        return self.call("get", f"quotes/{p['quote']}")

    def view(self, p, expected=200):
        return self.call("get", f"briefs/{p['id']}/results", status=expected)

    def assess(self, p, shown, verdict="aligned", status=200, key=None, **kw):
        return self.call(
            "post",
            f"briefs/{p['id']}/assess",
            dict(
                verdict=verdict,
                reason="timing",
                comment="Confirmed via arrival records",
                digest=shown["digest"],
            )
            | kw,
            status,
            shown["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def win(self, q):
        r = self.issue(self.act(q, "review", dict(decision="approved")))
        return self.act(r, "accept", dict(evidence="Client acceptance"), 201)


class OutcomeTests(EvaluationSetup, BusinessCase):
    def test_override_repricing_and_conversion_belong_to_the_exact_version(self):
        p = self.request_plan()
        self.assertEqual(self.view(p)["evidence"]["decision"], "review")
        first = self.execute(p, 1, reason="Earlier arrival")
        self.assertEqual(self.view(first)["evidence"]["decision"], "override")
        sent = self.issue(self.act(self.quote(first), "review", dict(decision="approved")))
        self.reply(sent, "change")
        second = self.execute(self.create("briefs", dict(source=first["enquiry"], strategy="cost")))
        q = self.quote(second)
        changed = self.call("patch", f"quotes/{q['id']}", {"sell": "4.70"}, 200, q["version"])
        job = self.win(changed)
        original = self.view(first)["evidence"]
        self.assertEqual(original["quote"]["successor"]["number"], changed["number"])
        self.assertNotIn("job", original)
        new = self.view(second)["evidence"]
        self.assertEqual(new["job"]["id"], job["id"])
        self.assertEqual(new["decision"], "adopted")
        self.assertEqual(new["quote"]["differences"], ["sell"])
        self.assertEqual(new["quote"]["original"]["carrier"], "Value Air")
        self.assertNotEqual(
            new["quote"]["original"]["sell"], new["quote"]["current"]["USD"]["sell"]
        )
        self.assertIsNone(new["job"]["forecast_delta"])
        self.assertIsNone(new["job"]["delta"])
        self.assertNotEqual(new["feedback"], "useful")
        self.assertFalse(new["money"]["settled"])
        self.assertEqual(new["money"]["currencies"]["USD"]["billed_ar"], "0.00")

    def test_prior_evidence_survives_events_and_only_independent_roles_can_access_reviews(self):
        user = self.member("sales")
        self.use(user, self.workspace)
        p = self.execute(self.request_plan())
        previous = self.view(p)
        self.assertFalse(previous["can_review"])
        self.assess(p, previous, status=403)
        self.use(self.owner, self.workspace)
        job = self.win(self.quote(p))
        self.assess(p, previous, status=409)
        observation = self.view(p)
        key = str(uuid4())
        review = self.assess(p, observation, "unknown", key=key)
        self.assertEqual(self.assess(p, observation, "unknown", key=key), review)
        self.assess(p, review, "partial", 409)
        self.assess(p, review, "unknown", 409, correction=True)
        self.assertEqual(DecisionReview.objects.count(), 1)
        self.assess(p, review, "partial", correction=True, comment="Pending handover")
        Milestone.objects.create(
            workspace=self.workspace,
            shipment_id=job["id"],
            stage="arrived",
            actor=Membership.objects.get(workspace=self.workspace, user=self.owner),
            occurred_on=self.on(),
            evidence="Arrivals register",
        )
        view = self.view(p)
        self.assertEqual(view["evidence"]["job"]["delta"], -3)
        self.assertEqual(view["evidence"]["job"]["forecast_delta"], -3)
        self.assertTrue(view["reviews"][0]["changed"])
        self.assertIsNone(view["reviews"][1]["evidence"]["job"]["arrived"])
        review = self.assess(p, view)
        self.assertEqual(len(review["reviews"]), 3)
        self.assertFalse(review["reviews"][0]["changed"])
        self.assertEqual(Audit.objects.filter(action="assess").count(), 3)
        self.use(user, self.workspace)
        self.assertEqual(self.view(p)["reviews"], [])
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(len(self.view(p)["reviews"]), 3)
        self.assess(p, review, status=403)
        self.use(self.member("ops"), self.workspace)
        self.view(p, 404)
        self.use(self.owner, self.remote)
        self.view(p, 404)

    def test_completed_task_is_not_evidence_of_resolution_and_withdrawals_do_not_count(self):
        job = self.create(
            "shipments", dict(self.lane, customer=self.c["id"], quantity=1, equipment="LOOSE")
        )
        p = self.execute(self.create("briefs", dict(shipment=job["id"])))
        self.call(
            "post", f"tasks/{p['task']}/complete", dict(resolution="Contact attempted"), 200, 1
        )
        e = self.view(p)["evidence"]
        self.assertTrue(e["task"]["completed"])
        self.assertTrue(e["task"]["active"])
        self.assertIsNone(e["money"]["settled"])
        other = self.execute(self.create("briefs", dict(text="空运出口 PVG → FRA")))
        self.call(
            "post",
            f"briefs/{other['id']}/withdraw",
            dict(reason="Withdrawn by origin"),
            200,
            other["version"],
        )
        outcome = self.view(other)
        self.assertTrue(outcome["evidence"]["task"]["withdrawn"])
        self.assertIsNone(outcome["evidence"]["task"]["completed"])
        self.assess(other, outcome, status=400)

    def test_live_receivables_reconcile_by_currency_after_reversal_and_cancellation(self):
        p = self.execute(self.request_plan())
        job = self.win(self.quote(p))
        self.create(
            "charges",
            dict(
                shipment=job["id"],
                item="Transit",
                direction="AP",
                party="Supplier",
                currency="JPY",
                amount="512",
            ),
        )
        fee = Charge.objects.get(workspace=self.workspace, direction="AR")
        path = f"charges/{fee.pk}"
        billed = self.call(
            "post", path + "/invoice", dict(invoice="AR01", due_on=self.on(-1)), 200, fee.version
        )
        paid = self.call(
            "post",
            path + "/pay",
            dict(reference="Bank one", amount="140.15", paid_on=self.on()),
            200,
            billed["version"],
        )
        observed = self.view(p)
        summary = observed["evidence"]["money"]["currencies"]
        self.assertEqual(summary["JPY"]["estimated_ap"], "512")
        self.assertEqual(summary["JPY"]["margin"], "-512")
        # 1.12 m³ at 6000 cm³/kg rounds up to 187 kg, billed at USD 3.40.
        self.assertEqual(summary["USD"]["billed_ar"], "635.80")
        self.assertEqual(summary["USD"]["open_ar"], "495.65")
        self.assertEqual(summary["USD"]["overdue_ar"], "495.65")
        self.assess(p, observed, "partial", reason="payment")
        self.call(
            "post",
            path + "/reverse",
            dict(reason="Returned", payment=Payment.objects.get(charge=fee).pk),
            200,
            paid["version"],
        )
        report = self.view(p)
        self.assertTrue(report["reviews"][0]["changed"])
        self.assertEqual(report["evidence"]["money"]["currencies"]["USD"]["open_ar"], "635.80")
        Shipment.objects.filter(pk=job["id"]).update(stage="cancelled")
        final = self.view(p)["evidence"]
        self.assertEqual(final["job"]["result"], "cancelled")
        self.assertNotIn("money", final)
