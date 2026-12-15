# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from django.test import override_settings

from ops.models import Customer, Enquiry, Membership, Role

from .base import BusinessCase
from .test_offers import QuoteTools


class Start:
    def ready(self):
        return self.call("get", "overview")["first_job"]


class EmptyTeam(Start, BusinessCase):
    def test_start_with_client_roles_and_existing_mail_not_just_the_last_party(self):
        self.create("customers", dict(name="Carrier", relations=["vendor", "carrier"]))
        self.assertFalse(self.ready()["customers"])
        c = self.create("customers", dict(name="Actual Client", relations=["customer", "payer"]))
        self.assertEqual(self.ready()["single"]["customers"]["id"], c["id"])
        self.create("customers", dict(name="Different Client"))
        self.assertTrue(self.ready()["customers"])
        self.assertNotIn("customers", self.ready()["single"])
        Customer.objects.filter(pk=c["id"]).update(active=False)
        self.assertIn("customers", self.ready()["single"])
        first = self.create("inbox", dict(subject="One", body="Original A"))
        second = self.create("inbox", dict(subject="Two", body="Original B"))
        self.assertTrue(self.ready()["inbox"])
        self.assertNotIn("inbox", self.ready()["single"])
        self.call(
            "post",
            f"inbox/{first['id']}/archive",
            {"reason": "Customer withdrew request"},
            200,
            first["version"],
        )
        self.assertEqual(self.ready()["single"]["inbox"]["id"], second["id"])
        self.assertEqual(Enquiry.objects.count(), 2)
        self.use(self.owner, self.remote)
        self.assertFalse(self.ready()["inbox"])
        self.assertEqual(self.ready()["single"], {})
        self.remote.training = True
        self.remote.save()
        self.assertIsNone(self.ready())

    def test_finance_requires_another_active_eligible_member_and_ordinary_staff_see_no_pricing(
        self,
    ):
        self.assertFalse(self.ready()["reviewer"])
        self.member(Role.VIEWER)
        self.member(Role.AUDITOR)
        self.assertFalse(self.ready()["reviewer"])
        finance = self.member(Role.ACCOUNTANT)
        self.assertTrue(self.ready()["reviewer"])
        self.use(finance, self.workspace)
        self.assertEqual(self.ready(), dict(single={}, reviewer=True))
        self.use(self.owner, self.workspace)
        Membership.objects.filter(user=finance).update(active=False)
        self.assertFalse(self.ready()["reviewer"])
        self.use(self.member(Role.CUSTOMS), self.workspace)
        self.assertEqual(self.ready(), dict(single={}))


class QuoteStart(Start, QuoteTools, BusinessCase):
    def test_rate_dates_retired_quotes_and_creation_of_real_shipment(self):
        self.assertFalse(self.ready()["rates"])
        self.create("rates", dict(self.base, transit_days=4, valid_from=self.on(2)))
        self.assertFalse(self.ready()["rates"])
        self.create(
            "rates", dict(self.base, carrier="Active", transit_days=3, valid_from=self.on())
        )
        self.assertTrue(self.ready()["rates"])
        q = self.create("quotes", self.payload)
        hints = self.ready()
        self.assertTrue(hints["quotes"])
        self.assertEqual(hints["single"]["quotes"], dict(id=q["id"], number=q["number"]))
        self.assertNotIn("PRIVATE", str(hints))
        self.use(self.member(Role.OPS), self.workspace)
        self.assertNotIn("quotes", self.ready())
        self.assertNotIn("rates", self.ready())
        self.use(self.owner, self.workspace)
        self.act(q, "void", dict(reason="No longer needed"))
        self.assertFalse(self.ready()["quotes"])
        self.create(
            "shipments", dict(self.lane, equipment="LOOSE", quantity=1, customer=self.c["id"])
        )
        self.assertIsNone(self.ready())

    @override_settings(OPENAI_API_KEY="contract-fixture")
    @patch("ops.assistant.model_response", return_value="Checked")
    def test_overview_suggestions_do_not_expand_the_question_payload(self, model):
        self.call("post", "team", {"action": "ai", "active": True})
        self.assertTrue(self.ready()["customers"])
        self.call("post", "assist", dict(question="工作概览", mode="openai"))
        self.assertIn("records", model.call_args.args[1])
        self.assertNotIn(self.c["number"], str(model.call_args))
        model.return_value = {"kind": "agenda", "answer": "", "options": ["mine_due_all"]}
        reply = self.call("post", "assist", dict(question="今天先做什么", mode="openai"))
        self.assertEqual(reply["proof"]["agenda"]["filters"], {"scope": "mine", "window": "due"})
        self.assertEqual(set(model.call_args.args[1]), {"question", "options"})
        self.assertNotIn(self.c["number"], str(model.call_args))
