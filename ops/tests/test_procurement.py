# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.billing.models import FreightBill
from ops.contracts.models import Draw, ProcurementCheck
from ops.models import Charge, Role, Shipment, Stage

from .contracts import AllocationCase
from .test_branches import Comparing, amounts


class ProcurementCase(AllocationCase):
    def setUp(self):
        super().setUp()
        self.q = self.lane_contract(
            total=8,
            extras=[
                dict(item="Bunker", party="North", basis="unit", buy=5, sell=6),
                dict(item="Handling", party="Wharf", basis="job", buy=14, sell=19),
            ],
        )
        self.j = self.shipment()
        self.plan_record = self.approve(self.plan(self.j))
        self.path = f"capacity/{self.plan_record['id']}/costs"

    def booked(self):
        group = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                carrier="North",
                vessel="AG",
                voyage="17",
                etd=self.date(),
                eta=self.date(7),
                mbl="M48",
            ),
        )
        url = f"shipments/{self.j['id']}"
        self.call(
            "patch",
            url,
            dict(consol=group["id"], booking="117", hbl="BL-28"),
            version=self.call("get", url)["version"],
        )
        self.advance(self.j, "booked")

    def rows(self):
        return self.call("get", self.path)["rows"]

    def act_cost(self, row, action="link", charges=None, code=None, **extra):
        return self.call(
            "post",
            self.path,
            dict(
                action=action,
                charges=charges or [],
                checked=True,
                evidence="Purchase check",
                ticket=row["ticket"],
            )
            | extra,
            code or (200 if action == "unlink" else 201),
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )

    def fee(self, name="Ocean freight", party="North", amount=50, **kw):
        return self.create(
            "charges",
            dict(
                shipment=self.j["id"],
                direction="AP",
                currency="USD",
                item=name,
                party=party,
                amount=amount,
            )
            | kw,
        )

    def billed(self, record, amount, ref="SUP-17", approve=True):
        line = dict(
            charge=record["id"],
            version=record["version"],
            amount=str(amount),
            reason="Rate correction",
        )
        bill = self.create(
            "bills",
            dict(
                issue_on=self.date(),
                due_on=self.date(20),
                lines=[line],
                reference=ref,
                evidence="Statement",
                submit=True,
            ),
        )
        if not approve:
            return bill
        self.use(self.reviewer, self.workspace)
        bill = self.step(bill, "approve")
        self.use(self.owner, self.workspace)
        return bill

    def step(self, b, action, **d):
        return self.call("post", f"bills/{b['id']}/{action}", d, 200, b["version"])


