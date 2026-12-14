# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.fulfilment.models import CartonLine, RefundReview, ReturnGrade
from ops.models import Role
from ops.warehouse.audit import audit
from ops.warehouse.models import StockLot

from .bonded import actual
from .outward import ShippingCase
from .warehouse import ago


class ReturnTests(ShippingCase):
    def setUp(self):
        super().setUp()
        self.order, self.boxes_sent = self.staged(4)
        self.ship(self.order, self.boxes_sent)
        self.act(self.order, "pod", self.pod)
        self.line = CartonLine.objects.get(carton__order_id=self.order["id"])
        self.dock = self.bin("RT", "returns")
        self.q = self.bin("Q", "hold")
        self.v = self.bin("V", "value")
        self.claim = dict(
            contract=self.contract["id"],
            reference="RA1",
            remedy="inspect",
            cause="change",
            due=str(self.today + timedelta(days=2)),
            tracking="R-001",
            **self.proof,
        )

    def request(self, n=4, code=200, **kw):
        data = dict(self.claim, items=[dict(line=self.line.pk, quantity=n)])
        return self.act(self.order, "return", dict(data, **kw), code)

    def approved(self, n=4, **kw):
        r = self.request(n, **kw)
        self.review(r)
        return r

    def receive(self, r, n, code=200, **kw):
        item = self.extra(r)["items"][0]["id"]
        data = dict(
            item=item,
            carton=self.line.carton.number,
            scan="REF",
            quantity=n,
            bin=self.dock["id"],
            target="RT",
            reference="INTAKE-1",
        )
        self.act(r, "receive", actual(**dict(data, **kw)), code)
        if code == 200:
            return self.extra(r)["receipts"][-1]["id"]

    def grade(self, r, key, n, kind="restock", code=200, user=None, **kw):
        place, target = {"restock": (self.rack, "A01"), "rework": (self.v, "V")}.get(
            kind, (self.q, "Q")
        )
        self.use(user or self.keeper, self.workspace)
        data = dict(
            receipt=key,
            scan="REF",
            quantity=n,
            bin=place["id"],
            target=target,
            eligible=True,
            grade=kind,
        )
        self.act(r, "grade", actual(**dict(data, **kw)), code)
        self.use(self.owner, self.workspace)
        if code == 200:
            return self.extra(r)["grades"][-1]["id"]

    def dispose(self, r, key, n, source="Q", result="scrap", code=200, **kw):
        data = dict(
            grade=key,
            source=source,
            scan="REF",
            quantity=n,
            resolution=result,
            reference="GR-RECORD",
        )
        self.act(r, "dispose", actual(**dict(data, **kw)), code)

    def test_return_balance_reject_cancel_and_independent_review(self):
        self.request(5, 400)
        r = self.request()
        self.act(r, "review", self.ok, 400)
        self.receive(r, 1, 400)
        self.request(1, 400, reference="EXCESS")
        self.review(r, result="decline")
        r = self.approved(reference="R2")
        self.act(r, "cancel", self.proof)
        r = self.approved(reference="R3")
        self.receive(r, 5, 400)
        self.receive(r, 2, 400, carton="OTHER")
        self.receive(r, 1, 400, scan="X")
        self.receive(r, 2)
        self.receive(r, 1, 409)
        self.receive(r, 3, 400, reference="INTAKE-2")
        self.receive(r, 2, reference="INTAKE-2")
        self.assertEqual(self.positions(condition="return").count(), 2)
        self.act(r, "cancel", self.proof, 400)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_inspect_in_stages_and_release_only_verified_quantities(self):
        r = self.approved()
        key = self.receive(r, 4)
        plan = self.act(r, "assess", dict(receipt=key))["preview"]["options"][0]["values"]
        self.assertEqual(plan, dict(receipt=key, quantity="4", grade="hold"))
        self.grade(r, key, 1, code=400, user=self.owner)
        self.grade(r, key, 1)
        self.grade(r, key, 4, code=400)
        self.act(r, "finalize", self.proof, 400)
        repair = self.grade(r, key, 1, "rework")
        recovered = self.grade(r, key, 1, "vendor", eligible=False)
        scrap = self.grade(r, key, 1, "scrap", eligible=False)
        self.assertEqual(self.positions(condition="free").get().quantity, 1)
        self.act(r, "finalize", self.proof, 400)
        self.dispose(r, repair, 1, "V", "restock", bin=self.rack["id"], target="A01")
        self.dispose(r, recovered, 1, code=400)
        self.dispose(r, recovered, 1, result="vendor")
        self.dispose(r, scrap, 1)
        self.act(r, "finalize", self.proof)
        self.assertEqual(self.extra(r)["state"], "done")
        self.assertEqual(self.positions().get().quantity, 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_unexpected_damage_and_inherited_recall_prevent_restock(self):
        original = self.line.position.lot
        held = self.act(
            {"link": f"/work/stock-lots/{original.pk}"},
            "hold",
            dict(scope="lot", reference="ROOT", **self.proof),
        )
        r = self.approved(2)
        self.receive(r, 2, 400, damaged=True)
        key = self.receive(r, 2, damaged=True, note="Torn")
        self.assertEqual(self.extra(held)["affected"], 2)
        self.assertCountEqual(self.extra(r)["receipts"][0]["flags"], ["damage", "recall"])
        self.assertEqual(StockLot.objects.filter(state="hold").count(), 1)
        self.grade(r, key, 2, code=400)
        hold = self.grade(r, key, 2, "hold")
        self.dispose(r, hold, 2, result="restock", code=400, bin=self.rack["id"], target="A01")
        self.use(self.supervisor, self.workspace)
        self.act(held, "clear", self.proof)
        self.dispose(r, hold, 2, result="restock", bin=self.rack["id"], target="A01")
        self.act(r, "finalize", self.proof)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_short_receipt_refund_authority_and_private_external_match(self):
        r = self.approved(remedy="refund")
        key = self.receive(r, 3)
        self.grade(r, key, 2)
        self.grade(r, key, 1, eligible=False)
        self.act(r, "finalize", self.proof, 400)
        self.act(r, "finalize", dict(self.proof, finding="One missing"), 400)
        self.use(self.supervisor, self.workspace)
        self.act(r, "finalize", dict(self.proof, finding="One missing"))
        self.use(self.owner, self.workspace)
        self.request(2, 400, reference="OVER")
        self.request(1, reference="LEFT")
        data = dict(original="IN-A", currency="USD", amount="123.45", **self.proof)
        self.act(r, "refund", dict(data, currency="JPY"), 400)
        q = self.act(r, "refund", data)
        self.assertEqual(self.extra(q)["basis"][str(self.prod["id"])]["quantity"], "2")

        def pending(item, state):
            self.assertEqual(self.extra(r)["state"], "refund")
            self.assertEqual(self.extra(item)["state"], state)
            row = RefundReview.objects.get(pk=item["id"])
            self.assertEqual(
                (row.reconciled, row.operator_id, row.reference, row.receipt), (None, None, "", "")
            )

        pending(q, "draft")
        self.act(r, "refund", data, 400)
        self.act(q, "review", self.ok, 400)
        self.review(q, result="decline")
        rejected = q
        pending(rejected, "declined")
        q = self.act(r, "refund", data)
        self.review(q)
        pending(q, "approved")
        receipt = actual(reference="PROVIDER-310", amount="123.45", currency="USD")
        self.act(q, "match", receipt, 400)
        self.use(self.keeper, self.workspace)
        self.call("get", q["link"][1:], status=403)
        self.assertNotIn("123.45", str(self.view(r)))
        self.use(self.member(Role.FINANCE), self.workspace)
        self.act(q, "match", dict(receipt, amount=124), 400)
        self.act(q, "match", dict(receipt, currency="EUR"), 400)
        self.act(q, "match", dict(receipt, reference=""), 400)
        pending(q, "approved")
        pending(rejected, "declined")
        self.act(q, "match", receipt)
        self.act(q, "match", receipt, 400)
        row = RefundReview.objects.get(pk=q["id"])
        self.assertEqual((row.reference, row.receipt), ("PROVIDER-310", receipt["evidence"]))
        self.assertTrue(row.reconciled and row.operator_id)
        self.assertEqual(self.extra(rejected)["state"], "declined")
        self.assertEqual(self.extra(r)["state"], "done")
        self.assertEqual(self.extra(q)["state"], "done")

    def test_replacement_uses_only_accepted_goods_and_releases_on_void(self):
        r = self.approved(remedy="exchange")
        key = self.receive(r, 4)
        self.grade(r, key, 2)
        self.grade(r, key, 2, eligible=False)
        self.act(r, "finalize", self.proof)
        data = dict(
            contract=self.contract["id"],
            reference="REPL",
            carrier="R",
            service="1D",
            due=ago(-1440),
            **self.proof,
        )
        order = self.act(r, "replace", data)
        self.assertEqual(self.extra(r)["state"], "reship")
        self.assertEqual(self.extra(order)["items"][0]["quantity"], "2")
        self.act(r, "replace", data, 400)
        self.act(order, "void", self.proof)
        self.assertEqual(self.extra(r)["state"], "exchange")
        again = self.act(r, "replace", data)
        self.reserve(again)
        self.assertEqual(self.extra(again)["state"], "reserved")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_prior_inspections_inform_next_case_without_automatic_grading(self):
        for i in range(2):
            r = self.approved(1, reference="B" + str(i))
            self.grade(r, self.receive(r, 1), 1)
            self.act(r, "finalize", self.proof)
        r = self.approved(1, reference="B3")
        receipt = self.receive(r, 1)
        option = self.act(r, "assess", dict(receipt=receipt))["preview"]["options"][0]
        self.assertEqual(option["values"]["grade"], "restock")
        self.assertEqual(ReturnGrade.objects.count(), 2)
        self.assertEqual(self.extra(r)["receipts"][0]["pending"], "1")
