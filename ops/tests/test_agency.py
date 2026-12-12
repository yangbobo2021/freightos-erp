# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.agency.models import AgencyMovement, PrincipalPayment
from ops.models import Charge, Role

from .ports import PortCase


class AgencyTests(PortCase):
    def account(self, kind="misc", status=201, **kw):
        return self.add(
            "agency-accounts",
            dict(
                dict(
                    kind=kind,
                    currency="USD",
                    reference="TERMS-" + self.serial(),
                    principal=self.other["id"],
                    authority="Appointment",
                ),
                **kw,
            ),
            status,
        )

    def estimate(self, a, **kw):
        row = dict(key="01", side="cost", label="Terminal", currency="USD", original=100)
        self.act(
            a, "estimate", dict(dict(rows=[row], requested=60, evidence="Verified pro forma"), **kw)
        )

    def approve(self, a):
        answer = dict(decision="accepted", evidence="Checked")
        self.act(a, "review", answer, 400)
        self.reviewer()
        self.act(a, "review", answer)
        self.author()

    def active(self, a):
        self.estimate(a)
        self.approve(a)
        return a

    def book(self, a, side, value, status=200, **kw):
        payload = dict(
            side=side,
            original=value,
            party=self.other["id"],
            label="Invoice line",
            currency="USD",
            occurred=self.date(-2),
            reference="PAY-" + self.serial(),
            evidence="Received receipt",
        )
        return self.act(a, "capture", dict(payload, **kw), status)

    def finish(self, a, expected=None):
        preview = self.act(a, "compare")["preview"]["options"][0]["values"]
        self.act(a, "submit", dict(preview, evidence="Reconciliation"))
        self.approve(a)
        self.act(
            a,
            "answer",
            dict(
                decision="approved",
                reference="DA-" + self.serial(),
                day=self.date(-1),
                evidence="Principal confirmation",
            ),
        )
        data = self.extra(a)
        self.assertEqual(data["state"], "final")
        if expected is not None:
            self.assertEqual(data["current"]["totals"]["balance"], expected)

    def proposal(self):
        scan = dict(
            principal=self.other["id"], currency="USD", start=self.date(-32), end=self.date()
        )
        results = self.add("principal-statements", scan, 200, "prepare")
        return dict(
            results["preview"]["options"][0]["values"],
            due=self.date(5),
            evidence="Consolidated statement",
        )

    def reconcile(self, statement):
        self.reviewer()
        self.act(statement, "review", dict(decision="approved", evidence="Checked"))
        self.author()
        self.act(
            statement,
            "ack",
            dict(
                decision="confirm",
                reference="PTS-" + self.serial(),
                confirmed=self.date(),
                evidence="Accepted",
            ),
        )

    def test_disbursement_controls_and_fx(self):
        v = self.liner()
        c = self.visits(v)[0]
        self.account("call", 400)
        a = self.account("call", call=c["id"], commission="2.5")
        self.act(v, "cancel", dict(evidence="Not allowed"), 400)
        row = dict(
            key="P1", side="cost", currency="JPY", original="8250", label="Port fee", fx="0.0067"
        )
        self.act(a, "estimate", dict(rows=[row], evidence="Missing FX"), 400)
        self.estimate(a, rows=[dict(row, source="Contract rate")])
        self.assertEqual(self.extra(a)["current"]["totals"]["cost"], "55.28")
        self.approve(a)
        self.book(a, "advance", 60)
        self.book(a, "refund", 70, 400)
        self.book(a, "refund", 10)
        self.act(
            a,
            "reverse",
            dict(entry=AgencyMovement.objects.get(side="advance").pk, evidence="Undo"),
            400,
        )
        self.book(a, "cost", 10, 400, fx="0.995")
        self.book(a, "cost", "8200.1", 400, currency="JPY", fx="0.0067", source="Rate 1")
        self.book(
            a,
            "cost",
            "8200",
            currency="JPY",
            fx="0.0067",
            source="Rate 1",
            reference="P",
            budget_line="P1",
        )
        self.book(
            a, "cost", "8200", 400, currency="JPY", fx="0.0067", source="Rate 1", reference="P"
        )
        self.book(a, "freight", 100)
        self.book(a, "fee", 10)
        self.act(a, "compare", code=400)
        self.cruise(c, -192)
        self.finish(a, "-82.56")
        x = self.extra(a)["current"]
        self.assertEqual(x["totals"]["commission"], "2.50")
        self.assertEqual(len(self.view(a)["content"]["prints"]), 2)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", a["link"][1:], status=403)
        self.use(self.owner, self.remote)
        self.call("get", a["link"][1:], status=404)

    def test_voyage_costs_service_and_bill_commission_conserve_total(self):
        v = self.liner(calls=[self.rotation()[0], self.rotation()[-1]])
        o, d = self.visits(v)
        a = self.active(self.account("voyage", voyage=v["id"], commission="7.5"))
        self.act(
            o,
            "service",
            dict(
                reference="W1", name="Terminal services", vendor=self.other["id"], evidence="Order"
            ),
        )
        svc = self.extra(o)["services"][0]
        self.book(a, "cost", 25, 400, service=svc)
        for k, h in [("started", -193), ("finished", -192)]:
            self.act(
                o,
                "update-service",
                dict(
                    event=k,
                    timing="actual",
                    at=self.when(h),
                    source="Supplier",
                    service=svc,
                    evidence="Receipt",
                ),
            )
        self.book(a, "cost", 25, service=svc)
        lots = []
        for i in range(2):
            r = self.space(v, end=2, kind="bulk", equipment="", teu=0, category="bulk")
            self.firm(r)
            self.identify(r, "GRAIN" + str(i), kind="lot", bill="BL" + str(i))
            self.book(a, "freight", "10.10", lot=r["id"], party=self.owner_org["id"])
            lots.append(r)
        self.act(a, "compare", code=400)
        self.received_manifest(o)
        self.alongside(o, -192)
        self.progress(o, -190)
        for r in lots:
            self.count_at(r, "load", -189)
        self.progress(o, -186)
        self.progress(o, -182)
        self.received_manifest(d, "arrival", -68)
        self.alongside(d, -60)
        self.progress(d, -58)
        for r in lots:
            self.count_at(r, "unload", -55)
        self.progress(d, -52)
        self.progress(d, -51)
        self.finish(a, "6.32")
        info = self.extra(a)
        self.assertEqual(sum(Decimal(z["balance"]) for z in info["bills"]), Decimal("6.32"))
        self.assertEqual([z["commission"] for z in info["bills"]], ["0.00", "0.76", "0.76"])

    def test_multi_voyage_statement_exclusivity_and_transfer_reversal(self):
        saved = []
        for key, amount in (("01", 14), ("02", 87)):
            v = self.liner(voyage=key, calls=[self.rotation()[0], self.rotation()[2]])
            for c, h in zip(self.visits(v), (-192, -60), strict=True):
                self.cruise(c, h)
            a = self.active(self.account("voyage", voyage=v["id"]))
            self.book(a, "cost", amount)
            self.finish(a)
            saved.append(a)
        old = self.proposal()
        a = self.active(self.account())
        self.book(a, "income", 25)
        self.finish(a)
        self.add("principal-statements", old, 409)
        s = self.add("principal-statements", self.proposal())
        self.assertEqual(self.extra(s)["net"], "76.00")
        self.assertEqual(self.extra(s)["accounts"], 3)
        self.act(saved[0], "correct", dict(evidence="In use"), 400)
        self.act(s, "review", dict(decision="approved", evidence="Self"), 400)
        self.reviewer()
        self.act(s, "review", dict(decision="returned", evidence="Please resubmit"))
        self.author()
        self.assertEqual(self.extra(a)["state"], "final")
        s = self.add("principal-statements", self.proposal())
        self.reconcile(s)
        payment = dict(
            direction="AR", amount=26, paid=self.date(), reference="Wire1", evidence="Received"
        )
        self.act(s, "pay", dict(payment, direction="AP"), 400)
        self.act(s, "pay", payment)
        self.act(s, "pay", payment, 400)
        self.act(s, "pay", dict(payment, reference="Wire2", amount=51), 400)
        self.act(s, "pay", dict(payment, reference="Wire2", amount=50))
        self.assertEqual(self.extra(s)["state"], "settled")
        self.assertEqual(self.extra(a)["state"], "settled")
        self.act(
            s,
            "reverse",
            dict(transfer=PrincipalPayment.objects.get(reference="Wire1").pk, evidence="Returned"),
        )
        self.assertEqual(self.extra(s)["open"], "26.00")
        self.assertEqual(self.extra(a)["state"], "allocated")
        self.act(s, "pay", dict(payment, reference="Wire3"))
        self.assertEqual(self.extra(a)["state"], "settled")

    def test_link_paid_forwarder_charge_once_and_preserve_receipt(self):
        j = self.job()
        b = self.confirmed(j)
        v = self.liner()
        self.ready_unit(b)
        r = self.space(v, booking=b["id"])
        self.firm(r, reference=self.refresh(j)["booking"])
        self.identify(r, bill=self.service["mbl"])
        c = self.create(
            "charges",
            dict(
                direction="AP",
                party=self.other["name"],
                item="Cargo costs",
                currency="USD",
                amount=20,
                shipment=j["id"],
            ),
        )
        a = self.active(self.account("voyage", voyage=v["id"]))
        link = dict(charge=c["id"], lot=r["id"])
        self.book(a, "cost", 20, 400, **link)
        base = f"charges/{c['id']}/"
        inv = self.call(
            "post", base + "invoice", dict(invoice="V", due_on=self.date()), 200, c["version"]
        )
        paid = self.call(
            "post",
            base + "pay",
            dict(amount=20, paid_on=self.date(-2), reference="BANK"),
            200,
            inv["version"],
        )
        self.book(a, "cost", 20, **link)
        self.book(a, "cost", 20, 400, **link)
        payment = dict(payment=Charge.objects.get().payments.get().pk, reason="Correction")
        self.call("post", base + "reverse", payment, 400, paid["version"])
        self.act(
            a, "reverse", dict(entry=AgencyMovement.objects.get().pk, evidence="Wrong allocation")
        )
        self.call("post", base + "reverse", payment, 200, paid["version"])

    def test_budget_learns_from_confirmed_accounts_and_rechecks_evidence(self):
        draft = self.account()
        self.assertFalse(self.act(draft, "forecast")["preview"]["options"])
        for amount in [80, 104, 5000]:
            a = self.active(self.account())
            self.book(a, "cost", amount, label="Terminal")
            self.book(a, "advance", 500)
            self.finish(a)
        plan = self.act(draft, "forecast")["preview"]["options"][0]["values"]
        self.assertEqual(plan["requested"], "104.00")
        self.assertEqual(len(plan["rows"]), 1)
        self.act(a, "correct", dict(evidence="Corrected"))
        self.act(draft, "estimate", dict(plan, evidence="Changed reference"), 409)
        self.finish(a)
        plan = self.act(draft, "forecast")["preview"]["options"][0]["values"]
        plan["rows"][0]["original"] = "120"
        self.act(draft, "estimate", dict(plan, evidence="Local increase"))
        review = self.extra(draft)["current"]
        self.assertEqual(review["totals"]["cost"], "120.00")
        self.assertEqual(review["suggestion"]["groups"][0]["median"], "104.00")
        self.approve(draft)
