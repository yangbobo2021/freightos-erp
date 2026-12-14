# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review decisions stay reconciled with the job report and the original statement."""

from urllib.parse import parse_qsl, urlsplit

from django.db import connection
from django.test.utils import CaptureQueriesContext

from ops.billing.models import BillProjection
from ops.models import Audit, Charge, Shipment

from .test_profit import EarningsCase, values
from .test_questions import Ask
from .test_sharedcost import CostCase


class Compare:
    def impact(self, b, status=200):
        return self.call("get", f"bills/{b['id']}/impact", dict(version=b["version"]), status)

    def current(self, b):
        return self.call("get", f"bills/{b['id']}")


class Comparison(Compare, Ask, EarningsCase):
    def test_receivable_changes_hold_other_charges_fixed_and_recheck_before_posting(self):
        self.charge(direction="AP", amount="101.50")
        line = self.charge(amount="102")
        row = dict(line, amount="110", tax="10", reason="Supplier tax details")
        b = self.create("bills", self.draft(row, submit=True))
        events = Audit.objects.count()
        proposal = self.impact(b)
        self.assertEqual(events, Audit.objects.count())
        self.assertFalse(proposal["posted"])
        self.assertEqual(proposal["turns_negative"], 1)
        (j,) = proposal["jobs"]
        self.assertEqual((j["baseline"], j["after"], j["impact"]), ("0.50", "-1.50", "-2.00"))
        self.assertEqual((j["gross_delta"], j["net_delta"]), ("8.00", "-2.00"))
        self.assertEqual(values(self.report())["profit"], "0.50")
        self.charge(item="Extra stop", direction="AP", amount="9")
        self.use(self.peer, self.workspace)
        self.act(b, "approve", 409, comparison=proposal["proof"])
        self.assertFalse(BillProjection.objects.exists())
        self.assertFalse(Charge.objects.exclude(state="estimated").exists())
        fresh = self.impact(b)
        self.assertNotEqual(fresh["proof"], proposal["proof"])
        result = self.act(b, "approve", comparison=fresh["proof"])
        self.impact(b, 409)
        posted = self.impact(result)
        self.assertTrue(posted["posted"])
        self.assertTrue(posted["original"]["confirmed"])
        self.assertEqual(posted["original"]["jobs"], fresh["jobs"])
        self.assertEqual(posted["totals"]["after"], "-10.50")
        self.assertEqual(posted["totals"], fresh["totals"])
        self.use(self.owner, self.workspace)
        self.charge(item="Final handling", amount="12")
        now = self.impact(result)
        self.assertEqual(now["original"], posted["original"])
        self.assertEqual((now["totals"]["after"], now["totals"]["baseline"]), ("1.50", "3.50"))
        params = dict(parse_qsl(urlsplit(j["report"]).query))
        self.assertEqual(values(self.report(**params))["profit"], "1.50")

    def test_payable_accrual_and_credits_preserve_estimate_and_reconcile_net_by_line(self):
        a = self.charge(direction="AP", amount="90")
        self.create(
            "accruals",
            dict(
                items=[dict(a, amount="100")],
                evidence="Service",
                service_on=self.date(-4),
                due_on=self.date(-3),
            ),
        )
        b = self.charge(direction="AP", amount="55")
        self.charge(amount="200")
        lines = [dict(a, version=2, amount="110", tax="9", reason="Receipt"), dict(b, tax="5")]
        draft = self.create(
            "bills", self.draft(*lines, reference="TX-1", evidence="AP file", submit=True)
        )
        proposal = self.impact(draft)
        totals = proposal["totals"]
        self.assertEqual(
            (totals["baseline"], totals["after"], totals["impact"]), ("45.00", "49.00", "4.00")
        )
        self.assertEqual(
            (totals["estimate"], totals["gross"], totals["tax"], totals["net"]),
            ("155.00", "165.00", "14.00", "151.00"),
        )
        self.assertTrue(proposal["jobs"][0]["lines"][0]["accrued"])
        self.use(self.peer, self.workspace)
        posted = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        review = self.act(
            posted,
            "credit",
            issued_on=self.date(),
            reference="CN-1",
            reason="Credit memo",
            evidence="Receipt",
            kind="reduce",
            items=[
                dict(charge=b["charge"], amount="55", tax="5"),
                dict(charge=a["charge"], amount="22", tax="2"),
            ],
        )
        pending = self.impact(review)
        self.assertTrue(pending["pending_credit"])
        self.assertEqual(pending["totals"], totals)
        self.assertFalse(pending["original"]["confirmed"])
        self.use(self.peer, self.workspace)
        approved = self.act(review, "decide", decision="approve", reason="Checked")
        now = self.impact(approved)
        self.assertFalse(now["pending_credit"])
        self.assertEqual(now["original"]["totals"], totals)
        summary = now["totals"]
        self.assertEqual(
            (summary["credit"], summary["tax"], summary["net"]), ("77.00", "7.00", "81.00")
        )
        self.assertEqual(
            (summary["baseline"], summary["after"], summary["impact"]), ("45.00", "119.00", "74.00")
        )
        first, second = now["jobs"][0]["lines"]
        self.assertEqual(
            (first["net"], first["impact"], first["accrued"]), ("81.00", "19.00", None)
        )
        self.assertEqual((second["net"], second["impact"]), ("0.00", "55.00"))
        self.assertEqual(values(self.report())["profit"], summary["after"])

    def test_other_money_and_pass_through_are_never_added_or_reported_as_job_loss(self):
        self.charge(item="Freight", amount="250", currency="KWD")
        self.charge(direction="AP", amount="95", currency="KWD")
        self.charge(item="Pass", amount="59000", currency="JPY")
        Charge.objects.filter(item="Pass").update(pass_through=True)
        self.charge(1, amount="1000000", currency="JPY")
        self.charge(amount="42", currency="JPY")
        x = self.charge(direction="AP", amount="39", currency="JPY")
        draft = self.create("bills", self.draft(dict(x, amount="48", tax="1", reason="Cartage")))
        v = self.impact(draft)
        self.assertEqual(v["other_currencies"], ["KWD"])
        self.assertEqual((v["declines"], v["turns_negative"]), (1, 0))
        self.assertEqual((v["totals"]["baseline"], v["totals"]["after"]), ("3", "-5"))
        self.assertEqual(v["jobs"][0]["other_currencies"], ["KWD"])
        self.impact(self.act(draft, "cancel", reason="Check other invoices"), 400)

    def test_reversed_reissued_and_legacy_documents_never_get_fabricated_history(self):
        x = self.charge(amount="7", currency="KWD")
        b = self.approve(dict(x, tax="0.001"))
        self.assertEqual(self.impact(b)["totals"]["after"], "6.999")
        BillProjection.objects.filter(bill_id=b["id"]).update(digest="0" * 64)
        self.impact(b, 409)
        BillProjection.objects.filter(bill_id=b["id"]).delete()
        self.assertIsNone(self.impact(b)["original"])
        self.adjust(b, kind="replace")
        self.impact(self.current(b), 400)
        self.assertEqual(values(self.report(currency="KWD"))["profit"], "7.000")

    def test_only_finance_or_auditor_can_view_live_effects_without_changing_history(self):
        b = self.create("bills", self.draft(self.charge(), submit=True))
        for role in ("manager", "auditor", "finance"):
            self.use(self.member(role), self.workspace)
            self.assertEqual(self.impact(b)["totals"]["impact"], "0.00")
        for role in ("sales", "pricing", "ops", "viewer"):
            self.use(self.member(role), self.workspace)
            self.impact(b, 403)
        self.use(self.owner, self.remote)
        self.impact(b, 404)
        self.use(self.owner, self.workspace)
        self.call("get", f"bills/{b['id']}/impact", status=400)
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(hbl="UPDATED")
        self.impact(b, 409)
        self.use(self.peer, self.workspace)
        returned = self.act(b, "reject", reason="Updated house")
        self.assertEqual(returned["state"], "returned")

    def test_bilingual_margin_questions_recompute_after_posting_adjustments_and_costs(self):
        a = self.charge(amount="150")
        self.charge(amount="140", direction="AP")
        self.charge(1, amount="12", currency="JPY")
        x = self.charge(1, amount="42")
        self.charge(1, amount="23", direction="AP")
        draft = self.create(
            "bills",
            self.draft(
                dict(a, amount="147", reason="Discount", tax="12"),
                dict(x, amount="70", reason="Handling", tax="5"),
                submit=True,
            ),
        )
        entry = self.ask(draft["number"])
        prompt = next(q for q in entry["proof"]["options"] if "毛利" in q)
        first = self.ask(prompt, entry)
        self.assertIn("入账前测算", first["answer"])
        self.assertIn("29.00 → 37.00", first["answer"])
        self.assertIn("1 票预计毛利转负", first["answer"])
        self.assertIn("毛利率 18.50%", first["answer"])
        self.assertIn("JPY", first["answer"])
        self.assertIn(self.jobs[0]["number"], first["proof"]["rows"][0]["label"])
        self.assertIn("f_job=", first["proof"]["rows"][0]["to"])
        self.assertIn("降幅最大", self.ask("哪票下降最多？", first)["answer"])
        self.assertFalse(BillProjection.objects.exists())
        self.use(self.peer, self.workspace)
        posted = self.act(draft, "approve", comparison=self.impact(draft)["proof"])
        self.use(self.owner, self.workspace)
        self.adjust(posted, kind="reduce", items=[dict(charge=x["charge"], amount="41", tax="1")])
        self.charge(1, amount="3", direction="AP")
        now = self.ask("Recalculate gross profit", first, lang="en")
        self.assertIn("26.00 → -6.00", now["answer"])
        self.assertIn("At posting 29.00 → 37.00", now["answer"])
        self.assertIn("posted credits 41.00", now["answer"])
        self.assertIn(self.jobs[1]["number"], now["proof"]["rows"][0]["label"])
        self.assertIn("已核销", self.ask("核对账单余额", now)["answer"])
        month = self.ask("本月毛利 USD", now)["proof"]
        self.assertEqual(month["report"]["metric"], "profit")
        self.assertNotIn("f_job=", month["to"])
        self.assertEqual(month["report"]["value"], values(self.report(currency="USD"))["profit"])
        self.use(self.member("sales"), self.workspace)
        self.ask(draft["number"] + " 的毛利是否转负？", status=403)
        self.use(self.owner, self.remote)
        self.ask(draft["number"] + " impact on profit", status=400)

    def test_bill_selection_retains_the_question_but_never_sums_both_directions(self):
        self.approve(self.charge(), reference="D-017")
        ap = self.approve(
            dict(self.charge(direction="AP"), tax="5.78"), reference="D-017", evidence="Vendor"
        )
        choose = self.ask('invoice "D-017" impact on gross profit', lang="en")
        self.assertEqual(len(choose["proof"]["rows"]), 2)
        target = next(v["ask"] for v in choose["proof"]["rows"] if v["label"] == ap["number"])
        answer = self.ask(target, choose, lang="en")
        self.assertIn("Net cost 160.00", answer["answer"])
        self.assertIn("0.00 → 5.78", answer["answer"])
        self.adjust(ap, kind="replace")
        self.ask("Recalculate gross profit", answer, lang="en", status=400)

    def test_many_charges_in_one_comparison_do_not_query_each_row(self):
        one = self.create("bills", self.draft(self.charge()))
        many = self.create(
            "bills", self.draft(*(self.charge(i % 2, item=f"Stop {i}") for i in range(50)))
        )
        with CaptureQueriesContext(connection) as once:
            self.impact(one)
        with CaptureQueriesContext(connection) as several:
            result = self.impact(many)
        self.assertEqual(len(once), len(several))
        self.assertEqual(len(result["jobs"]), 2)
        self.assertEqual(result["totals"]["estimate"], "8289.00")


