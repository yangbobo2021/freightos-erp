# SPDX-FileCopyrightText: 2026 yangbobo2021
from io import BytesIO

from openpyxl import load_workbook

from ops.models import Shipment

from .test_clientbills import BillingClient


class ClientPeriods(BillingClient):
    def freeze(self):
        fields = dict(
            from_on=self.date(-12),
            as_of=self.date(),
            party=self.party,
            direction="AR",
            currency="USD",
        )
        r = self.call("get", "statements/period", fields)
        return self.create("statements", dict(fields, digest=r["digest"]))

    def station(self, st):
        return self.call("get", f"statements/{st['id']}/portal")

    def send(self, st, code=200, **kw):
        review = self.station(st)
        fields = dict(
            action="publish",
            contact=self.access["id"],
            contact_version=self.access["version"],
            digest=review["digest"],
        )
        d = self.call(
            "post", f"statements/{st['id']}/portal", dict(fields, **kw), code, review["version"]
        )
        if code == 200:
            return "statements/" + str(d["id"])

    def test_client_sheet_ties_frozen_balance_and_links_only_named_bills(self):
        b = self.approved(issue_on=self.date(-14), due_on=self.date(-9))
        other = self.approved([self.charge(1)])
        self.create("remittances", self.bank(b["lines"], ref="private-wire"))
        st = self.freeze()
        path = self.send(st)
        self.assertEqual(self.retrieve("statements?date=" + self.date(-15))["count"], 0)
        self.assertEqual(self.retrieve("statements?currency=USD&view=pending")["count"], 1)
        self.assertFalse(self.retrieve(path)["links"])
        named = self.deliver(other)
        d = self.retrieve(path)
        self.assertEqual(d["links"], {other["reference"]: int(named.split("/")[1])})
        s = d["report"]["summary"]
        self.assertEqual(
            (s["opening"], s["closing"], s["bank"], s["late30"]),
            ("165.78", "301.56", "30.00", "135.78"),
        )
        self.assertEqual(len(d["report"]["open"]), 2)
        self.assertNotIn("private-wire", str(d))
        self.assertNotIn("remittance", str(d))
        f = self.retrieve(path + "/sheet?lang=en")
        book = load_workbook(BytesIO(f), data_only=False)
        self.assertEqual(book.sheetnames, ["Summary", "Transactions", "Open items"])
        text = str(list(book["Transactions"].values))
        self.assertNotIn("private-wire", text)
        self.assertNotIn("Transfer ID", text)
        self.assertIn("301.56", text)
        self.enter(self.customer, permissions=["billing"], username="other@accounts.example")
        self.retrieve(path, 404)
        self.retrieve(path + "/sheet", 404)

    def test_replacement_after_backdated_allocation_keeps_old_period(self):
        b = self.approved()
        st = self.freeze()
        original = self.send(st)
        d = self.retrieve(original)
        self.create("remittances", self.bank(b["lines"]))
        self.assertFalse(self.station(st)["original"])
        self.send(st, 409)
        newer = self.freeze()
        new_path = self.send(newer)
        self.assertEqual(self.retrieve(new_path)["closing"], "135.78")
        stale = self.retrieve(original)
        self.assertEqual(stale["report"], d["report"])
        self.assertTrue(stale["replaced"])
        self.assertEqual(self.retrieve("statements?view=old")["count"], 1)
        self.post(original, dict(action="agreed", digest=d["digest"]), 409, version=d["version"])
        self.post(
            original, dict(action="agreed", digest=d["digest"]), 400, version=stale["version"]
        )

    def test_client_difference_answer_and_confirmation_do_not_settle_the_bill(self):
        b = self.approved()
        st = self.freeze()
        path = self.send(st)
        d = self.retrieve(path)
        self.post(
            path,
            dict(action="issue", note="Check the amount", digest="changed"),
            409,
            version=d["version"],
        )
        self.post(
            path,
            dict(action="issue", note="Check the amount", digest=d["digest"]),
            200,
            version=d["version"],
        )
        staff = self.call("get", f"statements/{st['id']}")
        self.assertEqual(self.bill(b)["state"], "issued")
        thread = staff["threads"][0]
        self.assertEqual(thread["messages"][0]["note"], "Check the amount")
        self.assertIn("statement_issue", str(self.call("get", "decisions", dict(group="money"))))
        self.send(
            st,
            action="answer",
            delivery=d["id"],
            delivery_version=thread["version"],
            evidence="staff analysis",
            note="Two stops",
        )
        d = self.retrieve(path)
        self.assertEqual(d["messages"][-1]["note"], "Two stops")
        self.assertNotIn("staff analysis", str(d))
        self.post(path, dict(action="agreed", digest=d["digest"]), 200, version=d["version"])
        self.assertEqual(self.retrieve(path)["status"], "agreed")
        self.assertEqual(self.bill(b)["balance"], "165.78")
        self.send(
            st,
            action="hide",
            delivery=d["id"],
            delivery_version=d["version"] + 1,
            reason="Reassigned",
        )
        self.retrieve(path, 404)

    def test_opening_advance_must_belong_to_same_company(self):
        self.approved()
        create = self.create(
            "funds",
            dict(
                amount="87.22",
                planned_on=self.date(-18),
                evidence="Bank",
                reason="Deposit",
                kind="advance",
                shipment=self.jobs[1]["id"],
                party=self.party,
                currency="USD",
                direction="AR",
            ),
        )
        u = f"funds/{create['id']}/"
        self.use(self.peer, self.workspace)
        accepted = self.call(
            "post", u + "decide", dict(approve=True, opinion="Checked"), version=create["version"]
        )
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            u + "record",
            dict(amount="87.22", reference="Bank-ref", paid_on=self.date(-18), evidence="Bank"),
            version=accepted["version"],
        )
        st = self.freeze()
        self.assertEqual(self.station(st)["original"]["summary"]["advance_opening"], "87.22")
        other = self.create("customers", dict(name="Old organisation"))
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(customer_id=other["id"])
        self.assertFalse(self.station(st)["contacts"])
        self.send(st, 400)
