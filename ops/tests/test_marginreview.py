# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rebuild quote and charge differences using independent source figures."""

from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from ops.models import Charge, Role, Task

from .test_impact import Impact
from .test_profit import EarningsCase, values
from .test_questions import Ask


class ProfitCase(Ask, EarningsCase):
    def accepted(self):
        q = self.create(
            "quotes",
            dict(
                customer=self.customer["id"],
                quantity=1,
                equipment="20GP",
                currency="USD",
                buy="470",
                sell="570",
                valid_until=self.date(5),
                carrier="North",
                origin="CNSHA",
                destination="NLRTM",
            ),
        )
        path = f"quotes/{q['id']}"
        self.call("post", path + "/review", dict(decision="approved"), version=1)
        return self.create(
            path + "/accept", dict(evidence="Customer instruction"), HTTP_IF_MATCH="2"
        )

    def money(self, job, code="USD"):
        return self.call("get", f"shipments/{job['id']}/outcome")["financial"]["currencies"][code]

    def adjusted(self):
        j = self.accepted()
        ar = Charge.objects.get(shipment_id=j["id"], direction="AR")
        ap = Charge.objects.get(shipment_id=j["id"], direction="AP")
        extra = [
            self.charge(shipment=j["id"], direction="AP", amount=value, item="Port handling")[
                "charge"
            ]
            for value in ["45", "5"]
        ]
        neighbor = self.charge(1, amount="333.73")
        bill = self.approve(
            dict(charge=ar.pk, version=ar.version, amount="600", tax="30", reason="Two stops"),
            neighbor,
        )
        self.adjust(bill, kind="reduce", items=[dict(charge=ar.pk, amount="42", tax="2")])
        payable = self.approve(
            dict(charge=ap.pk, version=ap.version, amount="490", tax="10", reason="Storage"),
            reference="INV-A1",
            evidence="Supplier evidence",
        )
        return j, ar, ap, extra, bill, payable


