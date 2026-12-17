# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Product-level regression for goal coverage. Fake only the remote transport."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.test import override_settings

from ops.actions.guidance import Path
from ops.dialogue.models import WorkThread, WorkTurn
from ops.interfaces import capabilities
from ops.models import Audit, Enquiry, Membership, Quote
from ops.rfq.models import SupplierBid

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS, result
from .test_correspondence import IntakeCase
from .test_rfq import DeskTools, ahead

QUESTION = "比选有效运价如何在系统中操作？\n向供应商询价在系统中如何操作？"
RATES = "rfq.rates"
SUPPLIER = "rfq.supplier"


def goal(kind, *keys, part=1, text=""):
    return dict(parts=[part] if isinstance(part, int) else part, kind=kind, keys=keys, text=text)


def proposed(*goals):
    return result(json.dumps(dict(goals=goals, options=[])))


def review(*items, parts=None):
    response = {}
    for i, (ok, t) in enumerate(items, 1):
        response[f"g{i}_text"] = t
        for p in parts or [i]:
            response[f"g{i}_p{p}"] = ok
    return result(json.dumps(response))


class Questions:
    def setUp(self):
        super().setUp()
        self.grant = self.enable()["chat_scope"]

    def query(
        self,
        text,
        previous=None,
        *,
        selection=None,
        review=False,
        carry=True,
        status=200,
        key=None,
        lang="zh",
        share=False,
        subject="inbox",
        page=None,
    ):
        work = dict(
            agent=dict(version=2, review_steps=review, share_counts=share),
            fallback=True,
            carry=carry,
        )
        if previous:
            work["thread"] = previous["work"]["uid"]
        if selection is not None:
            work["view"] = dict(
                route="/rfqs"
                if subject == "inbox"
                else (
                    "/work/" if subject in ("air-bookings", "air-files", "ocean-bookings") else "/"
                )
                + subject,
                kind=subject,
                selected=[dict(kind=subject, id=m["id"]) for m in selection],
            )
        if page is not None:
            work["view"].update(page)
        return self.answer(
            dict(mode="bigmodel", question=text, lang=lang, chat_scope=self.grant, work=work),
            status=status,
            version=previous["work"]["version"] if previous else None,
            HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )

    def packets(self, index=-1):
        messages = self.http.call_args_list[index].kwargs["json"]["messages"]
        return messages[0]["content"], json.loads(messages[1]["content"])

    def context(self, index=-1):
        return json.loads(
            self.packets(index)[0].split("Verified system context\n", 1)[1].splitlines()[0]
        )


