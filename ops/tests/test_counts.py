# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.models import Membership, Role
from ops.warehouse.audit import audit
from ops.warehouse.models import StockEvent, StockLot

from .outbound import outward
from .warehouse import WarehouseCase


class CountTests(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.counter = self.member(Role.COUNTER)
        self.decision = dict(decision="approve", reason="Two physical counts", **self.proof)
        self.tomorrow = str(self.today + timedelta(days=1))

    def key(self, user):
        return Membership.objects.get(workspace=self.workspace, user=user).pk

    def plan(self, **kw):
        return self.add("stock-counts", dict(contract=self.contract["id"], **kw), 200, "plan")[
            "preview"
        ]["options"]

    def start(self, worker=None, **kw):
        d = self.plan(**kw)[0]["values"]
        return self.add(
            "stock-counts",
            dict(d, worker=self.key(worker or self.counter), due=self.tomorrow, **self.proof),
        )

    def assign(self, book, user, code=200):
        self.use(self.owner, self.workspace)
        self.act(book, "assign", dict(worker=self.key(user), **self.proof), code)

    def tally(self, user, book, n, code=200, found=None, **kw):
        self.use(user, self.workspace)
        x = self.extra(book)["entries"][0]
        data = dict(dict(entry=x["id"], bin=x["bin"], scan=x["number"], quantity=n), **kw)
        self.act(
            book,
            "tally",
            dict(items=[data], found=found or [], evidence="Counted by " + user.username),
            code,
        )

    def test_restricted_station_blind_rounds_and_release(self):
        self.opening(self.row(83))
        book = self.start()
        self.assertTrue(self.positions().get().locked)
        self.use(self.counter, self.workspace)
        path = book["link"][1:]
        directory = self.call("get", "work")
        self.assertEqual([a["slug"] for m in directory for a in m["boards"]], ["stock-counts"])
        for url in [
            "work/inventory",
            "work/stock-ledger",
            "work/products",
            "customers",
            "overview",
            "team",
            "audit",
            "work/stock-lots",
        ]:
            self.call("get", url, status=403)
        content = self.view(book)["content"]
        self.assertNotIn("expected", str(content))
        self.assertNotIn("账面", str(content))
        self.assertNotIn("quantity", str(content["extra"]["entries"]))
        data = next(x for x in self.form(book, "tally")["fields"] if x["name"] == "items")
        self.assertEqual(list(data["default"][0]), ["entry"])
        self.tally(self.counter, book, 2, 400, scan="NO")
        self.tally(self.counter, book, 80)
        self.assign(book, self.counter, 400)
        self.assign(book, self.keeper)
        self.use(self.counter, self.workspace)
        self.call("get", path, status=404)
        self.tally(self.keeper, book, 81)
        self.assertEqual(self.extra(book)["state"], "recount")
        self.assign(book, self.counter)
        self.tally(self.counter, book, 81)
        self.act(book, "review", self.decision, 403)
        self.use(self.owner, self.workspace)
        self.act(book, "review", dict(self.decision, reason=""), 400)
        self.act(book, "review", self.decision)
        self.assertFalse(self.positions().get().locked)
        self.assertEqual(self.positions().get().quantity, 81)
        self.assertEqual(StockLot.objects.get().on_hand, 81)
        self.assertEqual(self.extra(book)["rounds"], 3)
        self.assertEqual(self.plan()[0]["sections"][0]["rows"][0][4], "1 / 1")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_changed_stock_lock_and_void(self):
        self.opening(self.row(8))
        initial = self.plan()[0]["values"]
        self.opening(self.row(3), ref="NEW")
        self.add(
            "stock-counts",
            dict(initial, worker=self.key(self.counter), due=self.tomorrow, **self.proof),
            409,
        )
        b = self.start()
        self.assertEqual(self.plan(), [])
        self.expect(self.row(1), ref="DURING", code=400)
        r = self.add("outbound", outward(self.contract, self.prod, 4))
        choice = self.act(r, "plan")["preview"]["options"][0]
        self.act(r, "reserve", dict(choice["values"], **self.proof))
        self.assertEqual(self.extra(r)["state"], "open")
        self.act(b, "void", self.proof)
        self.assertEqual(self.positions(locked=True).count(), 0)
        choice = self.act(r, "plan")["preview"]["options"][0]
        self.act(r, "reserve", dict(choice["values"], **self.proof))
        self.assertEqual(self.extra(r)["state"], "reserved")
        self.assertEqual(self.plan(), [])

    def test_positive_adjustment_needs_space_and_independent_review(self):
        self.opening(self.row(8))
        b = self.start(self.supervisor)
        self.tally(self.supervisor, b, 1500)
        self.assign(b, self.owner)
        self.tally(self.owner, b, 1500)
        self.act(b, "review", self.decision, 400)
        other = self.member(Role.ADMIN)
        self.use(other, self.workspace)
        self.act(b, "review", self.decision, 400)
        self.assertTrue(self.positions().get().locked)
        self.assertEqual(StockEvent.objects.count(), 1)
        self.act(b, "void", self.proof)
        b = self.start()
        self.tally(self.counter, b, 10)
        self.assign(b, self.keeper)
        self.tally(self.keeper, b, 10)
        self.use(other, self.workspace)
        self.act(b, "review", self.decision)
        self.assertEqual(self.positions().get().quantity, 10)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_unlisted_stock_requires_separate_physical_intake(self):
        self.opening(self.row(4))
        b = self.start()
        found = [dict(bin="A01", tag="C112", sku="REF", quantity="2")]
        self.tally(self.counter, b, 4, found=found)
        self.assign(b, self.keeper)
        self.tally(self.keeper, b, 4, found=found)
        self.use(self.supervisor, self.workspace)
        self.act(b, "review", self.decision)
        self.assertEqual(self.positions().get().quantity, 4)
        self.assertEqual(StockEvent.objects.count(), 1)
        self.assertIsNotNone(self.extra(b)["notice"])
        self.assertEqual(self.call("get", "work/inbound")["count"], 1)

    def test_zero_requires_reason_and_full_entry_set(self):
        self.opening(self.row(4))
        b = self.start()
        self.tally(self.counter, b, 0, 400)
        self.tally(self.counter, b, 0, note="Missing")
        self.assign(b, self.keeper)
        self.tally(self.keeper, b, 0, note="Absent")
        self.use(self.owner, self.workspace)
        self.act(b, "review", self.decision)
        self.assertFalse(self.positions().exists())
        self.assertEqual(audit(self.workspace)["errors"], 0)
