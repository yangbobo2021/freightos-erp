# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Audit, Payment, Shipment
from ops.portal.models import BillDelivery

from . import test_settlement as settlement
from .portal import ClientTools
from .test_billing import BillCase


class BillingClient(ClientTools, BillCase):
    date = settlement.Settlement.date
    approved = settlement.Settlement.approved
    bill = settlement.Settlement.bill
    bank = settlement.Settlement.bank
    credit = settlement.Settlement.credit
    decision = settlement.Settlement.decision

    def setUp(self):
        super().setUp()
        self.enter(self.customer, permissions=["billing"])

    def preview(self, b, code=200):
        return self.call("get", f"bills/{b['id']}/portal", {}, code)

    def deliver(self, b, code=200, **overrides):
        payload = dict(
            action="publish",
            contact=self.access["id"],
            contact_version=self.access["version"],
            digest=self.preview(b)["digest"],
            response_days=3,
        )
        result = self.act(b, "portal", code, **dict(payload, **overrides))
        if code == 200:
            return f"bills/{result['id']}"

    def respond(self, d, action="delivered", code=200, key=None, **kw):
        return self.post(
            f"bills/{d['id']}",
            dict(dict(action=action, token=d["token"]), **kw),
            code,
            version=d["version"],
            key=key,
        )


