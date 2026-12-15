# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.models import Membership, Role
from ops.warehouse.audit import audit
from ops.warehouse.models import StockEvent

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
        second = self.product("ROPE")
        self.opening(self.row(83), self.row(47, second))
        book = self.start()

        def balances(n, m, locked):
            self.assertCountEqual(
                self.positions().values_list(
                    "lot__product__sku", "quantity", "locked", "lot__on_hand"
                ),
                [("REF", n, locked, n), ("ROPE", m, locked, m)],
            )

        balances(83, 47, True)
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

        def blind():
            content = self.view(book)["content"]
            fields = self.form(book, "tally")["fields"]
            self.assertNotIn("expected", str(content))
            self.assertNotIn("账面", str(content))
            self.assertEqual(set(content["extra"]), {"state", "entries"})
            entries = content["extra"]["entries"]
            self.assertCountEqual([v["sku"] for v in entries], ["REF", "ROPE"])
            for entry in entries:
                self.assertEqual(set(entry), {"id", "bin", "number", "sku"})
            data = next(x for x in fields if x["name"] == "items")
            self.assertCountEqual(data["default"], [{"entry": entry["id"]} for entry in entries])
            return content, fields

        def pair(user, left, right, wrong=False):
            self.use(user, self.workspace)
            quantities = {"REF": left, "ROPE": right}
            items = [
                dict(entry=x["id"], bin=x["bin"], scan=x["number"], quantity=quantities[x["sku"]])
                for x in self.extra(book)["entries"]
            ]
            if wrong:
                items[1]["scan"] = "OTHER"
            self.act(
                book,
                "tally",
                dict(items=items, evidence="Counted by " + user.username),
                400 if wrong else 200,
            )

        first = blind()
        pair(self.counter, 80, 51, wrong=True)
        pair(self.counter, 80, 51)
        self.assign(book, self.counter, 400)
        self.assign(book, self.keeper)
        self.use(self.counter, self.workspace)
        self.call("get", path, status=404)
        pair(self.keeper, 81, 49)
        self.assertEqual(self.extra(book)["state"], "recount")
        self.assign(book, self.counter)
        self.use(self.counter, self.workspace)
        self.assertEqual(blind(), first)
        balances(83, 47, True)
        pair(self.counter, 81, 49)
        self.act(book, "review", self.decision, 403)
        self.use(self.owner, self.workspace)
        self.act(book, "review", dict(self.decision, reason=""), 400)
        self.act(book, "review", self.decision)
        balances(81, 49, False)
        entries = StockEvent.objects.get(kind="adjust").entries
        self.assertCountEqual(
            entries.values_list("position__lot__product__sku", "quantity"),
            [("REF", -2), ("ROPE", 2)],
        )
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