class SharedImpact(Compare, CostCase):
    def test_shared_and_individual_rows_trace_original_and_largest_decline_first(self):
        self.group()
        for i in range(2):
            self.charge(i, amount="70")
        self.prepare()
        row = self.proposal["document"]["lines"][0]
        self.proposal = self.match(
            self.packet,
            lines=[row, dict(row, amount="11.00", tax="0.51", ref=self.jobs[1]["number"])],
            total="131.01",
            tax_total="10.82",
        )
        self.scope = self.read()
        bill = self.send(
            self.decision(basis="weight"),
            extra=[dict(self.targets[1], reason="Two supplier lines")],
        )
        result = self.impact(bill)
        first, second = result["jobs"]
        self.assertEqual(result["source"], self.packet["id"])
        self.assertEqual(first["number"], self.jobs[1]["number"])
        self.assertEqual(first["lines"][0]["sources"], [1, 2])
        self.assertEqual(second["lines"][0]["sources"], [1])
        self.assertEqual((first["impact"], first["after"]), ("-72.77", "-22.77"))
        self.assertEqual(second["impact"], "72.58")
        self.assertEqual(result["turns_negative"], 1)
        self.assertEqual(result["totals"]["after"], "19.81")
        self.assertEqual(self.profit()["profit"], "20.00")
        Shipment.objects.filter(pk=first["id"]).update(weight="480")
        self.impact(bill, 409)
        self.approve(bill, 409)
        self.assertFalse(BillProjection.objects.exists())
