# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Task
from ops.warehouse.audit import audit
from ops.warehouse.models import PutawayRecord, StockLot, StockPosting

from .bonded import BondCase
from .receiving import ReceivingCase, ago, inbound_data
from .supply import SupplyCase
from .warehouse import bin_data, house_data, terms_data


class ReceivingTests(ReceivingCase):
    def test_partial_receipt_quality_putaway_and_short_close(self):
        second = self.product("TALLY")
        n = self.notice(
            items=[
                dict(line="1", product=self.prod["id"], quantity=10),
                dict(line="2", product=second["id"], quantity=5),
            ]
        )
        previous = self.view(n)["version"]
        lines = {x["line"]: x["pk"] for x in self.extra(n)["lines"]}
        self.receive(n, scan="OTHER", code=400)
        self.receive(n, at=ago(55), code=400)
        self.receive(n, bin=self.rack["id"], code=400)
        r = self.receive(n, quantity=8, line=lines["1"])
        self.receive(n, quantity=1, code=409)
        next_data = dict(
            line=lines["2"],
            reference="R2",
            at=ago(39),
            scan="TALLY",
            bin=self.dock["id"],
            quantity=5,
            **self.proof,
        )
        self.act(n, "receive", next_data, 409, version=previous)
        self.assertEqual(StockLot.objects.count(), 1)
        other = self.act(n, "receive", next_data)
        self.assertEqual(self.extra(r)["state"], "pending")
        self.assertEqual(self.extra(other)["state"], "pending")

        def quantities(left, right):
            for item, product, expected in [(r, self.prod, left), (other, second, right)]:
                pos = self.extra(self.position(lot__product_id=product["id"]))
                self.assertEqual(pos["lot_id"], self.extra(item)["lot_id"])
                self.assertEqual(pos["pickable"], str(expected))

        quantities(0, 0)
        self.proposal(r, 400)
        self.act(n, "cancel", self.proof, 400)
        self.act(n, "finish", self.proof, 400)
        self.inspect(r, 8)
        quantities(0, 0)
        self.put(r)
        quantities(8, 0)
        self.assertEqual(self.extra(r)["stowed"], "8")
        self.inspect(other, 5)
        quantities(8, 0)
        self.put(other)
        quantities(8, 5)
        self.assertEqual(self.extra(other)["stowed"], "5")
        self.assertEqual(
            {x["line"]: str(x["received"]) for x in self.extra(n)["lines"]}, {"1": "8", "2": "5"}
        )
        self.act(n, "finish", self.proof)
        self.assertEqual(self.extra(n)["state"], "review")
        self.assertEqual(self.extra(n)["flags"], ["short"])
        self.act(n, "review", self.ok, 400)
        self.review(n)
        self.assertEqual(self.extra(n)["state"], "closed")
        self.assertFalse(
            Task.objects.filter(source__startswith="warehouse-", completed_at=None).exists()
        )
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_damage_overage_independent_partial_acceptance_and_quarantine(self):
        n = self.notice(items=[dict(line="1", product=self.prod["id"], quantity=10, batch="A")])
        self.receive(n, quantity=12, damaged=True, code=400)
        r = self.receive(
            n, quantity=12, damaged=True, variance="Broken case", plate="SEAL", batch="B"
        )
        self.assertCountEqual(self.extra(r)["flags"], ["over", "damage", "batch"])
        self.inspect(r, 12, 400)
        self.use(self.keeper, self.workspace)
        self.inspect(r, 10, 400)
        self.inspect(r, 10, reject_bin=self.isolation["id"], reject_plate="RED")
        self.put(r)
        self.assertEqual(self.extra(r)["rejected"], "2")
        self.assertEqual(self.extra(self.position(plate="RED"))["pickable"], "0")
        self.assertEqual(self.extra(self.position(plate="SEAL"))["pickable"], "10")
        self.act(n, "finish", self.proof)
        self.use(self.owner, self.workspace)
        self.act(n, "review", self.ok, 400)
        self.review(n)
        self.assertEqual(audit(self.workspace)["errors"], 0)
        self.assertEqual(StockLot.objects.get().on_hand, 12)

    def test_weight_temperature_expired_and_inspection_refusal(self):
        cold = self.product(
            "COLD", tracking="expiry", temperature_min=-5, temperature_max=5, category="cold"
        )
        n = self.notice(cold)
        fields = dict(batch="BX", expiry=self.expiry, scan="COLD", variance="Recorded temperature")
        self.receive(n, code=400, **fields)
        self.receive(n, code=400, temperature=9, **fields)
        d = self.bin("C1", "receive", low=-3, high=4)
        q = self.bin("C2", "hold", low=-4, high=2)
        r = self.receive(n, temperature=9, bin=d["id"], **fields)
        self.assertEqual(self.extra(r)["flags"], ["thermal"])
        self.use(self.keeper, self.workspace)
        self.inspect(r, 0, reject_bin=q["id"])
        self.assertEqual(self.extra(r)["state"], "done")
        self.assertEqual(self.extra(self.position())["pickable"], "0")
        self.act(n, "finish", self.proof)
        self.assertEqual(self.extra(n)["state"], "review")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_slotting_expands_to_multiple_bins_and_replans_on_interference(self):
        self.act(self.rack, "block", self.proof)
        b = self.bin("B2", "reserve", weight=6)
        n = self.notice()
        r = self.receive(n, plate="P001")
        self.inspect(r, 10)
        self.proposal(r, code=400)
        alt = self.bin("C2", "reserve", weight=4)
        plan = self.proposal(r)
        self.assertEqual({x["bin"] for x in plan["places"]}, {b["id"], alt["id"]})
        self.assertFalse(any(x["plate"] for x in plan["places"]))
        self.opening(self.row(1, place=b))
        self.put(r, plan, 409)
        self.assertEqual(self.extra(r)["stowed"], "0")
        self.bin("D2", "reserve", weight=1)
        plan = self.proposal(r)
        self.assertEqual(len(plan["places"]), 3)
        self.put(r, plan)
        self.assertEqual(self.extra(r)["stowed"], "10")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_human_override_becomes_new_evidence_without_autoposting(self):
        second = self.bin("A02", "reserve", priority=101)
        n = self.notice()
        r = self.receive(n)
        self.inspect(r, 10)
        proposal = self.proposal(r)
        self.assertEqual(proposal["places"][0]["bin"], self.rack["id"])
        proposal["places"][0]["bin"] = second["id"]
        self.put(r, proposal, 400)
        self.put(r, proposal, reason="Faster retrieval by the handler")
        record = PutawayRecord.objects.get()
        self.assertTrue(record.revised)
        self.assertEqual(record.recommendation[0]["bin"], self.rack["id"])
        self.act(n, "finish", self.proof)
        # Match the two bin contents so only learned choices can overcome the original tie-breaker.
        self.opening(self.row(10))
        n2 = self.notice(reference="NEXT")
        r2 = self.receive(n2)
        self.inspect(r2, 10)
        count = StockPosting.objects.count()
        learned = self.proposal(r2)
        self.assertEqual(learned["places"][0]["bin"], second["id"])
        self.assertEqual(count, StockPosting.objects.count())
        self.put(r2, learned)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_manual_partial_stow_and_ledger_balance_with_two_receipts(self):
        n = self.notice()
        a = self.receive(n, 4)
        b = self.receive(n, 6, reference="R2")
        self.inspect(a, 4)
        self.inspect(b, 6)
        self.put(a, data={"places": [dict(bin=self.rack["id"], quantity=2)]}, reason="Partial")
        self.assertEqual(self.extra(a)["stowed"], "2")
        self.put(a)
        self.put(b)
        self.act(n, "finish", self.proof)
        self.assertEqual(self.extra(n)["state"], "closed")
        self.assertEqual(audit(self.workspace)["errors"], 0)
        self.assertEqual(self.extra(self.rack)["weight"], "10")


