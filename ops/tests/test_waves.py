# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.fulfilment.models import PickScan, StockClaim
from ops.warehouse.audit import audit
from ops.warehouse.models import StockRestriction

from .warehouse import ago
from .waves import WaveCase


class Waves(WaveCase):
    def test_capacity_split_concurrency_and_assignments(self):
        self.opening(self.row(20))
        r = self.reserve(self.release(20))
        self.assertEqual(
            [x["code"] for x in self.call("get", "work/pick-waves")["commands"]], ["plan"]
        )
        d = self.options(weight=8)[0]["values"]
        data = dict(d, worker=self.operator.pk, **self.proof)
        first = self.add("pick-waves", data)
        self.add("pick-waves", data, 409)
        self.assertEqual(self.extra(first)["steps"][0]["quantity"], "8")
        self.assertEqual(StockClaim.objects.count(), 2)
        second = self.wave()
        self.assertEqual(self.extra(second)["steps"][0]["quantity"], "12")
        self.assertEqual(self.options(), [])
        self.scan(first, 8, code=400)
        self.act(first, "assign", dict(worker=self.mine.pk, **self.proof))
        self.scan(first, 8)
        self.assertEqual(self.extra(r)["state"], "waved")
        self.scan(second, 12)
        self.assertEqual(self.extra(r)["state"], "picked")
        self.assertEqual(self.positions().get().quantity, 20)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_tour_cost_zone_eligibility_and_pick_sequence(self):
        far = self.bin("F", bay=15)
        close = self.bin("C", bay=1)
        mid = self.bin("M", bay=7)
        another = self.bin("Y", zone="B", aisle=2)
        self.opening(*[self.row(1, place=b) for b in (far, close, mid, another)])
        r = self.reserve(self.release(4))
        wave = self.wave(zone="A")
        data = self.extra(wave)
        self.assertLess(data["plan"]["distance"], data["plan"]["before"])
        self.assertEqual(len(data["steps"]), 3)
        self.scan(wave, 1, 1, code=400)
        self.scan(wave, 1, 1, deviation="Aisle blocked")
        self.scan(wave, 1)
        self.scan(wave, 1, 2)
        self.assertEqual(self.extra(r)["state"], "reserved")
        last = self.wave(zone="B")
        self.act(last, "void", self.proof)
        self.assertEqual(self.extra(last)["state"], "void")
        self.scan(self.wave(zone="B"), 1)
        self.assertEqual(self.extra(r)["state"], "picked")

    def test_picking_partial_scans_stock_totes_and_duplicate(self):
        self.opening(self.row(20))
        a = self.reserve(self.release(priority=1))
        b = self.reserve(self.release(reference="TWO"))
        w = self.wave()
        for wrong in [dict(bin="C"), dict(target="P2"), dict(scan="NO"), dict(plate="PAL")]:
            self.scan(w, 4, code=400, **wrong)
        self.assertEqual(self.positions().get().reserved, 20)
        lot = self.positions().get().lot_id

        def packed(left, scans):
            source = self.positions(condition="free")
            if left:
                self.assertEqual(
                    list(source.values_list("lot_id", "bin_id", "quantity", "reserved")),
                    [(lot, self.rack["id"], left, left)],
                )
            else:
                self.assertFalse(source.exists())
            self.assertCountEqual(
                PickScan.objects.values_list(
                    "order_id",
                    "position__plate",
                    "position__lot_id",
                    "position__bin_id",
                    "quantity",
                ),
                [
                    (order["id"], tote, lot, self.pack["id"], quantity)
                    for order, tote, quantity in scans
                ],
            )
            for order, tote in [(a, "CRATE"), (b, "OTHER")]:
                stored = self.positions(
                    bin_id=self.pack["id"], lot_id=lot, plate=tote, condition="picked"
                )
                self.assertEqual(
                    sum(x.quantity for x in stored), sum(q for o, _, q in scans if o == order)
                )
                self.assertFalse(stored.exclude(reserved=0).exists())
            self.assertEqual(sum(x.quantity for x in self.positions()), 20)

        self.scan(w, 4, tote="CRATE")
        scans = [(a, "CRATE", 4)]
        packed(16, scans)
        self.scan(w, 7, code=400)
        self.scan(w, 6, tote="CRATE")
        scans.append((a, "CRATE", 6))
        packed(10, scans)
        self.scan(w, 1, code=400)
        self.scan(w, 10, 1, code=400, tote="CRATE")
        self.assertEqual(self.extra(a)["state"], "picked")
        self.assertEqual(self.extra(b)["state"], "waved")
        self.scan(w, 10, 1, tote="OTHER")
        packed(0, [*scans, (b, "OTHER", 10)])
        self.assertEqual(self.extra(w)["state"], "closed")
        self.assertEqual(self.extra(b)["state"], "picked")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_short_pick_hold_release_replan_and_supervised_decision(self):
        self.opening(self.row(10))
        r = self.reserve(self.release())
        w = self.wave()
        self.scan(w, 4)
        task = self.extra(w)["steps"][0]
        data = dict(step=task["id"], **self.proof)
        self.act(w, "issue", data)
        self.act(w, "resolve", dict(data, decision="retry"))
        self.act(w, "issue", data)
        self.use(self.keeper, self.workspace)
        self.act(w, "resolve", dict(data, decision="short"), 403)
        self.use(self.supervisor, self.workspace)
        self.act(w, "resolve", dict(data, decision="short"))
        self.assertEqual(self.extra(r)["state"], "partial")
        self.assertEqual(self.positions(condition="free").get().reserved, 0)
        self.assertEqual(StockRestriction.objects.count(), 1)
        self.reserve(r)
        self.assertEqual(self.extra(r)["items"][0]["allocated"], "4")
        self.act(r, "unreserve", self.proof, 400)
        self.use(self.owner, self.workspace)
        self.opening(self.row(6), ref="ADD")
        self.reserve(r)
        w2 = self.wave()
        self.scan(w2, 6)
        self.assertEqual(self.extra(r)["state"], "picked")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_reverse_physical_scans_releases_untouched_and_partial(self):
        self.opening(self.row(10))
        r = self.reserve(self.release())
        w = self.wave(weight=6)
        self.scan(w, 3, tote="C1")
        s = self.extra(w)["scans"][0]
        item = dict(
            receipt=s["id"], tote="C1", scan="REF", quantity=3, target=self.rack["id"], bin="A01"
        )
        d = dict(at=ago(10), items=[item], **self.proof)
        self.act(r, "unpick", dict(d, items=[dict(item, tote="B")]), 400)
        self.assertEqual(self.positions(condition="picked").get().quantity, 3)
        self.act(r, "unpick", d)
        self.assertEqual(self.positions().get().available, 10)
        self.assertEqual(self.extra(w)["state"], "void")
        self.assertEqual(self.extra(r)["state"], "open")
        self.act(r, "unpick", d, 400)
        self.reserve(r)
        self.assertEqual(audit(self.workspace)["errors"], 0)
