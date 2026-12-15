# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from django.test import override_settings

from ops.models import Role

from . import test_sea_bills as bills
from .air import AirCase
from .containers import BoxCase
from .test_brokerage import BrokerActions
from .test_carriage import CarriageCase
from .test_credit_control import Control
from .test_questions import Ask
from .trade import TradeCase


def evidence(reply):
    return str(reply["proof"]["rows"] + reply["proof"].get("records", []))


class AirTransit(Ask, AirCase):
    @override_settings(OPENAI_API_KEY="unused-in-contract-tests")
    @patch("ops.assistant.model_response", side_effect=AssertionError)
    def test_ask_after_air_schedule_change_omits_old_timing_until_confirmed(self, external):
        self.call("post", "team", {"action": "ai", "active": True})
        self.setup_file(2)
        a = self.flight("PN301", "PVG", "DOH", 3, 12)
        b = self.flight("PN302", "DOH", "FRA", 15, 22)
        self.flight("PN303", "DOH", "FRA", 20, 30)
        order = self.book([a, b])
        first = self.ask("HAWB PF1A 什么时候到？")
        self.assertIn("未全数确认", first["answer"])
        self.assertNotIn("ETA", evidence(first))
        self.act(order, "accept", {"evidence": "OK 34"})
        second = self.ask("改期和分批进度", first)
        self.assertTrue(second["proof"]["changed"])
        for key in ("PN301", "PN302", "ETA ", "+0800", "12 / 12"):
            self.assertIn(key, evidence(second))
        self.assertNotIn("PF1B", evidence(second))
        data = dict(operation="reschedule", arrive=self.t(14), evidence="Delay of PN301")
        change = self.act(a, "impact", data)["preview"]["options"][0]["values"]
        self.act(a, "apply", change)
        revised = self.ask("运输进度", second)
        self.assertIn("改配待核", revised["answer"])
        self.assertTrue(revised["proof"]["changed"])
        self.assertIn("空运批次", revised["proof"]["notes"][0])
        self.assertNotIn("ETA", evidence(revised))
        self.assertNotIn("+0800", evidence(revised))
        cases = self.ask("有哪些异常和待办？", revised)
        self.assertIn("待办 1 项", cases["answer"])
        self.assertTrue(any(r["to"].startswith("/tasks/") for r in cases["proof"]["rows"]))
        for text in ("有哪些任务？", "有哪些待办？", "Which tasks?", "Which exceptions and tasks?"):
            tasks = self.ask(text, revised)
            self.assertEqual(tasks["proof"]["shipment"], cases["proof"]["shipment"])
            self.assertIn("待办 1 项", tasks["answer"])
        personal = self.ask("今天有哪些任务需要我跟踪处理？", revised)["proof"]
        self.assertEqual(personal["agenda"]["filters"], {"scope": "mine", "window": "due"})
        self.assertIn("不限于所选单票", personal["notes"][0])
        public = self.ask("草拟客户进度邮件", cases, mode="openai")
        self.assertIn("正在核实", public["answer"])
        self.ask("改成别的", public, 400, mode="openai")
        self.ask("HAWB BAD", status=400, mode="openai")
        safe = self.ask("起草客户进度邮件，加上所有账单与未付余额", public, mode="openai")
        self.assertIn("客户进度草稿", safe["proof"]["title"])
        self.assertNotIn("应付", safe["answer"])
        for key in ("ETA", "PN30", "PF1A", "Mirasol", "改配", "OK 34", "Delay of"):
            self.assertNotIn(key, public["answer"])
        external.assert_not_called()
        opts = self.act(order, "replan", {"earliest": self.t(1), "latest": self.t(32)})["preview"][
            "options"
        ]
        self.act(order, "replace", {**opts[0]["values"], "evidence": "New connection"})
        last = self.ask("Check ETA and flights", public, lang="en")
        self.assertIn("PN303", evidence(last))
        self.assertNotIn("PN302", evidence(last))
        self.assertTrue(last["proof"]["changed"])
        self.assertIn("Planned arrival", last["answer"])
        self.assertFalse(self.ask("运输进度", last)["proof"]["changed"])


