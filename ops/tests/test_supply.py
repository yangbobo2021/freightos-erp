# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import CargoLine, Role, Shipment
from ops.supply.models import Dispatch, Production, TradeOrder

from .supply import SupplyCase


class SupplyTests(SupplyCase):
    def test_inactive_orders_keep_the_actual_reserved_batch_and_deadline(self):
        import io

        from django.core.management import call_command

        from ops.commitments import due, reserved, shipment_dates

        s = self.allocate(self.ready(100))
        job = self.extra(s)["job"]
        ws = self.workspace
        batch = Dispatch.objects.get(shipment_id=job)
        self.assertEqual(batch.state, "reserved")
        self.assertEqual(str(batch.deadline), self.date(30))

        def check():
            details = self.call("get", f"shipments/{job}/arrival-term")
            self.assertEqual(details["terms"]["dispatch"], self.date(30))
            self.assertEqual(details["deadline"], self.date(30))
            self.assertEqual(
                self.call("get", f"shipments/{job}")["commitment"]["requested"], self.date(30)
            )
            plain = Shipment.objects.get(pk=job)
            planned = Shipment.objects.prefetch_related(shipment_dates(ws)).get(pk=job)
            self.assertTrue(reserved(ws, plain))
            self.assertEqual(due(plain), batch.deadline)
            with self.assertNumQueries(0):
                self.assertEqual(due(planned), batch.deadline)

        check()
        call_command(
            "product_scope",
            "--workspace",
            str(ws.pk),
            "--set",
            "--revision",
            str(ws.version),
            "--evidence",
            "Close new purchase orders",
            stdout=io.StringIO(),
        )
        ws.refresh_from_db()
        self.assertNotIn("supply", ws.extensions)
        self.assertIn("supply", ws.retained_extensions)
        check()
        self.call("get", "work/dispatches", status=404)
        url = f"shipments/{job}/arrival-term/change"
        tighter = self.call(
            "post", url, {"date": self.date(20), "evidence": "Earlier slot"}, version=1
        )
        self.assertEqual(tighter["deadline"], self.date(20))
        wider = self.call("post", url, {"date": self.date(35), "evidence": "Later slot"}, version=2)
        self.assertEqual(wider["deadline"], self.date(30))
        self.assertEqual(wider["terms"]["instruction"], self.date(35))
        self.assertEqual(Dispatch.objects.get(pk=batch.pk).deadline, batch.deadline)

    def test_qualify_products_order_changes_and_two_responses(self):
        item = self.item("OTH-001", owner=self.vendor["id"])
        self.add(
            "orders", {**self.template, "reference": "bad", "items": self.lines(20, item)}, 400
        )
        self.assertFalse(TradeOrder.objects.exists())
        r = self.order()
        self.answer(r, "buyer")
        self.assertEqual(self.extra(r)["revision"], 0)
        self.answer(r, "buyer", code=400)
        self.answer(r, "seller", code=400, evidence="Reference buyer")
        self.answer(r, "seller")
        self.assertEqual(self.extra(r)["revision"], 1)
        change = dict(
            items=self.lines(70), ready=self.date(3), due=self.date(4), evidence="Request change"
        )
        self.act(r, "amend", change)
        self.assertEqual(self.line(r)["quantity"], "100")
        self.assertEqual(self.extra(r)["pending"], 2)
        self.act(r, "plan", self.planning, 400)
        self.answer(r, "seller", "declined")
        self.assertEqual(self.extra(r)["revision"], 1)
        self.act(r, "amend", change)
        self.confirm(r)
        self.assertEqual(self.line(r)["quantity"], "70")
        self.assertEqual(self.extra(r)["revision"], 3)
        self.assertEqual(len(self.view(r)["content"]["prints"]), 1)
        self.assertIn("18.7500", str(self.view(r)))
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.assertNotIn("18.7500", str(self.view(r)))
        self.act(r, "amend", change, 403)
        self.use(self.owner, self.remote)
        self.call("get", r["link"][1:], status=404)
        self.assertEqual(self.call("get", "work/orders")["count"], 0)

    def test_channel_sale_and_incremental_factory_handovers(self):
        r = self.order(40, kind="sale", seller=self.client_org["id"], buyer=self.vendor["id"])
        self.act(
            r,
            "production",
            {"line": 1, "phase": "ready", "at": self.when(), "quantity": 1, "reference": "Early"},
            400,
        )
        self.confirm(r)
        self.progress(r, "ready", 20, 400)
        self.progress(r, "produced", 41, 400)
        self.progress(r, "produced", 30)
        self.progress(r, "ready", 20)
        self.progress(r, "handed", 5)
        self.progress(r, "ready", 15, 400)
        self.progress(r, "handed", 25, 400)
        self.assertEqual(Production.objects.count(), 3)
        self.assertEqual(self.line(r)["available"], "20")
        self.act(
            r,
            "amend",
            dict(items=self.lines(29), ready=self.date(), due=self.date(4), evidence="Change"),
            400,
        )
        batch = self.allocate(r)
        load = {"evidence": "Release", "at": self.when()}
        self.act(batch, "load", load, 400)
        self.progress(r, "handed", 15)
        self.act(batch, "load", load)
        self.assertEqual(self.line(r)["loaded"], "20")
        self.assertEqual(
            self.call("get", "work/orders", {"channel": "Factory", "kind": "sale"})["count"], 1
        )

    def test_combine_ready_lines_catch_changed_proposal_then_split(self):
        first = self.ready(50)
        second = self.ready(60)
        different = self.ready(20, origin="CNNGB")
        self.assertEqual(self.line(different)["available"], "20")
        preview = self.suggest(first)
        self.assertEqual([i["quantity"] for i in preview["items"]], ["50", "30"])
        self.assertFalse(Dispatch.objects.exists())
        partial = self.allocate(second, max_weight=40)
        self.act(first, "dispatch", {**preview, "evidence": "old"}, 409)
        self.assertEqual(Shipment.objects.count(), 1)
        batch = self.allocate(first)
        self.assertEqual(self.line(second)["reserved"], "50")
        self.assertEqual(self.line(second)["available"], "10")
        self.assertFalse(
            self.act(second, "plan", {**self.planning, "max_weight": "12"})["preview"]["options"]
        )
        plan = self.suggest(second, max_weight="12", full=False)
        self.assertEqual(plan["items"][0]["quantity"], "6")
        self.act(
            second,
            "dispatch",
            {**plan, "items": [{**plan["items"][0], "quantity": 12}], "evidence": "edited"},
            400,
        )
        self.assertEqual(len(self.extra(batch)["items"]), 2)
        self.assertEqual(len(self.extra(partial)["items"]), 1)
        job = self.extra(partial)["job"]
        self.call(
            "post",
            f"shipments/{job}/advance",
            dict(stage="cancelled", occurred_on=self.date(), evidence="Change shipment"),
            version=1,
        )
        self.assertEqual(self.line(second)["reserved"], "30")
        self.assertEqual(self.extra(partial)["state"], "void")
        self.assertEqual(self.line(second)["available"], "30")
        self.assertEqual(self.call("get", "work/dispatches", {"order": second["id"]})["count"], 2)

    def test_actual_shortfall_and_delivery_gate(self):
        r = self.ready(100)
        batch = self.allocate(r)
        item = self.extra(batch)["items"][0]
        job = self.extra(batch)["job"]
        url = f"shipments/{job}"
        group = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                carrier="Sea",
                voyage="88",
                vessel="M01",
                mbl="M1",
                etd=self.date(),
                eta=self.date(),
            ),
        )
        self.call("patch", url, dict(packages=20), 400, 1)
        self.call("patch", url, dict(consol=group["id"], booking="B", hbl="H"), version=1)

        def advance(stage, code=200):
            return self.call(
                "post",
                url + "/advance",
                dict(stage=stage, evidence="Approved", occurred_on=self.date()),
                code,
                self.call("get", url)["version"],
            )

        advance("booked")
        advance("loaded", 400)
        data = {
            "items": [
                dict(
                    entry=item["id"],
                    actual=65,
                    packages=7,
                    weight="129.700",
                    volume="3.25",
                    reference="WH-430",
                )
            ],
            "at": self.when(),
            "evidence": "Tally 9",
        }
        self.act(batch, "load", data, 400)
        self.assertEqual(CargoLine.objects.count(), 0)
        self.act(batch, "load", dict(data, variance="Remaining items at factory"))
        self.assertEqual(self.line(r)["available"], "35")
        self.assertEqual(self.line(r)["loaded"], "65")
        self.assertEqual(self.call("get", url)["weight"], "129.700")
        self.assertEqual(CargoLine.objects.get().sku, "LAMP-1")
        advance("cancelled", 400)
        for step in ("loaded", "cleared", "departed", "arrived", "delivered"):
            advance(step)
        self.assertEqual(self.extra(batch)["state"], "delivered")
        self.assertEqual(self.line(r)["delivered"], "65")
        self.assertEqual(self.extra(r)["state"], "part")
        self.act(r, "cancel", {"evidence": "cancel"}, 400)

    def test_backfilled_loads_reconcile_every_handover_and_new_deadline(self):
        order = self.order()
        self.confirm(order)
        for phase in ("produced", "ready"):
            self.progress(order, phase, n=100, at=self.when(-9))
        self.progress(order, "handed", 40, at=self.when(-8))
        self.progress(order, "handed", 60, at=self.when(-3))
        a = self.allocate(order, max_weight=60)
        b = self.allocate(order, max_weight=80)
        self.act(
            order,
            "amend",
            dict(
                items=self.lines(100),
                ready=self.date(),
                due=self.date(24),
                evidence="Revised terms",
            ),
        )
        self.confirm(order)
        self.assertEqual({str(d.deadline) for d in Dispatch.objects.all()}, {self.date(24)})
        self.act(a, "load", dict(at=self.when(-6), evidence="Load A"))
        # B has enough if considered in isolation, but would leave A short.
        self.act(b, "load", dict(at=self.when(-7), evidence="Load B"), 400)
        self.act(b, "load", dict(at=self.when(-2), evidence="Load B"))
        self.assertEqual(self.line(order)["available"], "30")

    def test_load_variance_must_release_hub_commitment(self):
        r = self.ready(100)
        batch = self.allocate(r)
        item = self.extra(batch)["items"][0]
        job = self.extra(batch)["job"]
        stations = [
            self.add(
                "hub-stations", dict(code=city, name=city, agent=self.vendor["id"], place=city)
            )
            for city in ("CNSHA", "DEHAM")
        ]
        run = self.add(
            "hub-runs",
            dict(
                start=stations[0]["id"],
                end=stations[1]["id"],
                mode="ocean",
                carrier="Liner",
                service="A",
                depart=self.when(76),
                arrive=self.when(800),
                weight=200,
                volume=40,
                capacity=200,
            ),
        )
        plan = self.add(
            "hub-plans",
            dict(shipment=job, ready=self.when(73), route=[dict(run=run["id"])], evidence="PO"),
        )
        data = dict(
            items=[
                dict(
                    entry=item["id"],
                    actual=66,
                    packages=7,
                    weight="130",
                    volume="3.25",
                    reference="Warehouse",
                )
            ],
            at=self.when(),
            evidence="Load",
            variance="Split",
        )
        self.act(batch, "load", data, 400)
        self.assertFalse(CargoLine.objects.exists())
        self.assertEqual(Shipment.objects.get().weight, 160)
        self.act(plan, "void", {"evidence": "Variance"})
        self.act(batch, "load", data)
        self.assertEqual(Shipment.objects.get().weight, 130)
