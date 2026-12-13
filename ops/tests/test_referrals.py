# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Audit, Brief, Membership, PlanAssignment, Quote, Task

from .base import BusinessCase
from .test_results import EvaluationSetup


class Referrals(EvaluationSetup, BusinessCase):
    def setUp(self):
        super().setUp()
        self.ops = self.member("ops")
        self.pricing = self.member("pricing")
        self.sales = self.member("sales")
        self.senior = self.member("manager")
        self.use(self.ops, self.workspace)

    def current(self, p, expected=200):
        return self.call("get", f"briefs/{p['id']}", status=expected)

    def actor(self, person):
        return Membership.objects.get(workspace=self.workspace, user=person)

    def perform(self, p, action, status=200, key=None, **kwargs):
        return self.call(
            "post",
            f"briefs/{p['id']}/{action}",
            kwargs,
            status,
            p["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def route(self, p, recipient, purpose="price", status=200, **kw):
        return self.perform(
            p,
            "refer",
            status,
            **(
                dict(
                    recipient=self.actor(recipient).pk,
                    purpose=purpose,
                    due_on=self.on(1),
                    note="Review dimensions and rates",
                )
                | kw
            ),
        )

    def pricing_plan(self, p, status=201, key=None, **extra):
        return self.perform(
            p,
            "price",
            status,
            key,
            **(dict(verified=True, reason="Compared all source fields") | extra),
        )

    def test_operations_handoff_preserves_facts_but_hides_restricted_replacement_and_its_output(
        self,
    ):
        p = self.request_plan(strategy="")
        self.assertEqual(p["brief"]["block"], "desk")
        self.assertEqual(p["brief"]["offers"], [])
        sent = self.route(p, self.pricing)
        self.assertFalse(sent["assignment"]["can_act"])
        self.perform(sent, "execute", 409, choice="collect")
        self.perform(sent, "replan", 409, **p["inputs"])
        self.use(self.sales, self.workspace)
        self.current(p, 404)
        self.use(self.pricing, self.workspace)
        agenda = self.call("get", "decisions", dict(scope="review", group="plan"))["results"]
        self.assertEqual(len(agenda), 1)
        self.assertTrue(agenda[0]["mine"])
        self.assertEqual(agenda[0]["due"], self.on(1))
        self.assertEqual(agenda[0]["path"], f"/studio/{p['id']}")
        item = self.current(p)
        self.assertTrue(item["assignment"]["current"]["mine"])
        self.perform(sent, "execute", 409, choice="collect")
        self.pricing_plan(sent, 400, verified=False)
        key = str(uuid4())
        pending = self.pricing_plan(
            sent, key=key, customer=0, strategy="speed", fields={"weight": "1"}
        )
        self.assertEqual(
            pending,
            self.pricing_plan(sent, key=key, customer=0, strategy="speed", fields={"weight": "1"}),
        )
        self.assertEqual(pending["previous"], p["id"])
        self.assertEqual(pending["brief"]["facts"], p["brief"]["facts"])
        self.assertTrue(pending["priced"])
        self.assertEqual(len(pending["brief"]["offers"]), 2)
        self.assertFalse(Quote.objects.exists())
        result = self.execute(pending)
        self.assertEqual(self.quote(result)["state"], "draft")
        self.use(self.ops, self.workspace)
        source = self.current(p)
        self.assertEqual(source["assignment"]["history"][0]["state"], "priced")
        self.assertEqual(source["state"], "superseded")
        self.assertIsNone(source["replacement_id"])
        self.assertNotIn(result["quote_number"], str(source))
        self.assertNotIn("Value Air", str(source))
        self.current(result, 404)
        self.assertEqual(self.call("get", "briefs")["count"], 1)
        self.assertEqual(PlanAssignment.objects.count(), 1)

    def test_only_a_distinct_local_recipient_can_review_and_a_role_change_releases_access(self):
        p = self.request_plan()
        self.route(p, self.ops, "review", 400)
        self.route(p, self.member("finance"), status=400)
        self.route(p, self.pricing, status=400, due_on=self.on(-1))
        self.perform(
            p,
            "refer",
            404,
            recipient=Membership.objects.get(workspace=self.remote).pk,
            purpose="price",
        )
        sent = self.route(p, self.pricing)
        self.route(sent, self.sales, status=409)
        self.use(self.pricing, self.workspace)
        self.assertIn(sent["number"], str(self.current(sent)))
        target = self.actor(self.pricing)
        target.role = "sales"
        target.save(update_fields=["role"])
        self.current(sent, 404)
        self.pricing_plan(sent, 404)
        self.use(self.ops, self.workspace)
        alert = self.call("get", "decisions", dict(group="plan", scope="mine"))["results"][0]
        self.assertEqual(alert["priority"], 0)
        self.assertEqual(alert["label"][0], "移交岗位已变更")
        self.perform(sent, "release", decision="recalled", reason="Replacement required")
        sent = self.route(self.current(sent), self.sales)
        self.use(self.sales, self.workspace)
        self.perform(sent, "release", decision="returned", reason="Verify shipper details")
        self.current(sent, 404)
        self.use(self.ops, self.workspace)
        old = self.current(sent)
        self.assertTrue(old["assignment"]["can_act"])
        self.assertEqual(
            [r["state"] for r in old["assignment"]["history"]], ["returned", "recalled"]
        )

    def test_recheck_stale_rate_blocks_delegate_then_named_reviewer_applies_current_plan_once(self):
        self.use(self.sales, self.workspace)
        pending = self.request_plan()
        self.route(pending, self.ops, "review", 400)
        sent = self.route(pending, self.pricing, "review")
        self.perform(sent, "decline", 409, reason="Declined by sender")
        self.call("patch", f"rates/{self.slower['id']}", dict(buy="1.35"), 200, 1)
        self.use(self.pricing, self.workspace)
        action = sent["brief"]["actions"][0]["key"]
        self.perform(sent, "execute", 409, choice=action)
        self.assertFalse(Quote.objects.exists())
        self.perform(sent, "release", decision="returned", reason="Price changed")
        self.use(self.sales, self.workspace)
        fresh = self.perform(self.current(sent), "replan", 201, **sent["inputs"])
        sent = self.route(fresh, self.pricing, "review")
        self.use(self.pricing, self.workspace)
        approved = self.execute(sent)
        self.assertEqual(approved["assignment"]["history"][0]["state"], "executed")
        self.assertEqual(approved["reviewer"], self.pricing.username)
        self.assertEqual(self.quote(approved)["state"], "draft")
        self.perform(approved, "execute", 409, choice=action)
        self.assertEqual(Quote.objects.count(), 1)
        self.assertTrue(Audit.objects.filter(action="refer_executed").exists())
        self.assertFalse(Task.objects.exists())

    def test_new_operational_evidence_requires_return_before_pricing(self):
        plan = self.request_plan()
        sent = self.route(plan, self.senior)
        self.use(self.senior, self.workspace)
        self.call("patch", f"customers/{self.c['id']}", dict(name="Revised buyer"), 200, 1)
        self.pricing_plan(sent, 409)
        self.assertEqual(Brief.objects.count(), 1)
        self.assertEqual(PlanAssignment.objects.get().state, "open")
