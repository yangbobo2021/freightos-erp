# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An original supplier line stays intact while explicitly sharing its cost across jobs."""

from datetime import timedelta
from decimal import Decimal
from random import Random

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from ops.billing.models import BillLine, FreightBill
from ops.models import Charge, Shipment
from ops.money import digits
from ops.payables.distribute import breakdown
from ops.payables.models import SupplierLink

from .test_payables import SourceCase
from .test_profit import values


class Shares(SimpleTestCase):
    def test_apportioned_original_tax_and_net_conserve_small_and_large_cash_amounts(self):
        rng = Random(311040)
        for code in ("JPY", "USD", "KWD"):
            unit = Decimal(1).scaleb(-digits(code))
            for j in range(65):
                n = rng.randrange(2, 26)
                line = dict(amount=unit * rng.randrange(1, 1000000000000))
                if j == 0:
                    line["amount"] = n * unit
                line["tax"] = line["amount"] - unit if j % 2 else line["amount"] // 2
                rows = []
                for i in range(n):
                    estimate = unit * (1 if j == 0 else rng.randrange(1, 500))
                    r = dict(
                        id=i, number=str(i), house="", customer="First", suggested=i, measures={}
                    )
                    c = dict(id=i, version=1, number=str(i), item="Cost", estimate=str(estimate))
                    rows.append((r, c, None))
                parts = breakdown(rows, line, dict(basis="estimate"), code)
                for key in ("amount", "tax", "net"):
                    wanted = line.get(key, line["amount"] - line["tax"])
                    self.assertEqual(sum(Decimal(p[key]) for p in parts), wanted)
                    self.assertTrue(all(Decimal(p[key]) >= 0 for p in parts))
            with self.assertRaises(ValidationError):
                breakdown(rows, dict(amount=unit, tax=0), dict(basis="equal"), code)


class CostCase(SourceCase):
    def group(self, mode="ocean", master="SEA01"):
        lane = dict(
            mode=mode,
            origin="CNPVG" if mode == "air" else "CNSHA",
            destination="DEFRA" if mode == "air" else "NLRTM",
        )
        self.consol = self.create(
            "consols",
            dict(
                **lane,
                carrier=self.party,
                vessel="Flora",
                voyage="AL39",
                mbl=master,
                etd=str(self.today),
                eta=str(self.today + timedelta(days=3)),
            ),
        )
        self.main = master
        for i, job in enumerate(self.jobs):
            Shipment.objects.filter(pk=job["id"]).update(
                **lane,
                consol_id=self.consol["id"],
                hbl=f"HA-{i}",
                packages=i + 2,
                weight=("150", "450")[i],
                volume=("1.801", "1.2")[i],
                equipment="LOOSE" if mode == "air" else "LCL",
            )
        return self.consol

    def prepare(
        self,
        code="USD",
        price="120.01",
        tax="10.31",
        ref="COST-71",
        item="Handling",
        caption="Handling",
        estimates=("100", "20"),
    ):
        self.estimated = tuple(map(Decimal, estimates))
        self.targets = [
            self.charge(i, direction="AP", item=caption, currency=code, amount=a)
            for i, a in enumerate(estimates)
        ]
        for fee, raw in zip(self.targets, self.estimated, strict=True):
            self.assertEqual(Decimal(fee["amount"]), raw)
        text = (
            self.source(ref=ref, job=self.main, item=item, total=price)
            .replace("USD", code)
            .replace(price + " | 0", price + " | " + tax)
        )
        packet = self.create("payables", dict(text=text))
        self.packet = packet
        self.proposal = self.match(packet)
        self.scope = self.read()
        return self.scope

    def read(self, status=200, **kw):
        return self.act_source(
            self.packet,
            "allocation",
            status,
            document=self.proposal["document"],
            **{"line": 1, "consol": self.main, **kw},
        )

    def selection(self, basis="estimate", **kw):
        return dict(
            {
                "basis": basis,
                "snapshot": self.scope["snapshot"],
                "consol": self.consol["number"],
                "picks": [{"charge": c["charge"]} for c in reversed(self.targets)],
            },
            **kw,
        )

    def ask(self, status=200, **kw):
        return self.read(status, selection=self.selection(**kw))

    def decision(self, **kw):
        offer = self.ask(**kw)
        return dict(
            reason="Checked supplier rate basis and all covered houses",
            allocation=dict(self.selection(**kw), proof=offer["proof"], checked=True),
        )

    def send(self, choice, status=200, extra=None):
        response = self.submit(self.packet, self.proposal, [choice, *(extra or [])], status)
        if status == 200:
            return self.call("get", response["link"][1:])
        return response

    def approve(self, bill, status=200):
        self.use(self.peer, self.workspace)
        answer = self.act(bill, "approve", status)
        self.use(self.owner, self.workspace)
        if status == 200:
            self.assertEqual((answer["id"], answer["state"]), (bill["id"], "issued"))
        return answer

    def profit(self, **kw):
        return values(self.call("get", "performance", dict(report="profit", currency="USD", **kw)))


