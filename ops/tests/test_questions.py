# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from django.test import override_settings

from ops.billing.models import CollectionAction, FundsOrder
from ops.metrics.views import REPORTS
from ops.models import Audit, Brief, Membership, Payment, Role
from ops.questions.intents import METRICS

from . import test_settlement as settlement
from .test_collection import FollowCase


class Ask:
    def ask(self, text, previous=None, status=200, **options):
        data = dict(question=text, **options)
        if previous:
            data["context"] = previous["proof"]["context"]
        return self.call("post", "assist", data, status)


class AccountQuestions(Ask, FollowCase):
    approved = settlement.Settlement.approved

    def test_bill_and_invoice_shares_keep_separate_directions_currencies_and_reversal_proof(self):
        ar = self.approved(
            [self.charge(), self.charge(1)], issue_on=self.date(-10), due_on=self.date(-3)
        )
        usd = self.bank(ar["lines"][0]["charge"], "40.20")
        self.approved([self.charge(currency="JPY", amount="8")])
        self.charge(direction="AP", amount="49.23")
        job = self.jobs[0]["number"]
        details = self.ask(job + " 账单未结多少？")
        for text in (
            "USD",
            "JPY",
            "应付",
            "预估 49.23",
            "已开立 165.78",
            "未结 125.58",
            "逾期 125.58",
        ):
            self.assertIn(text, details["answer"])
        self.assertNotIn("331.56", details["answer"])
        only = self.ask("只看应付", details)
        self.assertNotIn("应收", only["answer"])
        self.assertNotIn("JPY", only["answer"])
        bill = self.ask(ar["number"], only)
        self.assertIn("331.56", bill["answer"])
        self.assertIn("291.36", bill["answer"])
        self.assertEqual(bill["proof"]["plan"], dict(bill=ar["id"]))
        self.assertIn(self.jobs[1]["number"], str(bill["proof"]["rows"]))
        self.back(usd)
        fresh = self.ask("Check payments and reversals", bill, lang="en")
        self.assertIn("outstanding USD 331.56", fresh["answer"])
        self.assertIn("Reversed", fresh["proof"]["rows"][0]["note"])
        self.assertEqual(fresh["proof"]["rows"][0]["to"], f"/remittances/{usd['id']}")
        again = self.ask(job + " 的应收", fresh)
        self.assertIn("未结 165.78", again["answer"])

    def test_payment_count_distinguishes_one_split_remittance_offset_and_reversal(self):
        ar = self.approved([self.charge(), self.charge(1)], issue_on=self.date(-7))
        initial = self.ask(ar["number"])
        self.assertIn("有效收款 0 笔", self.ask("已经收了几笔？", initial)["answer"])
        fees = [dict(charge=r["charge"], version=r["version"], amount="25.00") for r in ar["lines"]]
        payment = self.create(
            "remittances",
            dict(reference="Group", paid_on=self.date(-4), amount="50.00", items=fees),
        )
        fresh = self.ask("收款笔数", initial)
        self.assertIn("有效收款 1 笔", fresh["answer"])
        self.assertEqual(len([r for r in fresh["proof"]["rows"] if r["label"] == "Group"]), 2)
        advance = self.record(self.approve(self.advance(direction="AR")), day=self.date(-2))
        current = self.call("get", "bills/" + str(ar["id"]))
        line = current["lines"][0]
        self.offset(
            advance, dict(charge=line["charge"], version=line["version"], amount="12.00"), n=-1
        )
        later = self.ask("已经收了几笔？", fresh)
        self.assertIn("有效收款 1 笔，另有有效抵扣 1 笔", later["answer"])
        self.back(payment)
        after = self.ask("How many receipts?", later, lang="en")
        self.assertIn("Active receipts 0 · active offsets 1 · reversed 1", after["answer"])
        self.assertEqual(after["proof"]["to"], "/bills/" + str(ar["id"]))

    def test_duplicate_invoice_reference_asks_for_disambiguation_without_issuing_orders(self):
        a = self.approved(reference="INV-144")
        b = self.approved([self.charge(direction="AP")], reference="INV-144", evidence="Document")
        reply = self.ask('发票 "INV-144" 的余额')
        self.assertIn("选择", reply["answer"])
        self.assertEqual({r["ask"] for r in reply["proof"]["rows"]}, {a["number"], b["number"]})
        self.assertIsNone(reply["proof"]["plan"])
        ans = self.ask(f"直接付款 {b['number']}")
        self.assertIn("仅查询", ans["answer"])
        self.assertFalse(FundsOrder.objects.exists())
        self.assertFalse(CollectionAction.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(Brief.objects.exists())

    @patch("ops.assistant.model_response", side_effect=AssertionError)
    def test_context_cannot_be_replayed_after_role_or_company_change(self, _):
        b = self.approved()
        other = self.member(Role.FINANCE)
        initial = self.ask(b["number"])
        self.ask("来源", context=initial["proof"]["context"] + "a", status=400)
        with patch("django.core.signing.time.time", return_value=9999999999):
            self.ask("来源", initial, 400)
        self.use(self.owner, self.remote)
        self.ask(b["number"], status=400)
        self.ask("余额", initial, 403)
        self.use(other, self.workspace)
        self.ask("余额", initial, 403)
        second = self.ask(b["number"])
        member = Membership.objects.get(user=other)
        member.role = Role.OPS
        member.save(update_fields=["role"])
        self.ask("核对流水", second, 403)
        self.ask(b["number"], status=403)
        self.ask(self.jobs[0]["number"] + " 的应收账款", status=403)


class Reporting(Ask, FollowCase):
    approved = settlement.Settlement.approved

    def checked(self, result, expected=None):
        proof = result["proof"]
        report = proof["report"]
        args = dict(parse_qsl(urlsplit(proof["to"]).query))
        data = self.call("get", "performance", args)
        item = data["current"]["measures"][report["metric"]]
        self.assertEqual(item["value"], report["value"])
        self.assertEqual(item["n"], report["sample"])
        self.assertEqual(data["digest"], report["digest"])
        if expected is not None:
            self.assertEqual(item["value"], expected)
        return args

    def test_source_counts_and_filter_corrections_never_reuse_the_previous_total(self):
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNPVG",
                destination="USJFK",
                mode="air",
                direction="import",
                equipment="LOOSE",
                quantity=1,
                category="food",
                packages=10,
                weight="8.3",
            ),
        )
        question = self.ask("本月票量按运输方式")
        self.assertEqual(self.checked(question, "3")["group"], "mode")
        for text, n in [
            ("只看空运进口，按客户", "1"),
            ("换成海运出口", "2"),
            ("清除筛选", "3"),
            ("上个月呢？", "0"),
        ]:
            question = self.ask(text, question)
            self.checked(question, n)
        fresh = self.ask("本月总票量，空运 PVG 到 JFK，按目的国")
        self.assertEqual(self.checked(fresh, "1")["f_lane"], "CNPVG-USJFK")
        english = self.ask("This month shipment volume by customer", lang="en")
        self.assertEqual(self.checked(english, "3")["group"], "customer")
        records = self.ask("Show sources", english, lang="en")
        self.checked(records, "3")
        self.assertTrue(records["proof"]["report"]["expanded"])
        self.assertEqual(len(records["proof"]["records"]), 3)
        firm = self.ask('近30天客户 "Aster Forwarding" 的总毛重')
        self.assertEqual(self.checked(firm, "8.300")["f_customer"], str(self.customer["id"]))
        self.ask('客户 "not a customer" 票量', status=400)
        self.ask("排除海运看票量", status=400)
        self.ask("空运和铁路票量", status=400)
        self.ask("2026-02-30 的票量", status=400)

    def test_currency_clarification_and_role_filtered_report_values(self):
        self.approved(issue_on=self.date(-10), due_on=self.date(-1))
        self.approved(
            [self.charge(currency="JPY", amount="200")],
            issue_on=self.date(-9),
            due_on=self.date(-2),
        )
        unclear = self.ask("按往来单位看逾期应收")
        self.assertNotIn("report", unclear["proof"])
        self.assertTrue({"JPY", "USD"} <= set(unclear["proof"]["options"]))
        yen = self.ask("JPY", unclear)
        self.checked(yen, "200")
        usd = self.ask("改看美元", yen)
        self.checked(usd, "165.78")
        self.ask("美元和日元应收合计", status=400)
        self.use(self.member(Role.OPS), self.workspace)
        self.ask("按往来方看美元应付", status=403)
        self.ask("按客户分析建议采纳率", status=403)
        self.ask("只看空运", yen, status=403)
        r = self.ask("本月票量按流向")
        self.assertTrue(r["proof"]["to"].startswith("/performance?"))
        self.checked(r, "2")

    def test_followup_buckets_match_signed_balances_at_inclusive_boundaries(self):
        for n in (0, 1, 30, 31, 60, 61, 90, 91):
            self.issue(ref=f"AR{n}", n=-n, amount=str(n + 1))
        self.issue(ref="VENDOR", n=-91, amount="313.45", direction="AP")
        r = self.ask("今日应收账龄按客户")
        for question, key, value in (
            ("未逾期的", "current", "1.00"),
            ("1到30天", "late30", "33.00"),
            ("31–60 days", "late60", "93.00"),
            ("61-90 天", "late90", "153.00"),
            ("超过90天的", "older", "92.00"),
            ("Overdue payables over 90 days", "older", "313.45"),
        ):
            r = self.ask(question, r)
            scope = self.checked(r, value)
            self.assertEqual(scope["metric"], key)
            self.assertEqual(scope["group"], "customer")
            self.assertEqual(scope["report"], "payable_age" if "payables" in question else "aging")
        for text in ("逾期91天以上", "逾期超过15天", "30–60天", "90天及以上", "1-30天和31-60天"):
            self.ask(text, r, status=400)

    def test_clear_one_dimension_keeps_others_and_asks_if_the_replacement_conflicts(self):
        r = self.ask("本月海运出口票量按客户")
        under = self.ask("去掉运输方式限制", r)
        scope = self.checked(under, "2")
        self.assertNotIn("f_mode", scope)
        self.assertEqual(scope["f_direction"], "export")
        self.ask("所有方向，只看进口", r, status=400)
        ambiguous = self.ask("改成按国家分组", r)
        self.assertNotIn("report", ambiguous["proof"])
        self.assertEqual(ambiguous["proof"]["options"], ["改成按起运国", "改成按目的国"])
        for option, key in zip(
            ambiguous["proof"]["options"], ("from_country", "to_country"), strict=True
        ):
            confirmed = self.checked(self.ask(option, ambiguous), "2")
            self.assertEqual(confirmed["group"], key)
            self.assertEqual(confirmed["f_direction"], "export")
        first = self.ask('客户 "Aster Forwarding" 本月票量按国家')
        picked = self.checked(self.ask(first["proof"]["options"][1], first), "2")
        self.assertEqual(
            (picked["group"], picked["f_customer"]), ("to_country", str(self.customer["id"]))
        )
        unrecognized = self.ask("Show my travel allowance", r, lang="en")
        self.assertNotIn("report", unrecognized["proof"])
        self.assertFalse(unrecognized["proof"]["rows"])
        self.assertNotIn(self.party, str(unrecognized))
        self.checked(self.ask("刷新", unrecognized), "2")
        self.ask("只看应收超过1000", r, status=400)

    def test_allowlist_and_eta_denominator(self):
        measures = {r.key + "." + m.key for r in REPORTS for m in r.measures}
        self.assertFalse(set(METRICS) - measures)
        value = self.ask("近30天到达准点率按承运人")
        self.checked(value)
        self.assertIsNone(value["proof"]["report"]["value"])
        self.assertIn("样本不足", value["answer"])
        for raw, signal in [
            ("空运订舱确认率", "confirmed"),
            ("航班数", "flights"),
            ("海运订舱成功率", "acceptance"),
            ("本周逾期任务按负责人", "overdue"),
            ("本月报价转化率按客户", "conversion"),
        ]:
            r = self.ask(raw)
            self.assertEqual(self.checked(r)["metric"], signal)

    @override_settings(OPENAI_API_KEY="not-used-in-contract-tests")
    @patch("ops.assistant.model_response")
    def test_model_can_name_only_authorized_metrics_without_business_record_context(self, provider):
        self.call("post", "team", {"action": "ai", "active": True})
        provider.return_value = dict(metric="volume.jobs", group="mode")
        q = "本月运营报表有多少出运业务"
        result = self.ask(q, mode="openai")
        self.checked(result, "2")
        self.assertEqual(provider.call_args.args[1], dict(question=q))
        self.assertNotIn(self.party, str(provider.call_args))
        self.assertTrue(Audit.objects.filter(action="report_intent").exists())
        provider.return_value = dict(metric="unknown", group="unknown")
        vague = self.ask("其他运营报表", result, mode="openai")
        self.assertNotIn("report", vague["proof"])
        self.assertEqual(vague["proof"]["title"], "确认指标")
        self.checked(self.ask("只看空运", vague), "0")
        provider.return_value = dict(metric="volume.jobs", group="mode", amount=200)
        self.ask(q, mode="openai", status=502)
        self.use(self.member(Role.OPS), self.workspace)
        provider.return_value = dict(metric="profit.profit", group="mode")
        self.ask(q, mode="openai", status=502)
        self.assertNotIn("profit.profit", str(provider.call_args.kwargs))

    def test_periods_and_follow_up_prompts_have_verifiable_filters(self):
        for text in [
            "按客户查上上月票数",
            "去年同期票量",
            "上年同比毛利",
            "本月和去年票量",
            "本月与2026-02票量",
            "一季度按客户票数",
            "2026-02-01或2026-01-01的票量",
            "过去两个月的毛利",
        ]:
            self.ask(text, status=400)
        period = self.checked(self.ask("2024年铁路票量按目的地国家"))
        self.assertEqual(
            [period[k] for k in ("from_on", "through", "f_mode", "group")],
            ["2024-01-01", "2024-12-31", "rail", "to_country"],
        )
        case = self.ask(
            "How many shipments from 2025-02-10 to 2025-02-16 by origin country?", lang="en"
        )
        values = self.checked(case)
        self.assertEqual(
            [values[k] for k in ("from_on", "through", "group")],
            ["2025-02-10", "2025-02-16", "from_country"],
        )
        for option in case["proof"]["options"]:
            self.checked(self.ask(option, case, lang="en"))
        modified = self.ask("本月", case)
        total = self.checked(modified, "2")
        self.assertEqual(total["group"], "from_country")
        self.assertNotEqual(total["through"], values["through"])
        changed = self.checked(self.ask("换成按签收日，按运输方式", modified))
        self.assertEqual((changed["group"], changed["by"]), ("mode", "deliver"))
        self.ask("客户ASTRA的票量", status=400)
        self.ask("USD 票量", status=400)

    def test_new_records_and_single_source_currency_are_recomputed(self):
        b = self.approved(issue_on=self.date(-1), due_on=self.date())
        current = self.ask("按往来方查询本月应收余额")
        self.assertEqual(self.checked(current, "165.78")["currency"], "USD")
        self.bank(b["lines"][0]["charge"], "10")
        latest = self.ask("重新核对", current)
        self.checked(latest, "155.78")
        self.assertNotEqual(
            current["proof"]["report"]["digest"], latest["proof"]["report"]["digest"]
        )
        job = self.jobs[0]["number"]
        details = self.ask(job + " 的应收账单")
        self.assertIn("155.78", self.ask("来源", details)["answer"])
        self.checked(self.ask("本月应收", details), "155.78")

    @override_settings(OPENAI_API_KEY="not-used-in-contract-tests")
    @patch("ops.assistant.model_response")
    def test_customer_email_requests_never_include_bill_or_reporting_context(self, provider):
        self.call("post", "team", {"action": "ai", "active": True})
        b = self.approved()
        text = "写一封邮件给客户，引用 " + b["number"] + " 以及预计业务毛利"
        self.ask(text, mode="openai", status=400)
        self.ask("本月应付款项通知", mode="openai", status=400)
        provider.assert_not_called()
        bill = self.ask(b["number"])
        provider.return_value = "Checked"
        response = self.ask(text, bill, mode="openai", shipment=self.jobs[0]["id"])
        self.assertNotIn("proof", response)
        records = provider.call_args.args[1]["records"]
        self.assertNotIn("165.78", str(records))
        self.assertNotIn(b["number"], str(records))
        self.assertNotIn("job_profit", records)
        self.assertNotIn("charges", records)
        self.assertNotIn("context", provider.call_args.args[1])


