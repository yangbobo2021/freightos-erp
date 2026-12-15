# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.warehouse.audit import audit
from ops.warehouse.models import StockEvent, StockLot

from .warehouse import WarehouseCase, ago


class StockFlowTests(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.dest = self.bin("B01", "pick")
        self.args = dict(
            source="A01", target="B01", destination=self.dest["id"], at=ago(), **self.proof
        )

    def test_handling_unit_moves_as_one_or_rolls_back_overload(self):
        b = self.product("EXTRA", weight="2")
        self.opening(self.row(4, plate="P1"), self.row(7, b, plate="P1"))
        thin = self.bin("T1", weight=17)
        pos = self.position(lot__product_id=b["id"])
        d = dict(self.args, scan="P1")
        self.act(pos, "pallet", dict(d, destination=thin["id"], target="T1"), 400)
        self.assertEqual(self.positions(bin_id=thin["id"]).count(), 0)
        self.assertEqual(self.positions(bin_id=self.rack["id"]).count(), 2)
        self.assertEqual(StockEvent.objects.count(), 1)
        event = self.act(pos, "pallet", d)
        self.assertEqual(self.extra(event)["kind"], "move")
        self.assertEqual(self.positions(bin_id=self.dest["id"], plate="P1").count(), 2)
        self.assertEqual(self.extra(self.dest)["weight"], "18")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_scan_codes_for_lot_expiry_serial_and_sscc(self):
        g = self.product("T", barcode="4006381333931", tracking="serial")
        self.opening(
            self.row(
                1, g, serial="S-1", batch="TK", expiry="2090-01-02", plate="(00)123456789012345675"
            )
        )
        src = self.position()
        data = dict(self.args, quantity=1)
        for scan in (
            "T",
            "]C1010400638133393210TK\x1d21S-1",
            "(01)04006381333931(10)T(21)S-1",
            "(01)04006381333931(21)S-2",
            "(01)04006381333931(21)S-1(17)900101",
            "]d2010400638133393121S-1\x1d99ABC",
        ):
            self.act(src, "move", dict(data, scan=scan), 400)
        self.act(src, "pallet", dict(self.args, scan="]C100123456789012345678"), 400)
        self.act(src, "move", dict(data, target="B02", scan="S-1"), 400)
        moves = self.act(
            src, "move", dict(data, scan="]d201040063813339311790010210TK\x1d21S-1", plate="CASE-1")
        )
        self.assertEqual(self.extra(moves)["plate"], "CASE-1")
        self.assertEqual(self.extra(src)["state"], "empty")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_partial_transfer_scans_and_preserves_original_lot(self):
        self.opening(self.row(4, plate="FIRST"), self.row(10, plate="P"))
        first = self.position(plate="FIRST")
        src = self.position(plate="P")
        untouched = self.positions(plate="FIRST").get().lot_id
        original = self.positions(plate="P").get().lot_id
        self.assertLess(untouched, original)
        self.assertEqual(self.extra(src)["lot_id"], original)
        d = dict(self.args, scan="REF", quantity=3)
        self.act(src, "move", dict(d, plate="P"), 400)
        dest = self.act(src, "move", dict(d, plate="P-2"))
        for position, units, lot in [
            (src, "7", original),
            (dest, "3", original),
            (first, "4", untouched),
        ]:
            state = self.extra(position)
            self.assertEqual((state["quantity"], state["lot_id"]), (units, lot))
        self.assertCountEqual(
            self.positions().values_list("lot_id", "plate", "quantity"),
            [(original, "P", 7), (original, "P-2", 3), (untouched, "FIRST", 4)],
        )
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_recall_occupies_existing_and_new_batches_until_all_holds_clear(self):
        self.opening(self.row(1, batch="A"), self.row(2, batch="B"))

        def trace(batch):
            return dict(
                link="/work/stock-lots/" + str(StockLot.objects.filter(batch=batch).first().pk)
            )

        first = trace("A")
        ref = self.act(first, "hold", dict(scope="batch", reference="QUALITY", **self.proof))
        p = self.position(lot__batch="A")
        self.assertEqual(self.extra(p)["pickable"], "0")
        self.assertEqual(self.extra(self.position(lot__batch="B"))["pickable"], "2")
        self.act(p, "move", dict(self.args, scan="REF", quantity=1), 400)
        other = self.act(first, "hold", dict(scope="product", reference="BRAND", **self.proof))
        b = self.position(lot__batch="B")
        self.assertEqual(self.extra(b)["pickable"], "0")
        self.opening(self.row(3, batch="A"), ref="NEXT")
        recent = self.position(lot__batch="A", quantity=3)
        positions = [p, b, recent]

        def available(*amounts):
            self.assertEqual([self.extra(x)["pickable"] for x in positions], list(amounts))

        def manifest(record, included):
            data = self.call(
                "get",
                record["link"][1:] + "/download/trace",
                dict(version=self.view(record)["version"]),
            )
            expected = []
            for item, batch, qty in included:
                lot = self.positions(pk=item["id"]).get().lot
                expected.append((lot.number, batch, qty, qty))
            self.assertCountEqual(
                [(x["lot"], x["batch"], x["on_hold"], x["remaining"]) for x in data["lots"]],
                expected,
            )

        prior = (p, "A", "1")
        now = (recent, "A", "3")
        manifest(ref, [prior, now])
        manifest(other, [prior, (b, "B", "2"), now])
        available("0", "0", "0")
        self.assertEqual(self.extra(ref)["affected"], 2)
        self.assertEqual(self.extra(other)["affected"], 3)
        self.act(ref, "clear", self.proof, 400)
        self.use(self.supervisor, self.workspace)
        self.act(ref, "clear", self.proof)
        available("0", "0", "0")
        manifest(other, [prior, (b, "B", "2"), now])
        self.act(other, "clear", self.proof)
        available("1", "2", "3")
        self.assertEqual(audit(self.workspace)["errors"], 0)
