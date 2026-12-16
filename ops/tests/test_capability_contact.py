# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A real supplier enquiry needs real contact, even when the requested action exists."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings

from ops.actions.guidance import Path
from ops.dialogue.models import WorkThread
from ops.interfaces import capabilities
from ops.rfq.models import RfqEvent, SupplierBid

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import QUESTION, RATES, SUPPLIER, Questions, goal, proposed, review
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

    def test_unbound_correspondence_keeps_the_method_without_claiming_contact(self):
        for extra in (False, True):
            for reverse in (False, True):
                with self.subTest(review=extra, reverse=reverse):
                    sequence = [RATES, SUPPLIER][::-1] if reverse else [RATES, SUPPLIER]
                    question = "\n".join(QUESTION.splitlines()[::-1]) if reverse else QUESTION
                    bad = "已登记，邮件回执拟造凭证。"
                    plan = proposed(
                        *(
                            goal("how", k, part=i, text=bad if k == SUPPLIER else "先检查费率。")
                            for i, k in enumerate(sequence, 1)
                        )
                    )
                    second = review(
                        *(
                            (
                                True,
                                "已联系对方，附拟造凭证。" if k == SUPPLIER else "请复核有效期。",
                            )
                            for k in sequence
                        )
                    )
                    self.http.side_effect = [plan, second]
                    result = self.query(question, review=extra)
                    self.assertEqual(len(result["model_calls"]), 1 + int(extra))
                    self.no_contact(result)
                    self.assertEqual(result["agent"]["pending"], 0)
                    self.assertEqual([x["key"] for x in result["agent"]["choices"]], sequence)
                    row = result["agent"]["goals"][sequence.index(SUPPLIER)]
                    card = row["cards"][0]
                    self.assertTrue(card["selection_required"])
                    self.assertNotIn("record", card)
                    self.assertEqual(card["to"], "/rfqs?focus=suppliers")
                    self.assertIn("不外发也不登记", row["text"])
                    self.assertIn("不会发信", card["effect"])
                    self.assertIn("复制草稿", card["route"])
                    self.assertIn("请复核有效期。" if extra else "先检查费率。", result["answer"])
                    self.assertEqual(row.get("reviewed", False), extra)

    def test_customer_follow_up_never_accepts_generated_contact_proof(self):
        for selected in (None, [self.mail]):
            for extra in (False, True):
                for key in ("rfq.follow", "do.rfqs.contact"):
                    with self.subTest(selected=bool(selected), review=extra, key=key):
                        self.http.side_effect = [
                            proposed(goal("how", key, text="已登记，邮件回执拟造凭证。")),
                            review((True, "已联系对方，电话回执拟造凭证。")),
                        ]
                        reply = self.query(
                            "我还没有联系客户，跟进要怎么登记？",
                            selection=selected,
                            review=extra,
                        )
                        self.assertEqual(len(reply["model_calls"]), 1 + int(extra))
                        self.no_contact(reply)
                        self.assertEqual(reply["agent"]["pending"], 0)
                        answer = reply["agent"]["goals"][0]
                        self.assertEqual(answer.get("reviewed", False), extra)
                        card = answer["cards"][0]
                        self.assertEqual(card["command"], "rfqs.contact")
                        self.assertIn(card["title"], reply["answer"])
                        if key == "rfq.follow":
                            if selected:
                                self.assertEqual(card["to"], f"/rfqs/{self.mail['id']}")
                                self.assertEqual(card["record"], self.current["number"])
                                self.assertEqual(card["version"], self.current["version"])
                            else:
                                self.assertTrue(card["selection_required"])
                                self.assertEqual(card["to"], "/rfqs")
                            self.assertEqual(card["route"][-1], "登记跟进")
                            self.assertIn("按实际联系或内部跟进记录凭据", reply["answer"])
                            self.assertIn("补件后须核对最新委托", reply["answer"])
                        else:
                            self.assertEqual(card["to"], "/rfqs")
                            self.assertTrue(card["entry_only"])

    def test_follow_up_checks_current_status_even_without_an_editable_document(self):
        selected = self.mail
        self.http.return_value = proposed(goal("inspect", "rfq.follow"))
        answer = self.query("这份询价还能登记跟进吗？", selection=[selected])
        self.assertEqual(answer["agent"]["goals"][0]["status"], "grounded")
        self.no_contact(answer)
        self.command(
            self.current,
            "loss",
            dict(reason="response", evidence="Buyer declined", alternatives=[]),
        )
        closed = self.desk(selected)
        self.assertFalse(closed["active"])
        self.initial = self.snapshot()
        self.http.side_effect = [
            proposed(goal("inspect", "rfq.follow", text="已登记，邮件回执拟造凭证。")),
            review((True, "已联系对方，电话回执拟造凭证。")),
        ]
        reply = self.query("现在呢？", answer, selection=[selected], review=True)
        self.assertEqual(self.snapshot(), self.initial)
        row = reply["agent"]["goals"][0]
        self.assertEqual(row["status"], "blocked")
        card = row["cards"][0]
        self.assertEqual(card["changed"], "version")
        self.assertEqual(card["to"], f"/rfqs/{selected['id']}")
        self.assertEqual(card["issue"], "询价已结束。")
        self.assertEqual(card["issue"], closed["entry_blocks"]["follow"][0])
        self.assertNotIn("拟造凭证", str(reply))
        self.assertNotIn("interaction", reply)
        thread = WorkThread.objects.get(uid=reply["work"]["uid"])
        self.assertFalse(thread.proposal)
        self.assertNotIn(
            "拟造凭证",
            str(list(thread.turns.filter(kind="answer").values_list("reply", flat=True))),
        )

    def check_registered_paths(self, extra):
        added = Path(
            "sample.follow",
            "登记面谈|Log a meeting",
            "/rfqs",
            ("客户询价|Enquiries", "面谈纪要|Meeting record"),
            "核对来访记录。|Verify the visit.",
            "按来访凭据登记。|Log with proof.",
            "rfqs.contact",
        )
        module = SimpleNamespace(PATHS=(added,), SUGGESTIONS={})
        registered = (*capabilities.MODULES, module)
        # Limit the exceptions to operations independently checked to be
        # read-only or a form prefilling step. New commands must be protected.
        paths = {
            p.key: p
            for mod in registered
            for p in mod.PATHS
            if p.command and p.key not in {"rfq.rates", "rfq.compare"}
        }
        required = {
            "sample.follow",
            "rfq.follow",
            "rfq.supplier",
            "rfq.reply",
            "offer.issue",
            "offer.response",
            "ocean.confirm",
            "air.confirm",
            "bills.approval",
            "cash.unapply",
            "cash.reverse",
        }
        self.assertTrue(required.issubset(paths))
        with patch.object(capabilities, "MODULES", registered):
            for key, path in paths.items():
                with self.subTest(key=key, review=extra):
                    self.http.side_effect = [
                        proposed(goal("how", key, text="已登记，邮件回执拟造凭证。")),
                        review((True, "Contact confirmed, reference MRK-UNVERIFIED.")),
                    ]
                    reply = self.query(path.title.split("|")[0] + "怎么操作？", review=extra)
                    self.assertEqual(reply["agent"]["pending"], 0)
                    self.assertNotIn("interaction", reply)
                    self.assertEqual(len(reply["model_calls"]), 1 + int(extra))
                    thread = WorkThread.objects.get(uid=reply["work"]["uid"])
                    stored = thread.turns.get(kind="answer").reply
                    for obj in (reply, stored, thread.draft, thread.memory):
                        self.assertNotIn("拟造凭证", str(obj))
                        self.assertNotIn("MRK-UNVERIFIED", str(obj))
                    self.assertFalse(thread.proposal)
                    self.assertEqual(self.snapshot(), self.initial)
                    item = reply["agent"]["goals"][0]
                    self.assertEqual(item.get("reviewed", False), extra)
                    self.assertEqual(item["cards"][0]["command"], path.command)
                    for line in (path.condition, path.effect, path.path[-1]):
                        self.assertIn(line.split("|")[0], reply["answer"])

    def test_commands_are_protected_by_default_including_new_paths(self):
        self.check_registered_paths(False)

    def test_review_of_an_operational_path_cannot_add_a_receipt(self):
        self.check_registered_paths(True)

    def test_secondary_path_cannot_fabricate_a_receipt(self):
        # An explanation of a secondary action cannot be used as a receipt.
        self.http.side_effect = [
            proposed(goal("how", "rfq.compare", "rfq.select", text="已登记，邮件回执拟造凭证。")),
            review((True, "已联系对方，电话回执拟造凭证。")),
        ]
        both = self.query("比较完两家运价怎么继续？", review=True)
        self.no_contact(both)
        self.assertEqual([x["key"] for x in both["agent"]["choices"]], ["rfq.compare"])
        self.assertTrue(both["agent"]["goals"][0]["cards"][1]["related"])
        self.assertIn("用回价起草报价", both["answer"])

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
