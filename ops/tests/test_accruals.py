# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from ops.billing.models import CostAccrual
from ops.models import Audit, Charge

from .test_billing import BillCase


class CostRecognition(BillCase):
    def when(self, offset=0):
        return str(self.today + timedelta(days=offset))

    def data(self, *fees, **kw):
        return {
            "items": list(fees),
            "evidence": "Terminal POD 530",
            "service_on": self.when(-12),
            "due_on": self.when(-5),
            **kw,
        }

    def test_actual_supplier_cost_supersedes_accrual_only_for_billed_jobs(self):
        a, b = self.charge(direction="AP"), self.charge(1, direction="AP")
        self.assertEqual(self.call("get", "charges", dict(unaccrued=1))["count"], 2)
        rows = self.data(dict(a, amount="170.25"), b)
        key = str(uuid4())
        first = self.create("accruals", rows, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.create("accruals", rows, HTTP_IDEMPOTENCY_KEY=key), first)
        self.assertEqual(first["count"], 2)
        self.assertEqual(self.call("get", "charges", dict(unaccrued=1))["count"], 0)
        d = self.call("get", "accruals", dict(state="overdue"))
        self.assertEqual(d["totals"]["USD"]["overdue"], "336.03")
        self.assertEqual(d["results"][0]["evidence"], "Terminal POD 530")
        self.assertEqual(d["results"][0]["estimate"], "165.78")
        self.assertEqual(self.call("get", "charges/" + str(a["charge"]))["amount"], "170.25")
        self.call("post", "accruals", rows, 409)
        self.call("post", "bills", self.draft(a), 409)
        draft = self.create(
            "bills",
            self.draft(
                dict(a, version=2, amount="176", reason="Waiting"),
                reference="AP-X",
                evidence="Vendor copy",
                submit=True,
            ),
        )
        self.assertEqual(self.call("get", "accruals")["count"], 2)
        self.call(
            "post", f"accruals/{d['results'][0]['id']}/release", dict(reason="Reserved"), 400, 1
        )
        self.use(self.peer, self.workspace)
        self.act(draft, "approve")
        self.assertEqual(self.call("get", "accruals")["totals"]["USD"]["open"], "165.78")
        one = self.call("get", "accruals", dict(state="all", shipment=self.jobs[0]["id"]))
        self.assertEqual(one["totals"]["USD"]["variance"], "5.75")
        self.assertEqual(one["results"][0]["invoice"], "AP-X")
        self.assertEqual(one["results"][0]["closed_by"], self.peer.username)
        yesterday = self.call("get", "accruals", dict(as_of=self.when(-1)))
        self.assertEqual(yesterday["count"], 2)
        self.assertIsNone(yesterday["results"][0]["actual"])
        self.assertEqual(yesterday["results"][0]["invoice"], "")
        self.assertEqual(self.call("get", "accruals", dict(as_of=self.when(-13)))["count"], 0)
        self.call("get", "accruals", dict(as_of=self.when(1)), 400)
        self.call(
            "post",
            f"charges/{b['charge']}/invoice",
            dict(issue_on=self.when(-3), due_on=self.when(17), invoice="AP-Y"),
            version=2,
        )
        self.assertEqual(self.call("get", "accruals")["count"], 0)
        self.assertEqual(
            self.call("get", "accruals", dict(as_of=self.when(-2), state="cleared"))["results"][0][
                "variance"
            ],
            "0.00",
        )
        self.assertEqual(Audit.objects.filter(resource="costaccrual", action="clear").count(), 2)

    def test_released_cost_restores_amount_and_only_then_allows_cancel(self):
        a = self.charge(direction="AP")
        rec = self.create("accruals", self.data(dict(a, amount="113")))["results"][0]
        void = f"charges/{a['charge']}/void"
        cancel = f"shipments/{self.jobs[0]['id']}/advance"
        action = dict(stage="cancelled", evidence="Withdrawn", occurred_on=self.when())
        self.call("post", void, dict(reason="Cancel"), 400, 2)
        self.call("post", cancel, action, 400, 1)
        path = f"accruals/{rec['id']}/release"
        self.use(self.peer, self.workspace)
        self.call("post", path, dict(reason="Cancel"), 403, 1)
        self.use(self.owner, self.workspace)
        self.call("post", path, {}, 400, 1)
        self.assertEqual(
            self.call("post", path, dict(reason="Duplicate"), version=1)["state"], "released"
        )
        self.assertEqual(self.call("get", "charges/" + str(a["charge"]))["amount"], "165.78")
        self.call("post", "accruals", self.data(dict(a, version=3)), 409)
        self.call("post", void, dict(reason="Cancel"), version=3)
        self.call("post", cancel, action, version=1)
        self.assertEqual(self.call("get", "accruals", dict(state="released"))["count"], 1)

    def test_followup_belongs_to_one_supplier_and_effective_day(self):
        fees = [self.charge(i, direction="AP") for i in range(2)] + [
            self.charge(direction="AP", party="Others")
        ]
        results = self.create("accruals", self.data(*fees))["results"]
        items = [dict(id=v["id"], version=v["version"]) for v in results]
        post = dict(items=items, evidence="Call GH-77", due_on=self.when(3))
        self.call("post", "accruals/follow", post, 400)
        post["items"] = items[:2]
        self.call("post", "accruals/follow", dict(post, due_on=self.when(-2)), 400)
        self.assertEqual(self.call("post", "accruals/follow", post)["count"], 2)
        self.call("post", "accruals/follow", post, 409)
        self.assertEqual(self.call("get", "accruals", dict(state="overdue"))["count"], 1)
        old = self.call("get", "accruals", dict(state="overdue", as_of=self.when(-2)))
        self.assertEqual(old["count"], 3)
        self.assertEqual(old["results"][0]["contacts"], [])
        current = self.call("get", "accruals", dict(party=self.party))
        self.assertEqual(current["results"][0]["contacts"][0]["evidence"], "Call GH-77")
        self.assertEqual(current["results"][0]["due_on"], self.when(3))

    def test_mixed_invalid_batch_permissions_and_zeros(self):
        a = self.charge(direction="AP")
        b = self.charge(currency="JPY", amount="1700", direction="AP")
        for data in [
            self.data(a, a),
            self.data(a, self.charge()),
            self.data(a, dict(b, amount="10.12")),
            self.data(a, due_on=self.when(-14)),
            self.data(a, service_on=self.when(2), due_on=self.when(4)),
            self.data(dict(a, amount=0)),
        ]:
            self.call("post", "accruals", data, 400)
        self.assertEqual(CostAccrual.objects.count(), 0)
        self.assertEqual(Charge.objects.get(pk=a["charge"]).version, 1)
        self.use(self.owner, self.remote)
        self.call("post", "accruals", self.data(a), 409)
        self.use(self.owner, self.workspace)
        data = self.create("accruals", self.data(a, b))
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "accruals")["count"], 0)
        self.call("get", f"accruals/{data['results'][0]['id']}", status=404)
        self.use(self.member("ops"), self.workspace)
        self.call("get", "accruals", status=403)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.call("get", "accruals")["totals"]["JPY"]["open"], "1700")
        self.call("post", "accruals", self.data(a), 403)