@override_settings(**SETTINGS)
class CapabilityDialogue(Questions, DeskTools, IntakeCase, AgentCase):
    def checked(self, mail):
        return self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )

    def test_procedure_and_ownership_are_independent_at_the_current_stage(self):
        text = "这里的待询运价，需要怎么继续处理？是谁需要负责处理？"
        item = self.checked(self.send(self.letter))
        others = [self.send(dict(self.letter, subject=subject)) for subject in ("new 1", "new 2")]
        current = self.desk(item)
        info = current["responsibility"]
        self.assertEqual(current["stage"], "source")
        self.assertEqual(info["capacity"], "dispatch")
        page = dict(visible=[dict(kind="inbox", id=m["id"]) for m in [*others, item]])
        for kind, key in [
            ("read", "get_work_responsibility"),
            ("inspect", "rfq.source"),
            ("inspect", "get_enquiry_status"),
        ]:
            with self.subTest(key=key):
                self.http.return_value = proposed(
                    goal("how", RATES, SUPPLIER), goal(kind, key, part=2)
                )
                reply = self.query(text, selection=[], page=page)
                self.assertNotIn("degraded", reply)
                self.assertEqual(reply["agent"]["pending"], 0, reply["agent"]["goals"])
                method, owner = reply["agent"]["goals"]
                follow = method["cards"][1]
                self.assertTrue(follow["related"])
                self.assertTrue(follow["selection_required"])
                self.assertEqual(follow["to"], "/rfqs?focus=suppliers")
                self.assertEqual([c["key"] for c in reply["agent"]["choices"]], [RATES])
                read = owner["reads"][0]
                self.assertIn(item["number"], read["text"])
                self.assertIn(info["name"], read["text"])
                self.assertIn("负责分派", read["text"])
                self.assertIn("分派期限", read["text"])
                self.assertEqual(read["to"], f"/rfqs/{item['id']}#suppliers")
                proof = reply["proof"]["ownership"]
                self.assertEqual(
                    (proof["stage"], proof["visible"], proof["count"]), ("source", 3, 1)
                )
                self.assertEqual(proof["holders"][0]["member"], info["member"])
                self.assertIn("get_work_responsibility", self.context()["tools"])
                self.assertNotIn(item["number"], str(self.packets()))
                self.assertNotIn(others[0]["number"], str(reply))
        self.assertEqual(self.desk(item)["responsibility"], info)
        self.assertIsNone(self.desk(item)["owner"])
        self.assertFalse(SupplierBid.objects.exists())

    def test_ownership_is_rechecked_for_selected_explicit_and_transferred_work(self):
        item = self.checked(self.send(self.letter))
        current = self.desk(item)
        info = current["responsibility"]
        self.http.return_value = proposed(goal("read", "get_work_responsibility"))
        self.command(current, "assign", dict(owner=info["member"], evidence="Taking over"))
        self.assertEqual(self.desk(item)["owner"], info["member"])
        reply = self.query("Who's looking after this?", selection=[item], lang="en")
        self.assertEqual(reply["agent"]["pending"], 0)
        self.assertIn("is the handler", reply["answer"])
        reply = self.query("现在由谁推进 " + item["number"] + "？", carry=False)
        self.assertEqual(reply["agent"]["pending"], 0)
        self.assertIn("负责经办", reply["answer"])
        denied = self.query("E98768299125 由谁接单？", selection=[item])
        self.assertEqual(denied["agent"]["pending"], 1)
        self.assertNotIn(item["number"], str(denied))
        disabled = self.query("这份谁处理？", selection=[item], carry=False)
        self.assertEqual(disabled["agent"]["pending"], 1)
        self.http.return_value = proposed(goal("how", RATES, SUPPLIER))
        reply = self.query("这份询价怎么处理？", selection=[item])
        follow = reply["agent"]["goals"][0]["cards"][1]
        self.assertTrue(follow["related"])
        self.assertEqual(follow["to"], f"/rfqs/{item['id']}#suppliers")
        self.assertNotIn("document", follow)

    def test_ownership_never_widens_an_empty_page_or_a_conflicting_stage(self):
        item = self.checked(self.send(self.letter))
        other = self.send(dict(self.letter, subject="Check the sender"))
        self.http.return_value = proposed(goal("read", "get_work_responsibility"))
        text = "这里待询运价的询价由谁负责？"
        empty = self.query(text, selection=[], page=dict(visible=[]))
        proof = empty["proof"]["ownership"]
        self.assertEqual((proof["visible"], proof["count"], proof["holders"]), (0, 0, []))
        self.assertNotIn(item["number"], empty["answer"])
        subset = self.query(
            text, selection=[], page=dict(visible=[dict(kind="inbox", id=other["id"])])
        )
        self.assertEqual(subset["proof"]["ownership"]["count"], 0)
        self.assertNotIn(item["number"], subset["answer"])
        mismatch = self.query(text, selection=[other])
        self.assertEqual(mismatch["agent"]["pending"], 1)
        self.assertNotIn(item["number"], mismatch["answer"])

    def test_ownership_review_does_not_disclose_observed_data_and_rechecks_handover(self):
        item = self.checked(self.send(self.letter))
        before = self.desk(item)

        def change(*args, **kwargs):
            if self.http.call_count == 1:
                return proposed(goal("read", "get_work_responsibility"))
            self.command(
                before,
                "assign",
                dict(owner=before["responsibility"]["member"], evidence="Concurrent claim"),
            )
            return review((True, ""))

        self.http.side_effect = change
        self.query("由谁经办？", selection=[item], review=True, status=409)
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn(item["number"], str(self.packets()))
        self.assertIn("get_work_responsibility", str(self.packets()))
        self.assertFalse(WorkTurn.objects.exists())

    def test_two_requested_paths_follow_original_order_and_keep_model_prose(self):
        for reverse in (False, True):
            parts = QUESTION.splitlines()[:: -1 if reverse else 1]
            text = "\n".join(parts)
            keys = [RATES, SUPPLIER][:: -1 if reverse else 1]
            self.http.return_value = proposed(
                *(
                    goal("how", k, part=i, text=f"说明 {i}，请核对前置条件。")
                    for i, k in enumerate(keys, 1)
                )
            )
            with patch(
                "ops.intelligence.agent.intent.identify",
                side_effect=AssertionError("early classification"),
            ):
                reply = self.query(text)
            self.assertEqual(self.packets()[1]["question"], text)
            self.assertEqual(self.packets()[1]["parts"], {"1": parts[0], "2": parts[1]})
            context = self.context()
            self.assertTrue(set(keys) <= context["paths"].keys())
            self.assertIn("payments.apply", context["terms"])
            self.assertIn("charges", context["actions"])
            self.assertIn("air-bookings", context["actions"])
            self.assertIn("get_my_tasks", context["tools"])
            self.assertEqual(reply["agent"]["pending"], 0)
            self.assertEqual(reply["level"], 0)
            self.assertNotIn("degraded", reply)
            self.assertNotIn("interaction", reply)
            self.assertEqual([c["key"] for c in reply["agent"]["choices"]], keys)
            for i, row in enumerate(reply["agent"]["goals"]):
                self.assertEqual(row["subject"], parts[i])
                self.assertEqual(row["cards"][0]["key"], keys[i])
                if keys[i] == SUPPLIER:
                    self.assertEqual(row["text"], context["editable_documents"][SUPPLIER])
                    self.assertIn("不外发也不登记", row["text"])
                    self.assertNotIn(f"说明 {i + 1}", reply["answer"])
                else:
                    self.assertIn(f"说明 {i + 1}", reply["answer"])
            for word in (
                "对客报价",
                "创建报价",
                "可用运价",
                "采购询价与比选",
                "供应商询价草稿",
                "复制草稿",
                "外部渠道",
                "登记供应商询价",
                "不会发信",
            ):
                self.assertIn(word, reply["answer"])
            self.assertNotIn("rfq.process", str(reply))
            self.assertNotIn("tool_results", str(reply["model_calls"]))
        self.assertEqual(self.http.call_count, 2)
        self.assertFalse(
            Enquiry.objects.exists() or Quote.objects.exists() or SupplierBid.objects.exists()
        )

    def test_added_follow_on_does_not_take_another_goals_number(self):
        self.http.return_value = proposed(
            goal("how", SUPPLIER, "rfq.reply", text="收到回复后再按凭据记录。"),
            goal("how", RATES, part=2),
        )
        reply = self.query("我得另找一家拿数；有签过的价又怎么办？")
        first, second = reply["agent"]["goals"]
        self.assertEqual([c["key"] for c in first["cards"]], [SUPPLIER, "rfq.reply"])
        self.assertTrue(first["cards"][1]["related"])
        self.assertNotIn("record", first["cards"][1])
        self.assertEqual(second["cards"][0]["key"], RATES)
        self.assertEqual([c["key"] for c in reply["agent"]["choices"]], [SUPPLIER, RATES])
        self.http.return_value = proposed(goal("how", RATES))
        self.query("后一种具体看哪？", reply)
        self.assertEqual(self.context()["previous_choices"], [SUPPLIER, RATES])
        self.assertTrue(
            all(c.kwargs["json"]["reasoning_effort"] == "low" for c in self.http.call_args_list)
        )

    def test_bad_review_distinguishes_question_passages_from_evidence_ids(self):
        text = "先说操作方法。入口在哪？不要执行。"
        plan = proposed(dict(goal("how", RATES, part=2), limits=[1, 3]))
        for invalid, reason in [
            (review((True, "依据之一"), (True, "另一个目标")), "goal_coverage"),
            (review(), "goal_coverage"),
            (review((True, "核实"), parts=[1, 2, 3, 4]), "passage_coverage"),
            (review((True, "核实"), parts=[1, 2]), "passage_coverage"),
            (
                result(json.dumps(dict(g1_p1=1, g1_p2=True, g1_p3=True, g1_text="核实"))),
                "passage_coverage",
            ),
        ]:
            self.http.side_effect = [plan, invalid]
            reply = self.query(text, review=True)
            self.assertTrue(reply["review_failed"])
            self.assertEqual(len(reply["model_calls"]), 2)
            final = reply["model_calls"][-1]
            self.assertEqual((final["diagnostic"], final["stage"]), (reason, "validation"))
            self.assertIn("可用运价", reply["answer"])
            self.assertNotIn("另一个目标", reply["answer"])
            schema = json.loads(self.packets()[0].splitlines()[-1])
            self.assertCountEqual(schema["required"], ["g1_p1", "g1_p2", "g1_p3", "g1_text"])
            self.assertEqual(set(self.packets()[1]["observations"]), {"g1"})
            self.assertEqual(self.http.call_args.kwargs["json"]["reasoning_effort"], "low")
        self.assertFalse(Quote.objects.exists())

    def test_partial_answers_are_not_silently_counted_as_coverage(self):
        for bad, reason in [
            (None, "uncovered"),
            (goal("how", "rfq.process", part=2, text="概念不能代替步骤"), "method"),
            (goal("how", "do.rfqs.send_external", part=2, text="伪造的按钮"), "unsupported"),
            (goal("how", SUPPLIER, part=2, text="已经替你发信"), "unsafe"),
            (goal("how", SUPPLIER, part=2, text="https://invalid.example/"), "unsafe"),
            (goal("how", SUPPLIER, part=2, text="点击「一键发送邮件」"), "unsafe"),
            (goal("how", RATES, part=2, text="用同一步搪塞另一项目标。"), "conflict"),
            (goal("anything", SUPPLIER, part=2, text="格式错误的目标"), "format"),
        ]:
            goals = [goal("how", RATES, text="先看运价有效期。")]
            if bad:
                goals.append(bad)
            self.http.return_value = proposed(*goals)
            reply = self.query(QUESTION)
            self.assertEqual(reply["agent"]["pending"], 1)
            good, waiting = reply["agent"]["goals"]
            self.assertEqual(good["cards"][0]["route"][-1], "可用运价")
            self.assertEqual(waiting["reason"], reason)
            self.assertEqual(waiting["subject"], QUESTION.splitlines()[1])
            self.assertIn("先看运价有效期。", reply["answer"])
            if bad:
                self.assertNotIn(bad["text"], str(reply))
        self.http.return_value = proposed(goal("define", "rfq.process", part=[1, 2]))
        reply = self.query(QUESTION)
        self.assertEqual(reply["agent"]["pending"], 1)
        self.assertEqual(reply["agent"]["goals"][0]["reason"], "conflict")
        self.assertFalse(SupplierBid.objects.exists())

    def test_merged_passages_cannot_share_a_single_overview(self):
        examples = [
            "如果手里没有价，我想找承运人要个数；已有合同价又该去哪里挑？",
            "我需要请船东回价。\n也需要找到已有的协议价格。",
            "Get rates from the carrier; where are the contracted rates?",
        ]
        for text in examples:
            for kind, key in [("define", "rfq.process"), ("how", SUPPLIER), ("open", RATES)]:
                with self.subTest(text=text, kind=kind):
                    self.http.return_value = proposed(goal(kind, key, part=[1, 2], text="单个来源"))
                    answer = self.query(text)
                    self.assertEqual(answer["agent"]["pending"], 1)
                    self.assertEqual(answer["agent"]["goals"][0]["reason"], "conflict")
                    self.assertNotIn("单个来源", answer["answer"])
                    self.assertEqual(answer["agent"]["choices"], [])
                    self.assertNotIn("interaction", answer)
            self.http.return_value = proposed(goal("how", RATES, part=2), goal("how", SUPPLIER))
            good = self.query(text)
            self.assertEqual(good["agent"]["pending"], 0)
            self.assertEqual([row["key"] for row in good["agent"]["choices"]], [SUPPLIER, RATES])
        self.assertFalse(Quote.objects.exists() or SupplierBid.objects.exists())

    def test_view_field_resolution_never_submits_the_original_filter_values(self):
        query = "查询空运出口单票，含包装的重量超过 327.85 kg，客户为“澜湾 X982”，按目的地分组"
        self.http.return_value = result('{"field":"weight"}')
        with patch("ops.explore.service.Query.run") as execute:
            answer = self.query(query, review=True)
            execute.assert_not_called()
        self.assertEqual(self.http.call_count, 1)
        instructions, payload = self.packets()
        self.assertEqual(set(payload), {"phrase", "fields"})
        self.assertEqual(payload["phrase"], "含包装的重量")
        self.assertEqual(payload["fields"]["weight"]["unit"], "kg")
        for value in ["327.85", "澜湾", "X982", "目的地分组"]:
            self.assertNotIn(value, str((instructions, payload)))
        self.assertEqual(answer["model_calls"][0]["scope"], "fields")
        self.assertNotIn("interaction", answer)
        corrected = query.replace("含包装的重量", "毛重")
        self.assertEqual(answer["suggestion"]["question"], corrected)
        after = self.query(corrected, answer)
        self.assertEqual(after["mode"], "local")
        self.assertEqual(after["interaction"]["view"]["group"], ["destination"])
        self.assertEqual(
            after["interaction"]["view"]["definition"]["where"]["all"][0]["value"], "327.85"
        )
        self.assertEqual(self.http.call_count, 1)

    def test_follow_up_rechecks_desk_instead_of_copying_a_snapshot(self):
        mail = self.send(self.letter)
        self.http.return_value = proposed(goal("define", "rfq.source"))
        intro = self.query("待询运价是什么意思？")
        self.assertEqual([c["key"] for c in intro["agent"]["choices"]], [RATES, SUPPLIER])
        self.http.return_value = proposed(goal("inspect", SUPPLIER))
        blocked = self.query("后者呢？", intro, selection=[mail])
        self.assertEqual(self.context()["previous_choices"], [RATES, SUPPLIER])
        row = blocked["agent"]["goals"][0]
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["cards"][0]["issue"], self.desk(mail)["entry_blocks"]["supplier"][0])
        self.checked(mail)
        self.http.return_value = proposed(goal("prepare", SUPPLIER))
        draft = self.query("帮我先写个草稿，别发也别登记。", blocked, selection=[mail])
        d = draft["agent"]["goals"][0]["cards"][0]
        self.assertEqual(d["changed"], "version")
        self.assertEqual(d["document"], self.desk(mail)["supplier_draft"]["zh"])
        self.assertEqual(d["to"], f"/rfqs/{mail['id']}#suppliers")
        other = self.send({**self.letter, "subject": "Different requirement"})
        again = self.query("这条呢？", draft, selection=[other])
        row = again["agent"]["goals"][0]
        self.assertEqual(row["cards"][0]["changed"], "record")
        self.assertEqual(row["status"], "blocked")
        self.assertNotIn("document", row["cards"][0])
        reset = self.query("还有这个", again, selection=[other], carry=False)
        self.assertEqual(self.context()["previous_choices"], [])
        self.assertEqual(reset["agent"]["goals"][0]["reason"], "selection")
        self.assertFalse(SupplierBid.objects.exists() or Quote.objects.exists())
        self.assertEqual(WorkThread.objects.count(), 1)

    def test_explicit_review_releases_only_product_metadata_and_preserves_each_receipt(self):
        mail = self.send(self.letter)
        self.checked(mail)
        self.http.side_effect = [
            proposed(goal("prepare", SUPPLIER, text="草拟后由经办人核对。")),
            review((True, "核实服务范围后另行联系。")),
        ]
        key = uuid4()
        question = "只写一封给供应商的询价信"
        reply = self.query(question, selection=[mail], review=True, key=key)
        self.assertEqual(reply, self.query(question, selection=[mail], review=True, key=key))
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual([c["scope"] for c in reply["model_calls"]], ["context", "tool_results"])
        self.assertEqual([c["status"] for c in reply["model_calls"]], ["returned", "returned"])
        # Review can confirm support, but never author the state of a draft.
        checked = reply["agent"]["goals"][0]
        self.assertTrue(checked["reviewed"])
        self.assertEqual(checked["text"], "")
        self.assertNotIn("核实服务范围后另行联系。", reply["answer"])
        self.assertNotIn("草拟后由经办人核对。", reply["answer"])
        self.assertIn("登记只记录已发生的联系，不会发信", reply["answer"])
        self.assertIn("CNPVG", reply["answer"])
        self.assertNotIn("CNPVG", str(self.packets()))
        self.assertEqual(set(self.packets()[1]), {"question", "parts", "observations"})
        self.assertEqual(self.packets()[1]["observations"]["g1"]["cards"][0]["state"], "available")
        for private in (
            "Lumen",
            mail["number"],
            self.letter["body"],
            "展示样品",
            "草拟后由经办人核对。",
            "DEFRA",
            "kira",
        ):
            for idx in (0, 1):
                self.assertNotIn(private, str(self.packets(idx)))
        for a in Audit.objects.filter(action__in=["model_request", "model_result"]):
            self.assertNotIn(question, str(a.changes))
            self.assertNotIn("DEFRA", str(a.changes))
        self.assertEqual(WorkTurn.objects.filter(kind="answer").count(), 1)
        self.assertFalse(SupplierBid.objects.exists())

    def test_review_partial_failure_timeout_and_semantic_mismatch_preserve_other_items(self):
        reply = proposed(goal("how", RATES, text="先确认适用条件。"), goal("how", SUPPLIER, part=2))
        self.http.side_effect = [
            reply,
            review((True, "复核有效期。"), (False, "不支持该效果。")),
        ]
        answer = self.query(QUESTION, review=True)
        self.assertEqual(answer["agent"]["pending"], 1)
        self.assertIn("复核有效期。", answer["answer"])
        self.assertEqual(answer["agent"]["goals"][1]["reason"], "conflict")
        self.assertEqual(answer["agent"]["goals"][1]["unverified_parts"], [2])
        self.http.reset_mock()
        self.http.side_effect = [reply, httpx.ReadTimeout("private")]
        fallback = self.query(QUESTION, review=True)
        self.assertTrue(fallback["review_failed"])
        self.assertIn("先确认适用条件。", fallback["answer"])
        self.assertEqual([c["status"] for c in fallback["model_calls"]], ["returned", "failed"])
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn("private", str(fallback))

    def test_review_of_one_goal_cannot_release_a_dependent_document_or_silence_its_sibling(self):
        mail = self.send(self.letter)
        self.checked(mail)
        plan = proposed(
            goal("inspect", RATES),
            dict(goal("prepare", SUPPLIER, part=2), after=[1]),
            goal("read", "get_business_calendar", part=3),
        )
        self.http.side_effect = [plan, review((False, "待查"), (True, "请审阅"), (True, ""))]
        reply = self.query("先核对可用条件。再替我拟信。今天几号？", selection=[mail], review=True)
        first, second, third = reply["agent"]["goals"]
        self.assertEqual(first["unverified_parts"], [1])
        self.assertEqual(second["reason"], "dependency")
        self.assertNotIn("document", second["cards"][0])
        self.assertNotIn("请审阅", reply["answer"])
        self.assertEqual(third["status"], "grounded")
        self.assertEqual(third["reads"][0]["tool"], "get_business_calendar")
        self.assertEqual(reply["agent"]["pending"], 2)
        self.assertFalse(SupplierBid.objects.exists())

    def test_new_module_uses_the_same_model_contract_without_new_phrases(self):
        probe = Path(
            "new.sla",
            "时限依据核查|Check SLA sources",
            "/tasks",
            ("任务|Tasks", "到期日|Due date"),
            "记录已关联|Linked record",
            "只读|Read only",
            "tasks.create",
        )
        module = SimpleNamespace(PATHS=(probe,), SUGGESTIONS={})
        self.http.return_value = proposed(goal("how", probe.key, text="核对来源。"))
        text = "Where would a teammate see that cutoff?"
        before = self.query(text, lang="en")
        self.assertEqual(before["agent"]["pending"], 1)
        prompt = self.packets()[0].split("Verified system context")[0]
        with patch.object(capabilities, "MODULES", (*capabilities.MODULES, module)):
            current = self.query(text, lang="en")
        self.assertEqual(self.packets()[0].split("Verified system context")[0], prompt)
        self.assertEqual(current["agent"]["pending"], 0)
        self.assertEqual(current["agent"]["goals"][0]["cards"][0]["route"], ["Tasks", "Due date"])
        self.assertIn(probe.key, self.context()["paths"])
        self.assertNotIn("new.sla", prompt)

    def test_mixed_live_goals_preserve_identity_clock_tasks_and_references(self):
        task = self.task("T0911002")
        self.http.return_value = proposed(
            goal("read", "get_me"),
            goal("read", "get_business_calendar", part=2),
            goal("read", "get_my_tasks", part=3),
        )
        answer = self.query("我是谁？今天几月几日？今天有哪些任务需要我跟踪处理？")
        self.assertEqual(answer["agent"]["pending"], 0)
        self.assertEqual(answer["proof"]["agenda"]["total"], 1)
        self.assertEqual(len(answer["proof"]["additional"]), 2)
        self.assertEqual(answer["proof"]["additional"][1]["calendar"]["start"], str(self.day))
        for word in [task.title, self.owner.username, "2026年12月15日"]:
            self.assertIn(word, answer["answer"])
            self.assertNotIn(word, str(self.packets()))
        self.assertTrue(
            WorkTurn.objects.get().references.filter(target=task.pk, kind="tasks").exists()
        )
        self.http.assert_called_once()

    def test_missing_presentation_is_not_permission_to_invent_a_tool_or_drop_a_question(self):
        self.http.return_value = result(
            json.dumps(dict(goals=[dict(kind="read", keys=["get_me"], parts=[1])]))
        )
        reply = self.query("我是谁？哪天到期？")
        self.assertEqual(reply["mode"], "bigmodel")
        self.assertEqual(reply["model_call"]["status"], "returned")
        self.assertFalse(self.http.call_args.kwargs["json"]["do_sample"])
        identity, gap = reply["agent"]["goals"]
        self.assertEqual(identity["reads"][0]["tool"], "get_me")
        self.assertIn(self.owner.username, identity["reads"][0]["text"])
        self.assertEqual(gap["reason"], "uncovered")
        self.assertEqual(gap["subject"], "哪天到期？")
        self.assertNotIn("interaction", reply)
        self.http.return_value = result(json.dumps(dict(goals=[dict(kind="read", parts=[1])])))
        invalid = self.query("我是谁？")
        self.assertEqual(invalid["mode"], "local")
        self.assertEqual(invalid["model_call"]["diagnostic"], "goal_shape")

    def test_invalid_plans_explain_failure_without_losing_independent_local_facts(self):
        task = self.task("T0911025")
        question = "我是谁？今天几月几日？今天有哪些任务需要我跟踪处理？"
        marker = "NEVER-LOG-RAW"
        for error, response in [
            ("provider_message", result(None)),
            ("json_content", result('{"goals":[],"goals":[],"options":[]}')),
            ("json_content", result("{" + marker)),
            ("plan_shape", result(json.dumps(dict(goals=[], other=marker)))),
            ("goal_shape", proposed(goal("invalid", marker))),
            ("goal_references", proposed(goal("read", "get_my_tasks", part=8))),
            (
                "menu_options",
                result(json.dumps(dict(goals=[goal("read", "get_me")], options=[marker]))),
            ),
        ]:
            with self.subTest(error=error):
                self.http.reset_mock()
                self.http.return_value = response
                reply = self.query(question, review=True)
                self.http.assert_called_once()
                self.assertEqual(reply["mode"], "local")
                self.assertTrue(reply["degraded"])
                self.assertNotIn("interaction", reply)
                self.assertEqual(reply["model_call"]["status"], "failed")
                self.assertEqual(reply["model_call"]["diagnostic"], error)
                self.assertEqual(reply["agent"]["pending"], 3)
                items = reply["agent"]["goals"]
                self.assertEqual(
                    [r["tool"] for g in items for r in g["reads"]],
                    ["get_me", "get_business_calendar", "get_my_tasks"],
                )
                for item, expected in zip(
                    items, (self.owner.username, "2026年12月15日", task.title), strict=True
                ):
                    self.assertIn(expected, item["reads"][0]["text"])
                self.assertEqual(reply["proof"]["agenda"]["total"], 1)
                self.assertNotIn(marker, str(reply))
        self.assertFalse(SupplierBid.objects.exists() or Quote.objects.exists())
        self.assertNotIn(marker, str(list(Audit.objects.values_list("changes", flat=True))))
        self.assertNotIn(marker, str(list(WorkTurn.objects.values_list("reply", flat=True))))

    def test_degraded_calendar_preserves_the_requested_work_window_and_exclusions(self):
        today = self.task("T0911038")
        tomorrow = self.task("T0911039", day=1)
        self.http.side_effect = httpx.ReadTimeout("No provider")
        reply = self.query("今天星期几？明天我的待办有哪些？")
        self.assertTrue(reply["degraded"])
        date, agenda = reply["agent"]["goals"]
        self.assertIn("2026年12月15日", date["reads"][0]["text"])
        self.assertIn(tomorrow.title, agenda["reads"][0]["text"])
        self.assertNotIn(today.title, reply["answer"])
        self.assertEqual(reply["proof"]["agenda"]["total"], 1)
        # A separate qualifier is not a basic question. It must still bind
        # the full work read rather than turning this into an unfiltered list.
        limited = self.query("我是谁？明天我的待办有哪些？不要显示客户的任务。")
        self.assertIn(self.owner.username, limited["answer"])
        self.assertNotIn(today.title, limited["answer"])
        self.assertNotIn(tomorrow.title, limited["answer"])
        self.assertNotIn("interaction", limited)
        self.assertNotIn("agenda", limited.get("proof", {}))
        self.assertEqual(self.http.call_count, 2)

    def test_denied_module_and_revocation_do_not_leak_prior_access(self):
        self.http.return_value = proposed(goal("how", SUPPLIER))
        old = self.query("我想跟船东要一个价")
        self.assertIn("rfqs", self.context()["actions"])
        Membership.objects.filter(pk=self.me.pk).update(role="finance", version=self.me.version + 1)
        self.grant = next(
            ws["chat_scope"]
            for ws in self.call("get", "session")["workspaces"]
            if ws["id"] == self.workspace.pk
        )
        self.query("第二个呢", old, status=404)
        fresh = self.query("请教一下拿价")
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn("rfqs", self.context()["actions"])
        self.assertNotIn(SUPPLIER, self.context()["paths"])
        self.assertEqual(fresh["agent"]["pending"], 1)
        self.assertNotIn("/rfqs", str(fresh))

    def test_selected_record_changed_during_review_discards_the_whole_observation(self):
        mail = self.send(self.letter)
        self.checked(mail)

        def change(*args, **kwargs):
            if self.http.call_count == 1:
                return proposed(goal("inspect", SUPPLIER))
            Enquiry.objects.filter(pk=mail["id"]).update(version=100)
            return review((True, "核查来件。"))

        self.http.side_effect = change
        self.query("这个入口当前可以用吗", selection=[mail], review=True, status=409)
        self.assertEqual(self.http.call_count, 2)
        self.assertFalse(WorkTurn.objects.exists())
        self.assertEqual(
            Audit.objects.filter(action="model_result").last().changes["status"], "stale"
        )
        self.assertFalse(SupplierBid.objects.exists())

    def test_failed_proposal_never_retries_and_marks_even_a_local_match_as_incomplete(self):
        for unavailable in (
            httpx.ReadTimeout("local only"),
            result("[]"),
            proposed(goal("how", SUPPLIER, part=3)),
        ):
            self.http.reset_mock()
            if isinstance(unavailable, Exception):
                self.http.side_effect = unavailable
            else:
                self.http.side_effect = None
                self.http.return_value = unavailable
            reply = self.query(QUESTION, review=True)
            self.assertEqual(reply["mode"], "local")
            self.assertTrue(reply["degraded"])
            self.assertEqual(reply["agent"]["pending"], 2)
            self.assertEqual(reply["model_call"]["status"], "failed")
            self.http.assert_called_once()
            self.assertFalse(SupplierBid.objects.exists())

    def test_explicit_reference_cannot_silently_fall_back_to_selected_enquiry(self):
        selected = self.send(self.letter)
        self.checked(selected)
        actual = self.send({**self.letter, "subject": "Another booking"})
        self.http.return_value = proposed(goal("prepare", SUPPLIER))
        answer = self.query(f"帮我准备 {actual['number']} 的草稿", selection=[selected])
        row = answer["agent"]["goals"][0]
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["cards"][0]["changed"], "explicit")
        self.assertEqual(row["cards"][0]["record"], actual["number"])
        self.assertNotIn("document", row["cards"][0])
        self.assertTrue(
            WorkTurn.objects.get().references.filter(kind="inbox", target=actual["id"]).exists()
        )
        for target in ("E99999999999", actual["number"] + " 和 " + selected["number"]):
            row = self.query(f"{target} 帮我准备草稿", selection=[selected])["agent"]["goals"][0]
            self.assertNotIn("document", row["cards"][0])
            self.assertEqual(row["reason"], "selection")
        self.assertFalse(SupplierBid.objects.exists() or Quote.objects.exists())

    def test_dependent_goal_pauses_without_losing_an_independent_live_read(self):
        self.http.return_value = proposed(
            goal("inspect", SUPPLIER),
            dict(goal("prepare", SUPPLIER, part=2), after=[1], limits=[3]),
            goal("read", "get_me", part=4),
        )
        answer = self.query("请确认条件。满足才起草。别发。顺便告诉我登录人是谁？")
        rows = answer["agent"]["goals"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["reason"], "selection")
        self.assertEqual(rows[1]["reason"], "dependency")
        self.assertIn("别发", rows[1]["subject"])
        self.assertEqual(rows[2]["status"], "grounded")
        self.assertIn(self.owner.username, answer["answer"])
        self.assertNotIn("interaction", answer)
        self.assertNotIn("document", rows[1])
        self.assertFalse(SupplierBid.objects.exists() or Quote.objects.exists())

    def priced_bid(self, mail, supplier, cost, days, currency, handling="0.00"):
        current = self.command(
            self.desk(mail),
            "source",
            dict(
                supplier=supplier,
                service="Airport",
                due_at=ahead(120),
                channel="email",
                evidence="Private mail",
            ),
        )["bid"]
        self.command(
            self.desk(mail),
            "bid",
            dict(
                bid=current,
                status="priced",
                evidence="Private reply",
                terms=dict(
                    currency=currency,
                    carrier="Airline",
                    rate_basis="job",
                    buy=cost,
                    extras=[dict(item="Handling", basis="job", buy=handling)]
                    if handling != "0.00"
                    else [],
                    valid_until=str(self.day + timedelta(days=12)),
                    transit_days=days,
                ),
            ),
        )

    def test_due_date_and_cost_use_distinct_eligibility_and_include_handling(self):
        mail = self.send(self.letter)
        due = str(self.day + timedelta(days=5))
        mail["fields"].update(ready_on=str(self.day + timedelta(days=1)), deliver_by=due)
        self.checked(mail)
        for name, cost, days, handling in [
            ("Slow", "1", 5, "30"),
            ("Regular", "550", 4, "12.50"),
            ("Early", "600", 2, "27.60"),
        ]:
            self.priced_bid(mail, name, cost, days, "USD", handling)
        self.http.side_effect = [
            proposed(goal("read", "compare_bids")),
            review((True, "核对预计时效。")),
        ]
        data = self.query("谁能按期，快的多花多少？", selection=[mail], review=True)
        disclosure = self.packets()[1]["observations"]["g1"]["verified_locally"][0]
        self.assertEqual(disclosure["delivery"], "some_projected_late")
        self.assertIn("surcharges", str(disclosure["visible_to_user"]))
        self.assertNotIn("Slow", str(self.packets()))
        self.assertEqual(data["agent"]["pending"], 0)
        self.assertIn("要求交付日 " + due, data["answer"])
        self.assertIn("已登记的采购附加费", data["answer"])
        self.assertIn("USD 65.10", data["answer"])
        self.assertNotIn("USD 50.00", data["answer"])
        rows = {x["label"].split(" · ")[0]: x for x in data["proof"]["rows"]}
        self.assertIn("达不到要求日期", rows["Slow"]["note"])
        self.assertNotIn("预计满足交期", rows["Slow"]["note"])
        for name, amount in (("Regular", "USD 562.50"), ("Early", "USD 627.60")):
            self.assertIn("预计满足交期", rows[name]["note"])
            self.assertEqual(rows[name]["value"], amount)
        self.assertNotIn(due, str(self.packets()))
        self.assertFalse(Quote.objects.exists())

    def test_comparison_review_shares_only_outcome_category_and_preserves_exact_local_totals(self):
        mail = self.send(self.letter)
        self.checked(mail)
        question = "这两家谁到得快？比便宜那家贵多少？仅比较，别动报价。"
        plan = proposed(dict(goal("read", "compare_bids", part=[1, 2]), limits=[3]))
        self.priced_bid(mail, "Regular", "562.50", 4, "USD")
        self.priced_bid(mail, "Alternate", "20", 3, "EUR")
        self.http.return_value = plan
        incomplete = self.query(question, selection=[mail], review=True)
        self.assertEqual(incomplete["agent"]["pending"], 1)
        self.assertEqual(incomplete["agent"]["goals"][0]["reason"], "comparison")
        self.assertEqual(len(incomplete["model_calls"]), 1)
        self.assertIn("暂按今天起算", incomplete["answer"])
        self.assertIn("未填交付期限", incomplete["answer"])
        self.assertIn("没有同服务、同币种的可比回价", incomplete["answer"])
        self.assertIn("无法确认差额", incomplete["answer"])
        self.assertNotRegex(incomplete["answer"], r"(?:USD|EUR)\s*\d|\d+\.\d{2}|成本最低|相比之下")
        self.assertNotIn("interaction", incomplete)
        self.assertFalse(Quote.objects.exists())
        ungrouped = incomplete["proof"]["rows"]
        self.assertEqual(len(ungrouped), 2)
        self.assertEqual(len({r["to"] for r in ungrouped}), 2)
        by_supplier = {r["label"].split(" · ")[0]: r for r in ungrouped}
        for supplier, total, transit in (
            ("Regular", "USD 562.50", 4),
            ("Alternate", "EUR 20.00", 3),
        ):
            entry = by_supplier[supplier]
            self.assertEqual(entry["value"], total)
            self.assertIn("预计到达 " + str(self.day + timedelta(days=transit)), entry["note"])
            self.assertNotRegex(entry["note"], r"预计满足交期|542\.50|同组最")
        self.priced_bid(mail, "Express", "627.60", 2, "USD")
        self.http.side_effect = [
            plan,
            review((True, "时间和成本需要取舍，请按交期决定。"), parts=[1, 2, 3]),
        ]
        answer = self.query(question, selection=[mail], review=True)
        self.assertEqual(answer["agent"]["pending"], 0)
        self.assertEqual(
            self.packets()[1]["observations"]["g1"]["comparisons"], ["cost_speed_tradeoff"]
        )
        self.assertEqual(
            self.packets()[1]["observations"]["g1"]["verified_locally"][0]["delivery"],
            "deadline_not_specified",
        )
        for word in (
            "562.50",
            "627.60",
            "65.10",
            "Express",
            "Regular",
            mail["number"],
            "Private mail",
            "Private reply",
        ):
            self.assertNotIn(word, str(self.packets()))
        for word in ("Express", "Regular", "早 2 天", "USD 65.10", "时间和成本需要取舍"):
            self.assertIn(word, answer["answer"])
        self.assertFalse(Quote.objects.exists())
        self.assertNotIn("interaction", answer)
        self.assertEqual(len(answer["proof"]["rows"]), 3)
        self.assertEqual(SupplierBid.objects.count(), 3)

    def test_declared_draft_is_distinct_from_logging_a_contact_or_refusing_without_evidence(self):
        mail = self.send(self.letter)
        self.checked(mail)
        self.http.return_value = proposed(goal("how", RATES), goal("how", SUPPLIER, part=2))
        start = self.query(QUESTION, selection=[mail])
        self.assertIn("可编辑", self.context()["editable_documents"][SUPPLIER])
        self.assertNotIn("rfq.reply", self.context()["editable_documents"])
        self.assertNotIn("Lumen", str(self.context()))
        text = "刚刚提到的后一种，先拟信，等我看过再说。"
        self.http.return_value = proposed(goal("clarify", text="这里不能拟信。是要我直接登记吗？"))
        wrong = self.query(text, start, selection=[mail])
        self.assertEqual(wrong["agent"]["pending"], 1)
        self.assertNotIn("这里不能拟信", wrong["answer"])
        self.assertEqual([p["key"] for p in wrong["agent"]["choices"]], [RATES, SUPPLIER])
        self.http.return_value = proposed(goal("prepare", SUPPLIER))
        live = self.query(text, wrong, selection=[mail])
        self.assertEqual(self.context()["previous_choices"], [RATES, SUPPLIER])
        card = live["agent"]["goals"][0]["cards"][0]
        self.assertIn("CNPVG", card["document"])
        self.assertNotIn("Lumen", card["document"])
        self.assertFalse(SupplierBid.objects.exists())
        self.assertNotIn("interaction", live)

    def test_bound_read_is_identical_for_an_inspection_or_data_request(self):
        mail = self.send(self.letter)
        due = str(self.day + timedelta(days=5))
        mail["fields"].update(ready_on=str(self.day + timedelta(days=1)), deliver_by=due)
        self.checked(mail)
        self.priced_bid(mail, "Regular", "562.50", 4, "USD")
        self.priced_bid(mail, "Express", "627.60", 2, "USD")
        text = "哪边到得早点？多花多少？先别动。"
        for kind, key in [
            ("inspect", "compare_bids"),
            ("inspect", "rfq.compare"),
            ("read", "rfq.compare"),
        ]:
            self.http.side_effect = [
                proposed(goal(kind, key, part=[1, 2, 3], text="预计早九天，差额未经核算。")),
                review((True, "根据时间与总成本的差异决定。"), parts=[1, 2, 3]),
            ]
            data = self.query(text, selection=[mail], review=True)
            self.assertEqual(self.context(-2)["observations"]["rfq.compare"], "compare_bids")
            disclosure = self.packets()[1]["observations"]["g1"]["verified_locally"][0]
            self.assertEqual(disclosure["delivery"], "all_projected_on_time")
            for private in (due, "Regular", "Express", "562.50", "627.60", "65.10", mail["number"]):
                self.assertNotIn(private, str(self.packets()))
            self.assertEqual(data["agent"]["pending"], 0, data["answer"])
            self.assertEqual(len(data["model_calls"]), 2)
            self.assertIn("USD 65.10", data["answer"])
            self.assertIn("早 2 天", data["answer"])
            self.assertNotIn("早九天", data["answer"])
            self.assertEqual(data["agent"]["goals"][0]["reads"][0]["tool"], "compare_bids")
            self.assertFalse(Quote.objects.exists())
        self.http.side_effect = None
        self.http.return_value = proposed(goal("how", "rfq.compare"))
        guide = self.query("我想了解比选入口", selection=[mail])
        self.assertEqual(guide["agent"]["goals"][0]["reads"], [])
        self.assertNotIn("USD 65.10", guide["answer"])
        self.assertNotIn("interaction", guide)

    def test_action_draft_requires_agreement_with_view_api_and_does_not_execute(self):
        mail = self.send(self.letter)
        command = "do.rfqs.assign"
        suggestion = proposed(goal("prepare", command))
        self.http.return_value = suggestion
        denied = self.query("介绍一下怎么分派就好", selection=[mail])
        self.assertNotIn("interaction", denied)
        self.assertEqual(denied["agent"]["pending"], 1)
        self.http.return_value = proposed(goal("prepare", "do.quotes.create"))
        wrong = self.query("帮我认领这份询价", selection=[mail])
        self.assertNotIn("interaction", wrong)
        self.http.side_effect = [suggestion, review((False, "请核对用户要求。"))]
        stopped = self.query("帮我认领这份询价", selection=[mail], review=True)
        self.assertNotIn("interaction", stopped)
        self.assertEqual(stopped["agent"]["pending"], 1)
        self.http.side_effect = None
        self.http.return_value = suggestion
        answer = self.query("帮我认领这份询价", selection=[mail])
        self.assertEqual(answer["agent"]["pending"], 0, answer["answer"])
        form = answer["interaction"]["draft"]
        self.assertEqual(form["action"], "rfqs.assign")
        self.assertEqual(form["target"], mail["id"])
        self.assertEqual(form["arguments"]["owner"], self.me.pk)
        self.assertIsNone(self.desk(mail)["owner"])
        preview = self.create(
            "threads/" + answer["work"]["uid"] + "/preview",
            dict(form, channel="ai"),
            version=answer["work"]["version"],
        )
        self.assertTrue(preview["proposal"])
        self.assertIsNone(self.desk(mail)["owner"])
        self.assertFalse(Quote.objects.exists() or SupplierBid.objects.exists())
