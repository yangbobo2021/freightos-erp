# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify the public directory, dialogue and desk together using synthetic files."""

from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import httpx
from django.test import override_settings

from ops.models import Audit, Enquiry, Quote, Shipment

from .test_agent import NOW, AgentCase
from .test_agent_provider import read
from .test_bigmodel import SETTINGS, result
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

    def test_comparison_never_requires_an_enquiry_or_selects_a_live_file(self):
        self.grant = self.enable()["chat_scope"]
        catalogue = self.directory()
        mail = self.send(self.letter)
        view = {**DESK, "selected": [dict(kind="inbox", id=mail["id"])]}
        fixtures = (
            None,
            read(answer="先核实需求，之后才开始询价。"),
            read("explain_business", topics=["rfq.source", "rfq.review"]),
            read("get_enquiries"),
            read("get_enquiries", answer="待核对是需求确认。"),
        )
        with patch(
            "ops.intelligence.agent.enquiries.read", side_effect=AssertionError("unexpected read")
        ):
            for fixture in fixtures:
                self.http.reset_mock()
                self.http.return_value = fixture
                reply = self.ask(QUESTION, remote=bool(fixture), view=view)
                self.assertEqual(self.http.call_count, int(bool(fixture)))
                self.assertNotIn("degraded", reply)
                self.assertEqual(reply["mode"], "bigmodel" if fixture else "local")
                self.assertEqual(reply["agent"]["tool"], "explain_business")
                self.assertEqual(reply["agent"]["facets"], ["explain"])
                self.assertNotIn("rfq", reply["proof"])
                self.assertNotIn(mail["number"], reply["answer"])
                self.assertNotIn("Lumen", str(reply))
                self.assertNotIn("interaction", reply)
                rules = reply["proof"]["definitions"]
                self.assertEqual([r["key"] for r in rules], ["rfq.source", "rfq.review"])
                for r in rules:
                    expected = catalogue[r["key"]]
                    self.assertEqual(r["meaning"], expected["meaning"][0])
                    self.assertEqual(r["to"], expected["to"])
                    self.assertIn(r["step"], reply["answer"])
                    self.assertIn(r["meaning"], reply["answer"])
                if fixture:
                    self.assertEqual(reply["model_call"]["status"], "returned")
                    packet = str(self.http.call_args.kwargs["json"]["messages"])
                    for secret in ("Lumen", mail["number"], self.owner.username, self.grant):
                        self.assertNotIn(secret, packet)
        self.assertEqual(Enquiry.objects.get().version, mail["version"])
        self.assertFalse(Quote.objects.exists() or Shipment.objects.exists())

    def test_meaning_flow_approval_and_accounting_basis_across_business_areas(self):
        cases = [
            ("待询运价是什么意思？", ["rfq.source"]),
            ("待询运价和待核对有什么区别？", ["rfq.source", "rfq.review"]),
            ("询价里怎么才能进入待报价状态？", ["rfq.price"]),
            ("补件待核对和待核对是一回事吗，有何区别？", ["rfq.supplement", "rfq.review"]),
            ("为什么我不能审批报价？", ["quotes.review"]),
            ("报价怎么转单？", ["quotes.convert"]),
            ("单票和集运有什么区别？", ["shipments.job", "consols.group"]),
            ("海运订舱和空运订舱有什么不同，怎么操作？", ["ocean.request", "air.request"]),
            ("运输段是什么？", ["legs.progress"]),
            ("怎么核对单证？", ["documents.review"]),
            ("账单复核有哪些条件？", ["bills.review"]),
            ("应收和应付有什么区别？", ["charges.sides"]),
            ("收付款、核销和冲销分别是什么意思？", ["remittances.cash", "payments.apply"]),
            ("实际毛利率的计算口径是什么？", ["shipments.margin_pct"]),
            ("询价成交率怎么算？", ["rfq.win_rate"]),
            ("抵港准点率的定义是什么？", ["service.punctuality"]),
        ]
        for question, expected in cases:
            with self.subTest(question=question):
                reply = self.ask(question)
                rules = reply.get("proof", {}).get("definitions", [])
                self.assertEqual([r["key"] for r in rules], expected, reply["answer"])
                self.assertNotIn("interaction", reply)
        reply = self.ask("What do Source rates and Verify request mean for an RFQ?", lang="en")
        self.assertIn("supplier bid", reply["answer"])
        self.assertIn("human verification", reply["answer"])
        self.assertNotIn("核对", reply["answer"])
        self.http.assert_not_called()

    def test_current_status_reads_only_the_named_or_selected_enquiry(self):
        mail = self.send(self.letter)
        view = {**DESK, "selected": [dict(kind="inbox", id=mail["id"])]}
        prompt = "为什么这份询价处于待核对？"
        missing = self.ask(prompt)
        self.assertIn("选中一份", missing["answer"])
        self.assertNotIn("rfq", missing["proof"])
        current = self.ask(prompt, view=view)
        self.assertEqual(current["proof"]["rfq"]["id"], mail["id"])
        self.assertIn("尚未完成人工核对", current["answer"])
        self.assertIn("体积", current["answer"])
        self.checked(mail)
        changed = self.ask(prompt, current)
        self.assertEqual(changed["proof"]["rfq"]["stage"], "source")
        self.assertIn("当前显示为“待询运价”", changed["answer"])
        other = self.send(dict(self.letter, subject="Second file"))
        override = self.ask("为什么 " + other["number"] + " 还是待核对？", view=view)
        self.assertEqual(override["proof"]["rfq"]["id"], other["id"])
        self.assertNotIn(mail["number"], override["answer"])
        prepared = self.ask("帮我处理这份询价", view=view)
        self.assertEqual(prepared["proof"]["to"], f"/rfqs/{mail['id']}")
        self.assertNotIn("interaction", prepared)
        self.assertIn("未替你", str(prepared["proof"]["notes"]))
        self.assertIsNone(self.desk(mail)["owner"])

    def test_follow_up_and_mixed_question_keep_desk_total_separate_from_my_queue(self):
        self.clock.return_value = NOW - timedelta(days=1)
        backlog = self.checked(self.send(dict(self.letter, subject="Old request")))
        self.command(
            self.desk(backlog), "assign", dict(owner=self.me.pk, evidence="Previous shift")
        )
        self.clock.return_value = NOW
        current = self.checked(self.send(self.letter))
        self.command(self.desk(current), "assign", dict(owner=self.me.pk, evidence="Current shift"))
        dispatch = self.checked(self.send(dict(self.letter, subject="Unassigned")))
        self.assertEqual(self.desk(dispatch)["responsibility"]["member"], self.me.pk)
        self.send(dict(self.letter, subject="Needs review"))
        self.grant = self.enable()["chat_scope"]
        question = "待询运价是什么意思？目前有多少这样的询价？哪些需要我今天优先处理？"
        for fixture in (
            None,
            read("get_enquiries"),
            read("explain_business", "get_enquiries", topics=["rfq.source"]),
        ):
            self.http.reset_mock()
            self.http.return_value = fixture
            answer = self.ask(question, remote=bool(fixture))
            self.assertNotIn("degraded", answer)
            self.assertEqual(self.http.call_count, int(bool(fixture)))
            proof = answer["proof"]
            self.assertEqual(proof["definitions"][0]["key"], "rfq.source")
            group = proof.get("rfq", {})
            self.assertEqual(group.get("total"), 3, answer["answer"])
            self.assertEqual(group["filters"], {"stage": "source"})
            self.assertEqual(group["priority"]["total"], 3)
            self.assertEqual(group["priority"]["overdue"], 1)
            self.assertIn(backlog["number"], answer["answer"])
            for scope, n in ((proof["to"], 3), (group["priority"]["to"], 3)):
                actual = self.enquiries(**dict(parse_qsl(urlsplit(scope).query)))
                self.assertEqual(actual["count"], n)
            self.assertIn(backlog["number"], proof["rows"][0]["label"])
            self.assertEqual(len(proof["rows"]), 3)
            self.assertIn(dispatch["number"], str(proof["rows"]))
            self.assertNotIn("interaction", answer)
        intro = self.ask("待核对指什么？")
        next_term = self.ask("那待询运价呢？", intro, view=DESK)
        self.assertEqual(next_term["proof"]["definitions"][0]["key"], "rfq.source")
        related = self.ask(
            "那这类今天有几份？", next_term, view={"route": "/shipments", "kind": "shipments"}
        )
        self.assertEqual(related["proof"]["rfq"]["total"], 2)
        self.assertEqual(related["proof"]["rfq"]["filters"]["stage"], "source")
        ambiguous = self.ask("有多少这样的询价？", self.ask(QUESTION))
        self.assertNotIn("rfq", ambiguous["proof"])
        self.assertIn("一个阶段", ambiguous["answer"])

    def test_reporting_scope_priorities_and_uncertainty_are_explicit(self):
        self.send(self.letter)
        current = self.ask("今天有多少询价还没报价？")
        group = current["proof"]["rfq"]
        self.assertEqual(group["total"], 1)
        self.assertEqual(
            group["filters"], dict(scope="no_quote", from_on=str(self.day), through=str(self.day))
        )
        comparison = self.ask("为什么最近询价成交率下降？")
        period = comparison["proof"]["rfq"]["filters"]
        self.assertEqual(period["from_on"], str(self.day - timedelta(days=29)))
        self.assertIn("无法判断", comparison["answer"])
        self.assertIn("近 30", str(comparison["proof"]["notes"]))
        proposal = self.ask("哪些询价即将超时，帮我安排一下")
        self.assertEqual(proposal["proof"]["rfq"]["filters"], dict(scope="soon", order="due"))
        self.assertNotIn("interaction", proposal)
        self.assertIn("没有改派", str(proposal["proof"]["notes"]))
        self.http.assert_not_called()

    def test_failures_have_bounded_reasons_and_one_receipt_without_request_content(self):
        self.grant = self.enable()["chat_scope"]
        secret = "Private supplier example 42013"
        for fixture, stage, diagnostic in (
            (httpx.ConnectTimeout(secret), "connection", "timeout"),
            (httpx.Response(403, json={"error": {"message": secret}}), "service", "access"),
            (result(secret), "response", "format"),
            (result('{"tools":[],"answer":""}'), "response", "format"),
            (read("execute_quote", answer=secret), "intent", "tool"),
            (read("prepare_action"), "intent", "tool"),
            (read("explain_business", topics=["bills.review"]), "intent", "parameters"),
            (read("get_enquiries", target=secret), "intent", "parameters"),
            (read(answer="目前有 678 份询价。" + secret), "verification", "conflict"),
            (read("explain_business", answer="已发送报价。" + secret), "verification", "conflict"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.http.reset_mock()
                self.http.side_effect = [fixture]
                reply = self.ask(QUESTION, remote=True, view=DESK)
                self.http.assert_called_once()
                self.assertEqual(reply["mode"], "local")
                self.assertTrue(reply["degraded"])
                self.assertEqual(reply["agent"]["tool"], "explain_business")
                self.assertIn("供应商", reply["answer"])
                self.assertEqual(len(reply["model_calls"]), 1)
                call = reply["model_call"]
                row = Audit.objects.get(action="model_result", target=call["id"])
                receipt = self.call("get", "audit/" + str(call["id"]))["model_call"]
                for record in (call, reply["model_calls"][0], row.changes, receipt):
                    self.assertEqual(record["stage"], stage)
                    self.assertEqual(record["diagnostic"], diagnostic)
                    self.assertNotIn(QUESTION, str(record))
                    self.assertNotIn(secret, str(record))
                    self.assertNotIn(self.grant, str(record))
                self.assertNotIn(secret, str(reply))
        self.assertNotIn(secret, str(self.call("get", "quality")))
        self.assertFalse(Enquiry.objects.exists() or Quote.objects.exists())

    def test_incomplete_live_intent_falls_back_to_authorised_results_and_respects_downgrade(self):
        self.grant = self.enable()["chat_scope"]
        self.send(self.letter)
        self.http.return_value = read("explain_business", topics=["rfq.review"])
        reply = self.ask("待核对是什么意思？现在有多少这样的询价？", remote=True)
        self.assertEqual(reply["model_call"]["diagnostic"], "evidence")
        self.assertEqual(reply["proof"]["rfq"]["total"], 1)
        self.assertIn("尚未关联", reply["answer"])
        self.http.assert_called_once()
        self.http.reset_mock()
        self.use(self.member("ops"), self.workspace)
        self.grant = self.call("get", "session")["workspaces"][0]["chat_scope"]
        self.http.return_value = read("analyze_profit")
        other = self.ask(QUESTION, remote=True, view=DESK)
        self.assertEqual(other["model_call"]["diagnostic"], "permission")
        self.assertNotIn("采购成本", str(other))
        self.assertTrue(all(r["restricted"] for r in other["proof"]["definitions"]))
        self.http.assert_called_once()
        self.http.reset_mock()
        self.ask("实际毛利率的口径是什么？", remote=True, status=403)
        self.ask(QUESTION, reply, status=404)
        self.http.assert_not_called()

    def test_live_guidance_probe_matters_only_with_one_returned_call_and_no_customer_data(self):
        from scripts.check_glm import CheckFailed, exercise

        self.http.return_value = read("explain_business", topics=["rfq.source", "rfq.review"])
        report = exercise(self.client, self.workspace.pk, guidance=True)
        self.http.assert_called_once()
        self.assertEqual(report["definitions"], ["rfq.source", "rfq.review"])
        self.assertEqual(report["business_records"], 0)
        self.assertEqual(report["executed"], "explain_business")
        self.assertEqual(len(report["observations"]), 1)
        packet = str(self.http.call_args.kwargs["json"]["messages"])
        self.assertIn(QUESTION, packet)
        self.assertNotIn(self.client_org["name"], packet)
        for failure in (read("get_my_tasks"), httpx.ReadTimeout("test timeout")):
            self.http.reset_mock()
            self.http.side_effect = [failure]
            with self.assertRaises(CheckFailed):
                exercise(self.client, self.workspace.pk, guidance=True)
            self.http.assert_called_once()
        self.assertFalse(
            Enquiry.objects.exists() or Quote.objects.exists() or Shipment.objects.exists()
        )

    def test_trend_compares_actual_outcomes_without_a_list_page(self):
        for days, reason in ((36, "price"), (1, "response")):
            self.clock.return_value = NOW - timedelta(days=days)
            row = self.desk(self.checked(self.send(dict(self.letter, subject=reason))))
            self.command(
                row,
                "loss",
                dict(reason=reason, evidence="Buyer confirmed", alternatives=row["alternatives"]),
            )
        self.clock.return_value = NOW
        result = self.ask("为什么最近询价成交率下降？")
        prior = result["proof"]["rows"][0]
        check = self.enquiries(**dict(parse_qsl(urlsplit(prior["to"]).query)))
        self.assertEqual(check["review"]["totals"]["losses"], {"price": 1})
        self.assertEqual(prior["value"], "0%")
        self.assertIn("变化 +0.0 个百分点", result["answer"])
        self.assertNotIn("无法判断", result["answer"])
        self.assertIn("未显示成交率下降", result["answer"])
        self.assertIn("前期有结论 1 份，本期有结论 1 份", str(result["proof"]["notes"]))
        self.assertIn("不能仅凭超时推断", str(result["proof"]["notes"]))

    def test_field_and_profit_definitions_do_not_replace_live_shipment_questions(self):
        cases = (
            ("报价的计费基础是什么？", ["quotes.basis"]),
            ("什么是 ETA 和 ETD？", ["consols.eta", "consols.etd"]),
            ("客户账期和备货日期是什么意思？", ["customers.terms_days", "shipments.ready_on"]),
            ("计费重量跟计费吨有什么区别？", ["quotes.chargeable", "quotes.wm"]),
            ("预估毛利和实际毛利有什么区别？", ["profit.projected", "shipments.actual_profit"]),
            ("实际毛利率怎么算", ["shipments.margin_pct"]),
            ("How do air and ocean bookings differ?", ["air.request", "ocean.request"]),
            ("空运和海运订舱有什么区别？", ["air.request", "ocean.request"]),
        )
        for question, expected in cases:
            with self.subTest(question=question):
                response = self.ask(question, lang="en" if question.isascii() else "zh")
                rules = response["proof"].get("definitions", [])
                self.assertEqual([row["key"] for row in rules], expected, response["answer"])
                self.assertNotIn("interaction", response)
        job = self.create(
            "shipments",
            dict(
                customer=self.client_org["id"],
                origin="CNPVG",
                destination="USLAX",
                mode="air",
                direction="export",
                equipment="LOOSE",
                quantity=1,
            ),
        )
        view = {"kind": "shipments", "selected": [{"kind": "shipments", "id": job["id"]}]}
        for question, tool in (
            ("What is the status of this shipment?", "get_shipment_details"),
            ("这票单票的毛利是怎么算的？", "analyze_profit"),
        ):
            result = self.ask(question, view=view, lang="en" if question.isascii() else "zh")
            self.assertEqual(result["agent"]["tool"], tool)
            self.assertIn(job["number"], str(result["proof"]))
            self.assertNotIn("definitions", result["proof"])

    def test_full_stage_labels_are_preserved_in_desk_filters_and_workload(self):
        for question, stage in (
            ("哪些询价处于补件待核对？", "supplement"),
            ("列出已成交转单的询价", "won"),
            ("哪些询价还在等待客户反馈？", "feedback"),
            ("哪些询价待客户补充？", "waiting"),
        ):
            with self.subTest(question=question):
                result = self.ask(question, view=DESK)
                self.assertEqual(result["proof"]["rfq"]["filters"], {"stage": stage})
        self.assertEqual(
            self.ask("哪些待核对的询价今天需要我优先处理？")["proof"]["rfq"]["filters"],
            dict(stage="review", owner=str(self.me.pk), due_through=str(self.day)),
        )
        unknown = self.ask("询价中“待录单”是什么意思？", view=DESK)
        self.assertNotIn("rfq", unknown["proof"])
        self.assertNotIn("definitions", unknown["proof"])
        self.assertIn("页面上的名称", unknown["answer"])
        self.http.assert_not_called()

    def test_each_phase_has_its_own_live_count_and_desk_link_including_zero(self):
        self.send(dict(self.letter, subject=self.letter["subject"] + " To verify"))
        self.checked(self.send(dict(self.letter, subject=self.letter["subject"] + " Checked")))
        self.checked(
            self.send(dict(self.letter, subject=self.letter["subject"] + " Checked again"))
        )
        intro = self.ask(QUESTION, view=DESK)
        reply = self.ask("这两种状态各有多少份？", intro)
        direct = self.ask("待核对和待询运价分别有几份？")
        also = self.ask("今天的空运出口询价，待核对、待询运价和待报价各有多少？")
        for answer in (reply, direct, also):
            with self.subTest(answer=answer["answer"]):
                proof = answer["proof"]
                expected = dict(review=1, source=2)
                if answer is also:
                    expected["price"] = 0
                    self.assertEqual(proof["rfq"]["filters"]["mode"], "air")
                    self.assertEqual(proof["rfq"]["filters"]["direction"], "export")
                self.assertEqual(proof["rfq"]["breakdown"], expected)
                self.assertEqual(proof["rfq"]["total"], 3)
                self.assertFalse(proof["to"])
                self.assertEqual(len(proof["rows"]), len(expected))
                for row in proof["rows"]:
                    f = dict(parse_qsl(urlsplit(row["to"]).query))
                    self.assertEqual(expected[f["stage"]], int(row["value"]))
                    self.assertEqual(self.enquiries(**f)["count"], int(row["value"]))
        narrowed = self.ask("只看海运", reply)
        self.assertEqual(narrowed["proof"]["rfq"]["breakdown"], {"source": 0, "review": 0})
        self.assertEqual(narrowed["proof"]["rfq"]["filters"], {"mode": "ocean"})
        follow = self.ask("那待报价呢？", direct, view=DESK)
        self.assertEqual(follow["proof"]["rfq"]["filters"], {"stage": "price"})
        continued = self.ask("那待报价呢？", also, view=DESK)
        self.assertEqual(continued["proof"]["rfq"]["filters"]["stage"], "price")
        for text in (
            "待核对和待询运价的询价",
            "待核对和待询运价各有多少，不含空运？",
            "待核对和待询运价各有多少份？其中需要我今天优先处理哪些？",
        ):
            self.assertNotIn("rfq", self.ask(text)["proof"])
        self.http.assert_not_called()

    def test_model_can_match_a_paraphrase_to_visible_terms_only_without_a_live_read(self):
        self.grant = self.enable()["chat_scope"]
        question = "我想了解航空舱位申请的操作方法"
        mail = self.send(self.letter)
        view = {**DESK, "selected": [dict(kind="inbox", id=mail["id"])]}
        self.http.return_value = read("explain_business", topics=["air.request"])
        answer = self.ask(question, remote=True, view=view)
        self.http.assert_called_once()
        self.assertEqual(answer["agent"]["tool"], "explain_business")
        self.assertEqual(answer["agent"]["proposed"], ["explain_business"])
        self.assertEqual(answer["agent"]["facets"], ["explain"])
        self.assertEqual(answer["proof"]["definitions"][0]["key"], "air.request")
        self.assertIn("航司", answer["answer"])
        self.assertIn("匹配", answer["proof"]["matching_note"])
        self.assertNotIn("rfq", answer["proof"])
        packet = str(self.http.call_args.kwargs["json"]["messages"])
        self.assertIn("air.request", packet)
        for value in (mail["number"], "Lumen", self.grant, self.owner.username, "get_enquiries"):
            self.assertNotIn(value, packet.split("Verified system context")[-1])
        self.http.return_value = read("get_enquiries", topics=["air.request"])
        denied = self.ask(question, remote=True, view=view)
        self.assertEqual(denied["model_call"]["diagnostic"], "tool")
        self.assertNotIn(mail["number"], str(denied))
        self.http.return_value = read("explain_business")
        missing = self.ask(question, remote=True)
        self.assertEqual(missing["model_call"]["diagnostic"], "evidence")
        self.use(self.member("ops"), self.workspace)
        self.grant = self.call("get", "session")["workspaces"][0]["chat_scope"]
        self.http.return_value = read("explain_business", topics=["profit.projected"])
        restricted = self.ask(question, remote=True)
        self.assertTrue(restricted["degraded"])
        self.assertNotIn("profit.projected", str(self.http.call_args.kwargs["json"]["messages"]))
        self.assertNotIn("毛利", restricted["answer"])
        self.assertEqual(self.http.call_count, 4)
        self.assertEqual(Enquiry.objects.get().version, mail["version"])

    def test_stage_questions_bind_concepts_without_requiring_a_stock_phrase(self):
        self.grant = self.enable()["chat_scope"]
        mail = self.send(self.letter)
        view = {**DESK, "selected": [dict(kind="inbox", id=mail["id"])]}
        cases = (
            ("客户询价中待询运价和待核对各代表什么？", ("rfq.source", "rfq.review")),
            ("客户询价的待核对和待询运价两个状态，能帮我讲明白吗？", ("rfq.review", "rfq.source")),
            ("待核对与待询运价分别是在等谁？", ("rfq.review", "rfq.source")),
            ("待询运价是要我们询价还是等别人报价？", ("rfq.source",)),
            ("客户询价中的待核对需要谁来核对？", ("rfq.review",)),
            ("待核对需要核对哪些东西？", ("rfq.review",)),
            ("待询运价、待核对分别是什么？我应该先做哪件事？", ("rfq.source", "rfq.review")),
            ("Who handles the Verify request step?", ("rfq.review",)),
        )
        with patch(
            "ops.intelligence.agent.enquiries.read", side_effect=AssertionError("unexpected read")
        ):
            for question, expected in cases:
                for remote in (False, True):
                    with self.subTest(question=question, remote=remote):
                        self.http.return_value = read("explain_business", topics=list(expected))
                        res = self.ask(
                            question,
                            view=view,
                            remote=remote,
                            lang="en" if question.isascii() else "zh",
                        )
                        self.assertFalse(res.get("degraded"))
                        self.assertNotIn(mail["number"], str(res["answer"]))
                        self.assertEqual(
                            tuple(row["key"] for row in res["proof"]["definitions"]), expected
                        )
        self.assertEqual(self.http.call_count, len(cases))
        compared = self.ask("待询运价和待核对分别是什么意思？这两个环节分别有多少票？")
        self.assertEqual(compared["proof"]["rfq"]["breakdown"], dict(source=0, review=1))
        live = self.ask("哪些询价还处于待核对？", view=view)
        self.assertEqual(live["proof"]["rfq"]["filters"], dict(stage="review"))
        self.assertNotIn("definitions", live["proof"])

    def test_stage_overview_only_describes_the_real_desk_vocabulary(self):
        all_stages = [
            rule
            for key, rule in self.directory().items()
            if key.startswith("rfq.") and "?stage=" in rule["to"]
        ]
        self.assertEqual(len(all_stages), 17)
        for lang, question in (
            ("zh", "询价阶段"),
            ("zh", "询价中的状态有哪些？"),
            ("zh", "客户询价一共有几个阶段？"),
            ("en", "Can you walk me through the customer enquiry stages?"),
            ("en", "What are the RFQ statuses?"),
        ):
            with self.subTest(question=question):
                reply = self.ask(question, lang=lang)
                self.assertEqual(reply["proof"]["definitions"][0]["key"], "rfq.stages")
                self.assertNotIn("rfq", reply["proof"])
                for stage in all_stages:
                    self.assertIn(stage["title"][lang == "en"], reply["answer"])
        mail = self.send(self.letter)
        view = {**DESK, "selected": [dict(kind="inbox", id=mail["id"])]}
        for response in (
            self.ask("这些阶段各有几份？", reply),
            self.ask("今天空运出口询价各阶段有多少票？"),
            self.ask("How many RFQs in each stage?", lang="en"),
        ):
            with self.subTest(question=response["answer"]):
                self.assertEqual(len(response["proof"]["rows"]), 17)
                group = response["proof"]["rfq"]
                self.assertEqual(group["breakdown"]["review"], 1)
                self.assertEqual(group["total"], 1)
                self.assertNotIn("definitions", response["proof"])
        live = self.ask("这份询价目前是哪个阶段？", view=view)
        self.assertEqual(live["proof"]["rfq"]["stage"], "review")
        self.assertNotIn("definitions", live["proof"])
        self.http.assert_not_called()