class Drivers(ProfitCase):
    def test_bridge_from_contract_to_both_bills_and_a_credit_ties_back_in_original_currency(self):
        j, ar, ap, extra, bill, payable = self.adjusted()
        result = self.money(j)
        info = result["explanation"]
        p = result["profit"]
        report = self.call(
            "get", "performance", dict(parse_qsl(urlsplit(result["profit_report"]).query))
        )
        self.assertEqual(values(report), p)
        self.assertEqual(
            (p["quoted_profit"], p["profit"], p["profit_delta"]), ("100.00", "0.00", "-100.00")
        )
        self.assertTrue(info["lower"])
        self.assertFalse(info["loss"])
        self.assertEqual(info["baseline"], "50.00")
        self.assertEqual(
            info["impact"], dict(basis="-50.00", issue="10.00", revision="-42.00", tax="-18.00")
        )
        groups = info["groups"]
        self.assertEqual([g["change"] for g in groups], ["-50.00", "-40.00", "-10.00"])
        handling, sell, buy = groups
        self.assertEqual(
            (handling["item"], handling["side"], handling["offer"]), ("Port handling", "AP", [])
        )
        self.assertEqual([v["id"] for v in handling["fees"]], extra)
        for v, fee, quote, parent, gross, tax, net in [
            (sell, ar, "570.00", bill, "600.00", "28.00", "530.00"),
            (buy, ap, "470.00", payable, "490.00", "10.00", "480.00"),
        ]:
            self.assertEqual(v["offer"], [dict(sequence=1, amount=quote)])
            self.assertEqual(
                (v["item"], v["side"], v["baseline"], v["tax"], v["net"]),
                (fee.item, fee.direction, quote, tax, net),
            )
            (raw,) = v["fees"]
            self.assertEqual((raw["id"], raw["number"]), (fee.pk, fee.number))
            origin = raw["bill"]
            self.assertEqual(
                (origin["id"], origin["number"], origin["estimate"], origin["amount"]),
                (parent["id"], parent["number"], quote, gross),
            )
        self.assertNotIn("333.73", str(info))
        self.assertEqual(sell["largest"], "revision")
        self.assertEqual(sell["impact"]["tax"], "-28.00")
        self.assertEqual(buy["impact"]["tax"], "10.00")
        self.assertEqual(sum(Decimal(g["contribution"]) for g in groups), 0)
        self.assertEqual(sum(map(Decimal, info["impact"].values())), -100)

    def test_no_quote_does_not_assume_zero_profit_or_mix_pass_throughs_other_jobs_or_currencies(
        self,
    ):
        j = self.jobs[0]
        empty = self.charge(item="Import taxes", amount="980.20")
        Charge.objects.filter(pk=empty["charge"]).update(pass_through=True)
        self.assertIsNone(self.money(j)["explanation"])
        draft = self.charge(item="Dispatch", direction="AP", amount="21.60")
        self.create(
            "bills",
            self.draft(
                dict(draft, amount="180.40", tax="0.40", reason="Extra work"),
                reference="REVIEW",
                evidence="Under review",
            ),
        )
        self.issue("LEGACY", item="Gate", amount="7")
        self.charge(1, amount="7408.73", direction="AP")
        self.charge(currency="JPY", amount="3001", direction="AP")
        self.charge(currency="KWD", amount="3.001")
        void = self.charge(amount="51.13")
        Charge.objects.filter(pk=void["charge"]).update(state="void", void_reason="Cancelled")
        usd = self.money(j)["explanation"]
        self.assertFalse(usd["quoted"] or usd["lower"])
        self.assertTrue(usd["loss"])
        self.assertEqual(usd["baseline"], "-14.60")
        self.assertIsNone(usd["impact"]["basis"])
        a, b = usd["groups"]
        self.assertEqual((a["contribution"], b["contribution"]), ("-21.60", "7.00"))
        for v in (a, b):
            self.assertIsNone(v["quoted"])
            self.assertIsNone(v["change"])
            self.assertIsNone(v["fees"][0]["bill"])
        for raw in ("980.20", "180.40", "7408.73", "3001", "3.001", "51.13", "Import taxes"):
            self.assertNotIn(raw, str(usd))
        self.assertEqual(self.money(j, "JPY")["explanation"]["baseline"], "-3001")
        self.assertEqual(self.money(j, "KWD")["explanation"]["baseline"], "3.001")
        self.use(self.member(Role.OPS), self.workspace)
        self.assertNotIn("financial", self.call("get", f"shipments/{j['id']}/outcome"))

    def test_identical_names_on_opposing_sides_can_have_equal_and_opposite_contributions(self):
        j = self.accepted()
        for direction in ["AR", "AP"]:
            self.charge(shipment=j["id"], amount="45.03", direction=direction, item="Fees")
        info = self.money(j)["explanation"]
        lines = [g for g in info["groups"] if g["item"] == "Fees"]
        self.assertEqual(
            [(r["side"], r["change"]) for r in lines], [("AP", "-45.03"), ("AR", "45.03")]
        )
        self.assertEqual(info["impact"]["basis"], "0.00")
        self.assertFalse(info["loss"] or info["lower"])

    def test_ask_discloses_ranked_sides_and_clickable_evidence_without_conflating_currency(self):
        j, _, _, extra, _, _ = self.adjusted()
        self.charge(shipment=j["id"], amount="71.03", item="Delivery")
        self.charge(
            shipment=j["id"], amount="5001", item="Screening", currency="JPY", direction="AP"
        )
        result = self.ask(j["number"] + " 为什么毛利比报价低")
        self.assertIn("毛利减少最多 · 应付 · Port handling · USD · -50.00", result["answer"])
        self.assertIn("毛利增加最多 · 应收 · Delivery · USD · 71.03", result["answer"])
        self.assertIn("最大净成本项 · 应付 · Screening · JPY · -5001", result["answer"])
        now = self.ask("Explain the margin vs quote", result, lang="en")
        self.assertIn("Largest drag · AP · Port handling · USD · -50.00", now["answer"])
        (drag,) = [r for r in now["proof"]["rows"] if r["label"].startswith("Largest drag")]
        for pk in extra:
            self.assertIn(Charge.objects.get(pk=pk).number, drag["note"])
        self.assertIn("f_job=" + str(j["id"]), drag["to"])
        self.use(self.member(Role.SERVICE), self.workspace)
        self.ask(j["number"] + " 本票毛利差异", status=403)