class Clarification(Ask, FollowCase):
    @override_settings(OPENAI_API_KEY="not-used-in-contract-tests")
    @patch("ops.assistant.model_response", side_effect=AssertionError)
    @patch("ops.assistant.overview", side_effect=AssertionError)
    def test_unknown_requests_do_not_send_or_return_an_office_summary(self, _, provider):
        self.issue()
        self.call("post", "team", {"action": "ai", "active": True})
        for message in (
            "明天天气怎样",
            "Who's coming to lunch?",
            "列出未支持的业务",
            "供应商余额预测",
        ):
            answer = self.ask(message, mode="openai")
            self.assertEqual(answer["mode"], "local")
            self.assertFalse(answer["sources"])
            self.assertNotIn("165.78", str(answer))
            self.assertNotIn(self.party, str(answer))
            self.assertTrue(answer["proof"]["options"])
            self.assertFalse(answer["proof"]["context"])
        provider.assert_not_called()
        self.assertFalse(Audit.objects.filter(action="model_answer").exists())

    def test_mixed_asks_must_not_silently_become_inclusive_or_current(self):
        for message in (
            "本月非海运毛利",
            "本月不是进口的票量",
            "请看上月应收，排除逾期",
            "How many shipments other than exports?",
            "Import shipments worth more than 1000",
            "Pay overdue receivables now",
            "本月签收量大于100票的客户票量",
            "本月应付与去年同比",
        ):
            with self.subTest(message=message):
                self.ask(message, status=400)
        self.assertFalse(Payment.objects.exists())

    def test_cargo_mail_and_overview_requests_are_separate(self):
        outcome = self.ask("空运邮件货票量")["proof"]["report"]
        self.assertEqual(outcome["scope"]["f_category"], "mail")
        self.assertEqual(outcome["scope"]["f_mode"], "air")
        for message, language in (
            ("今天优先处理什么？", "zh"),
            ("What needs attention today?", "en"),
        ):
            overview = self.ask(message, lang=language)
            self.assertNotIn("proof", overview)
            self.assertIn("open shipments" if language == "en" else "活跃业务", overview["answer"])
