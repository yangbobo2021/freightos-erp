# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Agent bills carry obligation evidence into queries and reversible planning."""

from uuid import uuid4

from ops.billing.models import FundsOrder
from ops.models import Membership, Role

from . import test_hubbill as examples
from .test_questions import Ask
from .test_sharing import SharingCase


class AllocationAdvice(Ask, SharingCase):
    submit = examples.GatewayBills.submit
    bills = examples.GatewayBills.bills
    adjustment = examples.GatewayBills.adjustment
    bcall = examples.GatewayBills.bcall

    def advise(self, b):
        return self.create("briefs", dict(bill=b.pk))

    def payment(self, plan, code=200):
        return self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(
                choice="payment",
                reason="Verified allocation",
                evidence="Terms and contact",
                verified=True,
            ),
            code,
            plan["version"],
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )

    def test_pending_change_invalidates_only_affected_advice_and_opposite_open_bills_do_not_net(
        self,
    ):
        _, case = self.submit()
        self.verify(case)
        customer, a, b = self.bills()
        approved = self.advise(b)
        self.assertEqual(approved["brief"]["allocation"]["amount"], "46.00")
        self.assertEqual(approved["brief"]["gateway"]["ap"], "46.00")
        self.assertNotIn(a.number, str(approved["brief"]["gateway"]))
        self.assertNotIn(customer.number, str(approved["brief"]["gateway"]))
        self.adjustment(case)
        self.payment(approved, 409)
        updates = self.call("get", f"briefs/{approved['id']}/changes")
        self.assertEqual(updates["status"], "expired")
        self.assertIn("gateway_change", str(updates["rows"]))
        waiting = self.advise(b)["brief"]
        self.assertEqual(waiting["actions"], [])
        self.assertEqual(waiting["block"], "gateway_review")
        self.assertEqual(waiting["gateway"]["pending"]["amount"], "4.00")
        self.assertEqual(waiting["gateway"]["pending"]["side"], "AR")
        self.assertEqual(waiting["gateway"]["ar"], "0.00")
        result = self.ask(b.number + " 的未结余额")
        self.assertIn("USD 46.00", result["answer"])
        self.assertIn("待复核差额", result["answer"])
        self.assertIn(case["link"], [x["to"] for x in result["proof"]["rows"]])
        self.verify(case, "decide")
        receivable = self.bills()[-1]
        self.assertEqual(receivable.direction, "AR")
        for item in [b, receivable]:
            data = self.advise(item)["brief"]
            self.assertEqual(data["block"], "gateway_both")
            self.assertEqual(data["gateway"]["ar"], "4.00")
            self.assertEqual(data["gateway"]["ap"], "46.00")
            self.assertFalse(data["allocation"])
            self.assertNotIn("payment", [a["code"] for a in data["actions"]])
            self.assertNotIn("contact", [a["code"] for a in data["actions"]])
        response = self.ask(receivable.number + " outstanding balance", lang="en")
        self.assertIn("USD 4.00 open AR", response["answer"])
        self.assertIn("USD 46.00 open AP", response["answer"])
        self.assertNotIn("USD 42.00", str(response))
        self.assertFalse(FundsOrder.objects.exists())
        self.assertEqual(self.advise(a)["brief"]["allocation"]["amount"], "80.00")
        c = receivable.gateway_posting.charge
        self.call(
            "post",
            f"charges/{c.pk}/pay",
            dict(amount="4", reference="Cash receipt", paid_on=self.day),
            version=c.version,
        )
        ready = self.advise(b)
        self.assertEqual(ready["brief"]["gateway"]["ar"], "0.00")
        self.assertEqual(ready["brief"]["allocation"]["amount"], "46.00")
        self.payment(ready)
        self.assertEqual(FundsOrder.objects.get().state, "review")
        self.use(self.member(Role.SALES), self.workspace)
        answer = self.ask(b.number + " 的未结余额")
        self.assertNotIn("同一分润", str(answer))
        self.assertNotIn(case["link"], str(answer))
        self.call("post", "briefs", dict(bill=b.pk), 403)

    def test_unrelated_agent_change_is_not_a_payment_hold_then_a_related_dispute_is(self):
        _, case = self.submit()
        self.verify(case)
        _, a, b = self.bills()
        existing = self.advise(b)
        proposal = self.act(case, "preview", {"targets": [dict(agent=self.a, amount="60")]})[
            "preview"
        ]["options"][0]["values"]
        self.act(
            case,
            "adjust",
            {**proposal, **self.operating, "reference": "One only", "bill_on": self.day},
        )
        self.assertEqual(self.advise(a)["brief"]["block"], "gateway_review")
        self.assertEqual(self.call("get", f"briefs/{existing['id']}/changes")["status"], "current")
        self.verify(case, "decide")
        self.assertEqual(self.call("get", f"briefs/{existing['id']}/changes")["status"], "current")
        increment = self.bills()[-1]
        active = self.advise(a)
        self.assertEqual(active["brief"]["gateway"]["ap"], "100.00")
        owner = Membership.objects.get(workspace=self.workspace, user=self.manager)
        self.bcall(
            increment,
            "contact",
            event="disputed",
            channel="email",
            party="Agent",
            occurred_on=self.day,
            owner=owner.pk,
            due_on=self.day,
            evidence="Email",
            reason="Allocation dispute",
        )
        self.payment(active, 409)
        self.assertEqual(self.advise(a)["brief"]["block"], "gateway_dispute")
        self.assertEqual(self.advise(a)["brief"]["actions"], [])
        self.payment(existing)
