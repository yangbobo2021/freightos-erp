# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise invoicing runs with actual draft, approval, settlement and period controls."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ops.billing.models import AccountEntry, BillLine, FreightBill, ReceivableRun
from ops.directory.models import DirectorySite
from ops.directory.references import party
from ops.models import Audit, Charge, Customer, Shipment

from .test_journal import JournalCase


class ReceivableRuns(JournalCase):
    def page(self, **opts):
        return self.call("get", "bill-runs/candidates", opts)

    def form(self, scope=None, submit=False, tax=None, skip=None):
        data = scope or self.page()
        return dict(
            scope=data["scope"],
            token=data["token"],
            submit=submit,
            items=[
                dict(id=row["id"], tax=(tax or {}).get(row["id"], "0"))
                for group in data["documents"]
                for row in group["rows"]
                if row["id"] not in (skip or [])
            ],
        )

    def preview(self, data, status=200):
        return self.call("post", "bill-runs/preview", data, status)

    def plan(self, *args, **kwargs):
        v = self.form(*args, **kwargs)
        return dict(
            v, digest=self.preview(v)["digest"], evidence="Shipment review signed 92", checked=True
        )

    def confirm(self, data, status=201, request_id=None):
        return self.call(
            "post", "bill-runs", data, status, HTTP_IDEMPOTENCY_KEY=request_id or str(uuid4())
        )

    def info(self, id, status=200):
        return self.call("get", f"bill-runs/{id}", status=status)

    def test_grouped_receivables_resume_after_approval_in_original_currency(self):
        a = self.charge()
        b = self.charge(1, item="Ferry", amount="100")
        self.charge(currency="JPY", item="Station", amount="30")
        c = self.charge(currency="KWD", amount="3.155", item="Weighing")
        self.charge(direction="AP")
        later = self.charge(1, amount="17.44", item="Loading")
        page = self.page()
        self.assertEqual((page["count"], len(page["documents"])), (5, 3))
        self.assertEqual(len(self.page(grouping="job")["documents"]), 4)
        self.assertEqual(self.page(mode="air")["count"], 0)
        self.assertEqual(self.page(direction="export", party="Aster", currency="usd")["count"], 3)
        form = self.form(
            page, True, tax={a["charge"]: "15.78", c["charge"]: "0.155"}, skip=[later["charge"]]
        )
        proposal = self.preview(form)
        self.assertFalse(FreightBill.objects.exists())
        self.assertEqual(proposal["jobs"], 2)
        self.assertEqual(proposal["remaining"], 1)
        self.assertEqual(
            proposal["totals"],
            [
                dict(currency="JPY", amount="30", tax="0", net="30"),
                dict(currency="KWD", amount="3.155", tax="0.155", net="3.000"),
                dict(currency="USD", amount="265.78", tax="15.78", net="250.00"),
            ],
        )
        body = dict(form, digest=proposal["digest"], evidence="Estimate reconciliation")
        self.confirm(body, 400)
        body["checked"] = True
        key = str(uuid4())
        record = self.confirm(body, request_id=key)
        self.assertEqual(self.confirm(body, request_id=key), record)
        self.assertEqual(self.page()["count"], 1)
        self.assertEqual(ReceivableRun.objects.count(), 1)
        self.assertEqual(BillLine.objects.count(), 4)
        self.assertFalse(AccountEntry.objects.exists())
        self.assertTrue(all(c.state == "estimated" for c in Charge.objects.all()))
        statement = FreightBill.objects.get(currency="USD")
        detail = self.call("get", f"bills/{statement.pk}")
        self.assertEqual(detail["run"], dict(id=record["id"], number=record["number"]))
        self.assertEqual(detail["due_on"], str(self.today + timedelta(days=30)))
        self.act(detail, "approve", 403)
        self.use(self.peer, self.workspace)
        self.act(detail, "approve")
        self.call(
            "post",
            f"charges/{b['charge']}/pay",
            dict(reference="IN-128", amount="35.78", paid_on=str(self.today)),
            version=2,
        )
        report = self.info(record["id"])
        usd = next(d for d in report["documents"] if d["currency"] == "USD")
        self.assertEqual(usd["amount"], "265.78")
        self.assertEqual(usd["latest"]["balance"], "230.00")
        self.assertEqual(self.call("get", "aging")["totals"]["USD"]["balance"], "230.00")
        self.assertEqual(self.call("get", "bill-runs", dict(q=detail["number"]))["count"], 1)
        self.assertEqual(Audit.objects.filter(action="bill_run").count(), 3)
        self.assertEqual(FreightBill.objects.filter(state="review").count(), 2)

    def test_return_revise_and_cancel_preserve_first_run_and_old_lines(self):
        fee = self.charge()
        self.charge(currency="JPY", amount="120")
        record = self.confirm(self.plan(submit=True))
        bills = self.info(record["id"])["documents"]
        usd = next(d for d in bills if d["currency"] == "USD")
        jpy = next(d for d in bills if d["currency"] == "JPY")
        a = self.call("get", f"bills/{usd['id']}")
        b = self.call("get", f"bills/{jpy['id']}")
        self.use(self.peer, self.workspace)
        back = self.act(a, "reject", reason="Missing supplement")
        self.use(self.owner, self.workspace)
        updated = self.act(
            back, "edit", **self.draft(dict(fee, amount="210", reason="Adjusted annex"))
        )
        self.act(b, "cancel", reason="Customer asked for a separate account")
        report = self.info(record["id"])
        newer = next(d for d in report["documents"] if d["id"] == usd["id"])
        self.assertEqual(newer["amount"], "165.78")
        self.assertEqual(newer["latest"]["amount"], "210.00")
        self.assertEqual(newer["latest"]["edition"], 2)
        self.assertEqual(updated["run"]["id"], record["id"])
        self.assertEqual(self.page()["count"], 1)

    def test_booking_change_and_reused_reference_cancel_every_write(self):
        self.charge(currency="JPY", amount=450)
        self.charge(currency="USD")
        order = self.plan(submit=True)
        Shipment.objects.filter(pk=self.jobs[0]["id"]).update(reference="New transport booking")
        self.confirm(order, 409)
        order = self.plan(submit=True)
        # Reserve the reference of the last planned statement in a prior individual posting.
        self.workspace.refresh_from_db()
        number = f"BI{self.today:%y}{self.workspace.sequence + 3:05d}"
        Charge.objects.create(
            workspace=self.workspace,
            shipment_id=self.jobs[1]["id"],
            number="C10",
            direction="AR",
            state="invoiced",
            amount="490",
            currency="USD",
            party=self.party,
            item="Prior",
            invoice=number,
        )
        self.confirm(order, 409)
        self.assertFalse(ReceivableRun.objects.exists())
        self.assertFalse(FreightBill.objects.exists())
        self.assertFalse(BillLine.objects.exists())
        self.assertFalse(Audit.objects.filter(action="bill_run").exists())

    def test_currency_tax_duplicate_and_excluded_lines(self):
        c = self.charge(currency="JPY", amount="153")
        hidden = self.charge(direction="AP")
        for amount in ["0.10", "154", "-15", "NaN"]:
            self.preview(self.form(tax={c["charge"]: amount}), 400)
        form = self.form()
        self.preview(dict(form, items=form["items"] * 2), 400)
        self.preview(dict(form, items=[dict(id=hidden["charge"])]), 409)
        order = self.plan()
        self.call("post", "bill-runs", order, 400)
        self.confirm(dict(order, submit=True), 409)
        self.confirm(dict(order, items=[dict(id=c["charge"], tax="16")]), 409)
        self.create("bills", self.draft(c))
        self.confirm(order, 409)
        self.assertFalse(ReceivableRun.objects.exists())

    def test_company_day_and_milestone_are_separate_from_issue_date(self):
        a, b = self.charge(), self.charge(1)
        d = self.today - timedelta(days=1)
        Charge.objects.filter(pk=a["charge"]).update(
            created_at=datetime(d.year, d.month, d.day, 15, 59, tzinfo=UTC)
        )
        Charge.objects.filter(pk=b["charge"]).update(
            created_at=datetime(d.year, d.month, d.day, 16, 0, tzinfo=UTC)
        )
        one = Shipment.objects.filter(pk=self.jobs[0]["id"])
        two = Shipment.objects.filter(pk=self.jobs[1]["id"])
        one.update(stage="delivered")
        two.update(stage="departed")
        prior = self.page(cutoff=str(d))
        self.assertEqual(prior["count"], 1)
        self.assertEqual(prior["documents"][0]["rows"][0]["created_on"], str(d))
        self.assertEqual(self.page(milestone="departed")["count"], 2)
        self.assertEqual(self.page(milestone="arrived")["count"], 1)
        self.assertEqual(self.page(milestone="delivered")["count"], 1)
        self.call("get", "bill-runs/candidates", dict(cutoff=str(self.today), issue_on=str(d)), 400)
        self.call(
            "get", "bill-runs/candidates", dict(issue_on=str(self.today + timedelta(days=1))), 400
        )
        self.call("get", "bill-runs/candidates", dict(currency="XXX"), 400)
        one.update(stage="closed")
        two.update(stage="cancelled")
        self.assertEqual(self.page()["count"], 0)

    def test_separate_receipt_sites_and_changed_customer_details(self):
        self.charge()
        c = self.charge(1)
        self.charge(item="Handling", party="Unknown")
        x = self.create("customers", dict(name="Other"))
        self.charge(item="Handling", party=x["name"])
        company = Customer.objects.get(pk=self.customer["id"])
        site = DirectorySite.objects.create(
            workspace=self.workspace,
            party=company,
            number="S77",
            uses=["invoice"],
            label="Dock",
            country="CN",
            time_zone="Asia/Shanghai",
            city="Ningbo",
            address="77 Warehouse Rd",
        )
        Charge.objects.filter(pk=c["charge"]).update(directory=dict(party=party(company, site)))
        group = self.page()
        self.assertEqual(len(group["documents"]), 2)
        self.assertEqual({r["reason"] for r in group["blocked"]}, {"unlisted", "unlinked"})
        p = next(x for x in group["documents"] if x["site"])
        self.assertEqual(p["address"], "77 Warehouse Rd Ningbo CN")
        self.assertEqual(p["site_label"], "Dock")
        order = self.plan(group)
        Customer.objects.filter(pk=company.pk).update(terms_days=company.terms_days + 1)
        self.confirm(order, 409)
        self.assertIn("terms", {r["reason"] for r in self.page()["blocked"]})
        Customer.objects.filter(pk=company.pk).update(terms_days=company.terms_days)
        DirectorySite.objects.filter(pk=site.pk).update(active=False)
        self.assertIn("site", {r["reason"] for r in self.page()["blocked"]})
        DirectorySite.objects.filter(pk=site.pk).update(active=True, uses=["pickup"])
        self.assertIn("purpose", {r["reason"] for r in self.page()["blocked"]})
        DirectorySite.objects.filter(pk=site.pk).update(uses=["invoice"])
        Customer.objects.filter(pk=x["id"]).update(active=False)
        ready = self.page()
        self.assertIn("inactive", {r["reason"] for r in ready["blocked"]})
        run = self.confirm(self.plan(ready, submit=True))
        self.assertEqual(run["lines"], 2)
        self.assertEqual(run["bills"], 2)
        self.assertEqual(
            set(FreightBill.objects.values_list("address", flat=True)),
            {"", "77 Warehouse Rd Ningbo CN"},
        )

    def test_page_boundaries_reservations_and_all_503_minor_units(self):
        Charge.objects.bulk_create(
            [
                Charge(
                    workspace=self.workspace,
                    number=f"C{k:05}",
                    direction="AR",
                    party=self.party,
                    amount="0.01",
                    item="Freight",
                    currency="USD",
                    shipment_id=self.jobs[k % 2]["id"],
                )
                for k in range(503)
            ]
        )
        left = self.page()
        right = self.page(page=2)
        self.assertEqual(
            (left["count"], left["pages"], left["lines"], right["lines"]), (503, 2, 500, 3)
        )
        self.assertEqual(left["totals"], [dict(currency="USD", amount="5.00")])
        self.assertEqual(right["totals"], [dict(currency="USD", amount="0.03")])
        self.assertEqual([len(doc["rows"]) for doc in left["documents"]], [100] * 5)

        def line_ids(page):
            return {r["id"] for doc in page["documents"] for r in doc["rows"]}

        self.assertEqual(len(line_ids(left) | line_ids(right)), 503)
        stale = self.plan(right)
        a = self.confirm(self.plan(left))
        self.assertEqual(self.info(a["id"])["lines"], 500)
        self.confirm(stale, 409)
        self.assertEqual(line_ids(self.page()), line_ids(right))
        b = self.confirm(self.plan())
        self.assertEqual(b["lines"], 3)
        self.assertEqual(self.page()["count"], 0)
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 503)
        self.assertEqual(BillLine.objects.values("charge").distinct().count(), 503)

    def test_commercial_history_is_read_only_and_another_workspace_has_no_access(self):
        self.charge()
        order = self.plan()
        self.use(self.peer, self.workspace)
        self.confirm(order, 409)
        self.use(self.owner, self.workspace)
        receipt = self.confirm(order)
        for role in ["ops", "sales", "auditor"]:
            self.use(self.member(role), self.workspace)
            self.call("get", "bill-runs/candidates", status=403)
            self.preview(order, 403)
            self.confirm(order, 403)
            self.info(receipt["id"], 403 if role == "ops" else 200)
            self.call("get", "bill-runs", status=403 if role == "ops" else 200)
        self.use(self.owner, self.remote)
        self.info(receipt["id"], 404)
        self.assertEqual(self.call("get", "bill-runs")["count"], 0)
        self.assertEqual(self.page()["count"], 0)
        self.confirm(order, 409)

    def test_closed_ledger_blocks_a_prepared_run_without_reserving_anything(self):
        self.charge()
        order = self.plan()
        self.freeze()
        self.confirm(order, 400)
        self.call("get", "bill-runs/candidates", status=400)
        self.preview(order, 400)
        self.assertFalse(BillLine.objects.exists())
        self.assertFalse(ReceivableRun.objects.exists())

    def test_terms_and_identity_are_rechecked_before_individual_review(self):
        self.charge()
        self.confirm(self.plan(submit=True))
        bill = FreightBill.objects.get()
        current = self.call("get", f"bills/{bill.pk}")
        self.use(self.peer, self.workspace)
        customer = Customer.objects.filter(pk=self.customer["id"])
        customer.update(terms_days=19)
        self.act(current, "approve", 409)
        customer.update(terms_days=30, registration="P12")
        self.act(current, "approve", 409)
        customer.update(registration="", address="Unit F")
        self.act(current, "approve", 409)
        self.assertFalse(AccountEntry.objects.exists())
        self.act(current, "reject", reason="Changed address")
        self.assertEqual(FreightBill.objects.get().state, "returned")
