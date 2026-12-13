# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the meaning of a filter with nonempty and empty countries and customers."""

from ops.models import Membership, Role

from .test_billing import BillCase
from .test_questions import Ask


class BusinessFilters(Ask, BillCase):
    def setUp(self):
        super().setUp()
        self.actor = Membership.objects.get(user=self.owner, workspace=self.workspace)
        self.name = "上海航空进出口 USD S12345678 通知"
        self.new = self.create(
            "customers",
            dict(name=self.name, local_name="明轩托运", aliases=["East Bridge", "Mint Air"]),
        )
        self.create(
            "shipments",
            dict(
                customer=self.new["id"],
                mode="air",
                direction="export",
                category="food",
                equipment="LOOSE",
                origin="CNPVG",
                destination="USLAX",
                owner=self.actor.pk,
                quantity=1,
                incoterm="CPT",
            ),
        )
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                mode="ocean",
                direction="export",
                equipment="40HQ",
                origin="CNSHA",
                destination="USLAX",
                quantity=1,
                incoterm="FOB",
            ),
        )

    def scope(self, question, expected="1", previous=None, **fields):
        answer = self.ask(question, previous, **fields)
        proof = answer["proof"]["report"]
        self.assertEqual(proof["value"], expected, question)
        self.assertEqual(proof["digest"], self.call("get", "performance", proof["scope"])["digest"])
        return answer, proof["scope"]

    def test_exact_customer_alternative_names_cannot_inject_route_currency_or_job_switch(self):
        for name in (self.name, "East Bridge", "Mint Air", "明轩托运", self.new["number"]):
            with self.subTest(name=name):
                _, args = self.scope(f"本月客户「{name}」的票量")
                self.assertEqual(
                    {k: v for k, v in args.items() if k.startswith("f_")},
                    {"f_customer": str(self.new["id"])},
                )
        self.scope("客户 Mint Air 的票量")
        self.use(self.owner, self.remote)
        self.create("customers", dict(name="In the other office", aliases=["East Bridge"]))
        self.use(self.owner, self.workspace)
        self.scope('客户"East Bridge"的票量')
        self.create("customers", dict(name="Another Office Client", aliases=["East Bridge"]))
        self.ask('客户"East Bridge"的票量', status=400)
        self.scope(f'客户"{self.new["number"]}"的票量')

    def test_endpoint_country_changing_the_lane_and_clearing(self):
        q, s = self.scope("本月起运国为中国，目的国为美国的票量", "2")
        self.assertEqual((s["f_from_country"], s["f_to_country"]), ("CN", "US"))
        q, s = self.scope("目的机场 LAX", previous=q)
        self.assertEqual((s["f_mode"], s["f_destination"]), ("air", "USLAX"))
        q, s = self.scope("PVG to LAX", previous=q)
        self.assertEqual(s["f_lane"], "CNPVG-USLAX")
        self.ask("换成目的国为德国", q, status=400)
        q, s = self.scope("清除筛选，起运港 CNSHA 目的港 NLRTM", "2", q)
        self.assertNotIn("f_lane", s)
        self.assertNotIn("f_mode", s)
        self.scope(
            "Shipments with origin country China and destination country US by mode", "2", lang="en"
        )
        self.scope("How many shipments from PVG to LAX in March 2025?", "0", lang="en")

    def test_terms_current_owner_and_identified_team_keep_their_database_id(self):
        self.scope("本月按起运国查 FOB 票量")
        q, s = self.scope("只看我负责的票量")
        self.assertEqual(s["f_owner"], str(self.actor.pk))
        self.scope('本月负责人 "kira" 的票量')
        _, explicit = self.scope("Shipments assigned to me", lang="en")
        self.assertEqual(s["f_owner"], explicit["f_owner"])
        self.member(Role.OPS, "sky.team")
        self.ask('我负责的票量，负责人 "sky.team"', status=400)
        team = self.call(
            "post",
            "teams",
            dict(
                name="Air export",
                minutes=120,
                urgent=30,
                seats=[dict(member=self.actor.pk, capacity=5)],
            ),
        )
        response, args = self.scope('团队 "Air export" 本周逾期任务', "0")
        self.assertEqual(args["f_team"], str(team["id"]))
        self.assertIn("Air export", response["answer"])
        self.assertNotIn("f_mode", args)
        self.ask('团队 "Air export" 本月票量', status=400)

    def test_partial_or_contradictory_limits_never_become_company_totals(self):
        for question in (
            "空运 CN 到 LAX 的票量",
            "本月 PVG 到 XYZ 票量",
            "本月海运 PVG 到 LAX 票量",
            "CNSHA 到 NLRTM 目的国美国 票量",
            "起运港 CNSHA，起运地 CNCAN 的票数",
            "起运国 US 起运港 CNSHA 的票数",
            "目的国 TEST 的票数",
            "目的港旧金山的票量",
            "只查这条线路发往美国的票量",
            "Show shipments from Mars",
            "票量按客户，承运人 ABC",
            "DPU 和 DDP 票量",
            "只查青岛团队的任务数",
            "目的地 CN 的票量",
        ):
            with self.subTest(question=question):
                self.ask(question, status=400)
