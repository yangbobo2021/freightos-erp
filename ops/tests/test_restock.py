# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Task
from ops.warehouse.audit import audit
from ops.warehouse.models import CrossDock, RestockMove

from .outbound import outward
from .receiving import ReceivingCase
from .warehouse import ago
from .waves import WaveCase


class CrossTests(ReceivingCase):
    def setUp(self):
        super().setUp()
        self.cross = self.bin("X", "cross")
        self.n = self.notice()
        self.r = self.receive(self.n, batch="B")
        self.cmd = dict(target=self.cross["id"])

    def out(self, n=4, **kw):
        return self.add("outbound", outward(self.contract, self.prod, n, **kw))

    def matches(self):
        return self.act(self.r, "match", self.cmd)["preview"]["options"]

    def transfer(self, **kw):
        return dict(
            {
                **self.matches()[0]["values"],
                "source": "D1",
                "bin": "X",
                "scan": "REF",
                "at": ago(12),
                **self.proof,
            },
            **kw,
        )

    def test_priorities_partial_direct_transfer_and_remainder_storage(self):
        self.act(self.r, "match", self.cmd, 400)
        self.inspect(self.r, 10)
        normal = self.out()
        early = self.out(2, priority=1, reference="EXPRESS")
        skipped = self.out(
            reference="ONLY",
            items=[dict(product=self.prod["id"], line="1", quantity=2, batch="OTHER")],
        )
        first = self.extra(early)["items"][0]["id"]
        second = self.extra(normal)["items"][0]["id"]
        result = self.matches()
        self.assertEqual([x["values"]["demand"] for x in result], [first, second])
        self.assertIn(early["number"], str(result[0]))
        d = self.transfer()
        self.act(self.r, "cross", dict(d, source="ZZ"), 400)
        self.act(self.r, "cross", d)
        self.assertEqual(self.extra(early)["state"], "reserved")
        self.assertEqual(self.positions(bin_id=self.cross["id"]).get().available, 0)
        self.assertEqual([x["values"]["demand"] for x in self.matches()], [second])
        self.assertEqual(self.extra(normal)["state"], "open")
        self.assertEqual(self.extra(skipped)["state"], "open")
        self.act(self.r, "cross", self.transfer())
        self.assertEqual(self.extra(normal)["state"], "reserved")
        self.assertEqual(self.extra(skipped)["items"][0]["allocated"], "0")
        self.assertCountEqual(
            CrossDock.objects.values_list(
                "demand_id", "quantity", "claim__demand_id", "claim__quantity", "position__bin_id"
            ),
            [(first, 2, first, 2, self.cross["id"]), (second, 4, second, 4, self.cross["id"])],
        )
        self.assertEqual(sum(x.reserved for x in self.positions(bin_id=self.cross["id"])), 6)
        self.put(self.r)
        self.assertEqual(self.positions(bin_id=self.rack["id"]).get().quantity, 4)
        self.act(self.n, "finish", self.proof)
        self.assertEqual(CrossDock.objects.count(), 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_cross_dock_rechecks_existing_stock_rotation_and_order_version(self):
        self.inspect(self.r, 10)
        order = self.out()
        old = self.transfer()
        self.opening(self.row(3))
        self.assertEqual(self.matches(), [])
        self.act(self.r, "cross", old, 409)
        first = self.act(order, "plan")["preview"]["options"][0]
        self.act(order, "reserve", dict(first["values"], **self.proof))
        self.act(self.r, "cross", old, 409)
        self.act(self.r, "cross", self.transfer(at=ago(8)))
        self.assertEqual(self.extra(order)["state"], "reserved")
        self.assertEqual(CrossDock.objects.get().quantity, 1)
        self.assertEqual(audit(self.workspace)["errors"], 0)


class Replenishment(WaveCase):
    def setUp(self):
        super().setUp()
        self.face = self.bin("FAST", "pick")
        self.d = dict(source="A01", target="FAST", scan="REF", at=ago(21), **self.proof)

    def configure(self, **kw):
        return self.add(
            "pick-faces",
            dict(
                contract=self.contract["id"],
                product=self.prod["id"],
                bin=self.face["id"],
                minimum=3,
                target=10,
                **self.proof,
                **kw,
            ),
        )

    def plans(self, r):
        if r["slug"] == "pick-faces":
            return self.act(r, "plan")["preview"]["options"]
        return super().plans(r)

    def live(self):
        return Task.objects.filter(
            workspace=self.workspace, source="replenish", completed_at=None
        ).exists()

    def test_trigger_scan_adjustment_reserved_stock_and_clearing(self):
        self.opening(self.row(10), self.row(4, place=self.face))
        rule = self.configure()
        self.assertFalse(self.live())
        self.reserve(self.release(5))
        self.assertTrue(self.live())
        data = dict(self.plans(rule)[0]["values"], **self.d)
        self.assertEqual(data["quantity"], "9")
        self.reserve(self.release(2, reference="NEXT"))
        self.act(rule, "move", data, 409)
        data = dict(self.plans(rule)[0]["values"], **self.d)
        self.act(rule, "move", dict(data, target="WRONG"), 400)
        self.act(rule, "move", dict(data, quantity=5), 400)
        self.act(rule, "move", dict(data, quantity=5, reason="Partial refill"))
        self.assertEqual(RestockMove.objects.get().quantity, 5)
        self.assertEqual(self.extra(rule)["available"], "5")
        self.assertFalse(self.live())
        self.assertEqual(sum(p.quantity for p in self.positions()), 14)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_demand_signal_from_confirmed_picks_only(self):
        self.opening(self.row(10, place=self.face), self.row(20))
        rule = self.configure(cover=10)
        self.reserve(self.release(5))
        self.assertFalse(self.live())
        self.scan(self.wave(), 5)
        self.assertTrue(self.live())
        self.assertEqual(self.extra(rule)["threshold"], "10")
        self.assertEqual(self.extra(rule)["need"], "5")
        self.act(rule, "close", self.proof)
        self.assertFalse(self.live())
