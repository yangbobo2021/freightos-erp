# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only provider transport is simulated. Exercise the assistant, receipts and stored workspace."""

from uuid import uuid4

import httpx
from django.test import override_settings

from ops.dialogue.models import WorkThread, WorkTurn
from ops.models import Enquiry, Membership, Task

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import Questions, goal, proposed, review

EXACT = "打开客户询价视图。"
START = dict(selection=[], subject="shipments", page={"route": "/explore"})


@override_settings(**SETTINGS)
class ViewPlanning(Questions, AgentCase):
    def plan(self, question, selection_key, *, text="", lang="zh", **kwargs):
        self.http.return_value = proposed(goal("open", "view." + selection_key, text=text))
        return self.query(question, lang=lang, **kwargs)

    def test_model_selects_the_workspace_not_the_object_or_a_generic_read(self):
        key = uuid4()
        reply = self.plan(EXACT, "rfqs", key=key, **START)
        self.assertEqual(reply, self.query(EXACT, key=key, **START))
        self.assertEqual(self.http.call_count, 1)
        self.assertEqual(self.context()["current_view"], "view.explore")
        labels = self.context()["views"]
        self.assertEqual(labels["view.rfqs"], "客户询价")
        self.assertIn("view.inbox", labels)
        self.assertIn("view.analysis.inbox", labels)
        self.assertIn("estimated_revenue", self.context()["measures"]["profit"])
        self.assertIn("view.report.profit", labels)
        self.assertIn("阶段", self.context()["view_context"]["view.ownership.analysis"])
        self.assertIn("当前责任人", self.context()["view_context"]["view.report.tasks"])
        self.assertNotIn("/rfqs", str(labels))
        self.assertNotIn("view.work.rail-orders", labels)
        self.assertEqual(reply["agent"]["tool"], "open_view")
        self.assertEqual(reply["agent"]["pending"], 0)
        self.assertEqual(reply["agent"]["goals"][0]["proposed_view"], "rfqs")
        self.assertEqual(reply["agent"]["goals"][0]["binding"], "label")
        expected = dict(route="/rfqs", kind="inbox", destination="rfqs")
        self.assertEqual(reply["interaction"]["view"], expected)
        self.assertEqual(reply["proof"]["to"], "/rfqs")
        self.assertEqual(reply["interaction"]["operations"], [{"op": "open", "view": "rfqs"}])
        self.assertEqual(WorkThread.objects.get().view, expected)
        self.assertEqual(WorkTurn.objects.get().reply["interaction"]["view"], expected)
        self.assertEqual(reply["model_call"]["status"], "returned")
        self.assertEqual(reply["mode"], "bigmodel")
        self.assertFalse(Enquiry.objects.exists() or Task.objects.exists())

    def test_page_suffixes_preserve_menus_and_qualified_choices_can_be_asked_again(self):
        for question, key, route in [
            ("打开单票业务视图。", "shipments", "/shipments"),
            ("打开业务视图。", "explore", "/explore"),
            ("打开单票分析视图。", "analysis.shipments", "/explore"),
        ]:
            with self.subTest(question=question):
                reply = self.plan(question, key, **START)
                self.assertEqual(reply["agent"]["pending"], 0)
                self.assertEqual(reply["interaction"]["view"]["destination"], key)
                self.assertEqual(reply["interaction"]["view"]["route"], route)
        wrong = self.plan("打开单票业务视图。", "analysis.shipments", **START)
        self.assertNotIn("interaction", wrong)
        for phrase, suggested, lang in [
            ("Open Workflows", "rules", "en"),
            ("打开海运订舱", "work.ocean-bookings", "zh"),
            ("打开客户服务工单", "report.cases", "zh"),
        ]:
            reply = self.plan(phrase, suggested, lang=lang, **START)
            self.assertNotIn("interaction", reply)
            choices = reply["agent"]["goals"][0]["destinations"]
            self.assertEqual(len(choices), 2)
            for option in choices:
                with self.subTest(choice=option["title"]):
                    request = ("Open " if lang == "en" else "打开") + option["title"]
                    key = option["view"]["destination"]
                    follow = self.plan(request, key, lang=lang, **START)
                    self.assertEqual(follow["agent"]["pending"], 0)
                    self.assertEqual(follow["interaction"]["view"], option["view"])

    def test_a_paraphrase_needs_the_operational_view_and_not_a_single_average(self):
        phrase = "请带我去查看任务流转耗时的地方。"
        wrong = self.plan(phrase, "metric.tasks.elapsed", text=phrase)
        self.assertEqual(wrong["agent"]["goals"][0]["reason"], "view_mismatch")
        self.assertNotIn("interaction", wrong)
        direct = self.plan(phrase, "ownership.analysis")
        self.assertEqual(direct["agent"]["goals"][0]["evidence"], "passage")
        self.assertEqual(direct["agent"]["goals"][0]["subject"], phrase)
        self.assertEqual(direct["agent"]["goals"][0]["binding"], "semantic")
        self.assertEqual(direct["interaction"]["view"]["filters"], dict(tab="analysis"))
        metric = self.plan("打开待办与异常的平均处理用时", "metric.tasks.elapsed")
        self.assertEqual(
            metric["interaction"]["view"]["filters"], dict(report="tasks", metric="elapsed")
        )

    def test_the_original_passage_controls_scope_even_if_the_model_drops_a_qualifier(self):
        for user, key, echo in [
            ("打开上海的客户询价", "rfqs", "客户询价"),
            ("打开客户询价中仅看待审核", "rfqs", ""),
            ("打开今天收到的客户问价", "rfqs", "客户问价"),
            ("Open customer enquiries for Shanghai", "rfqs", "Open customer enquiries"),
            ("打开客户询价。", "inbox", "打开委托收件箱"),
        ]:
            with self.subTest(user=user):
                response = self.plan(user, key, text=echo)
                self.assertNotIn("interaction", response)
                row = response["agent"]["goals"][0]
                self.assertEqual(row["subject"], user)
                self.assertIn(row["reason"], {"view_conditions", "view_mismatch"})

    def test_provider_can_recognise_free_word_order_without_a_known_command_prefix(self):
        for text, key, lang in [
            ("麻烦把客户询价那一页调出来", "rfqs", "zh"),
            ("我得去停留分析那边看看", "ownership.analysis", "zh"),
            ("I'd like the customer enquiries workspace.", "rfqs", "en"),
        ]:
            response = self.plan(text, key, lang=lang)
            row = response["agent"]["goals"][0]
            self.assertEqual(row["status"], "grounded", row)
            self.assertEqual(row["binding"], "semantic")
            self.assertEqual(response["interaction"]["view"]["destination"], key)
        for text in [
            "客户询价是什么",
            "客户询价有多少",
            "先别调出客户询价",
            "换个页面",
            "客户询价和委托收件箱一起",
        ]:
            response = self.plan(text, "rfqs")
            self.assertNotIn("interaction", response)
            self.assertGreater(response["agent"]["pending"], 0)

    def test_paraphrase_and_unrelated_modules_preserve_the_typed_operation(self):
        samples = [
            ("请带我去接收新客户运价需求的地方", "rfqs", "接收新客户运价需求的地方", "/rfqs", "zh"),
            ("切到委托收件箱。", "inbox", "", "/inbox", "zh"),
            ("打开待询运价的客户询价。", "rfqs.source", "", "/rfqs?stage=source", "zh"),
            ("打开客户询价 · 待核对", "rfqs.review", "", "/rfqs?stage=review", "zh"),
            ("请打开空运订舱作业", "work.air-bookings", "", "/work/air-bookings", "zh"),
            ("进入海运订舱报表", "report.ocean", "", "/analytics?report=ocean", "zh"),
            ("帮我打开停留分析", "ownership.analysis", "", "/responsibilities?tab=analysis", "zh"),
            (
                "请打开业务毛利报表的待开净收入",
                "metric.profit.estimated_revenue",
                "",
                "/analytics?report=profit&metric=estimated_revenue",
                "zh",
            ),
            ("Open the customer enquiries page.", "rfqs", "", "/rfqs", "en"),
            ("Switch to Shipments", "shipments", "", "/shipments", "en"),
            ("Take me to the supplier matching screen", "payables", "", "/payables", "en"),
        ]
        for text, key, source, path, lang in samples:
            with self.subTest(text=text):
                reply = self.plan(text, key, text=source, lang=lang)
                row = reply["agent"]["goals"][0]
                self.assertEqual(row["status"], "grounded", row)
                self.assertEqual(row["navigation"]["destination"], key)
                self.assertEqual(reply["proof"]["to"], path)
                self.assertEqual(reply["agent"]["tool"], "open_view")
                self.assertEqual(reply["interaction"]["view"], row["navigation"])
        self.assertEqual(self.http.call_count, len(samples))

    def test_model_list_choice_cannot_silently_erase_freight_conditions(self):
        for text, lang, filters in [
            ("打开空运出口单票", "zh", {"mode": "air", "direction": "export"}),
            ("Open ocean import shipments", "en", {"mode": "ocean", "direction": "import"}),
            (
                "打开海运进口危险品单票",
                "zh",
                {"mode": "ocean", "direction": "import", "category": "hazardous"},
            ),
        ]:
            result = self.plan(text, "shipments", lang=lang, **START)
            row = result["agent"]["goals"][0]
            self.assertEqual(row["status"], "grounded", row)
            self.assertEqual(row["binding"], "filtered")
            self.assertEqual(row["reads"][0]["tool"], "adjust_view")
            self.assertEqual(result["interaction"]["view"]["filters"], filters)
            self.assertEqual(result["interaction"]["view"]["kind"], "shipments")
        for text in [
            "打开空运出口询价列表",
            "打开海运进口上海单票",
            "打开空运出口单票，但不含危险品",
        ]:
            result = self.plan(text, "shipments", **START)
            self.assertNotIn("interaction", result)
            self.assertEqual(result["agent"]["goals"][0]["status"], "pending")

    def test_ambiguous_unavailable_or_unverified_conditions_never_change_the_page(self):
        for text, key, reason in [
            ("打开空运订舱", "work.air-bookings", "choice"),
            ("打开海运订舱", "report.ocean", "choice"),
            (EXACT, "inbox", "mismatch"),
            ("不要打开客户询价视图。", "rfqs", "conditions"),
            ("客户询价从哪里打开？", "rfqs", "conditions"),
            ("打开今天从深圳发出的客户询价", "rfqs", "conditions"),
            ("打开待询运价的客户询价。", "rfqs", "mismatch"),
            ("打开客户询价 E10008", "rfqs", "conditions"),
            ("打开外部站点", "https://example.test", "unknown"),
            ("打开铁路委托", "work.rail-orders", "unknown"),
            ("打开运单费用核对", "air-charges", "selection"),
        ]:
            with self.subTest(text=text):
                reply = self.plan(text, key, text=text.removeprefix("打开"))
                self.assertNotIn("interaction", reply)
                row = reply["agent"]["goals"][0]
                self.assertEqual(row["reason"], "view_" + reason, row)
                if reason == "choice":
                    self.assertEqual(len(row["destinations"]), 2)
                    self.assertTrue(all("route" in c["view"] for c in row["destinations"]))
                if reason == "selection":
                    self.assertIn("航空档案", reply["answer"])
                if reason == "unknown":
                    self.assertNotIn(key, str(reply))
        self.assertFalse(Enquiry.objects.exists())

    def test_legacy_proposal_preserves_what_the_provider_actually_selected(self):
        for key in ("adjust_view", "get_enquiry_status", "get_enquiries", "rfq.process"):
            with self.subTest(key=key):
                self.http.return_value = proposed(goal("open", key))
                reply = self.query(EXACT, **START)
                row = reply["agent"]["goals"][0]
                self.assertEqual(row["binding"], "directory")
                self.assertEqual(row["proposed_tool"], key)
                self.assertEqual(reply["interaction"]["view"]["destination"], "rfqs")
                self.assertNotIn("proposed_view", row)

    def test_an_unbound_open_is_neither_a_record_read_nor_an_operational_entry(self):
        for text, key in [
            ("打开一个未命名的询价快照", "do.rfqs.source"),
            ("能帮我随便看看吗", "get_enquiries"),
            ("我想看看", "rfq.process"),
        ]:
            with self.subTest(key=key):
                self.http.return_value = proposed(goal("open", key))
                reply = self.query(text, **START)
                self.assertNotIn("interaction", reply)
                row = reply["agent"]["goals"][0]
                self.assertEqual(row["status"], "pending")
                self.assertFalse(row["reads"])
                self.assertFalse(row["cards"])

    def test_mixed_requests_keep_each_source_and_never_navigate_twice(self):
        self.http.return_value = proposed(
            goal("open", "view.rfqs"), goal("read", "get_business_calendar", part=2)
        )
        reply = self.query(EXACT + "\n今天是几号？", **START)
        self.assertEqual(reply["agent"]["pending"], 0)
        self.assertEqual(reply["interaction"]["view"]["route"], "/rfqs")
        self.assertEqual(
            [r["reads"][0]["tool"] for r in reply["agent"]["goals"]],
            ["open_view", "get_business_calendar"],
        )
        self.http.return_value = proposed(
            goal("open", "view.rfqs"), goal("open", "view.inbox", part=2)
        )
        reply = self.query(EXACT + "\n打开委托收件箱。", **START)
        self.assertNotIn("interaction", reply)
        self.assertEqual(
            [r["navigation"]["route"] for r in reply["agent"]["goals"]], ["/rfqs", "/inbox"]
        )
        self.http.return_value = proposed(goal("open", "view.rfqs"))
        reply = self.query(EXACT + "\n但只要上海的。", **START)
        self.assertNotIn("interaction", reply)
        self.assertGreater(reply["agent"]["pending"], 0)
        self.http.side_effect = [proposed(goal("open", "view.rfqs")), review((False, "不完整"))]
        reply = self.query(EXACT, review=True, **START)
        self.assertNotIn("interaction", reply)
        self.assertGreater(reply["agent"]["pending"], 0)

    def test_restoration_after_role_change_does_not_disclose_the_old_destination(self):
        key = uuid4()
        reply = self.plan(EXACT, "rfqs", key=key, **START)
        Membership.objects.filter(pk=self.me.pk).update(role="finance", version=self.me.version + 1)
        value = self.call("get", "threads/" + reply["work"]["uid"], status=404)
        self.assertNotIn("/rfqs", str(value))
        self.query(EXACT, key=key, status=404, **START)

    def test_outage_is_an_explicit_local_fallback_and_never_a_model_pass(self):
        self.http.side_effect = httpx.ConnectTimeout("offline")
        reply = self.query(EXACT, **START)
        self.assertTrue(reply["degraded"])
        self.assertEqual(reply["mode"], "local")
        self.assertEqual(reply["agent"]["goals"][0]["binding"], "offline")
        self.assertEqual(reply["interaction"]["view"]["route"], "/rfqs")
        self.assertEqual(self.http.call_count, 1)
