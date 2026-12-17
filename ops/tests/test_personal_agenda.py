# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the assistant, action center and durable conversation through their public endpoints."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from django.test import override_settings
from django.utils import timezone

from ops.dialogue.models import WorkTurn
from ops.models import Audit, Membership, Task
from ops.training import populate

from .test_bigmodel import SETTINGS, ProviderCase, result

ORIGINAL = "今天有哪些任务需要我跟踪处理？"


def select(key, **more):
    return result(json.dumps({"kind": "agenda", "answer": "", "options": [key], **more}))


@override_settings(**SETTINGS)
class PersonalWork(ProviderCase):
    def setUp(self):
        super().setUp()
        self.me = self.workspace.membership_set.get(user=self.owner)
        self.zone = ZoneInfo(self.workspace.time_zone)
        self.day = timezone.localdate(timezone=self.zone)

    def task(self, number, offset=0, **attrs):
        return Task.objects.create(
            workspace=self.workspace,
            owner=attrs.pop("owner", self.me),
            number=number,
            title="Private " + number,
            due_on=self.day + timedelta(days=offset),
            **attrs,
        )

    def ask(self, text, last=None, *, mode="local", lang="zh", status=200, **other):
        work = dict(scope="global", fallback=True)
        if last:
            work["thread"] = last["work"]["uid"]
        data = dict(question=text, work=work, mode=mode, lang=lang, **other)
        return self.answer(data, status=status, version=last["work"]["version"] if last else None)

    def check_queue(self, reply, **filters):
        proof = reply["proof"]
        query = dict(scope="mine", **filters)
        self.assertEqual(proof["agenda"]["filters"], query)
        link = urlsplit(proof["to"])
        self.assertEqual(link.path, "/decisions")
        self.assertEqual(dict(parse_qsl(link.query)), query)
        listing = self.call("get", "decisions", query)
        self.assertEqual(proof["agenda"]["total"], listing["count"])
        self.assertEqual(proof["agenda"]["tasks"], listing["types"].get("task", 0))
        self.assertEqual(proof["agenda"]["reminders"], listing["types"].get("signal", 0))
        self.assertEqual(
            [(r["number"], r["window"], r["to"]) for r in proof["rows"]],
            [(r["number"], r["window"], r["path"]) for r in listing["results"][:12]],
        )
        for row in proof["rows"]:
            self.assertIn(row["number"], reply["answer"])
            self.assertIn(row["value"], reply["answer"])
        return proof["agenda"]

    def test_training_question_and_shortcuts_reconcile_to_worklist(self):
        with timezone.override(self.zone):
            populate(self.workspace, self.owner)
        before = list(Task.objects.values_list("number", "version", "completed_at"))
        first = self.ask(ORIGINAL)
        facts = self.check_queue(first, window="due")
        self.assertEqual(
            [facts[k] for k in ("total", "late", "today", "tasks", "reminders")], [12, 5, 7, 4, 8]
        )
        due = self.call("get", "decisions", dict(scope="mine", window="due"))["results"]
        self.assertTrue(all(r["owner"] == self.me.pk and r["responsibility"]["name"] for r in due))
        self.assertTrue(any(r["responsibility"]["capacity"] == "dispatch" for r in due))
        self.assertIn("核对装箱单件数", first["answer"])
        self.assertIn("核对运输截点", first["answer"])
        self.assertIn("到达待确认", first["answer"])
        self.assertNotIn("确认目的港代理费用", first["answer"])
        for question in first["proof"]["options"]:
            reply = self.answer(dict(question=question, context=first["proof"]["context"]))
            self.assertIn("agenda", reply["proof"])
        self.assertEqual(
            before, list(Task.objects.values_list("number", "version", "completed_at"))
        )
        self.http.assert_not_called()

    def test_paraphrases_preserve_personal_scope_and_distinguish_explicit_deadlines(self):
        other = self.member("ops")
        peer = self.workspace.membership_set.get(user=other)
        self.task("T0000001", -1)
        self.task("T0000002")
        self.task("T0000003", 1)
        self.task("T0000004", owner=peer)
        self.task("T0000005", completed_at=timezone.now())
        # The on-duty lead, a different person, must see this unclaimed item.
        from ops.ownership.models import DutyRoster

        lead = self.member("manager")
        DutyRoster.objects.filter(workspace=self.workspace).update(
            primary=Membership.objects.get(user=lead)
        )
        self.task("T0000006", owner=None)
        for question in (
            ORIGINAL,
            "今天有哪些任务需要我跟踪处理",
            "你好，今天我该跟进哪些事？",
            "我想看看今天需要跟进的任务",
            "我今天有什么待办？",
            "我今天该做些什么？",
            "帮我整理一下今天需要我跟进的事项",
            "列一下今天我的待办",
            "列出我今天的待办事项，逾期优先",
            "今天优先处理什么？",
            "What needs attention today?",
            "What tasks do I need to follow up on today?",
            "Which of my tasks need tracking today?",
            "Show my work for today, overdue first.",
            "What should I do today?",
            "What's on my plate today?",
        ):
            with self.subTest(question=question):
                reply = self.ask(question, lang="en" if question.isascii() else "zh")
                self.check_queue(reply, window="due")
                self.assertEqual(
                    [r["number"] for r in reply["proof"]["rows"]], ["T0000001", "T0000002"]
                )
        for text, filters, count in (
            ("我的任务有哪些？", {}, 3),
            ("What are my tasks?", {}, 3),
            ("My open tasks", {}, 3),
            ("今天有哪些任务？", {"window": "due"}, 2),
            ("我今天有哪些未完成的任务？", {"window": "due"}, 2),
            ("今天我有多少个未办结任务？", {"window": "due"}, 2),
            ("Give me a summary of today's outstanding tasks", {"window": "due"}, 2),
            ("我今天到期的任务", {"window": "today"}, 1),
            ("Which of my tasks are due today?", {"window": "today"}, 1),
            ("我的逾期任务", {"window": "late"}, 1),
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    self.check_queue(self.ask(text), nature="task", **filters)["total"], count
                )
        for question, window in (("What's due today?", "today"), ("哪些事逾期了？", "late")):
            self.assertEqual(self.check_queue(self.ask(question), window=window)["total"], 1)
        self.use(other, self.workspace)
        self.assertIn("T0000004", self.ask(ORIGINAL)["answer"])
        self.use(lead, self.workspace)
        self.assertEqual([r["number"] for r in self.ask(ORIGINAL)["proof"]["rows"]], ["T0000006"])
        self.use(self.owner, self.remote)
        empty = self.ask(ORIGINAL)
        self.assertEqual(self.check_queue(empty, window="due")["total"], 0)
        self.assertNotIn("Private", str(empty))
        self.http.assert_not_called()

    def test_thread_scope_is_signed_restricted_and_live(self):
        task = self.task("TA", -1)
        self.task("TB")
        self.task("TC", 1)
        first = self.ask(ORIGINAL)
        late = self.ask("只看逾期的", first)
        self.check_queue(late, window="late")
        typed = self.ask("只看跟进任务", late)
        self.check_queue(typed, window="late", nature="task")
        narrowed = self.ask("只看空运", typed)
        self.assertNotIn("agenda", narrowed["proof"])
        self.assertIn("超出了个人待办查询范围", narrowed["answer"])
        self.use(self.owner, self.workspace)
        task.completed_at = timezone.now()
        task.save()
        fresh = self.ask("刷新", narrowed)
        self.assertEqual(self.check_queue(fresh, window="late", nature="task")["total"], 0)
        self.assertTrue(fresh["proof"]["changed"])
        self.assertNotIn("Private TA", fresh["answer"])
        unsupported = self.ask("那明天呢？", fresh)
        self.assertNotIn("agenda", unsupported["proof"])
        self.assertIn("指定日期", unsupported["answer"])
        today = self.ask("只看今天到期的", unsupported)
        self.check_queue(today, window="today", nature="task")
        reset = self.ask("全部时限", today)
        self.assertEqual(self.check_queue(reset, nature="task")["total"], 2)
        self.assertFalse(self.ask("重新查询", reset)["proof"]["changed"])
        self.assertIn("Private TA", WorkTurn.objects.get(sequence=1).reply["answer"])
        self.use(self.member("ops"), self.workspace)
        self.answer(dict(question="只看逾期的", context=typed["proof"]["context"]), status=403)
        self.ask("刷新", fresh, status=404)
        self.use(self.owner, self.workspace)
        Membership.objects.filter(pk=self.me.pk).update(role="ops", version=2)
        self.ask("刷新", reset, status=404)

    def test_local_midnight_and_past_due_clock_within_same_date(self):
        self.workspace.time_zone = "Asia/Shanghai"
        self.workspace.save()
        instant = datetime(2026, 3, 3, 16, 15, tzinfo=UTC)
        self.day = instant.astimezone(ZoneInfo(self.workspace.time_zone)).date()
        self.task("DATE")
        self.task("EARLY", target_at=instant - timedelta(minutes=5))
        self.task("LATER", target_at=instant + timedelta(minutes=5), priority="high")
        with patch("django.utils.timezone.now", return_value=instant):
            reply = self.ask(ORIGINAL)
            facts = self.check_queue(reply, window="due")
            self.assertEqual((facts["date"], facts["late"], facts["today"]), ("2026-03-04", 1, 2))
            self.assertEqual(reply["proof"]["rows"][0]["number"], "EARLY")
            self.assertIn("00:10", reply["answer"])
            self.assertNotIn("00:00", reply["answer"])
        with patch("django.utils.timezone.now", return_value=instant + timedelta(days=1)):
            rolled = self.ask("刷新", reply)
            self.assertTrue(rolled["proof"]["changed"])
            self.assertEqual(self.check_queue(rolled, window="due")["late"], 3)

    def test_full_counts_and_changes_beyond_first_page(self):
        for i in range(36):
            self.task(f"TC{i:02}", -1 if i % 2 else 0)
        first = self.ask(ORIGINAL)
        self.assertEqual(self.check_queue(first, window="due")["total"], 36)
        self.assertIn("前 12 项", first["answer"])
        self.assertEqual(len(first["proof"]["rows"]), 12)
        Task.objects.filter(number="TC34").update(title="Updated outside preview")
        fresh = self.ask("刷新", first)
        self.assertTrue(fresh["proof"]["changed"])
        self.assertEqual(first["proof"]["rows"], fresh["proof"]["rows"])

    def test_approved_glm_selects_a_read_and_never_sees_business_results_or_history(self):
        self.enable()
        self.task("PRIVATE-1")
        self.http.return_value = select("mine_due_all")
        first = self.ask("我的任务")
        done = self.ask(ORIGINAL, first, mode="bigmodel")
        self.assertEqual(done["mode"], "bigmodel")
        self.assertEqual(done["model_call"]["scope"], "guidance")
        self.assertEqual(done["model_call"]["status"], "returned")
        self.check_queue(done, window="due")
        self.assertIn("Private PRIVATE-1", done["answer"])
        packet = self.http.call_args.kwargs["json"]
        fields = json.loads(packet["messages"][1]["content"])
        self.assertEqual(set(fields), {"question", "options"})
        self.assertEqual(fields["question"], ORIGINAL)
        self.assertIn("mine_due_all", fields["options"])
        self.assertNotIn("PRIVATE-1", str(packet))
        self.assertNotIn("我的任务", str(packet))
        self.assertNotIn(
            "PRIVATE-1", str(Audit.objects.filter(action="model_request").values_list("changes"))
        )
        today = self.ask("只看今天到期的", done, mode="bigmodel")
        self.check_queue(today, window="today")
        self.assertEqual(today["mode"], "local")
        self.http.assert_called_once()

    def test_unfamiliar_phrasing_can_select_a_read_through_model_guidance(self):
        self.enable()
        self.task("T100")
        self.http.return_value = select("mine_due_all")
        key = str(uuid4())
        data = dict(self.question, question="今天我的工作篮子里压了哪些活儿？")
        reply = self.answer(data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(reply, self.answer(data, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(self.check_queue(reply, window="due")["total"], 1)
        self.http.assert_called_once()

    def test_agenda_probe_keeps_fictional_tasks_local_and_does_not_repeat_the_model_call(self):
        from scripts.check_glm import exercise

        self.http.return_value = select("mine_due_all")
        report = exercise(self.client, self.workspace.pk, agenda=True)
        self.assertEqual((report["synthetic_tasks"], report["due"], report["overdue"]), (3, 2, 1))
        self.assertEqual(len(report["observations"]), 1)
        self.http.assert_called_once()
        wire = self.http.call_args.kwargs["json"]
        sent = json.loads(wire["messages"][1]["content"])
        self.assertEqual(set(sent), {"question", "options"})
        self.assertEqual(sent["question"], ORIGINAL)
        self.assertNotIn("Fictional check", str(wire))
        self.assertEqual(WorkTurn.objects.count(), 2)

    def test_agenda_probe_rejects_wrong_scope_without_fallback_or_retry(self):
        from scripts.check_glm import CheckFailed, exercise

        self.http.return_value = select("mine_any_all")
        with self.assertRaises(CheckFailed):
            exercise(self.client, self.workspace.pk, agenda=True)
        self.http.assert_called_once()
        self.assertFalse(WorkTurn.objects.exists())

    def test_bad_selections_and_timeouts_recover_once_without_scope_changes(self):
        self.enable()
        self.task("T100", -1)
        self.task("T200", 1)
        self.http.side_effect = [
            select("mine_any_all"),
            select("mine_due_task"),
            select("team"),
            select("mine_due_all", owner=2),
            select("mine_due_all", answer="Fake work"),
            httpx.ReadTimeout("Simulated"),
        ]
        for _ in range(6):
            response = self.ask(ORIGINAL, mode="bigmodel")
            self.assertEqual(response["mode"], "local")
            self.assertTrue(response["degraded"])
            self.assertEqual(response["model_call"]["status"], "failed")
            self.assertEqual(self.check_queue(response, window="due")["total"], 1)
            self.assertNotIn("T200", str(response))
            self.assertNotIn("Fake", str(response))
        self.assertEqual(self.http.call_count, 6)
        self.assertEqual(Task.objects.count(), 2)

    def test_unknown_constraints_are_not_dropped_and_existing_routes_stay_available(self):
        self.task("T100")
        for text in (
            "我明天有哪些任务？",
            "今天有哪些任务需要小王跟踪处理？",
            "我今天有哪些海运任务？",
            "删掉我今天的任务",
            "今天有哪些已完成的任务？",
        ):
            with self.subTest(text=text):
                reply = self.ask(text)
                self.assertNotIn("agenda", reply["proof"])
                self.assertNotIn("Private", str(reply))
                self.assertNotIn("interaction", reply)
        self.assertIn("report", self.ask("本周逾期任务按负责人")["proof"])
        self.assertIn("团队", self.ask("今天我们团队有哪些任务？")["answer"])
        self.assertIn("活跃业务", self.ask("工作概览")["answer"])
        self.assertIn("interaction", self.ask("打开任务"))
        self.assertEqual(Task.objects.count(), 1)
        self.http.assert_not_called()
