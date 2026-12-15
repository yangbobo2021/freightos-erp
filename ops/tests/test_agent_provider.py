# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Contract and concurrency tests for bounded conversations. No network or credentials."""

import json
from datetime import timedelta
from uuid import uuid4

import httpx
from django.test import override_settings

from ops.dialogue.models import WorkThread, WorkTurn
from ops.models import Audit, Membership, Task

from .test_agent import AWAY, NOW, PLAN, AgentCase
from .test_bigmodel import SETTINGS, result


def read(*tools, answer="", options=None, **extra):
    return result(json.dumps(dict(tools=tools, answer=answer, options=options or [], **extra)))


def advise(*keys, reason="先核对交接凭据，再确认接手人。"):
    return result(json.dumps(dict(focus=keys, reason=reason)))


@override_settings(**SETTINGS)
class AgentProvider(AgentCase):
    def setUp(self):
        super().setUp()
        self.grant = self.enable()["chat_scope"]
        self.share = {"share_counts": True}

    def packets(self, call=-1):
        messages = self.http.call_args_list[call].kwargs["json"]["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        return messages[0]["content"], json.loads(messages[1]["content"])

    def facts(self, call=-1):
        return json.loads(
            self.packets(call)[0].split("Verified system context\n", 1)[1].splitlines()[0]
        )

    def logs(self, action):
        return Audit.objects.filter(action=action, workspace=self.workspace).order_by("pk")

    def test_planning_probe_limits_anonymous_evidence_and_fails_closed(self):
        from scripts.check_glm import exercise

        self.http.side_effect = [read("get_my_tasks"), read("get_my_tasks"), advise("away")]
        report = exercise(self.client, self.workspace.pk, planning=True)
        self.assertEqual(report["affected"], 1)
        self.assertEqual(report["unchanged"], 5)
        self.assertEqual(len(report["observations"]), 3)
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(set(self.packets(2)[1]), {"counts", "options"})
        for i in range(3):
            self.assertNotIn("Synthetic", str(self.packets(i)))

    def test_planning_probe_stops_at_the_first_failed_call(self):
        from scripts.check_glm import CheckFailed, exercise

        self.http.side_effect = httpx.ReadTimeout("Synthetic timeout")
        with self.assertRaises(CheckFailed):
            exercise(self.client, self.workspace.pk, planning=True)
        self.http.assert_called_once()

    def test_clock_identity_and_opaque_view_context_use_verified_tools(self):
        title = "SENSITIVE FILTER"
        task = self.task("T4500001")
        view = {
            "kind": "tasks",
            "filters": {"q": title},
            "selected": [{"kind": "tasks", "id": task.pk}],
        }
        self.http.return_value = read("get_business_calendar")
        first = self.ask("今天几月几号？", view=view, remote=True)
        self.assertIn("2026年12月15日，星期二", first["answer"])
        self.assertEqual(first["model_call"]["scope"], "context")
        self.assertEqual(first["mode"], "bigmodel")
        self.assertNotIn("degraded", first)
        self.http.return_value = read("get_me", "get_business_calendar")
        following = self.ask("我是谁，今天星期几？", first, remote=True)
        self.assertIn("星期二", following["answer"])
        self.assertIn(self.owner.username, following["answer"])
        self.assertEqual(len(following["agent"]["steps"]), 2)
        facts = self.facts()
        self.assertEqual(facts["user"], "self")
        self.assertEqual(facts["role"], "admin")
        self.assertEqual(facts["weekday"], "星期二")
        self.assertEqual(facts["today"], "2026-12-15")
        self.assertEqual(facts["zone"], "Asia/Shanghai")
        self.assertEqual(facts["screen"]["selection"], 1)
        self.assertEqual(facts["screen"]["subject"], "tasks")
        self.assertEqual(facts["screen"]["filters"], 1)
        self.assertEqual(facts["recent_tools"], ["get_business_calendar"])
        self.assertIn("get_my_tasks", facts["tools"])
        self.assertNotIn("my_open_work", facts)
        system, body = self.packets()
        self.assertEqual(body["question"], "我是谁，今天星期几？")
        for private in (
            title,
            self.owner.username,
            self.workspace.name,
            task.number,
            task.title,
            self.grant,
            "今天几月几号？",
        ):
            self.assertNotIn(private, system + str(body))
        self.http.return_value = read("get_work_context")
        current = self.ask("我选中了什么？", following, remote=True)
        self.assertIn(task.number, str(current["proof"]["rows"]))

    def test_free_conversation_can_choose_tools_without_a_known_local_phrase(self):
        self.task("T4500002")
        self.http.return_value = read("get_my_tasks")
        reply = self.ask("手头堆了些什么活儿？", remote=True)
        self.assertEqual(reply["mode"], "bigmodel")
        self.assertIn("T4500002", reply["answer"])
        self.assertNotIn("my_open_work", self.facts())
        self.http.assert_called_once()

    def test_extra_identity_and_screen_reads_are_not_a_side_effect_of_the_clock(self):
        task = self.task("T4500091")
        view = {"kind": "tasks", "selected": [{"kind": "tasks", "id": task.pk}]}
        for extra in ("get_me", "get_work_context"):
            self.http.return_value = read("get_business_calendar", extra)
            reply = self.ask("今天几月几日？", view=view, remote=True)
            self.assertTrue(reply["degraded"])
            self.assertIn("星期二", reply["answer"])
            self.assertNotIn(self.owner.username, reply["answer"])
            self.assertNotIn(task.number, reply["answer"])
            self.assertEqual(
                [row["tool"] for row in reply["agent"]["steps"]], ["get_business_calendar"]
            )
        self.http.return_value = read("get_me")
        combined = self.ask("我是谁，今天几号？", remote=True)
        self.assertIn(self.owner.username, combined["answer"])
        self.assertIn("星期二", combined["answer"])
        self.assertEqual(len(combined["agent"]["steps"]), 2)
        self.assertEqual(self.http.call_count, 3)

    def test_selection_is_not_consent_to_send_a_record_or_ignore_an_explicit_target(self):
        client = self.create("customers", {"name": "Synthetic Client North"})
        common = dict(
            customer=client["id"],
            mode="air",
            direction="export",
            equipment="LOOSE",
            quantity=1,
            destination="USLAX",
        )
        first = self.create("shipments", dict(common, origin="CNPVG"))
        other = self.create("shipments", dict(common, origin="CNCAN"))
        view = {"kind": "shipments", "selected": [{"kind": "shipments", "id": first["id"]}]}
        self.http.return_value = read(answer="可以先核对目的地的收货要求。")
        reply = self.ask("判断资料是否齐全有什么窍门？", view=view, remote=True)
        self.assertEqual(reply["model_call"]["scope"], "context")
        self.assertNotIn("records", self.packets()[1])
        self.assertEqual(self.facts()["screen"]["selection"], 1)
        for value in (first["number"], "CNPVG", "USLAX", client["name"]):
            self.assertNotIn(value, str(self.packets()))
        self.http.return_value = read("get_shipment_details")
        # Fullwidth characters are normalized before binding the reference.
        number = "Ｓ" + other["number"][1:]
        detail = self.ask("查一下单票 " + number + " 的状态", view=view, remote=True)
        self.assertIn("CNCAN", detail["answer"])
        self.assertNotIn(first["number"], detail["answer"])
        for value in (first["number"], "CNCAN", "CNPVG", "USLAX", client["name"]):
            self.assertNotIn(value, str(self.packets()))
        self.http.reset_mock()
        for query in ("查找单票 ", "客户资料 ", "状态 "):
            self.ask(query + first["number"] + " 和 " + number, view=view, remote=True, status=400)
        no_target = self.ask("这票有哪些异常？")
        self.assertNotIn("agenda", no_target["proof"])
        self.assertIn("选中", no_target["answer"])
        unknown = self.ask(
            "S0000000000000000 的客户资料",
            view={"kind": "customers", "selected": [{"kind": "customers", "id": client["id"]}]},
        )
        self.assertNotIn(client["name"], unknown["answer"])
        mine = self.ask("我今天有哪些紧急事项？", view=view)
        self.assertEqual(mine["proof"]["agenda"]["filters"]["scope"], "mine")
        self.http.assert_not_called()

    def test_anonymous_counts_two_receipts_retry_replay_and_revoke(self):
        self.task("T4500003")
        self.task("T4500004", 2)
        self.http.side_effect = [
            read("get_my_tasks"),
            advise("today", "future"),
            read("get_my_tasks"),
            advise("away", "today"),
            read("get_my_tasks"),
        ]
        key = str(uuid4())
        first = self.ask(PLAN, remote=True, prefs=self.share, key=key)
        self.assertEqual(first, self.ask(PLAN, remote=True, prefs=self.share, key=key))
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(self.facts(0)["my_open_work"]["three_days"], 2)
        self.assertEqual(self.facts(0)["constraints"]["through"], "2026-12-17")
        self.assertEqual(first["proof"]["schedule"]["advice"]["origin"], "model")
        self.assertEqual(
            [c["scope"] for c in first["model_calls"]], ["context_counts", "plan_counts"]
        )
        self.assertEqual(self.packets(1)[1]["counts"], {"today": 1, "future": 1})
        self.assertEqual(set(self.packets(1)[1]), {"counts", "options"})
        self.assertNotIn(PLAN, str(self.packets(1)))
        two = self.ask(AWAY, first, remote=True, prefs=self.share)
        self.assertEqual(self.facts(2)["previous_plan"]["through"], "2026-12-17")
        self.assertEqual(self.facts(2)["constraints"]["away"], "2026-12-17")
        self.assertNotIn(PLAN, str(self.packets(2)))
        self.assertEqual(self.packets(3)[1]["counts"], {"today": 1, "away": 1})
        self.assertEqual(two["proof"]["schedule"]["advice"]["focus"][0]["key"], "away")
        self.assertEqual(two["proof"]["schedule"]["affected"], 1)
        final = self.ask("取消请假假设", two, remote=True)
        self.assertEqual(self.http.call_count, 5)
        self.assertNotIn("my_open_work", self.facts(4))
        self.assertEqual(final["proof"]["schedule"]["advice"]["origin"], "local")
        self.assertFalse(final["agent"]["shared_counts"])
        calls = [*first["model_calls"], *two["model_calls"], *final["model_calls"]]
        self.assertEqual(
            [c["id"] for c in calls], list(self.logs("model_request").values_list("pk", flat=True))
        )
        self.assertEqual(self.logs("model_result").count(), 5)
        for call in calls:
            details = self.call("get", f"audit/{call['id']}")["model_call"]
            self.assertEqual(call["usage"]["output"], 12)
            self.assertEqual(call["usage"], details["usage"])
            self.assertEqual(call["elapsed_ms"], details["elapsed_ms"])
        for private in ("T4500003", "T4500004", self.grant, "Private", self.workspace.name):
            self.assertNotIn(private, str([self.packets(i) for i in range(5)]))
        events = str([a.changes for a in [*self.logs("model_request"), *self.logs("model_result")]])
        for secret in ("T4500003", "T4500004", PLAN, AWAY, self.grant, "核对交接凭据"):
            self.assertNotIn(secret, events)
        self.assertEqual(WorkTurn.objects.count(), 3)

    def test_wrong_read_or_invented_target_falls_back_once_without_writes(self):
        self.task("T4500005")
        for bad in (
            read("get_team_workload"),
            read("get_my_tasks", target=13),
            read("prepare_action"),
            read("get_me", "get_my_tasks", "get_my_tasks"),
            read("get_my_tasks", answer="已批准"),
            read(answer="已提交审批"),
            read("get_my_tasks", "analyze_profit"),
            read("get_my_tasks", options=["profit"]),
        ):
            self.http.reset_mock()
            self.http.return_value = bad
            reply = self.ask(PLAN, remote=True)
            self.http.assert_called_once()
            self.assertTrue(reply["degraded"])
            self.assertEqual(reply["mode"], "local")
            self.assertEqual(reply["model_call"]["status"], "failed")
            self.assertEqual(self.listing(reply)["count"], 1)
        self.assertTrue(all(not thread.draft for thread in WorkThread.objects.all()))
        self.assertEqual(Task.objects.get().version, 1)

    def test_failures_keep_verified_work_and_do_not_impersonate_a_success(self):
        self.task("T4500006")
        for fail in (
            httpx.ReadTimeout("private"),
            advise("away"),
            advise("today", reason="已通知客户"),
            advise("today", reason="推迟到周五。"),
        ):
            self.http.reset_mock()
            self.http.side_effect = [read("get_my_tasks"), fail]
            reply = self.ask(PLAN, remote=True, prefs=self.share)
            self.assertEqual(self.http.call_count, 2)
            self.assertEqual(reply["mode"], "local")
            self.assertTrue(reply["degraded"])
            self.assertEqual([c["status"] for c in reply["model_calls"]], ["returned", "failed"])
            self.assertEqual(reply["proof"]["schedule"]["advice"]["origin"], "local")
            self.assertEqual(self.listing(reply)["count"], 1)
        self.http.side_effect = httpx.ReadTimeout("hidden")
        local = self.ask("今天日期是什么？", remote=True)
        self.assertTrue(local["degraded"])
        self.assertIn("星期二", local["answer"])
        self.assertEqual(local["model_call"]["failure"], "timeout")
        self.assertNotIn("hidden", str(local))

    def test_in_flight_membership_thread_clock_and_business_changes_invalidate_output(self):
        self.task("T4500007")
        self.ask(PLAN, remote=True, scope="", status=403)
        self.ask(PLAN, remote=True, scope="expired", status=403)
        self.http.assert_not_called()

        def advance(*_, **kwargs):
            self.clock.return_value = NOW + timedelta(days=1)
            return read("get_business_calendar")

        self.http.side_effect = advance
        self.ask("今天星期几？", remote=True, status=409)
        self.clock.return_value = NOW
        self.assertEqual(self.logs("model_result").last().changes["status"], "stale")

        def complete(*_, **kwargs):
            Task.objects.update(completed_at=NOW)
            return read("get_my_tasks")

        self.http.side_effect = complete
        self.ask(PLAN, remote=True, prefs=self.share, status=409)
        self.assertEqual(self.logs("model_result").last().changes["status"], "stale")
        self.assertFalse(WorkTurn.objects.exists())
        self.task("T4500008")
        before = self.ask(PLAN)

        def interrupt(*_, **kwargs):
            WorkThread.objects.filter(uid=before["work"]["uid"]).update(version=22)
            return read("get_my_tasks")

        self.http.side_effect = interrupt
        self.ask(AWAY, before, remote=True, status=409)
        self.assertEqual(WorkTurn.objects.count(), 1)

        def revoke(*_, **kwargs):
            Membership.objects.filter(pk=self.me.pk).update(active=False)
            return read("get_me")

        self.http.side_effect = revoke
        self.ask("我是谁？", remote=True, status=403)
        self.assertEqual(self.logs("model_result").last().changes["status"], "restricted")
        self.assertEqual(WorkTurn.objects.count(), 1)

    def test_advice_rechecks_every_match_and_personal_counts_beyond_the_plan(self):
        for index in range(14):
            self.task(f"T47000{index:02d}")
        hidden = self.task("T4700022", 2)
        later = self.task("T4700033", 4)
        other = Membership.objects.get(workspace=self.workspace, user=self.member("ops"))
        colleague = self.task("T4700044", owner=other)

        def during_review(task, **updates):
            self.http.reset_mock()

            def reply(*args, **kwargs):
                if self.http.call_count == 1:
                    return read("get_my_tasks")
                Task.objects.filter(pk=task.pk).update(**updates)
                return advise("today", "future")

            self.http.side_effect = reply

        # No change in counts. A row beyond the twelve displayed items changed.
        during_review(hidden, title="Revised synthetic terms")
        self.ask(PLAN, remote=True, prefs=self.share, status=409)
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(self.logs("model_result").last().changes["status"], "stale")
        # No change in the plan. The overall count sent on the first pass changed.
        during_review(later, completed_at=NOW)
        self.ask(PLAN, remote=True, prefs=self.share, status=409)
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(self.logs("model_result").last().changes["status"], "stale")
        self.assertFalse(WorkTurn.objects.exists())
        # A colleague's unrelated work belongs to neither scope.
        during_review(colleague, completed_at=NOW)
        plan = self.ask(PLAN, remote=True, prefs=self.share)
        self.assertEqual(self.facts(0)["my_open_work"]["open"], 15)
        self.assertEqual(plan["proof"]["agenda"]["total"], 15)
        self.assertEqual(len(plan["proof"]["rows"]), 12)
        self.assertNotIn(hidden.number, str(plan["proof"]["rows"]))
        self.assertNotIn(colleague.number, str(plan))
        self.assertEqual(WorkTurn.objects.count(), 1)
