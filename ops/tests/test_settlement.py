# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4

from django.apps import apps
from django.db import connection

from ops.billing.models import AccountEntry
from ops.models import Charge, Membership, Payment, Shipment

from .test_billing import BillCase


class Settlement(BillCase):
    def date(self, n=0):
        return str(self.today + timedelta(days=n))

    def approved(self, lines=None, **kw):
        draft = self.create("bills", self.draft(*(lines or [self.charge()]), submit=True, **kw))
        self.use(self.peer, self.workspace)
        b = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        return b

    def bank(self, fees, amount="30.00", ref="WIRE", paid_on=None):
        return dict(
            items=[
                dict(charge=line["charge"], version=line["version"], amount=amount) for line in fees
            ],
            reference=ref,
            paid_on=paid_on or self.date(),
            amount=str(Decimal(amount) * len(fees)),
        )

    def bill(self, b):
        return self.call("get", "bills/" + str(b["id"]))

    def credit(self, b, kind="replace", status=200, **kw):
        return self.act(
            b,
            "credit",
            status,
            kind=kind,
            issued_on=self.date(),
            reference="CN100",
            reason="Duplicate stop",
            evidence="Agreed",
            **kw,
        )

    def decision(self, b, decision="approve", status=200):
        return self.act(b, "decide", status, decision=decision, reason="Checked")

    def test_delivery_dispute_blocks_individual_and_batch_then_requires_release(self):
        b = self.approved()
        handover = dict(
            channel="email", party="Accounts", occurred_on=self.date(), evidence="mail archive"
        )
        self.act(b, "contact", 400, event="delivered", **dict(handover, occurred_on=self.date(1)))
        b = self.act(b, "contact", event="delivered", **handover)
        self.assertEqual(b["contacts"][0]["actor"], self.owner.username)
        manager = Membership.objects.get(user=self.peer)
        args = dict(event="disputed", reason="No POD", owner=manager.pk, due_on=self.date(1))
        self.act(
            b,
            "contact",
            400,
            **dict(args, owner=Membership.objects.get(workspace=self.remote).pk),
            **handover,
        )
        dispute = self.act(b, "contact", **args, **handover)
        self.assertEqual(dispute["contacts"][0]["owner"], self.peer.username)
        self.assertEqual(dispute["state"], "held")
        row = dispute["lines"][0]
        payload = self.bank([row])
        self.call("post", "remittances", payload, 400)
        self.call(
            "post",
            f"charges/{row['charge']}/pay",
            dict(amount="30", reference="REF", paid_on=self.date()),
            400,
            row["version"],
        )
        self.assertFalse(Payment.objects.exists())
        released = self.act(dispute, "contact", event="resolved", reason="POD sent", **handover)
        self.assertEqual(released["state"], "issued")
        self.create("remittances", payload)
        self.assertEqual(self.bill(b)["balance"], "135.78")

    def test_reduce_preserves_original_and_cannot_consume_applied_cash(self):
        c = dict(self.charge(), tax="15.78")
        b = self.approved([c])
        self.create("remittances", self.bank(b["lines"]))
        b = self.bill(b)
        for gross, tax in [("145", "0"), ("130", "20"), ("130", "131")]:
            self.credit(b, "reduce", 400, items=[dict(charge=c["charge"], amount=gross, tax=tax)])
        self.credit(b, status=400)
        items = [dict(charge=c["charge"], amount="55.78", tax="5.78")]
        pending = self.credit(b, "reduce", items=items)
        self.assertEqual(pending["state"], "adjusting")
        self.decision(pending, status=403)
        self.assertEqual(self.call("get", "bills", dict(pending=1))["count"], 0)
        self.call("post", "remittances", self.bank(pending["lines"], ref="New"), 400)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", "bills", dict(pending=1))["count"], 1)
        approved = self.decision(pending)
        self.assertEqual(
            (
                approved["amount"],
                approved["credit"],
                approved["current"],
                approved["paid"],
                approved["balance"],
            ),
            ("165.78", "55.78", "110.00", "30.00", "80.00"),
        )
        self.assertEqual(approved["credits"][0]["items"][0]["after_tax"], "10.00")
        self.assertEqual(self.call("get", "aging")["totals"]["USD"]["balance"], "80.00")
        self.assertEqual(
            self.call("get", "shipments/" + str(self.jobs[0]["id"]))["totals"]["USD"]["margin"],
            "110.00",
        )
        self.assertEqual(sum(a.delta for a in AccountEntry.objects.all()), 80)
        self.assertEqual(sum(a.tax_delta for a in AccountEntry.objects.all()), 10)
        self.call("post", "bills", self.draft(self.charge(), reference="cn100"), 409)

    def test_reverse_and_rebill_preserves_immutable_original_charge(self):
        b = self.approved([self.charge(), self.charge(1)])
        c = self.credit(b)
        b = self.decision(c, "withdraw")
        c = self.credit(b)
        self.use(self.peer, self.workspace)
        b = self.decision(c, "reject")
        self.use(self.owner, self.workspace)
        c = self.credit(b)
        self.use(self.peer, self.workspace)
        b = self.decision(c)
        self.assertEqual(b["state"], "void")
        self.assertEqual(b["balance"], "0.00")
        self.assertEqual(b["credit"], b["amount"])
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.assertEqual(self.call("get", "bills/candidates")["results"][0]["amount"], "331.56")
        self.assertEqual([c["state"] for c in b["credits"]], ["approved", "rejected", "withdrawn"])
        replacements = {r["replacement"] for r in b["credits"][0]["items"]}
        self.assertEqual(
            replacements, set(Charge.objects.filter(state="estimated").values_list("pk", flat=True))
        )
        self.assertEqual(sum(a.delta for a in AccountEntry.objects.all()), 0)
        self.assertEqual(self.call("get", "aging")["count"], 0)

    def test_one_bank_payment_two_bills_reverse_checks_all_jobs_then_restores(self):
        first = self.approved()
        second = self.approved([self.charge(1)])
        fees = first["lines"] + second["lines"]
        self.call("post", "remittances", self.bank(fees, paid_on=self.date(-1)), 400)
        receipt = self.create("remittances", self.bank(fees))
        self.assertEqual(receipt["amount"], "60.00")
        a, b = self.bill(first), self.bill(second)
        self.assertGreater(a["version"], first["version"])
        self.assertEqual(a["balance"], b["balance"])
        path = "remittances/" + str(receipt["id"]) + "/reverse"
        data = dict(reason="Wrong beneficiary")
        self.use(self.peer, self.workspace)
        self.call("post", path, data, 403, 1)
        self.use(self.owner, self.workspace)
        locked = Shipment.objects.filter(pk=self.jobs[1]["id"])
        locked.update(stage="closed")
        self.call("post", path, data, 400, 1)
        self.assertFalse(Payment.objects.exclude(reversed_reason="").exists())
        self.assertEqual(AccountEntry.objects.count(), 4)
        locked.update(stage="draft")
        key = str(uuid4())
        for _ in range(2):
            result = self.call("post", path, data, 200, 1, HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(result["effective"], "0.00")
        self.assertEqual(self.bill(second)["balance"], "165.78")
        self.assertEqual(AccountEntry.objects.count(), 6)
        self.assertEqual(
            [
                v.event
                for v in AccountEntry.objects.filter(charge_id=fees[0]["charge"]).order_by("id")
            ],
            ["invoice", "payment", "reversal"],
        )
        self.call("post", path, data, 409, 1)
        self.call("post", path, data, 400, 2)

    def test_backfill_marks_unverified_dates_and_balances_mixed_postings(self):
        b = self.approved([self.charge(1)], issue_on=self.date(-14))
        manual = self.charge()
        fee = self.call(
            "post",
            f"charges/{manual['charge']}/invoice",
            dict(invoice="X", due_on=self.date(-2)),
            200,
            1,
        )
        paid = self.create(
            "remittances", self.bank(b["lines"] + [dict(manual, version=fee["version"])])
        )
        self.call("post", f"remittances/{paid['id']}/reverse", dict(reason="Corrections"), 200, 1)
        self.call("post", f"charges/{manual['charge']}/void", dict(reason="Duplicate"), 200, 4)
        self.assertEqual(AccountEntry.objects.count(), 7)
        AccountEntry.objects.all().delete()
        import_module("ops.migrations.0110_account_history").backfill(
            apps, SimpleNamespace(connection=connection)
        )
        self.assertEqual(AccountEntry.objects.count(), 7)
        old = AccountEntry.objects.get(charge_id=manual["charge"], event="invoice")
        self.assertTrue(old.inferred)
        invoice = AccountEntry.objects.get(charge_id=b["lines"][0]["charge"], event="invoice")
        self.assertFalse(invoice.inferred)
        self.assertEqual(str(invoice.effective_on), self.date(-14))
        self.assertEqual(sum(e.delta for e in AccountEntry.objects.all()), invoice.delta)

    def test_preview_orders_by_due_date_and_checks_exact_amount_before_posting(self):
        a = self.approved()
        b = self.approved([self.charge(1)], due_on=self.date(2))
        c = self.approved([self.charge(currency="EUR")])

        def pick(*rows):
            return {
                "bills": [dict(id=x["id"], version=x["version"]) for x in rows],
                "amount": "190",
            }

        for invalid in (pick(a, a), pick(a, c), dict(pick(a, b), amount="500")):
            self.call("post", "remittances/suggest", invalid, 400)
        group = pick(a, b)
        data = self.call("post", "remittances/suggest", group)
        self.assertEqual(data["remaining"], "141.56")
        self.assertEqual([r["amount"] for r in data["items"]], ["165.78", "24.22"])
        self.assertEqual(data["items"][0]["bill"], b["number"])
        payload = dict(group, items=data["items"], paid_on=self.date(), reference="B-108")
        self.call("post", "remittances", dict(payload, items=list(reversed(data["items"]))), 409)
        self.assertFalse(Payment.objects.exists())
        self.create("remittances", payload)
        self.call("post", "remittances/suggest", group, 409)
        self.assertEqual(self.bill(b)["balance"], "0.00")
        self.assertEqual(self.bill(a)["balance"], "141.56")
