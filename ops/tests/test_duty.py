# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from ops.duty.models import DutyRun
from ops.duty.rules import resolve
from ops.models import Role, Task

from .duty import DutyCase


class DutyTests(DutyCase):
    def test_cascading_duty_excise_recovery_and_landed_cost(self):
        run = self.valuation()
        data = self.extra(run)
        self.assertTrue(data["current"])
        self.assertEqual(data["levies"], {"C": "10.00", "E": "2.00", "V": "22.80"})
        self.assertEqual(
            data["totals"],
            dict(
                billed="98.50",
                customs="100.00",
                inland="4.50",
                tax="34.80",
                credit="11.40",
                cash="137.80",
                landed="126.40",
            ),
        )
        snapshot = DutyRun.objects.get().result
        self.assertEqual(snapshot["exchange"]["rates"]["USD"], "1.2")
        line = snapshot["items"][0]
        self.assertEqual(line["landed_unit"], "31.6")
        self.assertEqual(line["taxes"][-1]["base"], "114.00")
        self.assertEqual([x["rule"] for x in line["taxes"]], [2, 3, 4])
        self.assertFalse(Task.objects.filter(work_link=run["link"], completed_at=None).exists())
        self.use(self.member(Role.FINANCE), self.workspace)
        self.assertTrue(self.extra(run)["current"])
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.call("get", run["link"][1:], status=403)

    def test_rule_order_ties_missing_conditions_and_units(self):
        d = self.scheme
        measures = self.rules
        for row in [
            dict(measures[2], unit=""),
            dict(measures[1], prefix="AB"),
            dict(measures[3], order=1),
            dict(measures[3], maximum=1, minimum=2),
            dict(measures[2], operator="max"),
        ]:
            self.add("duty-plans", dict(d, measures=[*measures[:2], row]), 400)
        tie = self.scheme0(code="TIE", measures=[*measures, dict(measures[1], prefix="49")])
        self.estimate(tie, 400)
        missing = self.scheme0(code="M", measures=[dict(measures[0], condition="SPECIAL")])
        self.estimate(missing, 400)
        wrong = self.scheme0(code="U", measures=[measures[0], dict(measures[2], unit="LTR")])
        self.estimate(wrong, 400)
        good = self.scheme0(code="L", measures=[dict(measures[0], percent="0")])
        self.estimate(good)
        x = dict(
            code="490199",
            origin="CN",
            additional="A B",
            preference="P",
            origin_proof=None,
            procedure="",
        )
        rule = self.extra(good)["measures"][0]
        with self.assertRaises(ValidationError):
            resolve([rule], x, "TEST")
        prefer = dict(rule, preference="P", priority=3, condition="B")
        self.assertEqual(
            resolve([rule, prefer], dict(x, origin_proof="authority"), "TEST"), [prefer]
        )

    def test_dated_exchange_basis_stale_recalculation_and_review(self):
        p = self.add("duty-plans", self.scheme)
        self.act(p, "review", self.ok, 400)
        self.review(p)
        self.estimate(p, 400, costs=self.costs)
        f = self.rates()
        d = self.estimate(p, costs=self.costs, exchange=f["id"])
        modified = [dict(x) for x in d["costs"]]
        modified[1]["amount"] = "4.01"
        self.add("valuations", dict(d, costs=modified), 409)
        item = self.add("valuations", d)
        self.act(item, "review", self.ok, 400)
        self.act(f, "retire", dict(evidence="Replaced"))
        self.assertFalse(self.extra(item)["current"])
        self.review(item, 400)
        self.review(item, result="decline")
        item = self.add("valuations", self.estimate(p))
        self.act(self.entry0, "recall", dict(evidence="Changed"))
        self.review(item, 400)
        self.estimate(p, 400)

    def test_multi_line_remainder_preserved_and_specific_max_ceiling(self):
        self.act(self.entry0, "recall", self.note)
        inv = self.extra(self.entry0)["invoices"][0]["id"]
        self.act(self.entry0, "remove", dict(invoice=inv, **self.note))
        doc = self.doc(
            raw="Invoice No. T2\nDate: "
            + self.date
            + "\nCurrency: GBP\nLine,SKU,Qty,Unit,Amount,Net,Gross,Packages\n1,REF,2,PCS,49.25,4,5,1\n2,REF,2,PCS,49.25,4,5,0\nTotal: 98.50"
        )
        self.invoice(self.entry0, doc)
        self.approval(self.entry0)
        s = self.scheme0(
            measures=[
                dict(
                    self.rules[0],
                    weight="net",
                    percent="1",
                    specific="0.1251",
                    operator="max",
                    rounding="ceil",
                )
            ]
        )
        adjustment = dict(self.costs[1], amount="0.01", scope="both", basis="net")
        self.estimate(s, 400, costs=[adjustment, adjustment])
        self.estimate(s, 400, costs=[dict(adjustment, position=1)])
        r = self.add("valuations", self.estimate(s, costs=[adjustment]))
        self.review(r)
        x, y = DutyRun.objects.get().result["items"]
        self.assertEqual((x["customs"], y["customs"]), ("49.26", "49.25"))
        self.assertEqual((x["tax"], y["tax"]), ("0.51", "0.51"))
        self.assertEqual(sum(Decimal(v["landed"]) for v in (x, y)), Decimal("99.53"))
        p = self.add("duty-plans", dict(self.scheme, edition="B"))
        self.review(p, 400)
        self.use(self.supervisor, self.workspace)
        self.act(p, "review", dict(self.ok, replace=True))
        self.assertFalse(self.extra(r)["current"])