class SharedCharges(CostCase):
    def reconcile(self, offer, basis, code, parts, posted=None, *, factors=None):
        # Expected rows are keyed by the original job and AP item, never the
        # ordering of suggestions or the order in which picks were submitted.
        expected = {}
        for index, (job, fee, amounts) in enumerate(
            zip(self.jobs, self.targets, parts, strict=True)
        ):
            key = (job["id"], job["number"], f"HA-{index}", fee["charge"])
            expected[key] = amounts
        gross, tax, net = (sum(Decimal(x) for x in col) for col in zip(*parts, strict=True))
        source = dict(ref=self.main, item="Handling", amount=str(gross), tax=str(tax))
        self.assertEqual(gross - tax, net)

        def read(rows):
            self.assertEqual(len(rows), 2)
            self.assertEqual(
                {k: sum(Decimal(row[k]) for row in rows) for k in ("amount", "tax", "net")},
                dict(amount=gross, tax=tax, net=net),
            )
            return {
                (row["shipment"], row["job"], row["house"], row["charge"]): (
                    row["amount"],
                    row["tax"],
                    row["net"],
                )
                for row in rows
            }

        def check(group):
            self.assertEqual((group["line"], group["basis"], group["currency"]), (1, basis, code))
            self.assertEqual(group["source"], source)
            self.assertEqual(Decimal(group["net"]), net)
            self.assertEqual(read(group["parts"]), expected)
            estimates = {
                target["charge"]: value
                for target, value in zip(self.targets, self.estimated, strict=True)
            }
            self.assertEqual(Decimal(group["estimate"]), sum(estimates.values()))
            self.assertEqual(Decimal(group["variance"]), gross - sum(estimates.values()))
            for part in group["parts"]:
                fee = part["charge"]
                self.assertEqual(Decimal(part["estimate"]), estimates[fee])
                self.assertEqual(
                    Decimal(part["variance"]), Decimal(part["amount"]) - estimates[fee]
                )
            if factors:
                by_id = {
                    c["charge"]: Decimal(x) for c, x in zip(self.targets, factors, strict=True)
                }
                self.assertEqual({r["charge"]: Decimal(r["factor"]) for r in group["parts"]}, by_id)
            if basis == "chargeable":
                self.assertEqual(group["divisor"], 6000)
                self.assertEqual(Decimal(group["increment"]), Decimal("0.5"))
            if basis == "wm":
                self.assertEqual(Decimal(group["increment"]), Decimal("0.1"))

        check(offer)
        if posted is None:
            return
        linked = SupplierLink.objects.get(bill_id=posted["id"], source_id=self.packet["id"])
        self.assertEqual(linked.checked["lines"], [source])
        (assignment,) = linked.assignments
        check(assignment["allocation"])
        for invoice in (posted, self.call("get", f"bills/{posted['id']}")):
            self.assertEqual((invoice["id"], invoice["state"]), (posted["id"], "issued"))
            self.assertEqual(
                (invoice["currency"], invoice["amount"], invoice["tax"]),
                (code, str(gross), str(tax)),
            )
            rows = []
            for line in invoice["lines"]:
                job = line["shipment"]
                self.assertEqual(job["master"], self.main)
                self.assertEqual((line["state"], line["current"]), ("invoiced", line["amount"]))
                rows.append(dict(line, shipment=job["id"], job=job["number"], house=job["house"]))
            self.assertEqual(read(rows), expected)
        actual = BillLine.objects.filter(bill_id=posted["id"], reserved=True).select_related(
            "charge"
        )
        self.assertEqual(len(actual), 2)
        for row in actual:
            key = (
                row.charge.shipment_id,
                row.shipment["number"],
                row.shipment["house"],
                row.charge_id,
            )
            self.assertEqual(
                (row.amount, row.tax, row.amount - row.tax), tuple(map(Decimal, expected[key]))
            )
            self.assertEqual(
                (row.charge.state, row.charge.amount, row.charge.currency),
                ("invoiced", Decimal(expected[key][0]), code),
            )

    def test_ocean_master_to_costs_and_margin_requires_an_independent_reviewer(self):
        self.group()
        for i in range(2):
            self.charge(i, amount="120")
        scope = self.prepare()
        (row,) = self.proposal["rows"]
        self.assertIsNone(row["proposed"])
        self.assertEqual(row["reason"], "master")
        self.assertEqual(row["share"]["jobs"], 2)
        self.assertEqual(
            [j["suggested"] for j in scope["jobs"]], [t["charge"] for t in self.targets]
        )
        calc = self.ask(basis="weight")
        pairs = [("30.00", "2.58", "27.42"), ("90.01", "7.73", "82.28")]
        self.reconcile(calc, "weight", "USD", pairs, factors=(150, 450))
        self.assertEqual(calc["variance"], "0.01")
        self.assertEqual(self.profit()["profit"], "120.00")
        bill = self.send(self.decision(basis="weight"))
        self.assertEqual(bill["source"], self.packet["id"])
        self.assertEqual(bill["state"], "review")
        self.assertEqual(self.profit()["profit"], "120.00")
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 2)
        self.act(bill, "approve", 403)
        posted = self.approve(bill)
        self.reconcile(calc, "weight", "USD", pairs, posted, factors=(150, 450))
        self.assertEqual(posted["amount"], "120.01")
        link = SupplierLink.objects.get()
        self.assertEqual(len(link.checked["lines"]), 1)
        self.assertEqual(link.assignments[0]["allocation"], calc)
        self.assertEqual(self.profit()["profit"], "130.30")
        self.assertEqual(self.profit(f_consol=self.consol["id"])["profit"], "130.30")
        self.assertEqual(self.profit(f_job=self.jobs[0]["id"])["profit"], "92.58")
        self.assertEqual(self.profit(f_job=self.jobs[1]["id"])["profit"], "37.72")
        self.assertEqual(self.profit()["ap_delta"], "-10.30")

    def test_air_volume_weight_rounds_each_house_according_to_explicit_terms(self):
        self.group("air", "928-12345675")
        self.prepare(code="KWD", price="750.501", tax="0.501")
        self.ask(400, basis="chargeable")
        self.ask(400, basis="wm", increment="0.1")
        params = dict(basis="chargeable", divisor=6000, increment="0.5")
        proposal = self.ask(**params)
        self.assertEqual([Decimal(p["factor"]) for p in proposal["parts"]], [Decimal("300.5"), 450])
        pairs = [("300.500", "0.201", "300.299"), ("450.001", "0.300", "449.701")]
        self.reconcile(proposal, "chargeable", "KWD", pairs, factors=("300.5", 450))
        posted = self.approve(self.send(self.decision(**params)))
        self.reconcile(proposal, "chargeable", "KWD", pairs, posted, factors=("300.5", 450))
        self.assertEqual((posted["currency"], posted["tax"]), ("KWD", "0.501"))

    def test_ocean_weight_measurement_zero_digit_currency_and_stable_ties(self):
        self.group()
        second = Shipment.objects.filter(pk=self.jobs[1]["id"])
        second.update(weight="2249")
        self.prepare(code="JPY", price="101", tax="100")
        self.ask(400, basis="chargeable", increment="1", divisor=6000)
        wm = self.ask(basis="wm", increment=".1")
        self.assertEqual(
            [Decimal(p["factor"]) for p in wm["parts"]], [Decimal("1.9"), Decimal("2.3")]
        )
        self.reconcile(
            wm, "wm", "JPY", [("46", "46", "0"), ("55", "54", "1")], factors=("1.9", "2.3")
        )
        for basis, ratio, pairs in [
            ("pieces", (2, 3), [("40", "40", "0"), ("61", "60", "1")]),
            ("equal", (1, 1), [("51", "50", "1"), ("50", "50", "0")]),
            ("volume", ("1.801", "1.2"), [("61", "60", "1"), ("40", "40", "0")]),
        ]:
            self.reconcile(self.ask(basis=basis), basis, "JPY", pairs, factors=ratio)
        for field, prior in (("weight", "2249"), ("volume", "1.2"), ("packages", 3)):
            second.update(**{field: None})
            self.scope = self.read()
            method = "pieces" if field == "packages" else field
            attempts = [dict(basis=method)]
            if field != "packages":
                attempts.insert(0, dict(basis="wm", increment=".1"))
            for option in attempts:
                rejected = self.ask(400, **option)
                self.assertIn(self.jobs[1]["number"], str(rejected))
                self.assertNotIn(self.jobs[0]["number"], str(rejected))
            self.assertFalse(FreightBill.objects.exists())
            second.update(**{field: prior})
        self.scope = self.read()
        # Updating a cargo value after the preview cannot succeed even if the amounts are unchanged.
        choice = self.decision(basis="equal")
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(weight="10")
        self.send(choice, 409)
        self.assertFalse(FreightBill.objects.exists())

    def test_manual_tax_and_repeated_estimate_checks_are_enforced_on_every_confirmation(self):
        self.group()
        self.prepare()
        a, b = self.targets
        x = dict(charge=a["charge"], amount="47", tax="4")
        y = dict(charge=b["charge"], amount="73.01", tax="6.31")
        valid = dict(basis="manual", picks=[x, y])
        self.reconcile(
            self.ask(basis="estimate"),
            "estimate",
            "USD",
            [("100.01", "8.59", "91.42"), ("20.00", "1.72", "18.28")],
            factors=(100, 20),
        )
        pairs = [("47.00", "4.00", "43.00"), ("73.01", "6.31", "66.70")]
        preview = self.ask(**valid)
        self.reconcile(preview, "manual", "USD", pairs)
        self.ask(400, basis="equal", picks=[x, y])
        for wrong in (
            [x, dict(y, amount="73")],
            [x, dict(y, tax="6.30")],
            # Keep both totals correct when exercising the per-house rules.
            [dict(x, tax="11.31"), dict(y, tax="-1")],
            [dict(x, tax="-1"), dict(y, tax="11.31")],
            [dict(x, amount="46.999"), dict(y, amount="73.011")],
            [dict(x, tax="4.001"), dict(y, tax="6.309")],
            [x, y, x],
            [x, y, y],
            [dict(x, amount="1"), dict(y, amount="119.01")],
            [dict(x, amount="119.01"), dict(y, amount="1")],
        ):
            self.ask(400, basis="manual", picks=wrong)
            self.assertFalse(FreightBill.objects.exists() or BillLine.objects.exists())
        choice = self.decision(**valid)
        self.send(dict(choice, reason=""), 400)
        self.send(dict(choice, charge=x["charge"]), 400)
        for checked in (False, 1, "on"):
            self.send(dict(choice, allocation=dict(choice["allocation"], checked=checked)), 400)
        self.send(
            dict(
                choice,
                allocation=dict(
                    choice["allocation"], picks=[dict(x, amount="46"), dict(y, amount="74.01")]
                ),
            ),
            409,
        )
        self.assertFalse(BillLine.objects.exists())
        posted = self.approve(self.send(choice))
        self.assertEqual(posted["tax"], "10.31")
        self.reconcile(preview, "manual", "USD", pairs, posted)

    def test_changed_weights_and_added_jobs_must_be_returned_before_reviewing_again(self):
        self.group()
        self.prepare()

        def still_pending(bill, state="review"):
            self.assertEqual(FreightBill.objects.get(pk=bill["id"]).state, state)
            self.assertCountEqual(
                Charge.objects.values_list("pk", "state", "amount"),
                [
                    (x["charge"], "estimated", raw)
                    for x, raw in zip(self.targets, self.estimated, strict=True)
                ],
            )
            self.assertCountEqual(
                BillLine.objects.filter(reserved=True).values_list("bill_id", "charge_id"),
                [(bill["id"], x["charge"]) for x in self.targets],
            )

        original = self.ask(basis="volume")
        self.reconcile(
            original,
            "volume",
            "USD",
            [("72.02", "6.19", "65.83"), ("47.99", "4.12", "43.87")],
            factors=("1.801", "1.2"),
        )
        first = self.send(self.decision(basis="volume"))
        j = Shipment.objects.get(pk=self.jobs[0]["id"])
        j.volume = "3.25"
        j.save(update_fields=["volume"])
        self.approve(first, 409)
        still_pending(first)
        self.use(self.peer, self.workspace)
        returned = self.act(first, "reject", reason="Updated CBM")
        self.assertEqual((returned["id"], returned["state"]), (first["id"], "returned"))
        self.use(self.owner, self.workspace)
        still_pending(first, "returned")
        self.packet = self.call("get", f"payables/{self.packet['id']}")
        self.act_source(
            self.packet,
            "allocation",
            400,
            line=1,
            consol=self.main,
            document=self.proposal["document"],
        )
        still_pending(first, "returned")
        cancelled = self.act(returned, "cancel", reason="Remeasured")
        self.assertEqual((cancelled["id"], cancelled["state"]), (first["id"], "cancelled"))
        self.assertFalse(BillLine.objects.filter(reserved=True).exists())
        self.proposal = self.match(self.packet)
        self.scope = self.read()
        next_offer = self.ask(basis="volume")
        self.reconcile(
            next_offer,
            "volume",
            "USD",
            [("87.65", "7.53", "80.12"), ("32.36", "2.78", "29.58")],
            factors=("3.25", "1.2"),
        )
        second = self.send(self.decision(basis="volume"))
        self.assertNotEqual(second["id"], first["id"])
        self.assertEqual(
            SupplierLink.objects.get(bill_id=second["id"]).assignments[0]["allocation"],
            next_offer,
        )
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                consol=self.consol["id"],
                equipment="LCL",
                quantity=1,
                hbl="HA-Extra",
            ),
        )
        self.approve(second, 409)
        still_pending(second)
        # Reopen the *same original*. Recomputing the first split using today's
        # weights or presenting both entries as active would obscure the correction.
        record = self.call("get", f"payables/{self.packet['id']}")
        self.assertEqual(record["id"], self.packet["id"])
        self.assertEqual(len(record["results"]), 2)
        by_bill = {r["bill"]: r for r in record["results"]}
        self.assertEqual(set(by_bill), {first["id"], second["id"]})
        for bill, state, offer in ((first, "cancelled", original), (second, "review", next_offer)):
            result = by_bill[bill["id"]]
            self.assertEqual((result["number"], result["state"]), (bill["number"], state))
            self.assertEqual(result["checked"]["lines"], [offer["source"]])
            (item,) = result["items"]
            self.assertEqual(item["allocation"], offer)
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 2)
        self.assertFalse(Charge.objects.filter(state="invoiced").exists())

    def test_confirmed_consistent_history_suggests_a_basis_until_a_supplier_credit(self):
        self.group()
        bills = []
        for i in range(2):
            self.prepare(ref=f"INV-{i}", caption="Port cost", item="Gateway")
            self.assertFalse(self.scope["history"]["basis"])
            bills.append(self.approve(self.send(self.decision(basis="pieces"))))
        self.prepare(ref="INV-3", caption="Port cost", item="Gateway")
        self.assertEqual(self.scope["history"]["counts"], {"pieces": 2})
        self.assertEqual(self.scope["history"]["basis"], "pieces")
        self.assertEqual([r["reason"] for r in self.scope["jobs"]], ["history", "history"])
        choice = self.decision(basis="weight")
        self.act(
            bills[0],
            "credit",
            issued_on=str(self.today),
            reference="ADJ-1",
            reason="Correct invoice",
            evidence="Supplier correction",
            kind="replace",
        )
        self.send(choice, 409)
        live = self.read()
        self.assertFalse(live["history"]["basis"])
        self.assertEqual(live["jobs"][0]["reason"], "choose")

    def test_wrong_currency_vendor_closed_or_reserved_charges_and_duplicate_targets(self):
        self.group()
        held = self.charge(0, direction="AP", item="Handling")
        wrong = self.charge(1, direction="AP", item="Handling", party="Another supplier")
        wrong_currency = self.charge(
            0, direction="AP", item="Handling", currency="JPY", amount="105"
        )
        receivable = self.charge(0, item="Handling")
        extra = self.charge(0, direction="AP", item="Handling")
        self.create("bills", self.draft(held, reference="PENDING", evidence="Other invoice"))
        pool = self.prepare()
        self.assertEqual(pool["jobs"][0]["held"], 1)
        self.assertEqual(pool["jobs"][0]["reason"], "conflict")
        self.assertIsNone(pool["jobs"][0]["suggested"])
        for bad in (wrong, wrong_currency, held, receivable, extra):
            self.ask(
                400, picks=[dict(charge=bad["charge"]), dict(charge=self.targets[0]["charge"])]
            )
        self.read(400, line=0)
        self.read(400, line=2)
        self.read(400, consol="NO-SUCH-MASTER")
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(stage="closed")
        self.assertEqual(self.read()["jobs"][1]["reason"], "closed")
        self.use(self.member("sales"), self.workspace)
        self.read(403)
        self.use(self.member("auditor"), self.workspace)
        self.read(403)
        self.use(self.owner, self.remote)
        self.read(404)

    def test_confirmed_subset_and_single_charge_rows_merge_with_original_evidence(self):
        self.group()
        third = self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                consol=self.consol["id"],
                equipment="LCL",
                quantity=1,
                hbl="HA-Another",
            ),
        )
        self.prepare()
        self.assertEqual(self.scope["jobs"][2]["reason"], "missing")
        line = self.proposal["document"]["lines"][0]
        self.proposal = self.match(
            self.packet,
            lines=[line, dict(line, amount="11.00", tax="0.51", ref=self.jobs[1]["number"])],
            total="131.01",
            tax_total="10.82",
        )
        self.scope = self.read()
        share = self.decision(basis="equal")
        one = self.targets[1]
        self.send(share, 400, extra=[one])
        ready = self.send(share, extra=[dict(one, reason="Two original rows include delivery")])
        self.assertEqual(ready["items"], 2)
        posted = self.approve(ready)
        for invoice in (ready, posted, self.call("get", f"bills/{ready['id']}")):
            keys = ("estimate", "amount", "tax", "net", "variance")
            self.assertEqual(
                tuple(invoice[k] for k in keys),
                ("120.00", "131.01", "10.82", "120.19", "11.01"),
            )
            self.assertCountEqual(
                [
                    (r["charge"], r["shipment"]["id"], *(r[k] for k in keys))
                    for r in invoice["lines"]
                ],
                [
                    (
                        self.targets[0]["charge"],
                        self.jobs[0]["id"],
                        "100.00",
                        "60.01",
                        "5.16",
                        "54.85",
                        "-39.99",
                    ),
                    (one["charge"], self.jobs[1]["id"], "20.00", "71.00", "5.66", "65.34", "51.00"),
                ],
            )
        self.assertEqual(BillLine.objects.filter(bill_id=ready["id"]).count(), 2)
        self.assertEqual(self.profit()["ap_delta"], "0.19")
        self.assertEqual(self.profit()["profit"], "-120.19")
        self.assertEqual(self.profit(f_job=self.jobs[1]["id"])["profit"], "-65.34")
        row, second = SupplierLink.objects.get().assignments
        self.assertEqual(row["allocation"]["omitted"][0]["id"], third["id"])
        self.assertEqual(second["charge"], one["charge"])
        self.assertEqual(Charge.objects.get(pk=one["charge"]).amount, Decimal("71.00"))
        self.assertEqual(
            [
                (r["ref"], r["amount"], r["tax"])
                for r in SupplierLink.objects.get().checked["lines"]
            ],
            [(self.main, "120.01", "10.31"), (self.jobs[1]["number"], "11.00", "0.51")],
        )

    def test_second_charge_revision_alone_invalidates_submission_and_approval(self):
        self.group()
        self.prepare()
        first, second = self.targets
        old = self.decision(basis="weight")

        def revise_second(offset):
            # Simulate an intervening revision without changing measures,
            # candidate amounts, identifiers or any other business field.
            version = second["version"] + offset
            changed = Charge.objects.filter(pk=second["charge"], version=version - 1).update(
                version=version
            )
            self.assertEqual(changed, 1)

        def unchanged(offset):
            self.assertCountEqual(
                Charge.objects.values_list("pk", "state", "version", "amount"),
                [
                    (first["charge"], "estimated", first["version"], Decimal("100")),
                    (second["charge"], "estimated", second["version"] + offset, Decimal("20")),
                ],
            )
            self.assertEqual(self.profit()["profit"], "-120.00")

        revise_second(1)
        self.send(old, 409)
        unchanged(1)
        self.assertFalse(FreightBill.objects.exists())
        self.assertFalse(BillLine.objects.exists())
        self.assertFalse(SupplierLink.objects.exists())
        self.proposal = self.match(self.packet)
        self.scope = self.read()
        fresh = self.decision(basis="weight")
        bill = self.send(fresh)
        self.assertEqual(bill["state"], "review")

        def preserved():
            self.assertEqual(FreightBill.objects.get(pk=bill["id"]).state, "review")
            self.assertCountEqual(
                BillLine.objects.filter(bill_id=bill["id"]).values_list(
                    "charge_id", "charge_version", "reserved", "amount"
                ),
                [
                    (first["charge"], first["version"], True, Decimal("30.00")),
                    (second["charge"], second["version"] + 1, True, Decimal("90.01")),
                ],
            )

        preserved()
        revise_second(2)
        self.approve(bill, 409)
        unchanged(2)
        preserved()
        self.use(self.peer, self.workspace)
        returned = self.act(bill, "reject", reason="Recheck the second estimate")
        self.assertEqual((returned["id"], returned["state"]), (bill["id"], "returned"))
        self.use(self.owner, self.workspace)
        self.act(returned, "cancel", reason="Recalculate both amounts")
        self.assertFalse(BillLine.objects.filter(reserved=True).exists())
        self.packet = self.call("get", f"payables/{self.packet['id']}")
        self.proposal = self.match(self.packet)
        self.scope = self.read()
        posted = self.approve(self.send(self.decision(basis="weight")))
        self.assertNotEqual(posted["id"], bill["id"])
        self.assertEqual((posted["amount"], posted["tax"]), ("120.01", "10.31"))
        self.assertEqual(self.profit()["profit"], "-109.70")
