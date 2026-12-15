# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.bonded.models import BondLot
from ops.warehouse.audit import audit
from ops.warehouse.models import StockPosition
from ops.warehouse.transit import tally

from .bonded import BondCase, actual, site_data
from .warehouse import WarehouseCase, ago, bin_data, house_data, terms_data


def future():
    return (timezone.now() + timedelta(days=3)).isoformat()


def transfer_input(contract, items, target=None, transit=None, **kw):
    return dict(
        dict(
            contract=contract["id"],
            reference="TR-100",
            carrier="Carrier",
            items=items,
            target=target["id"] if target else None,
            transit=transit["id"] if transit else None,
            due=future() if transit else None,
            evidence="Signed dispatch",
        ),
        **kw,
    )


def send_data(scans, **kw):
    return actual(vehicle="GBX", scans=scans, **kw)


def sign(item, b, qty, reference="IN-1", **kw):
    return actual(
        item=item,
        bin=b["id"],
        quantity=qty,
        reference=reference,
        **{"scan": "REF", "target": "D2", **kw},
    )


class CustodyTests(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.east = self.add("warehouses", house_data("EAST"))
        self.other = self.terms(self.east)
        self.transit = self.bin("X1", "transit")
        self.inbound = self.bin("D2", "receive", self.east)
        self.opening(self.row(10, batch="B1"), self.row(3, batch="B2"))
        self.sources = list(self.positions())
        self.items = [dict(position=x.pk, quantity=int(x.quantity)) for x in self.sources]
        self.inputs = transfer_input(self.contract, self.items, self.other, self.transit)

    def reserve(self, code=201, **kw):
        return self.add("stock-transfers", dict(self.inputs, **kw), code)

    def dispatch_all(self, t):
        rows = self.extra(t)["items"]
        scans = [
            dict(item=row["pk"], scan="REF", quantity=row["quantity"], source="A01") for row in rows
        ]
        self.act(t, "dispatch", send_data(scans[:1]), 400)
        self.act(t, "dispatch", send_data(scans))
        return [x["pk"] for x in rows]

    def test_reserved_quantities_dispatch_scans_and_cancel(self):
        t = self.reserve()
        self.reserve(400, reference="EXTRA")
        self.assertFalse(self.positions(reserved=0).exists())
        self.act(t, "cancel", self.proof)
        self.assertEqual(self.positions(reserved=0).count(), 2)
        self.reserve(400, target=self.contract["id"], reference="SAME")
        other = self.create("customers", {"name": "West owner"})
        third = self.terms(self.east, other)
        self.reserve(400, target=third["id"], reference="OTHER")
        t = self.reserve(reference="GO")
        self.dispatch_all(t)
        self.act(t, "cancel", self.proof, 400)
        self.assertEqual(self.positions(condition="transit").count(), 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_partial_arrival_and_independent_loss_after_signed_handover(self):
        t = self.reserve()
        a, b = self.dispatch_all(t)

        def transit(first, second):
            expected = {a: ("B1", first), b: ("B2", second)}
            rows = self.extra(t)["items"]
            self.assertCountEqual(
                [(x["pk"], x["remaining"]) for x in rows],
                [(pk, str(n)) for pk, (_, n) in expected.items()],
            )
            moving = self.positions(condition="transit")
            self.assertCountEqual(
                moving.values_list("lot__batch", "quantity"),
                [(batch, n) for batch, n in expected.values() if n],
            )
            for item in rows:
                batch, n = expected[item["pk"]]
                if n:
                    pos = moving.get(lot__batch=batch)
                    self.assertEqual(pos.pk, item["away_id"])
                    self.assertEqual(
                        self.extra(dict(link=f"/work/inventory/{pos.pk}"))["pickable"], "0"
                    )

        transit(10, 3)
        notice = {"link": "/work/inbound/" + str(self.extra(t)["notice"])}
        self.act(notice, "cancel", self.proof, 400)
        self.act(t, "receive", sign(a, self.inbound, 8, scan="OTHER"), 400)
        received = self.act(t, "receive", sign(a, self.inbound, 8))
        self.assertEqual(self.extra(received)["state"], "pending")
        transit(2, 3)
        self.act(t, "receive", sign(a, self.inbound, 2), 409)
        transit(2, 3)
        self.act(t, "receive", sign(a, self.inbound, 2, reference="IN-2"))
        transit(0, 3)
        self.act(t, "receive", sign(a, self.inbound, 1, reference="IN-3"), 400)
        self.act(t, "receive", sign(b, self.inbound, 2))
        transit(0, 1)
        self.act(t, "short", actual(item=b), 400)
        transit(0, 1)
        self.use(self.supervisor, self.workspace)
        self.act(t, "short", actual(item=b))
        self.assertEqual(self.extra(t)["state"], "done")
        transit(0, 0)
        self.assertCountEqual(
            [(x["pk"], x["received"], x["lost"]) for x in self.extra(t)["items"]],
            [(a, "10", "0"), (b, "2", "1")],
        )
        self.assertCountEqual(
            self.positions(bin_id=self.inbound["id"]).values_list("lot__batch", "quantity"),
            [("B1", 8), ("B1", 2), ("B2", 2)],
        )
        self.assertEqual(self.extra(notice)["flags"], ["short"])
        self.assertFalse(self.positions(condition="transit").exists())
        self.assertEqual(self.extra(self.other)["weight"], "12")
        self.assertEqual(audit(self.workspace)["errors"], 0)


class SupervisedTransfers(BondCase):
    extensions = BondCase.extensions + ("stock",)

    def setUp(self):
        super().setUp()
        self.lot = self.stocked()
        self.w = self.add("warehouses", house_data(bond=self.site["id"], kind="bonded"))
        self.contract = self.add("storage-contracts", terms_data(self.w, self.customer))
        self.bin = self.add("bins", bin_data(self.w))
        self.transit = self.add("bins", bin_data(self.w, "X", "transit"))
        row = dict(product=self.prod["id"], bin=self.bin["id"], quantity=10, bond=self.lot["id"])
        opening = self.add(
            "stock-opening",
            dict(
                contract=self.contract["id"],
                reference="BEG",
                at=ago(3),
                items=[row],
                evidence="Initial",
            ),
        )
        self.review(opening)
        self.p = StockPosition.objects.get()
        self.items = [dict(position=self.p.pk, quantity=3)]
        self.proof = {"evidence": "Checked"}

    def dispatch_approved(self, m, target=None, moving=True):
        d = transfer_input(
            self.contract, self.items, target, self.transit if moving else None, move=m["id"]
        )
        self.add("stock-transfers", d, 400)
        self.review(m)
        self.act(m, "depart", actual(), 400)
        self.add("stock-transfers", dict(d, items=[dict(position=self.p.pk, quantity=2)]), 400)
        t = self.add("stock-transfers", d)
        self.act(m, "cancel", self.proof, 400)
        row = self.extra(t)["items"][0]
        self.act(
            t, "dispatch", send_data([dict(item=row["pk"], source="A01", scan="REF", quantity=3)])
        )
        return t, row["pk"]

    def matched(self, lot):
        totals = tally(BondLot.objects.get(pk=lot["id"]))
        self.assertEqual((totals["gap"], totals["transit_gap"]), (0, 0))
        self.view(lot)

    def test_transfer_requires_customs_receipt_and_cannot_double_book_child(self):
        east = self.add("bond-sites", site_data("EAST", kind="zone"))
        self.review(east)
        wh = self.add("warehouses", house_data("E2", bond=east["id"], kind="combined"))
        dest = self.add("bins", bin_data(wh, "D2", "receive"))
        cn = self.add("storage-contracts", terms_data(wh, self.customer))
        m = self.move(self.lot, kind="transfer", target=east["id"], due=self.expiry)
        t, item = self.dispatch_approved(m, cn)
        self.matched(self.lot)
        self.act(t, "receive", sign(item, dest, 3), 400)
        child = self.act(
            m, "receive", actual(reference="A2", line=1, status="ENTERED", expiry=self.expiry)
        )
        self.move(child, ref="EARLY", quantity=1, code=400)
        rack = self.add("bins", bin_data(wh, "R1"))
        d = dict(quantity=1, bin=rack["id"], product=self.prod["id"], bond=child["id"])
        self.add(
            "stock-opening",
            dict(contract=cn["id"], at=ago(0), evidence="Duplicate", reference="XX", items=[d]),
            400,
        )
        self.act(t, "receive", sign(item, dest, 3))
        self.matched(self.lot)
        self.matched(child)
        self.assertEqual(self.extra(t)["state"], "done")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_temporary_removal_stays_under_supervision_until_physical_return(self):
        m = self.move(self.lot, kind="temporary", due=self.expiry)
        t, item = self.dispatch_approved(m)
        self.matched(self.lot)
        self.act(t, "receive", sign(item, self.bin, 3, target="A01"), 400)
        self.act(m, "return", actual())
        self.act(t, "receive", sign(item, self.bin, 3, target="A01"))
        self.matched(self.lot)
        self.assertEqual(self.extra(self.lot)["exposure"], "100.01")
        self.p.refresh_from_db()
        self.assertEqual(self.p.quantity, 10)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_authorized_disposal_releases_warehouse_and_deferred_balances(self):
        m = self.move(self.lot, kind="domestic")
        t, item = self.dispatch_approved(m, moving=False)
        self.matched(self.lot)
        self.assertEqual(self.extra(self.lot)["exposure"], "70.01")
        self.assertEqual(self.extra(t)["state"], "done")
        self.p.refresh_from_db()
        self.assertEqual(self.p.quantity, 7)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_damaged_temporary_return_goes_to_hold_and_never_to_free_stock(self):
        m = self.move(self.lot, kind="temporary", due=self.expiry)
        t, item = self.dispatch_approved(m)
        self.act(m, "return", actual())
        q = self.add("bins", bin_data(self.w, "Q1", "hold"))
        self.act(
            t,
            "receive",
            sign(item, self.bin, 3, target="A01", damaged=True, variance="Broken seal"),
            400,
        )
        self.act(t, "receive", sign(item, q, 3, target="Q1", damaged=True, variance="Broken seal"))
        self.matched(self.lot)
        returned = StockPosition.objects.get(bin_id=q["id"])
        self.assertEqual((returned.condition, returned.lot.state), ("hold", "hold"))
        self.assertEqual(audit(self.workspace)["errors"], 0)
