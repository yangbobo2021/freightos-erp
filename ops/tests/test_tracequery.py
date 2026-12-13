# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from django.test import override_settings

from ops.air.models import House
from ops.models import Brief, Role

from .air import AirCase
from .containers import BoxCase
from .test_carriage import CarriageCase
from .test_questions import Ask


class AirReferences(Ask, AirCase):
    def test_master_has_two_houses_but_individual_booking_covers_one(self):
        self.setup_file(n=2)
        a, b = self.jobs
        code = self.master_row["mbl"]
        for key in (
            "MAWB 911 0000 0011",
            "空运主单 " + code,
            "91100000011",
            "集运号 " + self.master_row["number"],
        ):
            reply = self.ask(key)
            rows = reply["proof"]["rows"]
            self.assertIn("关联 2 票", reply["answer"])
            self.assertEqual([r["label"].split()[0] for r in rows], [b["number"], a["number"]])
            self.assertIsNone(reply["proof"]["plan"])
        self.assertEqual(self.ask("第 1 票", reply)["proof"]["shipment"], b["id"])
        self.assertEqual(self.ask("Choose 2", reply, lang="en")["proof"]["shipment"], a["id"])
        check = self.ask("MAWB " + code + " 下一节点还缺什么？")
        self.assertIn("关联 2 票", check["answer"])
        choice = self.ask("第 1 票", check)
        self.assertEqual(choice["proof"]["title"], "下一节点核对")
        self.assertEqual(choice["proof"]["shipment"], b["id"])
        self.assertNotIn(a["number"], str(choice))
        self.assertEqual(self.ask("同号其他单票", choice)["proof"]["rows"], check["proof"]["rows"])
        for key in ("HAWB PF1A", "house awb no. pf1a", "航空分单号 PF1A", "ＰＦ１Ａ"):
            picked = self.ask(key)
            self.assertEqual(picked["proof"]["shipment"], a["id"])
            self.assertNotIn(b["number"], str(picked))
        booking = self.book([self.flight()], ref="CAP-1", allocations=self.allocations[:1])
        included = House.objects.get(pk=self.allocations[0]["house"]).shipment_id
        match = self.ask('订舱号 "CAP-1"')
        self.assertEqual(match["proof"]["shipment"], included)
        self.act(booking, "accept", {"evidence": "OK-44"})
        self.assertEqual(
            self.ask("Booking CAP-1 status update", lang="en")["proof"]["shipment"], included
        )
        self.act(booking, "cancel", {"evidence": "Await rerouting"})
        self.ask("查进度", match, 400)
        self.assertIn("未查到", self.ask("订舱号 CAP-1")["answer"])

    def test_invalid_missing_multiple_and_conflicting_keys_require_correction(self):
        self.setup_file()
        for key in (
            "查件",
            "MAWB 911-00000012",
            "HAWB",
            "跟踪号",
            "查询 HAWB PF1A 和 HAWB PF1B",
            "MAWB 91100000011 " + self.jobs[0]["number"],
            "查 HAWB PF1A 和 BI12345678",
        ):
            self.ask(key, status=400)
        for key in ("HAWB PF1", "HB/L PF1AA", "Container PF1A", "MBL PF1A"):
            self.assertIn("未查到", self.ask(key)["answer"])


