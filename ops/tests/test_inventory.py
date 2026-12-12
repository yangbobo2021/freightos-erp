# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.warehouse.models import StockEvent, StockLot, StockPosition, StockPosting

from .warehouse import WarehouseCase, house_data


class InventoryTests(WarehouseCase):
    def test_large_conversion_review_and_exact_inventory(self):
        p = self.product("LARGE", tracking="serial", weight="0.001", volume="0.000001")
        lines = "货号,货位,数量,序列号\n" + "".join(f"LARGE,A01,1,S{i:05d}\n" for i in range(5000))
        d = self.opening_data()
        del d["evidence"]
        preview = self.add("stock-opening", dict(d, data=lines), 200, "check")["preview"][
            "options"
        ][0]
        self.assertFalse(StockPosition.objects.exists())
        data = preview["values"]
        self.add(
            "stock-opening",
            dict(data, data=lines + "LARGE,A01,1,S5001\n", **self.proof),
            400,
            "import",
        )
        draft = self.add("stock-opening", dict(data, **self.proof), 201, "import")
        self.review(draft)
        self.assertEqual(self.extra(draft)["lines"], 5000)
        self.assertEqual(StockEvent.objects.count(), 1)
        self.assertEqual(StockPosting.objects.count(), 5000)
        self.assertEqual(self.positions(lot__product_id=p["id"]).count(), 5000)
        self.assertEqual(self.extra(self.contract), dict(weight="5", volume="0.005", skus=1))

    def test_trace_owner_site_bin_rules_and_visibility(self):
        next_owner = self.create("customers", {"name": "Second"})
        other = self.terms(customer=next_owner, weight="9")
        p = self.product(customer=next_owner)
        self.expect(self.row(product=p), code=400)
        self.expect(self.row(product=p), contract=other, code=400)
        self.opening(self.row(4, plate="PAL-1"))
        self.expect(self.row(2, p), contract=other, code=400)
        rack = self.bin("B")
        self.expect(self.row(2, p, rack, plate="PAL-1"), contract=other, code=400)
        self.opening(self.row(2, p, rack), contract=other)
        self.assertEqual(
            self.call("get", "work/inventory", dict(customer=next_owner["id"]))["rows"][0]["id"],
            self.position(bin_id=rack["id"])["id"],
        )
        pos = self.position(bin_id=self.rack["id"])
        self.assertEqual(self.extra(pos)["pickable"], "4")
        data = self.call("get", self.contract["link"][1:] + "/download/statement", {"version": 1})
        self.assertEqual(len(data["positions"]), 1)
        self.assertEqual(data["positions"][0]["plate"], "PAL-1")
        self.assertEqual(data["positions"][0]["pickable"], "4")
        self.act(self.site, "block", self.proof)
        self.assertEqual(self.extra(pos)["pickable"], "0")
        self.act(self.site, "restore", self.proof)
        self.act(self.rack, "block", self.proof)
        self.assertEqual(self.extra(pos)["pickable"], "0")
        self.act(self.contract, "close", self.proof, 400)
        self.act(self.rack, "restore", self.proof)
        self.use(self.keeper, self.workspace)
        self.add("warehouses", house_data("X"), 403)
        self.view(self.site)
        self.view(self.contract)
        self.use(self.owner, self.remote)
        self.call("get", pos["link"][1:], status=404)

    def test_batch_rolls_back_when_capacity_changes_and_preserves_ledger(self):
        other = self.bin("B", volume="1.05")
        pending = self.expect(self.row(1), self.row(10, place=other))
        self.act(pending, "review", self.ok, 400)
        self.expect(self.row(6, place=other), self.row(5, place=other), ref="OVER", code=400)
        first = self.opening(self.row(1, place=other), ref="LATER")
        self.review(pending, 400)
        self.assertEqual(StockLot.objects.count(), 1)
        self.assertEqual(StockPosting.objects.count(), 1)
        self.assertEqual(StockEvent.objects.count(), 1)
        self.review(pending, result="decline")
        event = self.extra(first)["event"]
        self.assertEqual(self.extra(dict(link=f"/work/stock-ledger/{event}"))["kind"], "opening")
        pos = self.position()
        self.assertEqual(
            self.call("get", "work/stock-ledger", dict(position=pos["id"]))["rows"][0]["id"], event
        )
        lot = self.extra(pos)["lot_id"]
        self.assertEqual(self.extra(dict(link=f"/work/stock-lots/{lot}"))["on_hand"], "1")
        self.assertEqual(self.extra(other)["volume"], "0.1")

    def test_serial_batch_expiry_temperature_quotas_and_plate_checks(self):
        serial = self.product("S", tracking="serial")
        self.expect(self.row(2, serial, serial="1"), code=400)
        self.expect(self.row(1, serial), code=400)
        row = self.row(1, serial, serial="ABC", plate="(00)123456789012345678")
        self.expect(row, code=400)
        row.update(plate="(00)123456789012345675")
        self.expect(row, row, code=400)
        self.opening(row)
        east = self.add("warehouses", house_data("EAST"))
        other = self.terms(east)
        rack = self.bin("E", site=east)
        self.expect(dict(row, bin=rack["id"], plate="P"), code=400, contract=other)
        cold = self.product(
            "MILK", tracking="expiry", category="cold", temperature_min=2, temperature_max=9
        )
        wide = self.bin("B1", low=-1, high=7)
        chilled = self.bin("B2", low=2, high=8, categories=[dict(category="cold")])
        self.expect(self.row(1, cold, wide, batch="K", expiry=self.expiry), code=400)
        self.expect(self.row(1, cold, chilled, batch="K"), code=400)
        self.expect(self.row(1, cold, chilled, expiry=self.expiry), code=400)
        self.expect(self.row(1, self.prod, chilled), code=400)
        self.opening(self.row(1, cold, chilled, batch="K", expiry=self.expiry), ref="COLD")
        self.assertEqual(self.extra(self.position(bin_id=chilled["id"]))["pickable"], "1")

    def test_time_zone_and_minimum_shelf_life_rules(self):
        from zoneinfo import ZoneInfo

        d = timezone.localdate(timezone=ZoneInfo("Pacific/Kiritimati"))
        east = self.add("warehouses", house_data("EAST", zone="Pacific/Kiritimati", place="KICXI"))
        other = self.terms(east, min_days=7)
        b = self.bin("E", site=east)
        self.opening(self.row(1, place=b, expiry=str(d + timedelta(days=6))), contract=other)
        self.assertEqual(self.extra(self.position(bin_id=b["id"]))["pickable"], "0")
        self.expect(
            self.row(1, place=b, expiry=str(d - timedelta(days=2))),
            ref="BAD",
            contract=other,
            code=400,
        )
        self.expect(
            self.row(1, place=b, manufactured=str(d + timedelta(days=1))),
            ref="BAD",
            contract=other,
            code=400,
        )
        self.opening(
            self.row(2, place=b, expiry=str(d + timedelta(days=7))), ref="OK", contract=other
        )
        self.assertEqual(self.extra(self.position(quantity=2))["pickable"], "2")

    def test_replay_detects_drift_without_touching_business_records(self):
        import io

        from django.core.management import call_command
        from django.core.management.base import CommandError

        from ops.warehouse.audit import audit

        self.opening(self.row(), self.row(4, batch="Other"))
        out = io.StringIO()
        call_command("audit_inventory", workspace=self.workspace.pk, stdout=out)
        self.assertIn('"errors": 0', out.getvalue())
        self.assertEqual(audit(self.remote)["positions"], 0)
        self.positions(quantity=4).update(quantity=3)
        with self.assertRaises(CommandError):
            call_command("audit_inventory", workspace=self.workspace.pk, stdout=out)
        self.assertEqual(audit(self.workspace)["errors"], 2)
        self.assertEqual(self.positions(quantity=3).count(), 1)
