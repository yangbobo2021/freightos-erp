# SPDX-FileCopyrightText: 2026 yangbobo2021
from io import BytesIO

from openpyxl import load_workbook

from ops.billing.models import AccountEntry, StatementEdition
from ops.models import Audit

from .test_funds import FundsCase


class PeriodTests(FundsCase):
    def report(self, start=-35, end=0, **kw):
        return self.call(
            "get",
            "statements/period",
            dict(
                {
                    "from_on": self.date(start),
                    "as_of": self.date(end),
                    "direction": "AR",
                    "currency": "USD",
                    "party": self.party,
                },
                **kw,
            ),
        )

    def external(self, issued=-80, due=-45, **kw):
        line = self.charge(**kw)
        path = "charges/" + str(line["charge"])
        self.call(
            "post",
            path + "/invoice",
            dict(
                invoice=f"R-{line['charge']}",
                issue_on=self.date(issued) if issued is not None else None,
                due_on=self.date(due),
            ),
            version=1,
        )
        return path

    def sheet(self, path, **filters):
        reply = self.client.get("/api/" + path + "/", filters)
        self.assertEqual(reply.status_code, 200)
        return load_workbook(BytesIO(b"".join(reply.streaming_content)), data_only=False)

    def test_late_reversal_and_void_do_not_change_older_aging(self):
        path = self.external()
        payment = self.call(
            "post",
            path + "/pay",
            dict(paid_on=self.date(-7), amount="120.25", reference="BANK-1"),
            version=2,
        )
        self.call(
            "post",
            path + "/reverse",
            dict(payment=payment["payments"][0]["id"], reason="Wrong bank"),
            version=3,
        )
        self.call("post", path + "/void", dict(reason="Original bill deleted by issuer"), version=4)
        past = self.report(end=-2)
        row = past["summary"]
        self.assertEqual(
            (row["opening"], row["closing"], row["late60"]), ("165.78", "45.53", "45.53")
        )
        self.assertEqual(past["history"][0]["event"], "payment")
        self.assertEqual(past["history"][0]["balance"], "45.53")
        self.assertEqual(past["open"][0]["days"], 43)
        today = self.report()
        self.assertEqual(today["open"], [])
        self.assertEqual(today["summary"]["cash"], "0.00")
        self.assertEqual(today["summary"]["credits"], "165.78")
        self.assertEqual([x["event"] for x in today["history"]], ["payment", "reversal", "void"])
        self.assertEqual(self.report(start=0)["summary"]["opening"], "45.53")
        self.assertEqual(self.report(start=0)["summary"]["cash"], "-120.25")

    def test_all_age_cutoffs_per_currency_even_when_paginated(self):
        for day in (0, 1, 30, 31, 60, 61, 90, 91):
            self.external(issued=-120, due=-day, amount="2")
        self.external(currency="JPY", amount="318")
        self.external(currency="KWD", amount="17.877", party="Second")
        results = self.call("get", "statements/period", dict(limit=1))
        self.assertEqual(results["count"], 3)
        self.assertEqual(len(results["results"]), 1)
        usd = results["totals"]["USD"]
        self.assertEqual(
            [usd[k] for k in ("current", "late30", "late60", "late90", "older")],
            ["2.00", "4.00", "4.00", "4.00", "2.00"],
        )
        self.assertEqual(usd["overdue"], "14.00")
        self.assertEqual(results["totals"]["KWD"]["closing"], "17.877")
        self.assertEqual(results["totals"]["JPY"]["closing"], "318")
        self.assertEqual(self.call("get", "statements/period", dict(q="Aster"))["count"], 2)
        self.assertEqual(self.call("get", "statements/period", dict(direction="AP"))["count"], 0)

    def test_same_deposit_only_contributes_to_cash_at_receipt_and_refund(self):
        funds = self.record(self.approve(self.advance()), day=self.date(-50))
        line = self.invoice()
        paid = self.offset(funds, dict(line, amount="80"), n=-2)
        ret = self.post(paid, "refund", 201, **self.data("50"))
        self.record(self.approve(ret), reference="REV", day=self.date(-1))
        row = self.report(end=-1, direction="AP")
        r = row["summary"]
        self.assertEqual(
            (r["advance_opening"], r["offset"], r["refunds"], r["available"]),
            ("150.00", "80.00", "50.00", "20.00"),
        )
        self.assertEqual(r["closing"], "85.78")
        self.assertEqual(r["cash"], "-50.00")
        self.assertEqual([v["available"] for v in row["history"]], ["150.00", "70.00", "20.00"])
        remit = self.remittance(paid, 1)
        self.call(
            "post", f"remittances/{remit['id']}/reverse", dict(reason="Allocation error"), version=1
        )
        revised = self.report(start=-60, direction="AP")["summary"]
        self.assertEqual(
            (revised["closing"], revised["cash"], revised["available"]),
            ("165.78", "100.00", "100.00"),
        )
        self.assertEqual(revised["restored"], "80.00")
        self.assertEqual(self.call("get", "statements/period", dict(direction="AR"))["count"], 0)

    def test_frozen_revision_stale_snapshot_and_roles(self):
        fee = self.external()
        old = self.report()
        data = {**old["period"], "digest": old["digest"]}
        fixed = self.create("statements", data)
        self.assertEqual(self.call("post", "statements", data)["id"], fixed["id"])
        self.assertEqual(fixed["report"], old)
        self.call(
            "post",
            fee + "/pay",
            dict(paid_on=self.date(-1), reference="TRANSFER", amount="5.00"),
            version=2,
        )
        self.call("post", "statements", data, 409)
        live = self.report()
        self.assertNotEqual(old["digest"], live["digest"])
        newer = self.create("statements", dict(data, digest=live["digest"]))
        self.assertNotEqual(fixed["number"], newer["number"])
        self.assertEqual(
            self.call("get", "statements")["results"][1]["summary"]["closing"], "165.78"
        )
        self.assertEqual(self.call("get", f"statements/{fixed['id']}")["report"], old)
        self.assertEqual(StatementEdition.objects.count(), 2)
        self.use(self.member("auditor"), self.workspace)
        self.call("post", "statements", data, 403)
        self.use(self.member("ops"), self.workspace)
        self.call("get", "statements/period", status=403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "statements/period")["count"], 0)
        self.call("get", f"statements/{fixed['id']}/sheet", status=404)

    def test_inferred_day_can_only_move_backward_with_real_evidence(self):
        path = self.external(issued=None, due=5)
        self.call(
            "post",
            path + "/pay",
            dict(paid_on=self.date(-7), amount="25", reference="EARLY"),
            version=2,
        )
        row = self.report(end=-3)
        self.assertTrue(row["summary"]["inferred"])
        self.assertEqual(row["summary"]["closing"], "140.78")
        self.assertEqual(row["open"][0]["issued"], self.date(-7))
        self.assertEqual(AccountEntry.objects.get(event="invoice").version, 2)
        self.assertEqual(Audit.objects.get(action="earlier_proof").changes["previous"], self.date())
        second = self.external(issued=-5, due=5)
        self.call(
            "post",
            second + "/pay",
            dict(paid_on=self.date(-7), amount="25", reference="BEFORE"),
            400,
            2,
        )

    def test_workbook_exact_totals_references_and_no_formula_cells(self):
        self.external(
            issued=-3,
            due=-1,
            party="=SAMPLE",
            amount="106.721",
            currency="KWD",
            item="=Not a formula",
        )
        r = self.report(party="=SAMPLE", currency="KWD")
        edition = self.create("statements", dict(**r["period"], digest=r["digest"]))
        book = self.sheet(f"statements/{edition['id']}/sheet", lang="en")
        self.assertEqual(book.sheetnames, ["Summary", "Transactions", "Open items"])
        self.assertEqual(book["Summary"]["A3"].value, "=SAMPLE")
        self.assertEqual(book["Summary"]["A3"].data_type, "s")
        self.assertEqual(book["Open items"]["C3"].data_type, "s")
        self.assertEqual(book["Open items"]["J3"].value, 106.721)
        self.assertIn("0.000", book["Open items"]["J3"].number_format)
        book.close()
        self.external(party="Other")
        all_rows = self.sheet("statements/period", export=1, limit=1)
        self.assertEqual(all_rows["往来明细"].max_row, 4)
        all_rows.close()

    def test_credit_reduces_posted_tax_without_changing_previous_period(self):
        line = self.charge()
        draft = self.create(
            "bills", self.draft(dict(line, tax="19.03"), issue_on=self.date(-8), submit=True)
        )
        self.use(self.peer, self.workspace)
        posted = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        adjusting = self.act(
            posted,
            "credit",
            issued_on=self.date(-1),
            reason="Damaged",
            reference="C1",
            evidence="Claim",
            kind="reduce",
            items=[dict(charge=line["charge"], amount="12.4", tax="1.2")],
        )
        self.use(self.peer, self.workspace)
        self.act(adjusting, "decide", decision="approve", reason="Checked")
        self.assertEqual(self.report(end=-2)["summary"]["tax"], "19.03")
        row = self.report()["summary"]
        self.assertEqual(row["tax"], "17.83")
        self.assertEqual(row["closing"], "153.38")
        for args in (
            dict(as_of=self.date(1)),
            dict(from_on=self.date(), as_of=self.date(-1)),
            dict(party=self.party),
            dict(currency="ZZZ"),
        ):
            self.call("get", "statements/period", args, 400)