class ProcurementTests(Comparing, ProcurementCase):
    def test_two_payables_bill_separately_then_credit_keeps_original_estimate(self):
        a, b = self.rows()
        self.assertEqual((a["expected"], b["expected"]), ("55.00", "14.00"))
        self.assertFalse(a["allow_estimate"])
        self.act_cost(a, "estimate", code=400)
        self.booked()
        a, b = self.rows()
        self.assertTrue(a["allow_estimate"])
        check = self.act_cost(a, "estimate")
        self.act_cost(a, "estimate", code=409)
        self.assertFalse(FreightBill.objects.exists())
        self.assertEqual(Charge.objects.count(), 2)
        first, second = check["original"]
        current = self.rows()[0]
        self.assertFalse(current["allow_estimate"])
        self.assertEqual(current["summary"]["waiting"], "55.00")
        self.assertIsNone(current["summary"]["variance"])
        bill = self.billed(first, 53)
        self.assertEqual(bill["variance"], "3.00")
        row = self.rows()[0]
        self.assertEqual(row["summary"]["actual"], "53.00")
        self.assertEqual(row["summary"]["status"], "partial")
        self.assertIsNone(row["summary"]["variance"])
        self.assertEqual(row["checked"][0]["bill"]["number"], bill["number"])
        self.billed(second, 5, "SUP-18")
        row = self.rows()[0]
        self.assertEqual(row["summary"]["variance"], "3.00")
        self.assertEqual(row["summary"]["outstanding"], "58.00")
        self.assertEqual(row["summary"]["linked"], "55.00")
        credit = self.step(
            bill,
            "credit",
            issued_on=self.date(),
            kind="reverse",
            reference="SUP-REV",
            reason="Cancellation",
            evidence="Vendor notice",
        )
        self.assertEqual(self.rows()[0]["summary"]["status"], "held")
        self.use(self.reviewer, self.workspace)
        self.step(credit, "decide", decision="approve", reason="Confirmed")
        after = self.rows()[0]
        self.assertEqual(after["summary"]["status"], "reversed")
        self.assertIsNone(after["summary"]["variance"])
        self.assertEqual(after["original"], check["original"])
        self.assertEqual(after["checked"][0]["state"], "void")
        self.act_cost(after, "unlink")
        self.assertEqual(FreightBill.objects.count(), 2)
        self.assertEqual(Charge.objects.get(pk=second["id"]).state, "invoiced")
        self.assertFalse(self.rows()[0]["history"][0]["active"])

    def test_ambiguous_grouped_amounts_keep_other_parties_and_currencies_separate(self):
        x = self.fee("All in", amount=55)
        y = self.fee("Service", amount=55)
        wrong = self.fee("All in", currency="EUR", amount=55)
        other = self.fee("All in", party="Wharf", amount=55)
        hidden = [
            self.fee("All in", shipment=self.shipment()["id"]),
            self.fee(direction="AR", party=self.client_org["name"]),
            self.fee(),
        ]
        # Only a source workflow can classify a charge as a disbursement.
        Charge.objects.filter(pk=hidden[-1]["id"]).update(pass_through=True)
        a = self.rows()[0]
        self.assertEqual(a["suggestion"], "ambiguous")
        self.assertEqual(a["suggested"], [])
        self.assertEqual(len(a["candidates"]), 2)
        self.assertEqual(len(a["other"]), 2)
        for skip in hidden:
            self.assertNotIn(skip["number"], str(a))
        for skip in [wrong, other, *hidden]:
            self.act_cost(a, charges=[skip["id"]], exception=True, code=400)
        self.act_cost(a, charges=[x["id"]], code=400)
        self.act_cost(a, charges=[x["id"], x["id"]], code=400)
        self.act_cost(a, charges=[x["id"]], exception=True)
        self.act_cost(a, charges=[y["id"]], exception=True, code=409)
        self.assertEqual(ProcurementCheck.objects.count(), 1)
        self.assertEqual(self.rows()[0]["summary"]["linked"], "55.00")

    def test_ticket_binds_all_fee_candidates_user_office_and_decision(self):
        x = self.fee()
        y = self.fee("Bunker", amount="5")
        ids = [x["id"], y["id"]]
        row = self.rows()[0]
        self.assertEqual(row["suggestion"], "exact")
        self.assertEqual(row["suggested"], ids)
        self.use(self.member(Role.PRICING), self.workspace)
        self.assertFalse(self.rows()[0]["ticket"])
        self.act_cost(row, charges=ids, code=403)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", self.path, status=403)
        self.use(self.owner, self.remote)
        self.call("get", self.path, status=404)
        self.use(self.reviewer, self.workspace)
        self.act_cost(row, charges=ids, code=409)
        self.use(self.owner, self.workspace)
        self.fee("Surprise", amount="1")
        self.act_cost(row, charges=ids, code=409)
        fresh = self.rows()[0]
        self.act_cost(fresh, charges=ids, checked=False, code=400)
        self.act_cost(fresh, charges=ids)
        saved = self.rows()[0]
        self.act_cost(saved, "unlink")
        self.assertEqual(Charge.objects.count(), 3)
        check = self.act_cost(self.rows()[0], charges=ids)
        self.assertEqual(check["revision"], 2)

    def test_freight_change_and_capacity_release_prevent_new_estimates(self):
        restore = self.rows()[0]
        path = f"shipments/{self.j['id']}"
        self.call("patch", path, dict(weight="96"), version=self.call("get", path)["version"])
        self.booked()
        self.assertTrue(self.rows()[0]["changed"])
        self.act_cost(restore, "estimate", code=409)
        self.act_cost(self.rows()[0], "estimate", code=400)
        self.advance(self.j, "cancelled")
        self.assertEqual(Draw.objects.get().state, "released")
        self.assertEqual(self.rows()[0]["summary"]["status"], "released")
        self.assertFalse(Charge.objects.exists())

    def test_estimates_recheck_new_liabilities_and_other_suppliers(self):
        self.booked()
        first, second = self.rows()
        self.act_cost(first, "estimate")
        self.act_cost(second, "estimate", exception=True, code=409)
        current = self.rows()[1]
        self.assertTrue(current["allow_estimate"])
        self.assertEqual(len(current["other"]), 2)
        self.act_cost(current, "estimate", code=400)
        self.fee("Wharfage", "Wharf", 14)
        self.act_cost(current, "estimate", exception=True, code=409)
        self.act_cost(self.rows()[1], "estimate", exception=True, code=400)
        self.assertEqual(Charge.objects.count(), 3)
        self.assertEqual(ProcurementCheck.objects.count(), 1)

    def report(self, **params):
        return self.call("get", "performance", dict(report="contractcost", currency="USD") | params)

    def amounts(self, **params):
        return {k: x["value"] for k, x in self.report(**params)["current"]["measures"].items()}

    def test_contract_analysis_and_questions_separate_original_unmatched_and_actual(self):
        values = self.amounts()
        self.assertEqual(values["planned"], "69.00")
        self.assertEqual(values["unmatched"], "69.00")
        self.assertIsNone(values["actual"])
        self.assertEqual((values["purchases"], values["draws"], values["jobs"]), ("2", "1", "1"))
        self.assertEqual(self.amounts(by="depart")["draws"], "0")
        self.assertEqual(self.amounts(group="contract", by="etd")["planned"], "69.00")
        self.booked()
        posted = self.act_cost(self.rows()[0], "estimate")["original"]
        self.billed(posted[0], 53)
        half = self.amounts()
        self.assertEqual(half["unmatched"], "14.00")
        self.assertEqual(half["waiting"], "5.00")
        self.assertEqual(half["actual"], "53.00")
        self.assertIsNone(half["variance"])
        self.billed(posted[1], 4, "SUP-18")
        values = self.amounts()
        self.assertEqual(values["variance"], "2.00")
        self.assertEqual(values["comparable"], "55.00")
        self.assertEqual(values["outstanding"], "57.00")
        for question, key, value in (
            ("本月合同采购偏差按供应商 USD", "variance", "2.00"),
            ("本月合同采购估算按承运人 USD", "planned", "69.00"),
            ("contract purchase variance by supplier this month USD", "variance", "2.00"),
            ("billed contract purchases this month USD", "actual", "57.00"),
            ("本月合同采购未关联金额 USD", "unmatched", "14.00"),
        ):
            result = self.call("post", "assist", dict(question=question))
            report = result["proof"].get("report")
            self.assertIsNotNone(report, (question, str(result)[:350]))
            self.assertEqual((report["metric"], report["value"]), (key, value))
            self.assertIn(self.plan_record["link"], str(result))
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", "performance", dict(report="contractcost"), 400)
        blocked = self.call("post", "assist", dict(question="本月合同采购偏差按供应商 USD"), 403)
        self.assertNotIn("57.00", str(blocked))
        self.assertNotIn(self.plan_record["link"], str(blocked))

    def test_delivered_job_points_to_variance_and_unmatched_purchase_without_new_charge(self):
        fee = self.fee("Combined", amount=55)
        self.act_cost(self.rows()[0], charges=[fee["id"]], exception=True)
        ref = f"charges/{fee['id']}"
        self.assertEqual(self.call("get", ref)["procurement"]["link"], self.plan_record["link"])
        self.billed(fee, 48)
        Shipment.objects.filter(pk=self.j["id"]).update(stage=Stage.DELIVERED)
        path = f"fee-checks/{self.j['id']}"
        a, b = self.call("get", path)["clues"]["purchases"]
        self.assertEqual((a["variance"], a["actual"], b["status"]), ("-7.00", "48.00", "unlinked"))
        for question in ("Check billing gaps", "计费核对"):
            answer = self.call("post", "assist", dict(question=self.j["number"] + " " + question))
            self.assertIn(self.plan_record["link"], str(answer["proof"]))
            self.assertIn("USD -7.00", str(answer["proof"]))
        self.assertEqual(Charge.objects.count(), 1)
        self.act_cost(self.rows()[0], "unlink")
        self.assertIsNone(self.call("get", ref)["procurement"])

    def test_partial_payment_withdrawal_and_branch_comparison_follow_actual_amounts(self):
        west = self.branch()
        fee = self.fee("Combined", amount=55)
        self.act_cost(self.rows()[0], charges=[fee["id"]], exception=True)
        self.billed(fee, 53)
        path = f"charges/{fee['id']}"
        payment = self.call(
            "post",
            path + "/pay",
            dict(amount="30", paid_on=self.date(), reference="SL-440"),
            version=self.call("get", path)["version"],
        )
        row = self.rows()[0]
        self.assertEqual(row["summary"]["paid"], "30.00")
        self.assertEqual(row["summary"]["outstanding"], "23.00")
        self.assertEqual(self.amounts(q="SUP-17", group="party")["variance"], "-2.00")
        both = self.compare(
            self.workspace, west, report="contractcost", currency="USD", metric="variance"
        )
        self.assertEqual(amounts(both)["outstanding"], "23.00")
        self.assertEqual(amounts(both)["variance"], "-2.00")
        self.reconcile(both)
        self.call(
            "post",
            path + "/reverse",
            dict(payment=payment["payments"][0]["id"], reason="Bank reversal"),
            version=payment["version"],
        )
        self.assertEqual(self.amounts()["outstanding"], "53.00")
        self.assertEqual(self.rows()[0]["summary"]["paid"], "0.00")
        self.act_cost(row, "unlink", code=409)
        self.assertIsNone(self.amounts(currency="EUR")["planned"])

    def test_released_plan_with_existing_bill_cannot_be_a_saving(self):
        fee = self.fee("All in", amount=55)
        self.billed(fee, 52)
        self.act_cost(self.rows()[0], charges=[fee["id"]], exception=True)
        self.assertEqual(self.amounts()["variance"], "-3.00")
        self.act(
            dict(link=f"/work/draws/{self.plan_record['draws'][0]['id']}"),
            "release",
            dict(evidence="Rebook"),
        )
        after = self.amounts()
        self.assertEqual(after["released_billed"], "52.00")
        self.assertEqual(after["released"], "69.00")
        self.assertIsNone(after["variance"])
        self.assertIsNone(after["actual"])
        self.assertIsNone(after["planned"])
