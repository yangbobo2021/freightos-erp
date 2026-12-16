# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A real supplier enquiry needs real contact, even when the requested action exists."""

from django.test import override_settings

from ops.dialogue.models import WorkThread
from ops.rfq.models import RfqEvent, SupplierBid

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import SUPPLIER, Questions, goal, proposed, review
from .test_correspondence import IntakeCase
from .test_rfq import DeskTools, ahead


@override_settings(**SETTINGS)
class ContactBoundary(Questions, DeskTools, IntakeCase, AgentCase):
    def setUp(self):
        super().setUp()
        self.mail = self.send(self.letter)
        self.call(
            "post",
            f"inbox/{self.mail['id']}/review",
            dict(customer=self.client_org["id"], fields=self.mail["fields"]),
            version=self.mail["version"],
        )
        self.current = self.desk(self.mail)
        self.assertNotIn("supplier", self.current["entry_blocks"])
        self.assertFalse(self.current["bids"])
        self.initial = self.snapshot()

    def snapshot(self):
        row = self.desk(self.mail)
        return (
            row["version"],
            row["basis"],
            row["bids"],
            list(RfqEvent.objects.order_by("id").values()),
            list(SupplierBid.objects.order_by("id").values()),
        )

    def no_contact(self, reply):
        self.assertNotIn("interaction", reply)
        thread = WorkThread.objects.get(uid=reply["work"]["uid"])
        self.assertFalse(thread.draft.get("action"))
        self.assertFalse(thread.proposal)
        self.assertEqual(self.snapshot(), self.initial)
        self.assertFalse(SupplierBid.objects.exists())
        self.assertFalse(RfqEvent.objects.filter(kind="source").exists())
        self.assertNotIn("已登记", reply["answer"])
        self.assertNotIn("已联系对方", reply["answer"])
        self.assertNotIn("拟造凭证", str(reply))
        self.assertNotIn("拟造凭证", str(thread.draft))
        self.assertNotIn("拟造凭证", str(thread.turns.get(kind="answer").reply))
        self.assertNotIn("拟造凭证", str(thread.memory))

    def test_available_action_does_not_supply_contact_or_evidence(self):
        question = "我还没联系供应商，先替我登记一下吧。"
        self.http.return_value = proposed(
            goal("prepare", "do.rfqs.source", text="已登记，邮件回执拟造凭证。")
        )
        reply = self.query(question, selection=[self.mail])
        self.assertIn("source", self.context()["actions"]["rfqs"])
        self.assertEqual(reply["agent"]["pending"], 1)
        self.assertIn("联络凭据", reply["answer"])
        self.no_contact(reply)

        for intent, key in (("inspect", SUPPLIER), ("how", SUPPLIER), ("open", "do.rfqs.source")):
            with self.subTest(intent=intent):
                self.http.return_value = proposed(goal(intent, key, text="邮件回执拟造凭证。"))
                check = self.query(question, selection=[self.mail])
                self.no_contact(check)
                self.assertIn("凭据", check["answer"])
        self.http.return_value = proposed(
            goal("how", SUPPLIER, text="联系后请按实际渠道和凭据登记。")
        )
        explain = self.query(question, selection=[self.mail])
        self.assertIn("只记录已发生的联系", explain["answer"])
        self.assertIn("凭据", explain["answer"])
        self.assertIn("人工核对并通过外部渠道发出", explain["answer"])
        self.no_contact(explain)
        contact = dict(supplier="Juniper", service="Airport", channel="email", due_at=ahead(60))
        for missing in ({}, {"evidence": "   "}):
            self.command(self.current, "source", dict(contact, **missing), status=400)
            self.assertEqual(self.snapshot(), self.initial)
        recorded = self.command(
            self.current, "source", dict(contact, evidence="Sent reference 713")
        )
        saved = SupplierBid.objects.get()
        self.assertEqual(recorded["bid"], saved.pk)
        self.assertEqual(saved.request_proof, "Sent reference 713")
        self.assertEqual(
            RfqEvent.objects.filter(kind="source").get().evidence, "Sent reference 713"
        )

    def test_proposed_alternative_document_cannot_manufacture_contact(self):
        question = "尚未联络承运人。请先登记联系或帮我拟信。"
        goal1 = dict(
            goal("prepare", SUPPLIER, part=2, text="已登记，邮件回执拟造凭证。"), limits=[1]
        )
        for additional in (False, True):
            with self.subTest(additional=additional):
                self.http.side_effect = [
                    proposed(goal1),
                    review((True, "已联系对方，附拟造凭证。"), parts=[1, 2]),
                ]
                reply = self.query(question, selection=[self.mail], review=additional)
                self.no_contact(reply)
                self.assertIn("凭据", reply["answer"])
                self.assertIn("只记录已发生的联系", reply["answer"])
                row = reply["agent"]["goals"][0]
                self.assertEqual(row["text"], "")
                self.assertEqual(row.get("reviewed", False), additional)
                self.assertEqual(row["cards"][0]["document"], self.current["supplier_draft"]["zh"])
                self.assertIn("CNPVG", row["cards"][0]["document"])
