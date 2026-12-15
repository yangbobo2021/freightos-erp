# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from ops.fulfilment.models import CartonLine, CaseScan, DeliveryAction
from ops.warehouse.audit import audit
from ops.warehouse.models import StockEvent

from .bonded import actual
from .outbound import outward
from .outward import ShippingCase
from .warehouse import ago


class Shipping(ShippingCase):
    def test_pack_scan_check_weight_unstage_and_unpack(self):
        r, boxes = self.planned()
        b = boxes[0]
        data = self.fill_data(b)
        for error in [
            dict(tote="ERR"),
            dict(carton="ERR"),
            dict(scan="ERR"),
            dict(quantity=5),
            dict(station="D1"),
        ]:
            self.act(b, "fill", dict(data, **error), 400)
        self.act(b, "fill", dict(data, quantity=2))
        self.act(b, "seal", self.seal_data(b), 400)
        self.act(b, "fill", data, 400)
        self.act(b, "fill", dict(data, quantity=2, at=ago(17)))
        self.act(r, "discard-pack", self.proof, 400)
        seal = self.seal_data(b)
        self.act(b, "seal", dict(seal, actual=7, gap="5kg"), 400)
        self.act(b, "seal", dict(seal, actual="5.3"), 400)
        self.act(b, "seal", dict(seal, actual="5.3", gap="Cushion"))
        self.act(b, "stage", dict(self.stage_data(b), seal="bad"), 400)
        self.act(b, "stage", self.stage_data(b))
        self.assertEqual(self.positions().get().bin.code, "D1")
        self.act(
            b,
            "unstage",
            dict(
                carton=b["number"],
                seal=seal["seal"],
                source="D1",
                target="P1",
                at=ago(13),
                **self.proof,
            ),
        )
        self.act(b, "open", dict(carton=b["number"], seal=seal["seal"], at=ago(12), **self.proof))
        row = dict(item=data["item"], bin="P1", quantity=4, tote=data["tote"], scan=data["scan"])
        self.act(b, "empty", dict(carton=b["number"], items=[row], at=ago(10), **self.proof))
        self.act(r, "discard-pack", self.proof)
        self.assertEqual(self.positions().get().condition, "picked")
        self.assertEqual(CaseScan.objects.filter(voided__isnull=False).count(), 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_independent_review_load_unload_and_final_ship(self):
        r, boxes = self.staged(5)
        data = self.review_data(boxes)
        self.act(r, "review", data, 400)
        self.use(self.supervisor, self.workspace)
        self.act(r, "review", dict(data, weight="1"), 400)
        self.act(r, "review", dict(data, packages=4), 400)
        self.use(self.owner, self.workspace)
        self.release_boxes(r, boxes)
        self.assertEqual(self.extra(r)["state"], "ready")
        b = boxes[0]
        self.act(b, "load", self.loading(b, vehicle="BAD"), 400)
        self.act(b, "load", self.loading(b))
        self.act(r, "revoke", dict(at=ago(8), **self.proof), 400)
        self.act(r, "ship", self.truck, 400)
        self.act(b, "unload", self.loading(b, at=ago(8)))
        self.act(r, "revoke", dict(at=ago(7), **self.proof))
        self.use(self.supervisor, self.workspace)
        self.act(r, "review", data, 400)
        self.act(r, "review", dict(data, at=ago(6)))
        self.use(self.keeper, self.workspace)
        for x in boxes:
            self.act(x, "load", self.loading(x, at=ago(5)))
        self.assertEqual(sum(x.quantity for x in self.positions()), 5)
        self.act(r, "ship", dict(self.truck, at=ago(10)), 400)
        self.act(r, "ship", self.truck)
        self.assertEqual(self.positions().count(), 0)
        self.assertEqual(StockEvent.objects.filter(kind="ship").count(), 1)
        posted = StockEvent.objects.get(kind="ship")
        self.act(r, "ship", self.truck, 400)
        self.assertFalse(self.positions().exists())
        self.assertEqual(StockEvent.objects.get(kind="ship").pk, posted.pk)
        self.assertEqual(posted.related, r["id"])
        self.assertEqual(sum(x.quantity for x in posted.entries.all()), -5)
        self.assertEqual(len(self.view(r)["content"]["prints"]), 1)
        self.act(r, "pod", dict(self.pod, day=str(self.today - timedelta(days=2))), 400)
        self.act(r, "pod", self.pod)
        self.act(r, "pod", self.pod, 400)
        self.assertEqual(self.extra(r)["state"], "delivered")
        self.assertEqual(DeliveryAction.objects.filter(action="deliver").count(), 1)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_hold_introduced_between_load_and_dispatch(self):
        r, boxes = self.staged()
        self.release_boxes(r, boxes)
        self.act(boxes[0], "load", self.loading(boxes[0]))
        pos = self.positions().get()
        self.act(
            dict(link=f"/work/stock-lots/{pos.lot_id}"),
            "hold",
            dict(scope="lot", reference="STOP", **self.proof),
        )
        self.act(r, "ship", self.truck, 400)
        self.assertFalse(StockEvent.objects.filter(kind="ship").exists())
        self.assertEqual(self.positions().get().quantity, 4)
        self.act(boxes[0], "unload", self.loading(boxes[0], at=ago(6)))

    def test_sales_order_from_warehouse_through_signature(self):
        buyer = self.create("customers", dict(name="Paris Shop"))
        other = self.product("WIRE")
        r = self.add(
            "orders",
            dict(
                buyer=buyer["id"],
                seller=self.customer["id"],
                kind="sale",
                origin="GBLHR",
                destination="FRPAR",
                currency="EUR",
                reference="S10",
                incoterm="DAP",
                channel="Web",
                placed=self.date,
                ready=self.date,
                due=self.expiry,
                items=[
                    dict(product=self.prod["id"], quantity=4, line="L1", price="9"),
                    dict(product=other["id"], quantity=2, line="L2", price="13.75"),
                ],
                **self.proof,
            ),
        )
        for party in ["buyer", "seller"]:
            self.act(
                r,
                "respond",
                dict(party=party, decision="accepted", evidence="Confirmed by " + party),
            )
        self.box()
        self.rule()
        self.rule(other)
        self.opening(self.row(4), self.row(2, other))
        order = self.act(
            r,
            "outbound",
            outward(
                self.contract, self.prod, items=[self.demand(4), self.demand(2, other, line="L2")]
            ),
        )
        self.reserve(order)
        wave = self.wave()
        steps = self.extra(wave)["steps"]
        self.assertCountEqual([s["sku"] for s in steps], ["REF", "WIRE"])
        for i, step in enumerate(steps):
            self.scan(wave, {"REF": 4, "WIRE": 2}[step["sku"]], i)
        boxes = self.accept_plan(order)
        self.stage_boxes(boxes)
        self.ship(order, boxes)

        def check(first, second):
            self.assertCountEqual(
                [
                    (x["line"], x["quantity"], x["loaded"], x["delivered"])
                    for x in self.extra(r)["lines"]
                ],
                [("L1", "4", "4", first), ("L2", "2", "2", second)],
            )

        check("0", "0")
        self.act(order, "pod", self.pod)
        check("4", "2")
        dock = self.bin("RT", "returns")
        for product, sku, price in [(other, "WIRE", "13.75"), (self.prod, "REF", "9.00")]:
            part = (
                CartonLine.objects.filter(
                    carton__order_id=order["id"], position__lot__product_id=product["id"]
                )
                .order_by("pk")
                .first()
            )
            self.assertIsNotNone(part)
            claim = self.act(
                order,
                "return",
                dict(
                    reference="RR-" + sku,
                    contract=self.contract["id"],
                    due=self.expiry,
                    remedy="refund",
                    cause="change",
                    items=[dict(line=part.pk, quantity=1)],
                    **self.proof,
                ),
            )
            self.review(claim)
            item = self.extra(claim)["items"][0]
            self.act(
                claim,
                "receive",
                actual(
                    item=item["id"],
                    reference="RCV",
                    carton=part.carton.number,
                    scan=sku,
                    bin=dock["id"],
                    target="RT",
                    quantity=1,
                ),
            )
            received = self.extra(claim)["receipts"][0]["id"]
            self.use(self.keeper, self.workspace)
            self.act(
                claim,
                "grade",
                actual(
                    receipt=received,
                    scan=sku,
                    grade="restock",
                    eligible=True,
                    bin=self.rack["id"],
                    target="A01",
                    quantity=1,
                ),
            )
            self.use(self.owner, self.workspace)
            self.act(claim, "finalize", self.proof)
            data = dict(amount=price, original="SO", currency="EUR", **self.proof)
            self.act(claim, "refund", dict(data, amount=str(Decimal(price) + Decimal("0.01"))), 400)
            self.act(claim, "refund", dict(data, currency="USD"), 400)
            refund = self.act(claim, "refund", data)
            basis = self.extra(refund)["basis"]
            self.assertEqual(list(basis), [str(product["id"])])
            self.assertEqual(
                (basis[str(product["id"])]["sku"], basis[str(product["id"])]["quantity"]),
                (sku, "1"),
            )
            self.assertEqual(self.extra(refund)["amount"], price)
            check("4", "2")

    def test_linked_shipment_carries_carton_totals_and_final_pod(self):
        r, boxes = self.staged(5, destination="GBMAN")
        lane = dict(direction="domestic", mode="road")
        self.act(r, "shipment", dict(**lane, equipment="LTL", **self.proof))
        key = self.extra(r)["shipment"]
        path = f"shipments/{key}"
        job = self.call("get", path)
        weights = [Decimal(self.extra(box)["actual"]) for box in boxes]
        self.assertCountEqual(weights, [2, 5])
        self.assertEqual(job["packages"], len(boxes))
        self.assertEqual(Decimal(job["weight"]), sum(weights))
        group = self.create(
            "consols",
            dict(
                **lane,
                origin="GBLHR",
                destination="GBMAN",
                vessel="Vehicle",
                voyage="01",
                carrier="Line",
                mbl="Road-001",
                etd=self.date,
                eta=self.date,
            ),
        )
        self.call(
            "patch", path, dict(consol=group["id"], booking="B", hbl="H"), version=job["version"]
        )
        self.ship(r, boxes)
        self.act(r, "pod", self.pod, 400)
        self.call("patch", path, dict(weight="10"), 400, self.call("get", path)["version"])
        for stage in ("booked", "loaded", "departed", "arrived", "delivered"):
            self.call(
                "post",
                path + "/advance",
                dict(stage=stage, evidence="OK", occurred_on=self.date),
                200,
                self.call("get", path)["version"],
            )
            info = self.extra(r)
            self.assertEqual(info["shipment"], key)
            if stage != "delivered":
                self.assertEqual((info["state"], info["delivered"]), ("sent", None))
                self.assertFalse(DeliveryAction.objects.filter(action="deliver").exists())
        self.assertEqual((info["state"], info["delivered"]), ("delivered", self.date))
        self.assertEqual(DeliveryAction.objects.filter(action="deliver").count(), 1)

    def test_two_online_orders_require_separate_dispatch_and_delivery_evidence(self):
        self.box()
        self.rule()
        self.opening(self.row(8))
        ready = []
        for index, quantity in enumerate((5, 3)):
            order = self.reserve(self.release(quantity, reference=f"WEB-{index}"))
            self.scan(self.wave(), quantity)
            ready.append((order, self.accept_plan(order)))
        self.stage_boxes([b for _, boxes in ready for b in boxes])
        for order, boxes in ready:
            self.release_boxes(order, boxes)
            for b in boxes:
                self.act(b, "load", self.loading(b))
        self.assertEqual([len(b) for _, b in ready], [2, 1])
        states = ["ready", "ready"]
        refs = ["", ""]
        people = ["", ""]

        def check():
            for index, (order, boxes) in enumerate(ready):
                view = self.view(order)["content"]
                self.assertEqual(view["extra"]["state"], states[index])
                self.assertEqual(
                    view["extra"]["delivered"], self.pod["day"] if people[index] else None
                )
                (record,) = view["prints"]
                self.assertEqual(record["code"], order["number"])
                header, totals, contents = record["sections"]
                fields = {k[1]: v for k, v in totals["facts"]}
                self.assertEqual(fields["Handover"], refs[index])
                self.assertEqual(fields["Signed by or shipment"], people[index])
                self.assertEqual(fields["Cartons"], len(boxes))
                self.assertEqual(len(contents["rows"]), len(boxes))
                for b in boxes:
                    self.assertIn(b["number"], str(contents["rows"]))
                    self.assertEqual(self.extra(b)["state"], "sent" if refs[index] else "loaded")
            self.assertEqual(StockEvent.objects.filter(kind="ship").count(), sum(map(bool, refs)))
            self.assertEqual(
                DeliveryAction.objects.filter(action="deliver").count(), sum(map(bool, people))
            )
            self.assertEqual(audit(self.workspace)["errors"], 0)

        check()
        for index in (1, 0):
            order = ready[index][0]
            self.act(order, "pod", self.pod, 400)
            self.act(order, "ship", dict(self.truck, handover=""), 400)
            self.act(order, "ship", dict(self.truck, evidence=""), 400)
            if index == 0:
                self.act(order, "ship", dict(self.truck, handover=refs[1]), 400)
            check()
            refs[index] = f"DROP-{index}"
            self.act(order, "ship", dict(self.truck, at=ago(4), handover=refs[index]))
            states[index] = "sent"
            check()
        for index, (order, _) in enumerate(ready):
            self.act(order, "pod", dict(self.pod, signer=""), 400)
            self.act(order, "pod", dict(self.pod, evidence=""), 400)
            check()
            people[index] = f"Reader {index}"
            self.act(order, "pod", dict(self.pod, signer=people[index]))
            states[index] = "delivered"
            self.act(order, "pod", self.pod, 400)
            check()
