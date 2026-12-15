# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.models import Audit, Charge

from .test_explore import ExploreCase


class CompositeViews(ExploreCase):
    def ask(self, question, status=200, view=None, **other):
        return self.call(
            "post", "assist", dict(question=question, work=dict(view=view or {}), **other), status
        )

    def test_combine_air_export_no_active_pod_and_customer_aggregation_in_both_languages(self):
        target = self.jobs[self.air("CRANE", weight="310.35")]
        self.air("THRESHOLD", weight="300")
        self.air("SMALL", weight="29.8")
        self.air("IMPORT", direction="import", weight="420")
        done = self.jobs[self.air("HANDED", weight="540")]
        self.create(
            "documents", dict(kind="pod", shipment=done["id"], text="Signed by the dock manager")
        )
        for text in (
            "找出空运出口单票，毛重超过 300 公斤且缺少签收单，按客户分组，汇总毛重，用柱状图展示",
            "找出毛重超过 300 公斤、缺签收单的空运出口单票，按客户分组，汇总毛重，用柱状图展示",
            "Show air export shipments where weight > 300 kg and no proof of delivery, group by customer, sum weight, plot bar chart",
        ):
            with self.subTest(text=text):
                result = self.ask(text, lang="en" if text.startswith("Show") else "zh")
                answer = result["interaction"]
                self.assertEqual(answer["level"], 2)
                self.assertEqual([x["id"] for x in result["sources"]], [target["id"]])
                self.assertEqual(answer["view"]["group"], ["customer_name"])
                self.assertEqual(answer["view"]["definition"]["chart"], "bar")
                self.assertIn("310.35 kg", result["answer"])
                details = self.explore(answer["view"], digest=answer["result"]["digest"])
                self.assertEqual(
                    details["counts"], dict(population=7, matched=1, excluded=6, missing=0)
                )
                self.assertEqual(details["groups"][0]["values"]["customer_name"], self.party)

    def test_charge_direction_currency_and_rate_basis_are_part_of_each_comparison(self):
        line = self.charge(amount="120.04")
        self.charge(amount="120")
        self.charge(amount="120.04", currency="EUR")
        self.charge(amount="120.04", direction="AP")
        for text in (
            "查询费用视图，原币金额超过 120 USD，方向为应收，按往来单位分组，汇总原币金额",
            "List charges with amount > USD 120 and direction is receivable, group by counterparty, sum amount",
        ):
            answer = self.ask(text)
            result = answer["interaction"]["result"]
            self.assertEqual(result["counts"]["matched"], 1)
            self.assertEqual(answer["sources"][0]["id"], line["charge"])
            (total,) = result["totals"]["sum:amount"]
            self.assertEqual((total["unit"], Decimal(total["value"])), ("USD", Decimal("120.04")))
        self.assertEqual(Charge.objects.count(), 4)
        combined = self.ask("查询费用，方向为应收，汇总原币金额")
        self.assertIn("240.04 USD", combined["answer"])
        self.assertIn("120.04 EUR", combined["answer"])
        quote = self.ask("查询报价，销售单价高于 100 USD/kg")
        source = quote["interaction"]["view"]["definition"]["where"]["all"]
        self.assertEqual([c["value"] for c in source], ["USD", "kg", "100"])
        self.use(self.member("ops"), self.workspace)
        self.ask("查询费用，原币金额超过120 USD", 404)

    def test_refine_manual_projection_preserves_earlier_conditions_and_recovers_quoted_text(self):
        key = "型号甲，南区且保温"
        target = self.jobs[self.air("SENSORS", goods=key)]
        self.air("CARGO", weight="145")
        self.air("IN", goods=key, direction="import")
        initial = self.ask("找出空运出口单票，毛重至少100公斤，按毛重降序")
        current = initial["interaction"]["view"]
        current["columns"] = ["number", "goods"]
        current["definition"]["where"]["all"][0]["value"] = "115"
        response = self.ask("再加条件，品名包含“型号甲，南区且保温”，按客户分组", view=current)
        view = response["interaction"]["view"]
        self.assertEqual(view["columns"], ["number", "goods"])
        self.assertEqual(view["sort"], ["-weight"])
        self.assertEqual(view["filters"], current["filters"])
        self.assertEqual([c["value"] for c in view["definition"]["where"]["all"]], ["115", key])
        self.assertEqual(response["sources"][0]["id"], target["id"])
        self.assertEqual(response["interaction"]["result"]["counts"]["matched"], 1)
        either = self.ask("Find shipments where reference is CARGO or reference is SENSORS")
        self.assertEqual(either["interaction"]["result"]["counts"]["matched"], 2)

    def test_query_changed_record_source_missing_values_and_related_constraints(self):
        job = self.jobs[0]
        self.call(
            "patch",
            f"shipments/{job['id']}",
            dict(reference="PO-V2", notes="Short, cold and fragile"),
            version=1,
        )
        hit = self.ask('查询单票，原文包含"Short, cold and fragile"，参考号曾变更')
        self.assertEqual([s["id"] for s in hit["sources"]], [job["id"]])
        pending = self.ask("生成任务视图，完成时间为空，按到期日升序")
        self.assertEqual(pending["interaction"]["view"]["kind"], "tasks")
        self.assertEqual(
            pending["interaction"]["view"]["definition"]["where"]["all"][0]["op"], "missing"
        )
        self.charge(0)
        self.charge(1)
        linked = self.ask("查询费用，shipment.reference 等于 PO-V2，方向为应收")
        self.assertEqual(linked["interaction"]["result"]["counts"]["matched"], 1)

    def test_reject_unknown_units_or_unparsed_conditions_without_returning_part_of_a_query(self):
        self.air()
        before = Audit.objects.filter(action="model_request").count()
        for text in (
            "查询单票，毛重超过 100 美元",
            "找出空运出口单票，毛重超过 10 kg且未知字段高于1",
            "查询费用，金额大于10",
            "查询费用，金额大于10 ABC",
            "查询单票，实际业务毛利低于10 ABC",
            "查询报价，销售单价大于20 USD",
            "查询报价，销售单价大于20 USD/box",
            "查询单票，毛利率低于3",
            "查询任务视图，完成时间为空并审批所有账单",
            "查询单票，毛重超过100 kg，按毛重分组，按客户分组",
            "查询单票，品名包含“泵”然后审批",
            "Find shipments with gross weight > 100 kg and send bills",
        ):
            with self.subTest(text=text):
                reply = self.ask(text, 400)
                self.assertNotIn("interaction", reply)
        self.assertEqual(Audit.objects.filter(action="model_request").count(), before)
