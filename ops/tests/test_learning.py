# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Audit, Membership, Milestone, Shipment

from .base import BusinessCase
from .test_results import EvaluationSetup


class CustomerLearning(EvaluationSetup, BusinessCase):
    def case(self, name, strategy="cost", feedback="", index=0):
        p = self.request_plan(text=self.instruction + "\nOrder " + name, strategy=strategy)
        used = self.execute(p, index, reason="Independent decision")
        if not feedback:
            return used
        return self.call(
            "post",
            f"briefs/{p['id']}/feedback",
            dict(outcome=feedback, feedback="Case-specific note"),
            200,
            used["version"],
        )

    def arrived(self, item):
        job = self.win(self.quote(item))
        return Milestone.objects.create(
            workspace=self.workspace,
            shipment_id=job["id"],
            stage="arrived",
            actor=Membership.objects.get(workspace=self.workspace, user=self.owner),
            occurred_on=self.on(),
            evidence="Customer receipt",
        )

    def next(self, **kw):
        return self.request_plan(
            **(dict(strategy="", text=self.instruction + "\nAnother order") | kw)
        )

    def verdict(self, **kw):
        return self.next(**kw)["brief"]["objective"]

    def reuse(self, p, allow, status=200):
        return self.call(
            "post",
            f"briefs/{p['id']}/reuse",
            dict(allow=allow, reason="Case-specific service exception"),
            status,
            p["version"],
        )

    def test_two_distinct_confirmed_arrivals_inform_next_offer_and_late_reassessment_overrides_feedback(
        self,
    ):
        self.arrived(self.case("one"))
        self.assertIsNone(self.verdict()["history"])
        event = self.arrived(self.case("two", feedback="useful"))
        self.case("three", strategy="speed", feedback="useful")
        plan = self.next()
        goal = plan["brief"]["objective"]
        self.assertEqual(goal["source"], "history")
        self.assertEqual(goal["strategy"], "cost")
        self.assertEqual(goal["learning"]["basis"], "arrival")
        self.assertEqual(goal["learning"]["samples"], 2)
        self.assertEqual(plan["brief"]["offers"][0]["carrier"], "Value Air")
        job = Shipment.objects.get(pk=event.shipment_id)
        job.quote.timing = {**job.quote.timing, "requested": self.on(-1)}
        job.quote.save(update_fields=["timing"])
        self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=plan["brief"]["actions"][0]["key"]),
            409,
            plan["version"],
        )
        result = self.verdict()
        self.assertIsNone(result["history"])
        self.assertEqual(result["source"], "default")
        self.assertEqual(result["learning"]["late"], 1)
        self.assertEqual(result["learning"]["support"], 1)
        self.assertEqual(result["learning"]["samples"], 2)

    def test_a_negative_assessment_cannot_increase_confidence_by_erasing_a_late_job(self):
        for name in ("one", "two"):
            self.arrived(self.case(name))
        late = self.case("three", feedback="useful")
        event = self.arrived(late)
        quote = Shipment.objects.get(pk=event.shipment_id).quote
        quote.timing = {**quote.timing, "requested": self.on(-1)}
        quote.save(update_fields=["timing"])
        self.assertIsNone(self.verdict()["history"])
        self.assess(late, self.view(late), "missed")
        current = self.verdict()
        self.assertIsNone(current["history"])
        check = current["learning"]
        self.assertEqual(
            (check["observed"], check["support"], check["late"], check["samples"]), (3, 2, 1, 3)
        )
        self.assertEqual(check["excluded"], 0)
        self.assertEqual(check["votes"], {"cost": 2})
        self.assertNotIn(late["number"], str(check["references"]))
        self.use(self.member("pricing"), self.workspace)
        visible = self.verdict()
        self.assertEqual(visible["learning"]["samples"], 3)
        self.assertEqual(visible["learning"]["references"], [])
        self.assertNotIn("missed", str(visible))

    def test_competing_votes_explain_an_inconclusive_preference_without_a_false_winner(self):
        self.arrived(self.case("first", strategy="cost"))
        self.arrived(self.case("second", strategy="speed"))
        self.case("unconfirmed", strategy="speed", feedback="useful")
        decision = self.verdict()
        self.assertIsNone(decision["history"])
        summary = decision["learning"]
        self.assertEqual(summary["votes"], {"cost": 1, "speed": 1})
        self.assertEqual(summary["support"], 1)
        self.assertEqual(summary["samples"], 2)
        self.assertEqual(summary["confirmed"], 1)

    def test_corrected_review_reopens_punctual_support_without_teaching_from_a_failed_quote(self):
        self.arrived(self.case("one"))
        self.arrived(self.case("two"))
        p = self.case("on time")
        self.arrived(p)
        self.assertEqual(self.verdict()["learning"]["support"], 3)
        reviewed = self.assess(p, self.view(p), "partial")
        blocked = self.next()
        history = blocked["brief"]["objective"]["learning"]
        self.assertEqual((history["observed"], history["withheld"], history["late"]), (3, 1, 0))
        self.assertIsNone(history["strategy"])
        self.assess(p, reviewed, "aligned", correction=True)
        self.assertEqual(self.verdict()["learning"]["support"], 3)
        self.call(
            "post",
            f"briefs/{blocked['id']}/execute",
            dict(choice=blocked["brief"]["actions"][0]["key"]),
            409,
            blocked["version"],
        )
        self.arrived(self.case("correction", feedback="change"))
        evidence = self.verdict()["learning"]
        self.assertEqual(
            (evidence["support"], evidence["withheld"], evidence["samples"]), (3, 1, 4)
        )

    def test_adverse_feedback_counts_until_comparable_delivery_evidence_replaces_it(self):
        self.case("one", feedback="useful")
        self.case("two", feedback="useful")
        adverse = self.case("three", feedback="change")
        objective = self.verdict()
        self.assertIsNone(objective["history"])
        learning = objective["learning"]
        self.assertEqual((learning["support"], learning["samples"], learning["adverse"]), (2, 3, 1))
        self.assertNotIn(adverse["number"], str(learning["references"]))
        self.arrived(self.case("four"))
        self.arrived(self.case("five"))
        more = self.verdict()["learning"]
        self.assertEqual((more["support"], more["samples"], more["adverse"]), (2, 2, 1))
        self.assertEqual(more["strategy"], "cost")

    def test_first_arrival_is_shared_by_offer_progress_review_reports_and_learning(self):
        p = self.case("first")
        actual = self.arrived(p)
        actual.occurred_on = self.on(-2)
        actual.save(update_fields=["occurred_on"])
        job = Shipment.objects.get(pk=actual.shipment_id)
        job.quote.timing = {**job.quote.timing, "requested": self.on(-1)}
        job.quote.save(update_fields=["timing"])
        for offset in (0, 1):
            Milestone.objects.create(
                workspace=self.workspace,
                shipment=job,
                actor=actual.actor,
                stage="arrived",
                occurred_on=self.on(offset),
                evidence="Second receipt",
            )
        self.assertEqual(self.view(p)["evidence"]["job"]["delta"], -1)
        self.assertEqual(self.verdict()["learning"]["support"], 1)
        report = self.call("get", "performance", dict(report="advice", q=p["number"]))["current"][
            "measures"
        ]
        self.assertEqual(report["on_time"]["value"], "100.00")

    def test_personalized_ranking_is_optional_and_cannot_learn_from_itself(self):
        a = self.case("one", feedback="useful")
        b = self.case("two", feedback="useful")
        self.case("inferred", strategy="", feedback="useful")
        result = self.verdict()
        self.assertEqual(result["learning"]["samples"], 2)
        self.assertEqual(set(result["history"]["examples"]), {a["number"], b["number"]})
        self.assertIsNone(self.verdict(use_history=False)["learning"])
        self.assertIsNone(
            self.verdict(customer=self.create("customers", dict(name="Other"))["id"])["learning"]
        )
        self.assertIsNone(self.verdict(fields={"direction": "import"})["learning"])
        self.use(self.member("sales"), self.workspace)
        other = self.verdict()
        self.assertEqual(other["strategy"], "cost")
        self.assertEqual(other["learning"]["references"], [])
        self.assertEqual(other["history"]["examples"], [])
        self.reuse(a, False, 404)
        self.use(self.member("ops"), self.workspace)
        self.assertIsNone(self.verdict()["learning"])
        self.reuse(a, False, 403)

    def test_separate_adverse_feedback_from_overrides_cancelled_jobs_and_duplicate_sources(self):
        self.case("override", index=1, feedback="useful")
        self.case("negative", feedback="change")
        user = self.case("adverse", feedback="useful")
        self.assess(user, self.view(user), "missed")
        won = self.case("cancelled", feedback="useful")
        self.arrived(won)
        Shipment.objects.filter(quote_id=won["quote"]).update(stage="cancelled")
        counts = self.verdict()["learning"]
        self.assertEqual((counts["excluded"], counts["adverse"], counts["samples"]), (2, 2, 2))
        a = self.case("first", feedback="useful")
        issued = self.issue(self.act(self.quote(a), "review", dict(decision="approved")))
        self.reply(issued, "change")
        b = self.execute(self.create("briefs", dict(source=a["enquiry"], strategy="cost")))
        self.call("post", f"briefs/{b['id']}/feedback", dict(outcome="useful"), 200, b["version"])
        objective = self.verdict()
        self.assertIsNone(objective["history"])
        self.assertEqual(objective["learning"]["samples"], 3)
        self.assertEqual(objective["learning"]["support"], 1)
        self.assertEqual(objective["learning"]["excluded"], 2)

    def test_stop_reuse_rechecks_before_execution_and_preserves_the_original(self):
        self.case("one", feedback="useful")
        b = self.case("two", feedback="useful")
        plan = self.next()
        changed = self.reuse(b, False)
        self.reuse(changed, False, 400)
        self.assertIsNone(self.verdict()["history"])
        self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=plan["brief"]["actions"][0]["key"]),
            409,
            plan["version"],
        )
        self.assertEqual(
            self.call("get", f"briefs/{plan['id']}")["brief"]["objective"]["source"], "history"
        )
        self.reuse(changed, True)
        self.assertEqual(self.verdict()["strategy"], "cost")
        self.assertEqual(Audit.objects.filter(action="preference", target=b["id"]).count(), 2)

    def test_explicit_choice_overrides_history_and_negative_or_competing_instructions_require_review(
        self,
    ):
        self.case("one", feedback="useful")
        self.case("two", feedback="useful")
        for line in ("不要最低买价，时效优先", "not the cheapest, fastest please"):
            objective = self.verdict(text=self.instruction + "\n" + line)
            self.assertEqual(objective["source"], "instruction")
            self.assertEqual(objective["strategy"], "speed")
        for line in ("不要成本优先", "not the cheapest", "cheapest, fastest", "不急", "no rush"):
            obj = self.verdict(text=self.instruction + "\n" + line)
            self.assertEqual(obj["source"], "ambiguous")
            self.assertEqual(obj["strategy"], "balanced")
        priority = self.verdict(text=self.instruction + "\nfastest", strategy="reliability")
        self.assertEqual(priority["strategy"], "reliability")
        self.assertEqual(priority["source"], "user")

    def test_ambiguous_price_needs_verified_reason_and_latest_reply_outranks_the_first_request(
        self,
    ):
        plan = self.next(text=self.instruction + "\nnot the cheapest")
        self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=plan["brief"]["actions"][0]["key"]),
            400,
            plan["version"],
        )
        self.execute(plan, reason="Client confirmed balanced option")
        mail = self.create(
            "inbox", dict(subject="Cost first", body=self.instruction + "\ncheapest")
        )
        self.call(
            "post",
            f"inbox/{mail['id']}/reply",
            dict(subject="Priority", body="Fastest please", evidence="Client update"),
            200,
            1,
        )
        case = self.create("briefs", dict(source=mail["id"]))
        self.assertEqual(case["brief"]["objective"]["strategy"], "speed")