class Review(Impact, ProfitCase):
    def prepare(self, job, code="USD", lang="en", status=201):
        return self.call(
            "post", "briefs", dict(shipment=job["id"], profit_currency=code, lang=lang), status
        )

    def execute(self, plan, status=200, **kwargs):
        proposal = plan["brief"]["actions"][0]
        return self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=proposal["key"]),
            status,
            plan["version"],
            **kwargs,
        )

    def result(self, plan, status=200):
        return self.call("get", f"briefs/{plan['id']}/results", status=status)

    def test_recheck_exact_evidence_approve_once_and_measure_again_after_completion(self):
        j, _, _, _, bill, _ = self.adjusted()
        start = Task.objects.count()
        p = self.prepare(j)
        twin = self.prepare(j, "USD", "zh")
        self.assertIn("毛利减少最多", twin["brief"]["summary"])
        self.assertIn("Largest drag", p["brief"]["summary"])
        evidence = p["brief"]["margin"]
        self.assertEqual((evidence["profit"], evidence["difference"]), ("0.00", "-100.00"))
        self.assertIn(bill["number"], str(evidence))
        self.assertFalse(p["brief"]["draft"])
        self.assertEqual(self.check(p)["status"], "current")
        c = self.charge(shipment=j["id"], direction="AP", amount="18.64", item="Handling")
        self.execute(p, 409)
        update = self.check(p)
        self.assertEqual(update["status"], "expired")
        self.assertIn("margin", {v["purpose"] for v in update["impacts"]})
        self.assertEqual(
            next(v["to"] for v in update["rows"] if v["kind"] == "cost"), f"/charges/{c['charge']}"
        )
        now = self.follow(p, update)
        self.assertEqual(now["inputs"]["profit_currency"], "USD")
        self.assertEqual(now["brief"]["margin"]["profit"], "-18.64")
        self.assertEqual(Task.objects.count(), start)
        second = self.prepare(j)
        key = str(uuid4())
        done = self.execute(now, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.execute(now, HTTP_IDEMPOTENCY_KEY=key)["id"], done["id"])
        self.execute(second, 409)
        self.assertEqual(Task.objects.count(), start + 1)
        self.assertEqual(self.money(j)["profit"]["profit"], "-18.64")
        task = Task.objects.get(pk=done["task"])
        self.assertEqual(task.owner.user, self.owner)
        self.assertEqual(task.shipment_id, j["id"])
        self.assertEqual(
            (task.source, task.priority, task.customer_draft), ("issue-margin-USD", "high", {})
        )
        fee = self.charge(shipment=j["id"], currency="JPY", amount="3991", direction="AP")
        yen = self.prepare(j, "JPY")
        self.assertEqual(yen["brief"]["margin"]["profit"], "-3991")
        self.assertIsNone(yen["brief"]["actions"][0]["task"])
        assigned = self.execute(yen)
        separate = Task.objects.get(pk=assigned["task"])
        self.assertNotEqual(task.pk, separate.pk)
        self.assertEqual((separate.shipment_id, separate.source), (j["id"], "issue-margin-JPY"))
        self.assertEqual(self.prepare(j, "JPY")["brief"]["actions"][0]["task"], separate.pk)
        same = self.prepare(j)
        self.assertEqual(same["brief"]["actions"][0]["task"], task.pk)
        self.execute(same, 400)
        self.call(
            "post",
            f"tasks/{task.pk}/complete",
            dict(resolution="Documents checked"),
            200,
            task.version,
        )
        after = self.result(done)["evidence"]
        self.assertTrue(after["task"]["completed"])
        self.assertTrue(after["task"]["active"])
        self.assertEqual(after["margin"]["change"], "0.00")
        self.charge(shipment=j["id"], direction="AR", amount="118.64", item="Other revenue")
        final = self.result(done)["evidence"]
        self.assertFalse(final["task"]["active"])
        self.assertEqual(
            final["margin"],
            dict(
                currency="USD",
                prior="-18.64",
                quoted="100.00",
                current="100.00",
                change="118.64",
                difference="0.00",
                active=False,
            ),
        )
        self.assertEqual(self.prepare(j)["brief"]["actions"], [])
        self.assertEqual(
            self.call("get", f"briefs/{done['id']}")["brief"]["margin"]["profit"], "-18.64"
        )
        self.assertTrue(self.result(assigned)["evidence"]["task"]["active"])
        Charge.objects.filter(pk=fee["charge"]).update(
            state="void", void_reason="Duplicate document"
        )
        withdrawn = self.result(assigned)["evidence"]
        self.assertIsNone(withdrawn["task"]["active"])
        self.assertEqual(
            withdrawn["margin"],
            dict(
                currency="JPY",
                prior="-3991",
                quoted=None,
                current=None,
                change=None,
                difference=None,
                active=None,
            ),
        )
        self.assertEqual(self.result(done)["evidence"]["margin"], final["margin"])

    def test_no_quote_currency_specific_loss_and_removal_do_not_imply_success(self):
        j = self.jobs[0]
        c = self.charge(currency="JPY", amount="3991", direction="AP")
        self.charge(currency="KWD", amount="0.009", direction="AP")
        self.charge(currency="USD", amount="6591", direction="AR")
        p = self.prepare(j, "JPY")
        self.assertIn("Largest net cost", p["brief"]["summary"])
        self.assertIsNone(p["brief"]["margin"]["quote"])
        self.assertNotIn("6591", str(p["brief"]["margin"]))
        done = self.execute(p)
        k = self.prepare(j, "KWD")
        self.assertEqual(k["brief"]["margin"]["profit"], "-0.009")
        other = self.execute(k)
        self.assertNotEqual(done["task"], other["task"])
        self.assertFalse(self.prepare(j)["brief"]["actions"])
        self.assertFalse(self.prepare(j, "EUR")["brief"]["actions"])
        Charge.objects.filter(pk=c["charge"]).update(state="void", void_reason="Cancelled")
        live = self.result(done)["evidence"]
        self.assertIsNone(live["task"]["active"])
        self.assertEqual(
            live["margin"],
            dict(
                currency="JPY",
                prior="-3991",
                quoted=None,
                current=None,
                change=None,
                difference=None,
                active=None,
            ),
        )
        self.assertTrue(self.result(other)["evidence"]["task"]["active"])
        withdrawn = self.call(
            "post",
            f"briefs/{other['id']}/withdraw",
            dict(reason="Joint review"),
            200,
            other["version"],
        )
        self.assertNotIn("margin", self.result(withdrawn)["evidence"])
        self.assertIsNone(self.prepare(j, "KWD")["brief"]["actions"][0]["task"])

    def test_priced_evidence_is_restricted_during_proposal_execution_and_result_lookup(self):
        j, _, _, _, bill, _ = self.adjusted()
        for extra in [
            dict(text="unrelated"),
            dict(bill=bill["id"]),
            dict(fields={"volume": "1"}),
            dict(strategy="cost"),
        ]:
            self.call("post", "briefs", dict(shipment=j["id"], profit_currency="USD", **extra), 400)
        self.prepare(j, "QQQ", status=400)
        self.call("post", "briefs", dict(text="Cost?", profit_currency="USD"), 400)
        self.use(self.member(Role.FINANCE), self.workspace)
        p = self.prepare(j)
        done = self.execute(p)
        self.assertTrue(self.result(done)["evidence"]["margin"]["active"])
        self.use(self.member(Role.OPS), self.workspace)
        self.prepare(j, status=403)
        self.call("get", f"briefs/{p['id']}", status=404)
        self.result(done, 404)
        task = self.call("get", f"tasks/{done['task']}")
        for secret in ("530.00", "100.00", "Port handling", bill["number"]):
            self.assertNotIn(secret, str(task))
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.assertEqual(self.result(done)["evidence"]["margin"]["prior"], "0.00")
        self.prepare(j, status=403)
        self.use(self.owner, self.remote)
        self.prepare(j, status=404)
        self.result(done, 404)
