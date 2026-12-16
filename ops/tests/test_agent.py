# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the contextual assistant through the HTTP API using synthetic business records."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from django.test import override_settings

from ops.dialogue.models import WorkThread, WorkTurn
from ops.models import Membership, Task

from .test_bigmodel import SETTINGS, ProviderCase

NOW = datetime(2026, 12, 14, 16, 10, tzinfo=UTC)  # Tuesday in Shanghai, Monday in Los Angeles.
PLAN = "未来三天我有哪些事情需要处理？帮我安排一下优先级。"
AWAY = "如果我周四请假呢？"


class AgentCase(ProviderCase):
    def setUp(self):
        super().setUp()
        self.workspace.time_zone = "Asia/Shanghai"
        self.workspace.save(update_fields=["time_zone"])
        self.me = Membership.objects.get(user=self.owner, workspace=self.workspace)
        self.day = NOW.date() + timedelta(days=1)
        clock = patch("django.utils.timezone.now", return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def task(self, number, day=0, **fields):
        return Task.objects.create(
            workspace=self.workspace,
            number=number,
            title="Private " + number,
            due_on=self.day + timedelta(days=day),
            owner=fields.pop("owner", self.me),
            **fields,
        )

    def ask(
        self,
        text,
        last=None,
        *,
        view=None,
        remote=False,
        prefs=None,
        lang="zh",
        carry=True,
        status=200,
        scope=None,
        key="",
        fallback=True,
    ):
        work = dict(agent=dict(version=1, **(prefs or {})), carry=carry, fallback=fallback)
        if last:
            work["thread"] = last["work"]["uid"]
        if view is not None:
            work["view"] = view
        body = dict(question=text, work=work, mode="local", lang=lang)
        if remote:
            body.update(mode="bigmodel", chat_scope=scope if scope is not None else self.grant)
        return self.answer(
            body,
            version=last["work"]["version"] if last else None,
            status=status,
            **({"HTTP_IDEMPOTENCY_KEY": key} if key else {}),
        )

    def listing(self, answer):
        proof = answer["proof"]
        query = dict(parse_qsl(urlsplit(proof["to"]).query))
        self.assertEqual(proof["agenda"]["filters"], query)
        result = self.call("get", "decisions", query)
        self.assertEqual(result["count"], proof["agenda"]["total"])
        self.assertEqual(
            [r["number"] for r in result["results"][:12]], [r["number"] for r in proof["rows"]]
        )
        return result


@override_settings(**SETTINGS)
class OfficeContext(AgentCase):
    def test_private_preview_and_time_are_bound_to_office_and_actor(self):
        self.task("T1000001", -1)
        self.task("T1000002")
        self.task("T1000003", 2)
        self.task("T1000004", 3)
        self.task("T1000005", owner=None)
        preview = self.call("get", "assist")
        self.assertEqual(preview["today"], "2026-12-15")
        self.assertEqual(preview["weekday"], "星期二")
        self.assertEqual(preview["name"], self.owner.username)
        self.assertEqual(preview["office"], self.workspace.name)
        self.assertEqual(
            preview["counts"],
            dict(open=4, late=1, today=1, future=2, none=0, urgent=0, three_days=2),
        )
        self.assertIn("get_team_workload", preview["tools"])
        self.assertEqual(preview["labels"]["get_team_workload"], "团队工作量")
        self.assertNotIn("Private", str(preview))
        current = self.ask("今天几月几号？")
        self.assertIn("2026年12月15日，星期二", current["answer"])
        self.assertIn("00:10", current["answer"])
        self.assertEqual(current["agent"]["tool"], "get_business_calendar")
        profile = self.ask("我是谁？", current)
        self.assertIn(self.owner.username, profile["answer"])
        self.assertIn("管理员", profile["answer"])
        combined = self.ask("我是谁，今天星期几？", profile)
        self.assertIn("星期二", combined["answer"])
        self.assertIn(self.owner.username, combined["answer"])
        self.assertEqual(len(combined["agent"]["steps"]), 2)
        self.assertEqual(
            self.ask("明天星期几？", combined)["proof"]["calendar"]["weekday"], "星期三"
        )
        self.remote.time_zone = "America/Los_Angeles"
        self.remote.save()
        self.use(self.owner, self.remote)
        info = self.ask("What's the date today?", lang="en")
        self.assertIn("2026-12-14 (Monday)", info["answer"])
        self.assertEqual(self.call("get", "assist")["counts"]["open"], 0)
        self.ask(AWAY, current, status=404)
        self.http.assert_not_called()

    def test_preflight_resumes_only_the_current_authorized_plan_and_never_calls_a_provider(self):
        self.task("T3000130", 2)
        first = self.ask(PLAN)
        data = dict(thread=first["work"]["uid"], version=first["work"]["version"])
        initial = self.call("get", "assist", data)
        self.assertIn("2026-12-15 至 2026-12-17", initial["plan"])
        self.assertNotIn("T3000130", str(initial))
        adjusted = self.ask(AWAY, first)
        self.call("get", "assist", data, status=409)
        data["version"] = adjusted["work"]["version"]
        current = self.call("get", "assist", data)
        self.assertIn("假设请假日 2026-12-17", current["plan"])
        en = self.call("get", "assist", {**data, "lang": "en"})
        self.assertIn("Assumed day off 2026-12-17", en["plan"])
        self.assertEqual(en["labels"]["get_team_workload"], "Team workload")
        self.assertNotIn("plan", self.call("get", "assist"))
        self.call("get", "assist", {"thread": data["thread"]}, status=400)
        self.use(self.member("ops"), self.workspace)
        peer = self.call("get", "assist")
        self.assertNotIn("analyze_profit", peer["labels"])
        self.assertNotIn("get_team_workload", peer["labels"])
        self.call("get", "assist", data, status=404)
        self.use(self.owner, self.remote)
        self.call("get", "assist", data, status=404)
        self.http.assert_not_called()

    def test_calendar_days_survive_midnight_leap_day_and_a_skipped_hour(self):
        for offset in range(5):
            self.task(f"T350000{offset}", offset - 1)
        cases = [
            ("Pacific/Auckland", "2026-12-31T10:59Z", "2026-12-31T23:59:00+13:00", "星期四"),
            ("Pacific/Auckland", "2026-12-31T11:01Z", "2027-01-01T00:01:00+13:00", "星期五"),
            ("Asia/Kathmandu", "2028-02-28T18:16Z", "2028-02-29T00:01:00+05:45", "星期二"),
            ("Europe/Berlin", "2026-03-29T00:59Z", "2026-03-29T01:59:00+01:00", "星期日"),
            ("Europe/Berlin", "2026-03-29T01:01Z", "2026-03-29T03:01:00+02:00", "星期日"),
        ]
        for zone, instant, expected, weekday in cases:
            with self.subTest(instant=instant):
                self.workspace.time_zone = zone
                self.workspace.save(update_fields=["time_zone"])
                self.clock.return_value = datetime.fromisoformat(instant)
                self.use(self.owner, self.workspace)
                today = datetime.fromisoformat(expected).date()
                for offset in range(5):
                    Task.objects.filter(workspace=self.workspace, number=f"T350000{offset}").update(
                        due_on=today + timedelta(days=offset - 1)
                    )
                day = self.ask("今天几月几号？")
                self.assertEqual(day["agent"]["now"], expected)
                self.assertIn(weekday, day["answer"])
                plan = self.ask(PLAN, day)
                self.assertEqual(self.listing(plan)["count"], 3)
                self.assertEqual(
                    [d["date"] for d in plan["proof"]["schedule"]["days"]],
                    [str(today + timedelta(days=i)) for i in range(3)],
                )
        self.http.assert_not_called()

    def test_repeated_hour_distinguishes_instants_and_overlapping_deadlines(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        self.clock.return_value = datetime.fromisoformat("2026-11-01T05:15Z")
        self.day = self.clock.return_value.date()
        for i, at in enumerate(("05:45", "06:05", "06:45", "06:45")):
            self.task(f"T360000{i}", target_at=datetime.fromisoformat(f"2026-11-01T{at}Z"))
        self.task("T3600004")
        first = self.ask(PLAN, prefs={"order": "time"})
        self.assertEqual(first["proof"]["agenda"]["late"], 0)
        self.assertEqual(self.call("get", "assist")["utc_offset"], "-04:00")
        self.clock.return_value += timedelta(hours=1)
        profile = self.call("get", "assist")
        self.assertEqual(profile["utc_offset"], "-05:00")
        self.assertEqual(profile["counts"]["late"], 2)
        self.assertEqual(profile["counts"]["urgent"], 2)
        self.assertIn("01:15 UTC-05:00", self.ask("现在几点？")["answer"])
        revised = self.ask("重新查询", first)
        result = self.listing(revised)
        self.assertEqual(
            [row["number"] for row in result["results"]], [f"T360000{i}" for i in range(5)]
        )
        self.assertEqual(
            [row["window"] for row in result["results"]],
            ["late", "late", "today", "today", "today"],
        )
        self.assertEqual([r["priority"] for r in result["results"]], [0, 0, 1, 1, 1])
        items = revised["proof"]["rows"]
        self.assertEqual([r["overlap"] for r in items], [False, False, True, True, False])
        self.assertIn("01:45 UTC-04:00", items[0]["note"])
        self.assertIn("01:45 UTC-05:00", items[2]["note"])
        plan = revised["proof"]["schedule"]
        self.assertEqual(plan["first"]["deadline"], items[0]["note"])
        self.assertEqual(
            [(r["time"], r["count"]) for r in plan["overlaps"]], [("2026-11-01T01:45-05:00", 2)]
        )
        self.assertEqual(self.ask("今天有哪些任务需要我跟踪处理？")["proof"]["agenda"]["late"], 2)
        self.http.assert_not_called()

    def test_schedule_totals_absence_conflict_and_new_evidence_after_reopen(self):
        self.task("T0999999", -1)
        self.task("T2000000")
        for i in range(14):
            self.task(f"T21000{i:02}", 1)
        thursday = NOW + timedelta(days=2, hours=8)
        last = self.task("T2200001", 2, target_at=thursday)
        self.task("T2200002", 2, target_at=thursday)
        self.task("T2300000", 3)
        self.task("T2399999", 1, owner=None)
        first = self.ask(PLAN)
        self.assertEqual(self.listing(first)["count"], 17)
        self.assertEqual(len(first["proof"]["rows"]), 12)
        self.assertEqual(
            first["proof"]["agenda"]["filters"],
            dict(scope="mine", from_on="2026-12-15", through="2026-12-17"),
        )
        plan = first["proof"]["schedule"]
        self.assertEqual([day["count"] for day in plan["days"]], [1, 14, 2])
        self.assertEqual(plan["overlaps"][0]["count"], 2)
        self.assertEqual(first["proof"]["agenda"]["late"], 0)
        adjusted = self.ask(AWAY, first, view={"route": "/tasks", "kind": "tasks"})
        scenario = adjusted["proof"]["schedule"]
        self.assertEqual((scenario["away"], scenario["affected"]), ("2026-12-17", 2))
        self.assertIn("2026-12-16", adjusted["answer"])
        self.assertIn("T2200001", str(scenario["handover"]))
        self.assertEqual(self.listing(adjusted)["count"], 17)
        self.assertEqual(Task.objects.get(pk=last.pk).owner_id, self.me.pk)
        self.assertEqual(Task.objects.get(pk=last.pk).target_at, thursday)
        last.completed_at = NOW
        last.save()
        old = self.call("get", "threads/" + adjusted["work"]["uid"])
        self.assertEqual(old["turns"][-1]["answer"]["proof"]["schedule"]["affected"], 2)
        after = self.ask("重新查询", adjusted)
        self.assertEqual(self.listing(after)["count"], 16)
        self.assertTrue(after["proof"]["changed"])
        self.assertEqual(after["proof"]["schedule"]["affected"], 1)
        reset = self.ask("取消请假假设", after)
        self.assertEqual(reset["proof"]["schedule"]["away"], "")
        self.assertEqual(self.listing(reset)["count"], 16)
        self.assertNotIn("agenda", self.ask(AWAY, reset, carry=False)["proof"])
        self.assertNotIn("agenda", self.ask(AWAY)["proof"])
        self.http.assert_not_called()

    def test_time_ranges_preferences_and_unknown_conditions(self):
        for offset in range(12):
            self.task(f"T30000{offset:02}", offset)
        tomorrow = self.ask("明天我的待办有哪些？")
        self.assertEqual(self.listing(tomorrow)["count"], 1)
        week = self.ask("Plan my work for next week", lang="en", prefs={"order": "time"})
        self.assertEqual(week["proof"]["schedule"]["order"], "time")
        self.assertEqual(week["proof"]["agenda"]["filters"]["from_on"], "2026-12-21")
        self.assertEqual(self.listing(week)["count"], 6)
        self.assertEqual(
            self.ask("Replan by priority", week, lang="en")["proof"]["schedule"]["order"],
            "priority",
        )
        for question in (
            "我未来200天有哪些待办？",
            "我未来三个工作日要处理哪些任务？",
            "2026-02-31 我有哪些工作安排？",
            "我的待办只看空运出口",
        ):
            with self.subTest(question=question):
                self.assertNotIn("agenda", self.ask(question)["proof"])
        self.ask(PLAN, prefs={"actor": 1}, status=400)
        self.ask(PLAN, prefs={"share_counts": "yes"}, status=400)
        self.ask(PLAN, prefs={"order": "importance"}, status=400)

    def test_team_and_private_work_are_distinct_and_grant_bound(self):
        peer = self.member("ops")
        colleague = Membership.objects.get(user=peer, workspace=self.workspace)
        self.task("T4050000")
        self.task("T4050001", owner=colleague)
        self.task("T4050002", owner=None)
        self.assertEqual(self.listing(self.ask(PLAN))["count"], 1)
        team = self.ask("查看团队未来三天的工作量")
        self.assertEqual(self.listing(team)["count"], 3)
        names = [r["name"] for r in team["proof"]["schedule"]["owners"]]
        self.assertEqual(set(names), {self.owner.username, peer.username, "待分配"})
        self.use(peer, self.workspace)
        tools = self.call("get", "assist")["tools"]
        self.assertFalse(set(tools) & {"analyze_profit", "get_team_workload"})
        self.ask("团队今天的工作量", status=403)
        self.ask("重新查询", team, status=404)
        private = self.ask(PLAN)
        self.assertIn("T4050001", private["answer"])
        self.assertNotIn("T4050000", str(private))
        Membership.objects.filter(pk=colleague.pk).update(role="finance", version=2)
        self.ask(AWAY, private, status=404)

    def test_changes_to_one_facet_keep_the_other_planning_conditions(self):
        for offset in range(-1, 5):
            self.task(f"T420000{offset + 1}", offset)
        prefs = {"order": "time"}
        due = self.ask("今天有哪些任务需要我跟踪处理？", prefs=prefs)
        self.assertEqual(self.listing(due)["count"], 2)
        self.assertEqual(due["proof"]["agenda"]["late"], 1)
        first = self.ask("未来 3 个自然日我有哪些待办？", prefs=prefs)
        self.assertEqual(self.listing(first)["count"], 3)
        narrowed = self.ask("只看跟进任务", first)
        self.assertEqual(
            narrowed["proof"]["agenda"]["filters"],
            dict(
                scope="mine",
                from_on="2026-12-15",
                through="2026-12-17",
                nature="task",
                order="time",
            ),
        )
        self.assertEqual(self.listing(narrowed)["count"], 3)
        late = self.ask("只看已逾期的", narrowed)
        self.assertEqual(self.listing(late)["count"], 0)
        self.assertEqual(late["proof"]["agenda"]["filters"]["from_on"], "2026-12-15")
        self.assertEqual(late["proof"]["agenda"]["filters"]["window"], "late")
        reset = self.ask("全部时限", late)
        self.assertEqual(self.listing(reset)["count"], 6)
        changed = self.ask("那明天呢？", reset)
        self.assertEqual(self.listing(changed)["count"], 1)
        self.assertEqual(changed["proof"]["agenda"]["filters"]["nature"], "task")
        self.assertEqual(changed["proof"]["schedule"]["order"], "time")
        again = self.ask("重新查询", changed)
        self.assertEqual(self.listing(again)["count"], 1)
        self.assertFalse(again["proof"]["changed"])
        self.http.assert_not_called()

    def test_first_action_tracks_live_ranking_and_high_priority_cover_beyond_the_preview(self):
        tomorrow = self.task("T4210000", 1)
        for offset in range(14):
            self.task(f"T42101{offset:02}", 1)
        for offset in range(8):
            self.task(f"T42102{offset:02}", 2)
        priority = self.task("T4210999", 2, priority="high")
        ranked = self.ask(PLAN)
        self.assertEqual(self.listing(ranked)["count"], 24)
        first = ranked["proof"]["schedule"]["first"]
        self.assertEqual(first["to"], f"/tasks/{priority.pk}")
        self.assertIn("优先级", first["reason"])
        chronological = self.ask("按到期时间重排", ranked)
        self.assertEqual(self.listing(chronological)["count"], 24)
        first = chronological["proof"]["schedule"]["first"]
        self.assertEqual(first["to"], f"/tasks/{tomorrow.pk}")
        self.assertIn("最早到期", first["reason"])
        self.assertNotIn(priority.number, str(chronological["proof"]["rows"]))
        scenario = self.ask(AWAY, chronological)
        self.assertEqual(scenario["proof"]["schedule"]["affected"], 9)
        first = scenario["proof"]["schedule"]["first"]
        self.assertEqual(first["to"], f"/tasks/{priority.pk}")
        self.assertIn("交接", first["reason"])
        self.assertIn(priority.number, scenario["answer"])
        empty = self.ask("下周我有哪些待办？")
        self.assertEqual(self.listing(empty)["count"], 0)
        self.assertNotIn("first", empty["proof"]["schedule"])
        team = self.ask("查看团队未来三天的工作量")
        self.assertNotIn("first", team["proof"]["schedule"])
        self.http.assert_not_called()

    def test_imprecise_or_disjoint_conditions_do_not_widen_a_plan(self):
        self.task("T4300001")
        self.task("T4300002", 2)
        current = self.ask(PLAN)
        for text in (
            "只看小李的",
            "只看三个工作日内的",
            "只看未来六小时",
            "那本月20号呢？",
            "我的待办只看今天和后天",
            "明天下午我有哪些待办？",
            "哪几项是我未来 2 天和下周的待办？",
            "我的待办今天 15:00 之前的",
            "团队未来三天的空运出口任务",
            "查看团队周末的工作量",
        ):
            with self.subTest(text=text):
                answer = self.ask(text, current)
                self.assertNotIn("agenda", answer["proof"])
                self.assertNotIn("T4300001", answer["answer"])
                current = self.ask("重新查询", answer)
                self.assertEqual(self.listing(current)["count"], 2)
        week = self.ask("What weekday is tomorrow?", lang="en")
        self.assertEqual(week["proof"]["calendar"]["weekday"], "Wednesday")
        consecutive = self.ask("明天和后天我有哪些待办？")
        self.assertEqual(self.listing(consecutive)["count"], 1)
        self.http.assert_not_called()

    def test_business_records_and_amounts_use_the_original_permission_boundary(self):
        customer = self.create("customers", {"name": "Specimen", "terms_days": 35})
        job = self.create(
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNPVG",
                destination="USLAX",
                mode="air",
                direction="export",
                equipment="LOOSE",
                quantity=1,
            ),
        )
        view = {"kind": "shipments", "selected": [{"kind": "shipments", "id": job["id"]}]}
        self.create(
            "charges",
            dict(
                shipment=job["id"],
                direction="AR",
                item="Freight",
                party="Specimen",
                amount="120.00",
                currency="USD",
            ),
        )
        self.create(
            "charges",
            dict(
                shipment=job["id"],
                direction="AP",
                item="Handling",
                party="Account",
                amount="10.00",
                currency="EUR",
            ),
        )
        details = self.ask("这票的情况怎么样？", view=view)
        self.assertIn(job["number"], details["answer"])
        self.assertIn("CNPVG", details["answer"])
        result = self.ask("查找单票 " + job["number"])
        self.assertIn(job["number"], str(result["proof"]["rows"]))
        card = self.ask("看一下这票的客户档案", view=view)
        self.assertIn("Specimen", card["answer"])
        self.assertIn("35", card["answer"])
        profit = self.ask("这票的毛利是多少？", view=view)
        self.assertIn("120.00", profit["answer"])
        self.assertIn("EUR", profit["answer"])
        self.assertIn("USD", profit["answer"])
        self.assertEqual(self.ask("这票有异常吗？", view=view)["agent"]["tool"], "get_exceptions")
        self.use(self.member("ops"), self.workspace)
        self.ask("这票的毛利是多少？", view=view, status=403)
        self.assertNotIn("35 天", self.ask("这票的客户档案", view=view)["answer"])
        self.use(self.owner, self.remote)
        self.assertNotIn("Specimen", str(self.ask("查找单票 " + job["number"])))
        self.http.assert_not_called()

    def test_a_handover_is_an_editable_draft_only(self):
        task = self.task("T8900001")
        draft = self.ask("准备交接任务 T8900001")
        changes = draft["interaction"]["draft"]
        self.assertEqual(changes["action"], "tasks.partial_update")
        self.assertEqual(changes["target"], task.pk)
        self.assertEqual(changes["arguments"], {})
        self.assertFalse(WorkThread.objects.get().proposal)
        self.assertEqual(WorkTurn.objects.count(), 1)
        self.ask("准备交接任务 T8900001", draft, status=400)
        task.refresh_from_db()
        self.assertEqual(task.owner_id, self.me.pk)
        self.assertEqual(task.version, 1)
        self.http.assert_not_called()