class CustomerBills(BillingClient):
    def test_named_recipient_two_jobs_remains_private_and_can_be_hidden(self):
        bill = self.approved(
            [
                dict(self.charge(), note="Pickup for PO-01"),
                dict(
                    self.charge(1),
                    amount="172.00",
                    tax="2.33",
                    reason="staff-only",
                    note="Waiting time",
                ),
            ],
            evidence="office only",
            memo="Thank you",
        )
        self.assertEqual(self.retrieve("bills")["count"], 0)
        self.deliver(bill, 409, digest="bad")
        self.deliver(bill, 409, contact_version=999)
        path = self.deliver(bill)
        self.deliver(self.bill(bill), 409)
        self.assertEqual(self.retrieve("bills?view=unread&currency=USD")["count"], 1)
        self.assertEqual(self.retrieve("bills?view=paid")["count"], 0)
        self.assertEqual(self.retrieve("bills?currency=EUR")["count"], 0)
        self.assertFalse(self.bill(bill)["contacts"])
        d = self.retrieve(path)
        self.assertEqual((d["jobs"], d["amount"], d["balance"]), (2, "337.78", "337.78"))
        self.assertEqual(d["original"]["lines"][1]["note"], "Waiting time")

        def check_lines(original):
            self.assertEqual(original["memo"], "Thank you")
            self.assertEqual(
                [r["note"] for r in original["lines"]], ["Pickup for PO-01", "Waiting time"]
            )
            self.assertEqual(
                (original["number"], original["currency"], original["net"], original["tax"]),
                (bill["number"], "USD", "335.45", "2.33"),
            )
            self.assertEqual(
                [
                    (
                        row["shipment"]["number"],
                        row["shipment"]["reference"],
                        row["amount"],
                        row["tax"],
                        row["net"],
                    )
                    for row in original["lines"]
                ],
                [
                    (self.jobs[0]["number"], "PO-01", "165.78", "0.00", "165.78"),
                    (self.jobs[1]["number"], "PO-02", "172.00", "2.33", "169.67"),
                ],
            )

        check_lines(d["original"])
        for word in [
            "staff-only",
            "office only",
            "estimate",
            "master",
            "evidence",
            "reviewer",
            "variance",
        ]:
            self.assertNotIn(word, str(d))
        visitor, g = self.visitor, self.access
        self.enter(self.customer, permissions=["billing"], username="other@client.example")
        self.retrieve(path, 404)
        for event in ("delivered", "disputed"):
            self.respond(d, event, 404, note="Another recipient")
        self.assertIsNone(BillDelivery.objects.get(pk=d["id"]).received_at)
        self.assertEqual(self.bill(bill)["contacts"], [])
        self.visitor, self.access = visitor, g
        self.assertEqual(self.retrieve(path), d)
        k = str(uuid4())
        for _ in range(2):
            self.respond(d, key=k, note="Received")
        self.assertEqual(self.retrieve("bills?view=unread")["count"], 0)
        self.assertEqual(len(self.bill(bill)["contacts"]), 1)
        accepted = self.retrieve(path)["original"]
        check_lines(accepted)
        self.assertEqual(accepted, d["original"])
        self.assertTrue(
            Audit.objects.filter(
                resource="freightbill", action="delivered", user=self.grant_model.user
            ).exists()
        )
        latest = self.retrieve(path)
        self.respond(latest, code=400)
        self.act(
            self.bill(bill),
            "portal",
            action="hide",
            delivery=d["id"],
            delivery_version=self.preview(bill)["history"][0]["version"],
            reason="Change contact",
        )
        self.retrieve(path, 404)
        self.assertTrue(self.preview(bill)["history"][0]["hidden"])
        self.respond(latest, "disputed", 404, note="After withdrawal")
        retained = self.bill(bill)
        self.assertEqual((retained["state"], retained["balance"]), ("issued", "337.78"))
        self.assertEqual([x["event"] for x in retained["contacts"]], ["delivered"])

    def test_reject_supplier_mixed_customer_drafts_and_outdated_access(self):
        draft = self.create("bills", self.draft(self.charge()))
        self.deliver(draft, 400)
        ap = self.approved([self.charge(direction="AP")], evidence="AP copy", reference="ZZ")
        self.deliver(ap, 400)
        wrong = self.create("customers", dict(name="Alias"))
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(customer_id=wrong["id"])
        mixed = self.approved([self.charge(), self.charge(1)])
        self.assertFalse(self.preview(mixed)["contacts"])
        self.deliver(mixed, 400)
        b = self.approved()
        self.use(self.member("sales"), self.workspace)
        self.preview(b, 403)
        self.use(self.owner, self.workspace)
        path = self.deliver(b)
        self.grant(
            self.access, "change", permissions=["track"], scope="account", until=self.date(20)
        )
        self.retrieve(path, 403)

    def test_dispute_from_customer_blocks_payments_has_due_owner_and_public_answer(self):
        b = self.approved([self.charge(), self.charge(1, amount="40.10")])
        path = self.deliver(b)
        guest, g = self.visitor, self.access
        first_original = self.retrieve(path)["original"]
        self.enter(self.customer, permissions=["billing"], username="accounts@client.example")
        alternate = self.deliver(self.bill(b))
        colleague, contact = self.visitor, self.access
        second_copy = self.retrieve(alternate)
        self.assertNotEqual(path, alternate)
        self.assertEqual(second_copy["original"], first_original)
        self.visitor, self.access = guest, g
        self.respond(self.retrieve(path), "disputed", note="Check proof of delivery")
        held = self.bill(b)
        self.assertEqual(held["state"], "held")
        self.assertEqual(held["contacts"][0]["due_on"], self.date(3))
        pending = self.call("get", "decisions", dict(scope="mine", group="money"))
        (dispute,) = (x for x in pending["results"] if x["kind"] == "bill_dispute")
        self.assertIn(b["number"], str(dispute))
        self.call("post", "remittances", self.bank(held["lines"]), 400)
        second = held["lines"][1]
        self.call(
            "post",
            f"charges/{second['charge']}/pay",
            dict(amount="30", paid_on=self.date(), reference="Second"),
            400,
            second["version"],
        )
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.bill(b)["balance"], "205.88")
        self.assertEqual([r["paid"] for r in self.retrieve(path)["lines"]], ["0.00", "0.00"])
        fields = dict(
            channel="portal",
            occurred_on=self.date(),
            event="resolved",
            party=self.party,
            reason="Team only",
            evidence="Internal memo",
        )
        self.act(held, "contact", 400, **fields)
        self.act(held, "contact", reply="Confirmed delivery", **fields)
        d = self.retrieve(path)
        self.assertEqual(d["contacts"][-1]["note"], "Confirmed delivery")
        self.assertEqual(d["state"], "issued")
        self.assertNotIn("Team only", str(d))
        self.assertNotIn("Internal memo", str(d))
        self.visitor, self.access = colleague, contact
        self.retrieve(path, 404)
        independent = self.retrieve(alternate)
        self.assertEqual(independent["contacts"], [])
        self.assertEqual(independent["original"], d["original"])
        for private in (
            "Check proof of delivery",
            "Confirmed delivery",
            "Team only",
            "Internal memo",
        ):
            self.assertNotIn(private, str(independent))
        self.assertEqual(independent["id"], second_copy["id"])
        self.respond(independent, "disputed", note="Check the second stop")
        latest = self.bill(b)
        self.assertEqual((latest["state"], latest["balance"]), ("held", "205.88"))
        self.act(latest, "contact", reply="Second stop confirmed", **fields)
        resolved = self.retrieve(alternate)
        self.assertEqual(
            (resolved["id"], resolved["state"], resolved["original"]),
            (second_copy["id"], "issued", second_copy["original"]),
        )
        self.assertEqual(
            [(entry["event"], entry["note"]) for entry in resolved["contacts"]],
            [("disputed", "Check the second stop"), ("resolved", "Second stop confirmed")],
        )
        self.retrieve(path, 404)
        for private in (
            "Check proof of delivery",
            "Confirmed delivery",
            "Team only",
            "Internal memo",
        ):
            self.assertNotIn(private, str(resolved))
        self.visitor, self.access = guest, g
        self.retrieve(alternate, 404)
        first_after = self.retrieve(path)
        self.assertEqual(
            (first_after["id"], first_after["original"], first_after["contacts"]),
            (d["id"], first_original, d["contacts"]),
        )
        for private in (
            "Check the second stop",
            "Second stop confirmed",
            "Team only",
            "Internal memo",
        ):
            self.assertNotIn(private, str(first_after))
        self.create("remittances", self.bank([second]))
        cleared = self.retrieve(path)
        self.assertEqual(cleared["balance"], "175.88")
        self.assertEqual(
            [(r["paid"], r["balance"]) for r in cleared["lines"]],
            [("0.00", "165.78"), ("30.00", "10.10")],
        )

    def test_live_cash_credits_reversals_and_concurrent_edits_keep_original(self):
        previous = self.approved([dict(self.charge(1, amount="83.17"), tax="3.17")])
        other = self.deliver(previous)
        b = self.approved([dict(self.charge(), tax="15.78")])
        path = self.deliver(b)
        d = self.retrieve(path)

        def check_original(data, bill, index, amount, tax, net):
            copy = data["original"]
            self.assertEqual(
                (copy["number"], copy["currency"], copy["tax"], copy["net"]),
                (bill["number"], "USD", tax, net),
            )
            (row,) = copy["lines"]
            self.assertEqual(
                (
                    row["shipment"]["number"],
                    row["shipment"]["reference"],
                    row["amount"],
                    row["tax"],
                    row["net"],
                ),
                (self.jobs[index]["number"], f"PO-0{index + 1}", amount, tax, net),
            )

        check_original(d, b, 0, "165.78", "15.78", "150.00")
        prior = self.retrieve(other)
        check_original(prior, previous, 1, "83.17", "3.17", "80.00")
        self.assertEqual(prior["balance"], "83.17")

        def checkpoint(balance):
            current = self.retrieve(path)
            self.assertEqual(
                (current["id"], current["original"], current["balance"]),
                (d["id"], d["original"], balance),
            )
            self.assertEqual(current["lines"][0]["balance"], balance)
            sibling = self.retrieve(other)
            self.assertEqual(sibling, prior)
            self.assertEqual((sibling["balance"], sibling["state"]), ("83.17", "issued"))
            return current

        receipt = self.create("remittances", self.bank(b["lines"], ref="hidden-bank"))
        money = checkpoint("135.78")
        self.respond(d, "disputed", 409, note="Amount changed")
        self.assertEqual(self.retrieve(path), money)
        self.assertEqual(money["events"][0]["delta"], "-30.00")
        self.assertNotIn("hidden-bank", str(money))
        self.respond(money, code=409, token=d["token"])
        self.call("post", f"remittances/{receipt['id']}/reverse", dict(reason="wrong wire"), 200, 1)
        self.assertEqual(checkpoint("165.78")["events"][-1]["delta"], "30.00")
        pending = self.credit(
            self.bill(b),
            "reduce",
            items=[dict(charge=b["lines"][0]["charge"], amount="55.78", tax="5.78")],
        )
        self.assertFalse(checkpoint("165.78")["credits"])
        self.use(self.peer, self.workspace)
        self.decision(pending)
        net = checkpoint("110.00")
        self.assertEqual(net["balance"], "110.00")
        self.assertEqual(net["credits"][0]["items"][0]["tax"], "5.78")
        self.assertEqual(net["original"], d["original"])
        self.assertNotIn("Duplicate stop", str(net))
        check_original(net, b, 0, "165.78", "15.78", "150.00")
        self.assertEqual(net["credits"][0]["items"][0]["amount"], "55.78")
        self.assertEqual(net["lines"][0]["current"], "110.00")
        self.assertEqual(self.retrieve(other), prior)
        BillDelivery.objects.filter(pk=d["id"]).update(original={})
        self.retrieve(path, 409)
        self.assertEqual(self.retrieve(other), prior)

    def test_void_remains_available_without_new_disputes(self):
        b = self.approved()
        path = self.deliver(b)
        pending = self.credit(self.bill(b))
        self.use(self.peer, self.workspace)
        self.decision(pending)
        d = self.retrieve(path)
        self.assertEqual((d["state"], d["balance"], d["credit"]), ("void", "0.00", "165.78"))
        self.assertEqual(self.retrieve("bills?view=void")["count"], 1)
        self.respond(d, "disputed", 400, note="A void invoice")
