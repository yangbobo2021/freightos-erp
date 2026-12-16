# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify the public directory, dialogue and desk together using synthetic files."""

from django.test import override_settings

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_correspondence import IntakeCase
from .test_rfq import DeskTools

DESK = {"route": "/rfqs", "kind": "inbox"}
QUESTION = "客户询价中“待询运价”，“待核对”是什么意思？"


@override_settings(**SETTINGS)
class BusinessGuidance(DeskTools, IntakeCase, AgentCase):
    def directory(self):
        data = self.call("get", "semantics", {"guidance": "1"})
        return {item["key"]: item for item in data["guidance"]}

    def checked(self, mail):
        return self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )

    def test_directory_follows_roles_and_matches_live_desk_and_outcome_basis(self):
        catalogue = self.directory()
        self.assertEqual(self.call("get", "semantics")["guidance"], [])
        for rule in catalogue.values():
            for field in ("title", "meaning", "source"):
                self.assertEqual(len(rule[field]), 2)
                self.assertTrue(all(rule[field]))
            self.assertTrue(rule["to"].startswith("/"))
        self.assertEqual(
            self.enquiries(by="mode")["review"]["win_rate_basis"],
            catalogue["rfq.win_rate"]["meaning"],
        )
        phases = {k for k in catalogue if k.startswith("rfq.") and "?stage=" in catalogue[k]["to"]}
        self.assertEqual(len(phases), 17)
        for key in phases:
            rule = catalogue[key]
            self.assertEqual(self.enquiries(stage=rule["to"].split("=")[1])["count"], 0)
        mail = self.send(self.letter)
        for state in ("review", "source"):
            row = self.desk(mail)
            self.assertEqual(row["stage"], state)
            self.assertEqual(row["stage_meaning"], catalogue["rfq." + state]["meaning"])
            if state == "review":
                self.checked(mail)
        self.use(self.member("sales"), self.workspace)
        sales = self.directory()
        self.assertTrue(sales["quotes.review"]["restricted"])
        self.assertFalse(sales["rfq.source"]["restricted"])
        self.use(self.member("ops"), self.workspace)
        handling = self.directory()
        self.assertTrue(handling["rfq.source"]["restricted"])
        for key in ("quotes.review", "rfq.win_rate", "shipments.margin_pct", "payments.apply"):
            self.assertNotIn(key, handling)
        self.use(self.member("finance"), self.workspace)
        billing = self.directory()
        self.assertNotIn("rfq.source", billing)
        self.assertIn("payments.apply", billing)
        self.http.assert_not_called()
