# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Product-level regression for goal coverage. Fake only the remote transport."""

import json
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
from .test_rfq import DeskTools

QUESTION = "比选有效运价如何在系统中操作？\n向供应商询价在系统中如何操作？"
RATES = "rfq.rates"
SUPPLIER = "rfq.supplier"


def goal(kind, *keys, part=1, text=""):
    return dict(parts=[part] if isinstance(part, int) else part, kind=kind, keys=keys, text=text)


def proposed(*goals):
    return result(json.dumps(dict(goals=goals, options=[])))


def review(*items, missing=()):
    return result(
        json.dumps(
            dict(
                items=[dict(id=i, text=t, supported=ok) for i, (ok, t) in enumerate(items, 1)],
                missing=missing,
            )
        )
    )


@override_settings(**SETTINGS)
class CapabilityDialogue(DeskTools, IntakeCase, AgentCase):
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
                route="/rfqs",
                kind="inbox",
                selected=[dict(kind="inbox", id=m["id"]) for m in selection],
            )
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

    def checked(self, mail):
        return self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )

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

    def test_partial_answers_are_not_silently_counted_as_coverage(self):
        for bad, reason in [
            (None, "uncovered"),
            (goal("how", "rfq.process", part=2, text="概念不能代替步骤"), "method"),
            (goal("how", "do.rfqs.send_external", part=2, text="伪造的按钮"), "unsupported"),
            (goal("how", SUPPLIER, part=2, text="已经替你发信"), "unsafe"),
            (goal("how", SUPPLIER, part=2, text="https://invalid.example/"), "unsafe"),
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
        self.assertIn("核实服务范围后另行联系。", reply["answer"])
        self.assertIn("CNPVG", reply["answer"])
        self.assertNotIn("CNPVG", str(self.packets()))
        self.assertEqual(set(self.packets()[1]), {"question", "parts", "observations"})
        self.assertEqual(self.packets()[1]["observations"]["1"]["cards"][0]["state"], "available")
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
            review((True, "复核有效期。"), (False, "不支持该效果。"), missing=[2]),
        ]
        answer = self.query(QUESTION, review=True)
        self.assertEqual(answer["agent"]["pending"], 1)
        self.assertIn("复核有效期。", answer["answer"])
        self.assertEqual(answer["agent"]["goals"][1]["reason"], "conflict")
        self.http.reset_mock()
        self.http.side_effect = [reply, httpx.ReadTimeout("private")]
        fallback = self.query(QUESTION, review=True)
        self.assertTrue(fallback["review_failed"])
        self.assertIn("先确认适用条件。", fallback["answer"])
        self.assertEqual([c["status"] for c in fallback["model_calls"]], ["returned", "failed"])
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn("private", str(fallback))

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
