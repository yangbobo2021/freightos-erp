# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from importlib import import_module

from django.apps import apps

from ops.warehouse.audit import audit
from ops.warehouse.models import KitInput, LotLink, StockLot

from .bonded import actual
from .test_custody import send_data, sign, transfer_input
from .warehouse import WarehouseCase, house_data


def output(p, n, **kw):
    return dict(product=p["id"], quantity=n, **kw)


def lot(key):
    return dict(link=f"/work/stock-lots/{key}")


class KittingTests(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.kit = self.product("KIT")
        self.extra_part = self.product("WRAP")
        self.station = self.bin("S", "value", weight=12)
        self.data = dict(
            product=self.kit["id"],
            code="KIT-L",
            edition="A",
            kind="kit",
            quantity=1,
            reversible=True,
            parts=[output(self.prod, 2), output(self.extra_part, 1)],
            instructions="Use approved labels",
            **self.proof,
        )
        self.due = str(self.today + timedelta(days=1))

    def bill(self, **kw):
        r = self.add("material-bills", dict(self.data, **kw))
        self.review(r)
        return r

    def proposals(self, bill, op="assemble", count=3, code=200):
        data = dict(
            contract=self.contract["id"],
            recipe=bill["id"],
            station=self.station["id"],
            operation=op,
            due=self.due,
            runs=count,
        )
        result = self.add("kit-orders", data, code, "plan")
        if code == 200:
            return [x["values"] for x in result["preview"]["options"]]

    def reserve(self, values, reference="WK", code=201):
        return self.add("kit-orders", dict(values, reference=reference, **self.proof), code)

    def issue(self, r, reverse=False, code=200, **kw):
        entries = KitInput.objects.filter(order_id=r["id"]).order_by("pk")
        lines = [
            dict(
                item=x.pk,
                scan=(x.work if reverse else x.position).number,
                bin=x.position.bin.code,
                quantity=str(x.quantity),
            )
            for x in entries
        ]
        self.act(
            r,
            "reverse" if reverse else "issue",
            actual(**dict(dict(station="S", items=lines), **kw)),
            code,
        )

    def finish(self, r, *items, code=200, **kw):
        self.act(r, "finish", actual(station="S", results=list(items), minutes=40, **kw), code)

    def check(self, r, b=None, target="A01", outcome="free", code=200):
        items = [
            dict(
                item=x["id"],
                quantity=x["quantity"],
                scan=x["stock"],
                outcome=outcome,
                bin=(b or self.rack)["id"],
                target=target,
            )
            for x in self.extra(r)["results"]
        ]
        self.use(self.supervisor, self.workspace)
        self.act(r, "inspect", actual(items=items), code)
        self.use(self.owner, self.workspace)

    def test_bill_revision_authority_and_indirect_cycle(self):
        other = self.create("customers", dict(name="Other warehouse owner"))
        foreign = self.product("FOREIGN", other)
        serial = self.product("ONE", tracking="serial")
        for bad in (
            [output(foreign, 1)],
            [output(self.kit, 1)],
            [output(self.prod, 1)] * 2,
            [output(serial, "0.1")],
        ):
            self.add("material-bills", dict(self.data, parts=bad), 400)
        r = self.add("material-bills", self.data)
        self.act(r, "review", self.ok, 400)
        self.review(r)
        self.add("material-bills", self.data, 409)
        x = self.add(
            "material-bills", dict(self.data, product=self.prod["id"], parts=[output(self.kit, 1)])
        )
        self.review(x, 400)
        self.bill(edition="B")
        self.assertEqual(self.extra(r)["state"], "superseded")

    def test_station_capacity_shortage_and_stale_reservation(self):
        self.opening(self.row(12), self.row(5, self.extra_part))
        r = self.bill()
        values = self.proposals(r, count=7)[0]
        self.assertEqual(values["runs"], 4)
        self.assertFalse(KitInput.objects.exists())
        w = self.reserve(values)
        self.reserve(values, "OVER", 409)
        self.assertFalse(self.proposals(r))
        self.act(r, "withdraw", self.proof, 400)
        self.act(w, "cancel", self.proof)
        self.assertEqual(self.positions(reserved=0).count(), 2)
        self.reserve(values, "STALE", 409)
        self.assertEqual(self.proposals(r, count=5)[0]["runs"], 4)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_issue_reverse_and_service_lineage(self):
        self.opening(self.row(4, batch="A"))
        r = self.bill(
            product=self.prod["id"], kind="label", reversible=False, parts=[output(self.prod, 1)]
        )
        self.proposals(r, "split", code=400)
        data = self.proposals(r, "service", 4)[0]
        w = self.reserve(data)
        self.issue(w, code=400, station="WRONG")
        self.issue(w)
        self.assertEqual(self.positions(condition="work").count(), 1)
        self.issue(w, reverse=True)
        self.assertEqual(self.positions(condition="free", lot__batch="A").get().quantity, 4)
        w = self.reserve(self.proposals(r, "service", 4)[0])
        self.issue(w)
        self.finish(w, output(self.prod, 4, batch="B"))
        self.check(w)
        self.assertTrue(LotLink.objects.filter(origin__batch="A", result__batch="B").exists())
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_yield_expiry_inspection_and_quarantine(self):
        first = str(self.today + timedelta(days=25))
        self.opening(self.row(8, expiry=first), self.row(6, self.extra_part))
        r = self.bill()
        w = self.reserve(self.proposals(r)[0])
        self.issue(w)
        self.finish(w, output(self.kit, 3), code=400)
        self.finish(w, output(self.kit, 4, expiry=first), code=400)
        self.finish(w, output(self.kit, 2, expiry=first), code=400)
        self.assertEqual(self.positions(condition="work").count(), 2)
        self.finish(w, output(self.kit, 2, expiry=first), loss="One wrapper rejected")
        x = self.extra(w)["results"][0]
        self.assertEqual(self.positions(condition="qa").get().quantity, 2)
        data = actual(
            items=[
                dict(
                    item=x["id"],
                    quantity=2,
                    scan="KIT",
                    outcome="free",
                    bin=self.rack["id"],
                    target="A01",
                )
            ]
        )
        self.act(w, "inspect", data, 400)
        self.check(w, target="WRONG", code=400)
        self.check(w, self.bin("Q", "hold"), "Q", "hold")
        self.assertEqual(self.positions(condition="hold").get().quantity, 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_multi_generation_recall_across_assembly_split_and_transfer(self):
        self.opening(self.row(6, batch="PAPER"), self.row(3, self.extra_part, batch="PACK"))
        origin = lot(StockLot.objects.get(batch="PAPER").pk)
        r = self.bill()
        order = self.reserve(self.proposals(r)[0])
        self.issue(order)
        self.finish(order, output(self.kit, 3))
        self.check(order)
        split = self.reserve(self.proposals(r, "split")[0], "SPLIT")
        self.issue(split)
        self.finish(
            split, output(self.prod, 6, batch="BOOKS"), output(self.extra_part, 3, batch="BOXES")
        )
        self.check(split)
        east = self.add("warehouses", house_data("EAST"))
        other = self.terms(east)
        transit = self.bin("X1", "transit")
        dock = self.bin("D2", "receive", east)
        pos = self.positions(lot__batch="BOOKS").get()
        t = self.add(
            "stock-transfers",
            transfer_input(self.contract, [dict(position=pos.pk, quantity=5)], other, transit),
        )
        key = self.extra(t)["items"][0]["pk"]
        self.act(t, "dispatch", send_data([dict(item=key, scan="REF", source="A01", quantity=5)]))
        self.act(t, "receive", sign(key, dock, 5))
        self.assertEqual(LotLink.objects.count(), 5)
        cross = scope = LotLink.objects.get(source="stock-transfers")
        # Simulate an upgrade with a previously issued notice at the origin.
        cross.delete()
        first = self.act(origin, "hold", dict(scope="lot", reference="H1", **self.proof))
        self.assertEqual(self.extra(first)["affected"], 4)
        upgrade = import_module("ops.migrations.0061_prior_transfer_lots")
        upgrade.link_existing(apps, None)
        self.assertEqual(self.extra(first)["affected"], 5)
        self.assertEqual(self.positions(lot__contract_id=other["id"]).get().lot.state, "hold")
        second = self.act(
            lot(scope.origin_id), "hold", dict(scope="lot", reference="H2", **self.proof)
        )
        self.assertEqual(self.extra(second)["affected"], 2)
        self.assertEqual(self.positions(lot__state="hold").count(), 3)
        self.use(self.supervisor, self.workspace)
        self.act(first, "clear", self.proof)
        self.assertEqual(self.positions(lot__state="hold").count(), 2)
        self.act(second, "clear", self.proof)
        self.assertFalse(self.positions(lot__state="hold").exists())
        self.assertEqual(audit(self.workspace)["errors"], 0)