class SeaTransit(Ask, BoxCase):
    loading = bills.BillTests.loading

    def test_expired_delivery_order_and_actual_terminal_exit_are_not_a_delivery(self):
        self.lane["direction"] = "import"
        self.service = self.sailing()
        j, r, u = self.loading(direct=True, hbl="")
        b = self.draft(r)
        self.proofed(b, flow="receive")
        self.advance(j, "departed")
        self.move(u, "land", 0)
        self.advance(j, "arrived")
        self.issue(b, clause="received", issued_at=self.when(-19))
        self.order(b, valid_until=self.when(-1))
        first = self.ask("箱号 CSQU3054383 可以提货了吗？")
        self.assertIn("放货指令已到期", evidence(first))
        self.assertIn("目的地放行节点", first["answer"])
        self.assertIn("主单放货", first["answer"])
        self.assertNotIn("分单放货", first["answer"])
        self.assertIn(b["link"], evidence(first))
        self.act(b, "recall", self.proof(-1))
        self.order(b, n=-1, order="Clear-2")
        self.advance(j, "cleared")
        self.move(u, "out", 0)
        second = self.ask("再核实交接", first)
        self.assertIn("已出场", evidence(second))
        self.assertNotIn("已到期", evidence(second))
        self.assertIn("未签发放货指令", second["answer"])
        self.assertNotIn("整票已签收", second["answer"])
        self.assertTrue(second["proof"]["changed"])
        self.assertIn("海运与放货单", second["proof"]["notes"][0])
        self.tally(u)
        self.advance(j, "delivered")
        last = self.ask("运输进度", second)
        self.assertIn("整票已签收", last["answer"])
        self.assertIn("已拆箱", evidence(last))
        self.assertIn(u["link"], evidence(last))
        self.assertIn("签收日", self.ask("草拟客户进度邮件", last)["answer"])


class Delivery(Ask, CarriageCase):
    def test_elapsed_plan_without_arrival_does_not_claim_that_the_cargo_was_late_or_received(self):
        self.job("parcel", "domestic", True)
        self.advance("booked")
        report = self.ask("运单号 MBL-142 到港了吗")
        self.assertIn("已过计划到达日", report["answer"])
        self.assertIn("尚无整票到达凭据", report["answer"])
        self.assertNotIn("晚到", report["answer"])
        self.assertIn("正在核实", self.ask("草拟客户进度邮件", report)["answer"])

    def test_partial_signature_and_pause_never_imply_final_delivery(self):
        self.job("air", "import", True)
        r = self.setup_order("Final")
        for stage in ("booked", "departed", "arrived", "cleared"):
            self.advance(stage)
        self.pickup(r)
        self.move(r, "issue", 8, incident="refusal")
        paused = self.ask("跟踪号 E-414 交接了吗？")
        self.assertIn("承运交接暂停", paused["answer"])
        self.assertNotIn("预计交接", evidence(paused))
        self.move(r, "recover", 9, forecast=self.at(13))
        self.pod(r, 10, pieces=2)
        partial = self.ask("签收进度", paused)
        self.assertTrue(partial["proof"]["changed"])
        self.assertIn("实收 2 / 7", evidence(partial))
        self.assertIn("待收 5 件", evidence(partial))
        self.assertIn("整票实际到达", partial["answer"])
        self.assertNotIn("整票已签收", partial["answer"])
        self.pod(r, 11, receipt="POD-2", pieces=5)
        completed = self.ask("Delivery status", partial, lang="en")
        self.assertIn("Shipment delivered", completed["answer"])
        self.assertIn("Received 7 / 7", evidence(completed))
        self.assertIn("Received in full", evidence(completed))


class ReleaseReview(Ask, Control, BrokerActions, TradeCase):
    def test_broker_signoff_and_credit_hold_are_distinct_no_financials_in_transport_answer(self):
        self.reviewer = self.member(Role.FINANCE)
        j = self.job(consol=self.service["id"], booking="Ready")
        c = self.appoint(j)
        self.advance(j, "booked")
        self.advance(j, "loaded")
        self.collect(j, c)
        self.filing(c)
        self.receipt(c)
        first = self.ask(j["number"] + " 关务放行了吗？")
        self.assertIn("放行待复核", evidence(first))
        self.assertNotIn("已核实放行", evidence(first))
        self.verify_notice(c)
        self.live(self.owner_org, kind="hold")
        self.use(self.member(Role.OPS), self.workspace)
        second = self.ask("核实放行和交接", shipment=j["id"])
        self.assertIn("已核实放行", evidence(second))
        self.assertIn("待财务复核", evidence(second))
        for key in ("Review 404", "USD", "100.00", "Updated terms"):
            self.assertNotIn(key, str(second))
        self.assertIn(c["link"], evidence(second))
        self.assertNotIn("查看本票收付", second["proof"]["options"])