class DispatchNoticeTests(SupplyCase):
    extensions = SupplyCase.extensions + ("stock",)

    def test_import_actual_remaining_from_ready_purchase_order(self):
        site = self.add("warehouses", house_data(place="DEHAM", zone="Europe/Berlin"))
        terms = self.add("storage-contracts", terms_data(site, self.client_org))
        order = self.ready(60)
        batch = self.allocate(order)
        self.act(batch, "load", {"at": self.when(), "evidence": "Checked"})
        from ops.supply.models import Dispatch

        ship = Dispatch.objects.get(pk=batch["id"]).shipment
        selection = dict(contract=terms["id"], shipment=ship.pk)

        def plan(code=200):
            reply = self.add("inbound", selection, code, "load")
            if code == 200:
                return reply["preview"]["options"][0]["values"]

        d = plan()
        self.assertEqual(d["items"][0]["quantity"], "60")
        fields = {**inbound_data(terms, self.product), **d}
        fields["items"][0]["quantity"] = "40"
        first = self.add("inbound", fields)
        self.assertEqual(plan()["items"][0]["quantity"], "20")
        self.add("inbound", dict(fields, reference="DOUBLE"), 400)
        self.add("inbound", dict(fields, reference="REST", items=plan()["items"]))
        plan(400)
        self.act(first, "arrive", dict(at=self.when(), vehicle="Truck", evidence="claimed"), 400)
        self.act(first, "cancel", {"evidence": "Owner delay"})
        self.assertEqual(plan()["items"][0]["quantity"], "40")


class BondReceivingTests(BondCase):
    extensions = BondCase.extensions + ("stock",)

    def test_physical_bond_requires_authorization_and_prevents_double_receipt(self):
        lot = self.stocked()
        wh = self.add("warehouses", house_data(kind="bonded", bond=self.site["id"]))
        contract = self.add("storage-contracts", terms_data(wh, self.customer, inspect=False))
        dock = self.add("bins", bin_data(wh, "D1", "receive"))
        notice = self.add("inbound", inbound_data(contract, self.prod))
        self.act(notice, "arrive", dict(at=ago(4), vehicle="Truck", evidence="Arrival"))
        line = self.extra(notice)["lines"][0]["pk"]
        data = dict(
            line=line,
            reference="SL1",
            at=ago(3),
            scan="REF",
            bin=dock["id"],
            quantity=10,
            evidence="Checked",
        )
        self.act(notice, "receive", data, 400)
        intake = self.act(notice, "receive", dict(data, bond=lot["id"]))
        self.assertEqual(self.extra(intake)["state"], "stow")
        self.act(
            notice,
            "receive",
            dict(data, bond=lot["id"], quantity=1, reference="SL2", variance="Extra"),
            400,
        )
        self.assertEqual(StockLot.objects.get().bond_id, lot["id"])
