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
        self.fees = {}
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
        previous = set(Quote.objects.values_list("pk", flat=True))
        p = self.create("briefs", dict(source=source["id"], strategy="cost", customer=self.c["id"]))
        self.assertEqual(set(Quote.objects.values_list("pk", flat=True)), previous)
        self.assertEqual(p["enquiry"], source["id"])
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
        self.assertNotIn(quote["id"], previous)
        self.assertEqual(set(Quote.objects.values_list("pk", flat=True)), previous | {quote["id"]})
        self.assertEqual(Quote.objects.get(pk=quote["id"]).enquiry_id, source["id"])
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
        self.assertEqual(outcomes["shipment"]["id"], job["id"])
        self.assertEqual(outcomes["shipment"]["delivered"], self.on())
        self.ask(job["number"] + "的应付", status=403)
        self.switch("manager")
        observed = self.view(action)
        facts = observed["evidence"]
        self.assertEqual(facts["source"]["id"], source["id"])
        self.assertEqual(facts["quote"]["id"], quote["id"])
        self.assertEqual(facts["job"]["id"], job["id"])
        self.assertEqual(facts["job"]["number"], job["number"])
        self.assertEqual(facts["job"]["delivered"], self.on())
        self.assertFalse(facts["money"]["settled"])
        self.assertEqual(observed["evidence"]["job"]["delta"], -3)
        self.fees[job["id"]] = {
            f.direction: (f.id, f.number, f"{f.amount:.2f}")
            for f in Charge.objects.filter(shipment_id=job["id"])
        }
        self.assertEqual(set(self.fees[job["id"]]), {"AR", "AP"})
        self.check_outcome(action, job, observed, "estimated", "estimated")
        review = self.assess(action, observed)
        (entry,) = review["reviews"]
        self.assertEqual(entry["evidence"], facts)
        self.assertFalse(entry["changed"])
        self.assertTrue(entry["at"])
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

    def check_outcome(self, action, job, view, ar, ap):
        facts = view["evidence"]
        self.assertEqual(
            (
                facts["plan"],
                facts["source"]["id"],
                facts["quote"]["id"],
                facts["job"]["id"],
                facts["job"]["number"],
            ),
            (action["number"], action["enquiry"], action["quote"], job["id"], job["number"]),
        )
        expected = {}
        for side, state in (("AR", ar), ("AP", ap)):
            key, number, amount = self.fees[job["id"]][side]
            balance = {"estimated": None, "paid": "0.00", "invoiced": amount}[state]
            expected[side] = (key, number, "USD", state, amount, balance)
        money = facts["money"]
        self.assertEqual(len(money["rows"]), 2)
        self.assertEqual(
            {
                r["direction"]: (
                    r["id"],
                    r["number"],
                    r["currency"],
                    r["state"],
                    r["amount"],
                    r["balance"],
                )
                for r in money["rows"]
            },
            expected,
        )
        usd = money["currencies"]["USD"]
        for side, values in expected.items():
            self.assertEqual(usd["open_" + side.lower()], values[-1] or "0.00")
        self.assertIs(money["settled"], ar == ap == "paid")

    def scorecard(self, pairs, unused, paid):
        report = self.call("get", "performance", dict(report="advice"))
        totals = report["current"]["measures"]
        self.assertEqual(totals["on_time"], dict(n=2, value="100.00", sum="2", denominator="2"))
        self.assertEqual(
            totals["settled"],
            dict(
                n=2, value="100.00" if paid else "0.00", sum="2" if paid else "0", denominator="2"
            ),
        )
        expected = {p["number"] for p, _ in pairs} | {unused["number"]}
        self.assertCountEqual([row["number"] for row in report["results"]], expected)
        for plan, job in pairs:
            (row,) = [item for item in report["results"] if item["number"] == plan["number"]]
            self.assertEqual(row["href"], f"/studio/{plan['id']}")
            self.assertCountEqual(
                [link for _, _, link in row["details"] if link],
                [
                    f"/inbox/{plan['enquiry']}",
                    f"/quotes/{plan['quote']}",
                    f"/shipments/{job['id']}",
                ],
            )
            self.assertEqual(
                [row["values"][k] for k in ("won", "on_time", "settled")],
                ["1", "100", "100" if paid else "0"],
            )
        (waiting,) = [item for item in report["results"] if item["number"] == unused["number"]]
        self.assertEqual(
            [waiting["values"][k] for k in ("won", "on_time", "settled")], ["0", None, None]
        )
        return {k: v["value"] for k, v in totals.items()}

    @patch("ops.assistant.model_response", side_effect=AssertionError("Local-only workflow"))
    def test_two_air_exports_reconcile_the_exact_proposals_and_change_the_next_choice(
        self, provider
    ):
        self.assertFalse(self.workspace.extensions)
        first, a, early = self.purchase("101")
        second, b, later = self.purchase("102")
        self.assertEqual(Quote.objects.count(), 2)
        self.assertNotEqual(a["enquiry"], b["enquiry"])
        self.assertNotEqual(a["quote"], b["quote"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertFalse(Payment.objects.exists())
        self.switch("pricing")
        learned = self.request_plan(strategy="", text=self.instruction + "\nThird enquiry")
        goal = learned["brief"]["objective"]
        self.assertEqual((goal["source"], goal["strategy"]), ("history", "cost"))
        self.assertEqual(goal["learning"]["samples"], 2)
        self.assertEqual(goal["learning"]["basis"], "arrival")
        self.assertCountEqual(
            goal["learning"]["references"],
            [dict(id=p["id"], number=p["number"], basis="met") for p in (a, b)],
        )
        self.assertCountEqual(goal["history"]["examples"], [a["number"], b["number"]])
        pairs = ((a, first), (b, second))
        bank = self.settle((first, second), "AR")
        self.switch("manager")
        for action, job in pairs:
            self.check_outcome(action, job, self.view(action), "paid", "estimated")
        self.settle((first, second), "AP")
        self.switch("manager")
        completed = {}
        for action, job in pairs:
            data = self.view(action)
            self.check_outcome(action, job, data, "paid", "paid")
            completed[action["id"]] = data
            self.assertTrue(data["reviews"][0]["changed"])
            self.assertTrue(data["evidence"]["money"]["settled"])
        self.assertFalse(early["evidence"]["money"]["settled"])
        self.switch("auditor")

        posted = self.scorecard(pairs, learned, True)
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
        for plan, job in ((a, first), (b, second)):
            outcome = self.view(plan)
            self.check_outcome(plan, job, outcome, "invoiced", "paid")
            facts = outcome["evidence"]
            self.assertEqual(facts["job"]["id"], job["id"])
            self.assertFalse(facts["money"]["settled"])
        self.assertEqual(self.scorecard(pairs, learned, False)["settled"], "0.00")
        current = self.view(b)
        old = completed[b["id"]]
        self.assertNotEqual(current["digest"], old["digest"])
        self.assess(
            b,
            {**current, "digest": old["digest"]},
            "missed",
            status=409,
            reason="payment",
            comment="Before return",
        )
        self.assertEqual(self.view(b), current)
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
        correction = review["reviews"][0]
        self.assertEqual(
            (correction["verdict"], correction["reason"], correction["comment"]),
            ("missed", "payment", "Receipts returned"),
        )
        manager = self.people["manager"].get_username()
        self.assertEqual(correction["reviewer"], manager)
        self.assertFalse(correction["changed"])
        self.assertNotEqual(correction["id"], later["reviews"][0]["id"])
        self.assertEqual(correction["evidence"]["job"]["id"], second["id"])
        self.assertTrue(review["reviews"][1]["changed"])
        retrieved = self.view(b)
        self.assertEqual(retrieved["reviews"], review["reviews"])
        self.assertEqual(retrieved["reviews"][0]["evidence"], current["evidence"])
        (original_a,) = self.view(a)["reviews"]
        for original, snapshot in ((original_a, early), (retrieved["reviews"][1], later)):
            self.assertEqual(
                (
                    original["verdict"],
                    original["reason"],
                    original["comment"],
                    original["reviewer"],
                ),
                ("aligned", "timing", "Confirmed via arrival records", manager),
            )
            self.assertEqual(original, {**snapshot["reviews"][0], "changed": True})
            self.assertEqual(original["evidence"], snapshot["evidence"])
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
        choice = fresh["brief"]["objective"]
        self.assertEqual((choice["source"], choice["strategy"]), ("default", "balanced"))
        signals = choice["learning"]
        self.assertEqual(
            (
                signals["observed"],
                signals["samples"],
                signals["support"],
                signals["withheld"],
                signals["excluded"],
            ),
            (2, 2, 1, 1, 0),
        )
        self.assertEqual(signals["references"], [dict(id=a["id"], number=a["number"], basis="met")])
        self.switch("manager")
        history = self.view(b)
        self.assertEqual(history["reviews"], retrieved["reviews"])
        amended = self.assess(
            b,
            history,
            "partial",
            correction=True,
            reason="cost",
            comment="Paid carrier, receivable returned",
        )
        self.assertEqual(len(amended["reviews"]), 3)
        latest = amended["reviews"][0]
        self.assertEqual(
            (latest["verdict"], latest["reason"], latest["comment"], latest["reviewer"]),
            ("partial", "cost", "Paid carrier, receivable returned", manager),
        )
        self.assertEqual(latest["evidence"], current["evidence"])
        self.assertEqual(amended["reviews"][1:], retrieved["reviews"])
        self.assertEqual(self.view(b)["reviews"], amended["reviews"])
        self.assertEqual(self.view(a)["reviews"], [original_a])
        self.workspace.refresh_from_db()
        self.assertFalse(self.workspace.extensions)
        provider.assert_not_called()
        self.assertEqual(Quote.objects.count(), 2)
