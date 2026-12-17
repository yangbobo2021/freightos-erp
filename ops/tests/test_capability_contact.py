# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A method, a draft or an available command is never proof of actual contact."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings

from ops.actions.guidance import Path
from ops.air.models import AirBooking, AirFile, AirLoad, Hop
from ops.dialogue.models import WorkThread
from ops.facts.models import Operation
from ops.interfaces import capabilities
from ops.models import Charge, Quote, Shipment
from ops.rfq.models import RfqEvent, SupplierBid
from ops.sales.models import QuoteContact, QuoteRelease
from ops.sea.models import Booking, CarrierRequest, SeaEvent, SeaPart

from .air import AirCase
from .sea import SeaCase
from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import QUESTION, RATES, SUPPLIER, Questions, goal, proposed, review
from .test_correspondence import IntakeCase
from .test_offers import QuoteTools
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

        for intent, key in (
            ("inspect", SUPPLIER),
            ("how", SUPPLIER),
            ("open", "do.rfqs.source"),
            ("open", SUPPLIER),
        ):
            with self.subTest(intent=intent):
                self.http.return_value = proposed(goal(intent, key, text="邮件回执拟造凭证。"))
                check = self.query(question, selection=[self.mail])
                self.no_contact(check)
                self.assertIn("凭据", check["answer"])
                self.assertNotIn("navigation", check["agent"]["goals"][0])
                self.assertNotIn("拟造凭证", check["answer"])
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


class SelectedEvidence(Questions):
    """Even a currently executable command supplies no proof that it was run."""

    def check_method(self, item, path, key, command, question, available=True):
        current = self.records[0].objects.get(pk=item["id"])

        def facts():
            return [list(model.objects.order_by("pk").values()) for model in self.records]

        original = facts()
        for kind in ("how", "inspect"):
            for extra in (False, True):
                with self.subTest(key=key, available=available, kind=kind, review=extra):
                    self.http.side_effect = [
                        proposed(goal(kind, key, text="已登记，邮件回执拟造凭证。")),
                        review((True, "Contact confirmed, reference MRK-UNVERIFIED.")),
                    ]
                    response = self.query(
                        question, selection=[item], subject=self.subject, review=extra
                    )
                    self.assertEqual(facts(), original)
                    self.assertNotIn("interaction", response)
                    self.assertEqual(len(response["model_calls"]), 1 + int(extra))
                    thread = WorkThread.objects.get(uid=response["work"]["uid"])
                    turn = thread.turns.get(kind="answer")
                    self.assertFalse(thread.proposal or turn.proposal)
                    audit = Operation.objects.get(uid=turn.operation, workspace=self.workspace)
                    self.assertIn("assist", audit.source)
                    self.assertFalse(thread.draft.get("action"))
                    for value in (
                        response,
                        turn.reply,
                        turn.snapshot,
                        list(turn.references.values()),
                        thread.steps,
                        thread.draft,
                        thread.memory,
                    ):
                        self.assertNotIn("拟造凭证", str(value))
                        self.assertNotIn("MRK-UNVERIFIED", str(value))
                    self.assertEqual(response["agent"]["pending"], 0)
                    (result,) = response["agent"]["goals"]
                    self.assertEqual(result.get("reviewed", False), extra)
                    self.assertEqual(result["status"], "grounded" if available else "blocked")
                    card = result["cards"][0]
                    self.assertEqual(card["key"], key)
                    self.assertEqual(card["command"], command)
                    self.assertEqual(card["to"], path)
                    self.assertEqual(card["record"], current.number)
                    self.assertEqual(card["version"], current.version)
                    self.assertEqual(bool(card["issue"]), not available)
                    self.assertTrue(card["route"] and card["effect"])
                    for item_text in (
                        [card["route"][-1], card["effect"]] if available else [card["issue"]]
                    ):
                        self.assertIn(item_text, response["answer"])
                        self.assertIn(item_text, turn.reply["answer"])