class OceanReferences(Ask, BoxCase):
    def test_houses_sharing_a_master_are_restricted_to_actual_container_contents(self):
        a, b = self.job(), self.job()
        booking = self.confirmed(a, b)
        unit = self.box(booking, cube_limit=5)
        self.assertIn("未查到", self.ask("箱号 CSQU 305438 3")["answer"])
        self.fill(unit)
        included = self.extra(unit)["items"]
        self.assertEqual(len(included), 1)
        result = self.ask("Track container CSQU 305438-3", lang="en")
        self.assertIn(result["proof"]["shipment"], {a["id"], b["id"]})
        chosen = next(j for j in (a, b) if j["id"] == result["proof"]["shipment"])
        for key in ("HBL " + chosen["hbl"], "分提单 " + chosen["hbl"], "CSQU3054383"):
            self.assertEqual(self.ask(key)["proof"]["shipment"], chosen["id"])
        for key in ("主提单号 MBL-001", 'Master bill "MBL-001"', "Bill of lading MBL-001"):
            result_all = self.ask(key)
            self.assertEqual(len(result_all["proof"]["rows"]), 2)
        self.act(
            unit, "unpack", dict(row=included[0], at=self.when(-21), evidence="Corrected report")
        )
        self.ask("查件进度", result, 400)
        self.assertIn("未查到", self.ask("CSQU3054383")["answer"])

    def test_paging_over_reused_references_rechecks_distinct_membership_and_current_links(self):
        jobs = [self.job(reference="PO 12 345") for _ in range(10)]
        first = self.ask("客户参考号“PO 12 345”")
        self.assertEqual(len(first["proof"]["rows"]), 8)
        self.assertIn("10 票", first["answer"])
        still = self.ask("运输进度", first)
        self.assertEqual(still["proof"]["rows"], first["proof"]["rows"])
        last = self.ask("下一页", first)
        self.assertEqual([x["ask"] for x in last["proof"]["rows"]], ["第 9 票", "第 10 票"])
        self.ask("第 1 票", last, 400)
        one = self.ask("第 10 票", last)
        self.assertEqual(one["proof"]["shipment"], jobs[0]["id"])
        self.assertEqual(self.ask("同号其他单票", one)["proof"]["rows"], first["proof"]["rows"])
        self.patch(jobs[0], reference="Changed")
        self.ask("第 10 票", last, 400)
        self.ask("运输进度", one, 400)
        self.use(self.member(Role.OPS), self.workspace)
        self.ask("第 2 票", first, 403)
        self.use(self.owner, self.remote)
        self.ask("上一页", last, 403)
        self.assertIn("未查到", self.ask('PO "PO 12 345"')["answer"])

    @override_settings(OPENAI_API_KEY="unused-in-contract-tests")
    @patch("ops.assistant.model_response", side_effect=AssertionError)
    def test_identifier_words_are_data_and_freight_queries_remain_local(self, model):
        self.call("post", "team", {"action": "ai", "active": True})
        for ref in ("BILL PAY UPDATE M0000001", "BI12345678", "S0000001", "AR-1", "workspace-01"):
            item = self.job(reference=ref)
            response = self.ask('Client ref. "' + ref + '"', lang="en", mode="openai")
            self.assertEqual(response["proof"]["shipment"], item["id"])
            self.assertEqual(response["mode"], "local")
            self.assertNotIn("draft", response["proof"]["title"].lower())
        model.assert_not_called()

    @patch("ops.assistant.model_response", side_effect=AssertionError)
    def test_dedicated_lookup_treats_the_entire_reference_as_literal_data(self, model):
        ref = 'PAY "BILL" 123 顾客 A'
        j = self.job(reference=ref)

        def track(kind, value, code=200):
            return self.call("post", "assist", dict(purpose="track", kind=kind, value=value), code)

        for kind, value in [
            ("customer", ref),
            ("any", j["number"].lower()),
            ("any", ref),
            ("house", j["hbl"]),
        ]:
            result = track(kind, value)
            self.assertTrue(result["proof"]["tracking"])
            self.assertEqual(result["proof"]["shipment"], j["id"])
            self.assertEqual(result["mode"], "local")
        track("no_such_key", ref, 400)
        track("customer", "no\nno", 400)
        track("customer", "X" * 161, 400)
        track("mawb", "911-12", 400)
        model.assert_not_called()

    def test_one_job_switch_to_finance_rechecks_role_without_dispatching(self):
        job = self.job(reference="YF-123")
        chosen = self.ask("请直接办理提货，客户参考号 YF-123")
        self.assertIn("未办理", chosen["answer"])
        self.assertEqual(chosen["proof"]["plan"], dict(shipment=job["id"]))
        money = self.ask("查看本票收付", chosen)
        self.assertIn(job["number"], str(money))
        self.use(self.member(Role.OPS), self.workspace)
        work = self.ask("客户参考号 YF-123")
        self.ask("查看本票收付", work, 403)
        self.ask("客户参考号 YF-123 的应付", status=403)
        self.use(self.member(Role.VIEWER), self.workspace)
        self.assertIsNone(self.ask("查件 YF-123")["proof"]["plan"])
        self.assertFalse(Brief.objects.exists())


class CarrierRefs(Ask, CarriageCase):
    def test_carrier_reference_is_not_a_master_or_customer_reference(self):
        job = self.job()
        order = self.setup_order()
        self.book(order)
        for q in ("承运委托 E-414", "物流单号 E-414", "Tracking number E-414", "Waybill WB-147"):
            self.assertEqual(self.ask(q)["proof"]["shipment"], job["id"])
        self.assertIn("未查到", self.ask("客户参考号 E-414")["answer"])
