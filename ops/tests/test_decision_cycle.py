# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run two synthetic enquiries through pricing, handover, payment and subsequent learning."""

from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from ops.models import Charge, Payment, Quote

from .base import BusinessCase
from .test_questions import Ask
from .test_results import EvaluationSetup


class ForwardingLoop(Ask, EvaluationSetup, BusinessCase):
    def setUp(self):
        super().setUp()
        self.people = {
            role: self.member(role)
            for role in ("ops", "pricing", "finance", "accountant", "manager", "auditor")
        }

    def switch(self, role):
        self.use(self.people[role], self.workspace)

    def purchase(self, num):
        self.switch("pricing")
        source = self.create(
            "inbox",
            dict(
                subject="Air freight export PVG-JFK " + num,
                sender="procurement@sample.test",
                body=self.instruction,
            ),
        )
        p = self.create("briefs", dict(source=source["id"], strategy="cost", customer=self.c["id"]))
        self.assertEqual(p["brief"]["offers"][0]["carrier"], "Value Air")
        self.assertFalse(p["quote"])
        self.assertFalse(Quote.objects.filter(workspace=self.workspace, state="draft").exists())
        key = str(uuid4())

        def confirm():
            return self.call(
                "post",
                f"briefs/{p['id']}/execute",
                dict(choice=p["brief"]["actions"][0]["key"]),
                200,
                p["version"],
                HTTP_IDEMPOTENCY_KEY=key,
            )

        action = confirm()
        self.assertEqual(confirm(), action)
        quote = self.quote(action)
        self.assertEqual((quote["state"], quote["carrier"]), ("draft", "Value Air"))
        self.act(quote, "review", dict(decision="approved"), 403)
        self.switch("manager")
        shipped = self.win(quote)
        self.assertFalse(self.view(action)["evidence"]["money"]["settled"])
        self.switch("ops")
        self.view(action, 404)
        master = self.create(
            "consols",
            dict(
                **self.lane,
                carrier="Value Air",
                mbl="MA-" + num,
                vessel="Freighter",
                voyage="VA" + num,
                etd=self.on(),
                eta=self.on(2),
            ),
        )
        url = f"shipments/{shipped['id']}"
        job = self.call(
            "patch",
            url,
            dict(hbl="HA-" + num, booking="BK-" + num, consol=master["id"]),
            200,
            self.call("get", url)["version"],
        )
        for stage in ("booked", "loaded", "cleared", "departed", "arrived", "delivered"):
            job = self.call(
                "post",
                url + "/advance",
                dict(stage=stage, occurred_on=self.on(), evidence="Receipt " + num + " " + stage),
                200,
                job["version"],
            )
        self.assertEqual(job["commitment"]["result"], "met")
        outcomes = self.call("get", f"inbox/{source['id']}")["progress"]
        self.assertFalse(outcomes["quotes"])
        self.assertEqual(outcomes["shipment"]["delivered"], self.on())
        self.ask(job["number"] + "的应付", status=403)
        self.switch("manager")
        observed = self.view(action)
        self.assertEqual(observed["evidence"]["job"]["delta"], -3)
        review = self.assess(action, observed)
        return job, action, review

    def settle(self, jobs, side):
        self.switch("finance")
        lines = []
        for job in jobs:
            fee = Charge.objects.get(
                workspace=self.workspace, shipment_id=job["id"], direction=side
            )
            lines.append(dict(charge=fee.pk, version=fee.version, amount=str(fee.amount)))
        draft = self.create(
            "bills",
            dict(
                lines=lines,
                submit=True,
                issue_on=self.on(),
                due_on=self.on(),
                reference="LOG-" + side,
                evidence="Agreed fee schedule",
            ),
        )
        self.assertEqual(draft["jobs"], 2)
        approval = f"bills/{draft['id']}/approve"
        self.call("post", approval, {}, 403, draft["version"])
        self.switch("accountant")
        approved = self.call("post", approval, {}, 200, draft["version"])
        total = approved["balance"]
        self.assertEqual(Decimal(total), sum(Decimal(line["amount"]) for line in lines))
        self.switch("finance")
        evidence = self.ask(approved["number"])
        self.assertIn("USD " + total, evidence["answer"])
        self.assertEqual(evidence["proof"]["plan"], {"bill": approved["id"]})
        for job in jobs:
            self.assertIn(job["number"], str(evidence["proof"]["rows"]))
        allocations = [
            {k: row[k] for k in ("charge", "version", "amount")} for row in approved["lines"]
        ]
        posted = self.create(
            "remittances",
            dict(amount=total, reference="PAY-" + side, paid_on=self.on(), items=allocations),
        )
        current = self.ask("核对流水和冲回", evidence)
        self.assertIn("未结 USD 0.00", current["answer"])
        self.assertEqual(current["proof"]["rows"][0]["to"], f"/remittances/{posted['id']}")
        return posted

    @patch("ops.assistant.model_response", side_effect=AssertionError("Local-only workflow"))
    def test_two_air_exports_reconcile_the_exact_proposals_and_change_the_next_choice(self, _):
        self.assertFalse(self.workspace.extensions)
        first, a, early = self.purchase("101")
        second, b, _later = self.purchase("102")
        self.assertEqual(Quote.objects.count(), 2)
        self.assertFalse(Payment.objects.exists())
        self.switch("pricing")
        learned = self.request_plan(strategy="", text=self.instruction + "\nThird enquiry")
        goal = learned["brief"]["objective"]
        self.assertEqual((goal["source"], goal["strategy"]), ("history", "cost"))
        self.assertEqual(goal["learning"]["samples"], 2)
        self.assertEqual(goal["learning"]["basis"], "arrival")
        bank = self.settle((first, second), "AR")
        self.settle((first, second), "AP")
        self.switch("manager")
        for action in (a, b):
            data = self.view(action)
            self.assertTrue(data["reviews"][0]["changed"])
            self.assertTrue(data["evidence"]["money"]["settled"])
        self.assertFalse(early["evidence"]["money"]["settled"])
        self.switch("auditor")

        def stats():
            report = self.call("get", "performance", dict(report="advice"))
            return {k: v["value"] for k, v in report["current"]["measures"].items()}

        posted = stats()
        self.assertEqual(
            (posted["won"], posted["on_time"], posted["settled"]), ("2", "100.00", "100.00")
        )
        self.switch("finance")
        self.call(
            "post",
            f"remittances/{bank['id']}/reverse",
            dict(reason="Rejected and returned"),
            403,
            bank["version"],
        )
        self.switch("manager")
        self.call(
            "post",
            f"remittances/{bank['id']}/reverse",
            dict(reason="Rejected and returned"),
            200,
            bank["version"],
        )
        self.assertFalse(self.view(a)["evidence"]["money"]["settled"])
        self.assertEqual(stats()["settled"], "0.00")
        self.assess(
            b,
            self.view(b),
            "missed",
            status=409,
            correction=True,
            reason="payment",
            comment="New evidence",
        )
        review = self.assess(
            b,
            self.view(b),
            "missed",
            reason="payment",
            comment="Receipts returned",
        )
        self.assertEqual(len(review["reviews"]), 2)
        self.assertTrue(review["reviews"][1]["changed"])
        self.switch("pricing")
        self.call(
            "post",
            f"briefs/{learned['id']}/execute",
            dict(choice=learned["brief"]["actions"][0]["key"]),
            409,
            learned["version"],
        )
        fresh = self.request_plan(strategy="", text=self.instruction + "\nFourth enquiry")
        self.assertIsNone(fresh["brief"]["objective"]["history"])
        self.assertEqual(Quote.objects.count(), 2)