@override_settings(**SETTINGS)
class AirReply(SelectedEvidence, AirCase, AgentCase):
    subject = "air-bookings"
    records = (AirBooking, AirLoad, Hop, AirFile)

    def test_method_preserves_pending_and_recorded_airline_reply(self):
        self.setup_file()
        order = self.book([self.flight()])
        args = (order, order["link"], "air.confirm", "air-bookings.accept", "怎么登记航司确认？")
        before = AirBooking.objects.get(pk=order["id"])
        self.assertEqual(before.state, "requested")
        self.assertFalse(before.confirmation or before.answered_at or before.first_plan)
        self.assertIn("承运确认", str(self.view(order)["commands"]))
        self.check_method(*args)
        self.act(order, "accept", {"evidence": "Approved space AC-1"})
        after = AirBooking.objects.get(pk=order["id"])
        self.assertEqual(after.confirmation, "Approved space AC-1")
        self.assertTrue(after.first_plan)
        self.assertNotIn("承运确认", str(self.view(order)["commands"]))
        self.check_method(*args, available=False)


@override_settings(**SETTINGS)
class OceanReply(SelectedEvidence, SeaCase, AgentCase):
    subject = "ocean-bookings"
    records = (Booking, CarrierRequest, SeaPart, SeaEvent)

    def test_reply_cannot_fill_or_overwrite_a_carrier_request(self):
        booking = self.booking()
        self.attach(booking, self.job())
        source = (booking, booking["link"])
        submit = (*source, "ocean.submit", "ocean-bookings.request", "如何报送这份订舱？")
        confirm = (*source, "ocean.confirm", "ocean-bookings.reply", "船公司回执怎么登记？")
        self.assertFalse(CarrierRequest.objects.exists())
        self.check_method(*submit)
        self.check_method(*confirm, available=False)
        self.request(booking)
        pending = CarrierRequest.objects.get(booking_id=booking["id"])
        self.assertEqual(pending.reply, "pending")
        self.assertFalse(pending.response or pending.reply_time)
        self.assertIn("登记订舱回执", str(self.view(booking)["commands"]))
        self.check_method(*submit, available=False)
        self.check_method(*confirm)
        self.response(booking, evidence="Accepted by line OC-2")
        pending.refresh_from_db()
        self.assertEqual(pending.reply, "accept")
        self.assertEqual(pending.response, "Accepted by line OC-2")
        self.assertNotIn("登记订舱回执", str(self.view(booking)["commands"]))
        self.check_method(*confirm, available=False)


@override_settings(**SETTINGS)
class CustomerOffer(SelectedEvidence, QuoteTools, AgentCase):
    subject = "quotes"
    records = (Quote, QuoteRelease, QuoteContact, Shipment, Charge)

    def test_approval_never_substitutes_for_actual_delivery(self):
        draft = self.create("quotes", self.payload)
        source = (draft, f"/quotes/{draft['id']}")
        approve = (*source, "offer.approve", "quotes.review", "主管怎么审批报价？")
        issue = (*source, "offer.issue", "quotes.issue", "如何登记已批准的报价出具？")
        self.check_method(*approve)
        self.check_method(*issue, available=False)
        approved = self.act(draft, "review", dict(decision="approved"))
        self.assertEqual(approved["state"], "approved")
        self.assertFalse(QuoteRelease.objects.exists() or QuoteContact.objects.exists())
        self.check_method(*approve, available=False)
        self.check_method(*issue)
        self.assertFalse(QuoteRelease.objects.exists() or QuoteContact.objects.exists())

    def test_customer_reply_cannot_be_created_or_replaced_by_a_model(self):
        approved = self.approved()
        source = (approved, f"/quotes/{approved['id']}")
        issue = (*source, "offer.issue", "quotes.issue", "如何登记已批准的报价出具？")
        feedback = (*source, "offer.response", "quotes.respond", "如何登记客户反馈？")
        self.check_method(*feedback, available=False)
        issued = self.issue(approved, evidence="Issued via EM-3")
        proof = QuoteRelease.objects.get(quote_id=approved["id"])
        self.assertEqual(proof.status, "issued")
        self.assertEqual(QuoteContact.objects.get(release=proof).evidence, "Issued via EM-3")
        self.check_method(*issue, available=False)
        self.check_method(*feedback)
        self.reply(issued, "accepted", evidence="Customer accepted EM-4")
        proof.refresh_from_db()
        self.assertEqual(proof.status, "accepted")
        self.assertEqual(
            QuoteContact.objects.get(release=proof, kind="accepted").evidence,
            "Customer accepted EM-4",
        )
        self.check_method(*feedback, available=False)
        self.check_method(*source, "offer.convert", "quotes.accept", "核实成交后如何转单？")
        self.assertFalse(Shipment.objects.exists())
