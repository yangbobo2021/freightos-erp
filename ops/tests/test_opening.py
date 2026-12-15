# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A cutover uses the audited balance only, never a second sale or backdated cash."""

import csv
import hashlib
import json
from io import BytesIO, StringIO
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from ops.billing.models import AccountEntry
from ops.models import Audit, Charge, Customer, Payment, Role
from ops.opening import balances
from ops.opening.models import OpeningBalance, OpeningBatch

from .portal import ClientTools
from .test_journal import JournalCase, assert_voucher


class OpeningCase(JournalCase):
    path = "opening-balances"
    columns = balances.COLUMNS
    totals = {"AR:USD": "600.00"}

    def line(self, **fields):
        return dict(
            dict(
                external="source-002",
                party_number=self.customer["number"],
                party=self.party,
                direction="AR",
                invoice="INV-802",
                issued_on=self.date(-74),
                due_on=self.date(-42),
                currency="USD",
                original="1000",
                settled="400",
                credits="",
                balance="600",
                item="Freight",
                job_reference="old-773",
            ),
            **fields,
        )

    def table(self, *rows):
        file = StringIO()
        writer = csv.DictWriter(file, fieldnames=self.columns)
        writer.writeheader()
        writer.writerows(rows or [self.line()])
        return file.getvalue().encode("utf-8-sig")

    def upload(
        self, blob=None, *, filename="source.csv", ticket=None, status=None, key=None, **fields
    ):
        data = dict(
            dict(
                system="Old system",
                cutoff=self.date(-8),
                evidence="Reconciliation 70",
                file=SimpleUploadedFile(filename, blob or self.table()),
            ),
            **fields,
        )
        path = f"/api/{self.path}/"
        if ticket is None:
            path += "preview/"
        else:
            data["ticket"] = ticket
            data.setdefault("controls", json.dumps(self.totals))
        response = self.client.post(
            path, data, format="multipart", HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )
        self.assertEqual(
            response.status_code,
            status or (200 if ticket is None else 201),
            getattr(response, "data", ""),
        )
        return response.json()

    def send(self, *rows, controls=None):
        blob = self.table(*rows)
        p = self.upload(blob)
        self.assertFalse(p["invalid"], p["errors"])
        return self.upload(
            blob,
            ticket=p["ticket"],
            controls=json.dumps(controls if controls is not None else self.totals),
        )

    def record_path(self, item):
        return f"{self.path}/{item['id']}"

    def detail(self, item):
        return self.call("get", self.record_path(item))

    def decide(self, item, action="approve", status=200, *, actor=None, change=None, **kwargs):
        self.use(actor or self.peer, self.workspace)
        data = dict(
            action=action,
            digest=(change or item)["digest"],
            comment="Compared to the source register",
        )
        if change:
            data["adjustment"] = change["id"]
        response = self.call(
            "post",
            self.record_path(item) + ("/decide-return" if change else "/decide"),
            dict(data, **kwargs),
            status,
            item["version"],
        )
        self.use(self.owner, self.workspace)
        return response

    def fee(self, item, number="2"):
        row = self.detail(item)["links"][number]
        return dict(charge=row["charge"], version=row["charge_version"])

    def undo(self, item, number="2", status=200, day=0, **kwargs):
        row = self.detail(item)["links"][number]
        form = dict(
            line=row["line"],
            charge_version=row["charge_version"],
            reason="Correct source ledger",
            effective_on=self.date(day),
        )
        return self.call(
            "post",
            self.record_path(item) + "/request-return",
            dict(form, **kwargs),
            status,
            item["version"],
        )

    def period(self, start=-10, end=0, side="AR", code="USD", status=200):
        return self.call(
            "get",
            "statements/period",
            dict(
                from_on=self.date(start),
                as_of=self.date(end),
                direction=side,
                currency=code,
                party=self.party,
            ),
            status,
        )


class CutoverFiles(OpeningCase):
    def test_validate_every_row_then_bind_original_people_dates_and_totals(self):
        rows = self.table(
            self.line(),
            self.line(invoice="Other"),
            self.line(external="Two", invoice=" ＩＮＶ-802 "),
            self.line(party_number="unknown"),
            self.line(party="Bad name"),
            self.line(balance="500"),
            self.line(issued_on=self.date(-4)),
            self.line(currency="JPY", balance="599.99", original="999.99"),
            self.line(currency="Z12"),
            self.line(settled="-400"),
            self.line(balance="0", settled="1000"),
        )
        p = self.upload(rows)
        self.assertEqual([e["row"] for e in p["errors"]], list(range(3, 13)))
        self.assertEqual(p["summary"]["count"], 11)
        self.assertEqual(p["rows"][0]["external"], "source-002")
        self.assertFalse(p["ticket"])
        self.client.credentials(HTTP_X_WORKSPACE=str(self.workspace.pk), HTTP_ACCEPT_LANGUAGE="en")
        self.assertIn("less settlements", self.upload(rows)["errors"][4]["message"])
        self.upload(cutoff=self.date(1), status=400)
        p = self.upload()
        self.upload(ticket=p["ticket"] + "a", status=400)
        self.upload(self.table(self.line(item="new")), ticket=p["ticket"], status=409)
        self.upload(ticket=p["ticket"], cutoff=self.date(-7), status=409)
        self.use(self.peer, self.workspace)
        self.upload(ticket=p["ticket"], status=409)
        self.use(self.owner, self.workspace)
        for controls in [
            "{}",
            '{"AR:USD":"600","AP:USD":"0"}',
            '{"AR:USD":"600","AR:USD":"600"}',
            '[["AR:USD","600"]]',
            '{"AR:USD":"600.01"}',
            '{"AR:USD":600}',
        ]:
            self.upload(ticket=p["ticket"], controls=controls, status=400)
        self.assertFalse(OpeningBatch.objects.exists())
        self.assertFalse(Charge.objects.exists())
        key = str(uuid4())
        item = self.upload(ticket=p["ticket"], key=key)
        self.assertEqual(self.upload(ticket=p["ticket"], key=key), item)
        self.assertTrue(item["can_withdraw"])
        self.assertEqual(item["checksum"], hashlib.sha256(self.table()).hexdigest())
        self.assertEqual(self.detail(item)["controls"], self.totals)
        raw = self.client.get("/api/" + self.record_path(item) + "/source/")
        self.assertEqual(b"".join(raw.streaming_content), self.table())
        self.assertEqual(OpeningBalance.objects.filter(active=True).count(), 1)
        self.assertFalse(AccountEntry.objects.exists())
        self.upload(ticket=p["ticket"], status=409)
        self.decide(item, actor=self.owner, status=403)
        self.decide(item, "withdraw", status=403)
        self.decide(item, digest="f" * 64, status=409)
        self.decide(dict(item, version=2), status=409)
        Customer.objects.filter(pk=self.customer["id"]).update(version=4)
        self.decide(item, status=409)
        rejected = self.decide(item, "reject")
        self.assertEqual(rejected["state"], "rejected")
        self.assertFalse(self.detail(item)["links"]["2"]["active"])
        retry = self.send()
        self.assertEqual(self.decide(retry, "withdraw", actor=self.owner)["state"], "withdrawn")
        self.assertFalse(OpeningBalance.objects.filter(active=True).exists())
        self.assertFalse(AccountEntry.objects.exists())

    def test_roles_xlsx_original_and_no_exposure_to_another_office(self):
        response = self.client.get("/api/opening-balances/template/?lang=en")
        self.assertEqual(response.status_code, 200)
        book = load_workbook(BytesIO(response.content))
        self.assertEqual([c.value for c in book.active[1]], list(self.columns))
        book.active.append(list(self.line().values()))
        buf = BytesIO()
        book.save(buf)
        p = self.upload(buf.getvalue(), filename="source.xlsx")
        self.assertFalse(p["invalid"], p["errors"])
        item = self.upload(buf.getvalue(), filename="source.xlsx", ticket=p["ticket"])
        self.use(self.owner, self.remote)
        self.call("get", self.record_path(item), status=404)
        self.call("get", self.record_path(item) + "/source", status=404)
        self.assertEqual(self.call("get", self.path)["count"], 0)
        auditor = self.member(Role.AUDITOR)
        self.use(auditor, self.workspace)
        self.assertFalse(self.detail(item)["can_decide"])
        self.upload(status=403)
        self.decide(item, status=403, actor=auditor)
        sales = self.member(Role.SALES)
        self.use(sales, self.workspace)
        self.call("get", self.path, status=403)
        self.call("get", self.record_path(item) + "/source", status=403)
        self.upload(status=403)
        self.decide(item)
        fee = self.fee(item)
        self.use(sales, self.workspace)
        source = self.call("get", f"charges/{fee['charge']}")["origin"]
        self.assertFalse(source["link"])
        self.assertFalse(source["number"])
        self.assertNotIn("row", source)

    def test_existing_invoice_and_new_source_key_claims_stop_double_posting(self):
        item = self.send()
        other = self.charge()
        path = f"charges/{other['charge']}/invoice"
        invoice = dict(invoice="INV-802", due_on=self.date())
        self.call("post", path, invoice, 409, other["version"])
        self.assertTrue(
            self.upload(self.table(self.line(invoice="Changed", external="SOURCE-002")))["invalid"]
        )
        self.assertTrue(
            self.upload(self.table(self.line(external="replaced")), system="Another")["invalid"]
        )
        self.decide(item, "reject")
        self.call("post", path, invoice, version=other["version"])
        self.assertTrue(self.upload(self.table(self.line(invoice="ｉｎｖ-802")))["invalid"])
        a = self.send(self.line(invoice="second"))
        OpeningBatch.objects.filter(pk=a["id"]).update(data=b"changed")
        self.decide(a, status=409)
        self.assertFalse(AccountEntry.objects.filter(event="opening").exists())
        self.assertEqual(Charge.objects.count(), 1)


class CarriedForward(OpeningCase):
    def test_opening_batch_and_returns_block_application_and_independent_approval(self):
        initial = self.decide(self.send())

        def check(pending, targets):
            snapshot = self.journal()
            expected = sorted(targets)

            def blockers(data):
                rows = data["blockers"]
                self.assertEqual(rows["count"], len(expected))
                self.assertEqual(
                    sorted(
                        (x["event"], x["opening"], x["number"], x["day"], x["to"])
                        for x in rows["items"]
                    ),
                    expected,
                )

            blockers(snapshot)
            self.assertEqual(self.journal(-9)["blockers"]["count"], 0)
            if pending:
                self.vote(pending, status=409)
                archived = self.copy(pending)
                self.assertEqual(archived["review"]["state"], "pending")
                blockers(archived)
            else:
                self.call("post", "periods", self.application(snapshot["summary"]), 409)
                self.assertIsNone(self.journal()["pending"])
            self.assertFalse(self.journal()["active"])

        def expect(event, batch, number, day):
            return (event, batch["id"], number, self.date(day), "/" + self.record_path(batch))

        for phase in ("application", "vote"):
            pending = self.submit_close() if phase == "vote" else None
            draft = self.send(self.line(external="OLD-" + phase, invoice="BILL-" + phase))
            imported = expect("opening", draft, draft["number"], -8)
            check(pending, [imported])
            fixed = self.undo(initial, day=-2)
            change = self.detail(fixed)["adjustments"][0]
            returned = expect("opening_return", initial, change["number"], -2)
            check(pending, [imported, returned])
            self.assertEqual(self.journal(-3)["blockers"]["count"], 1)
            self.decide(draft, "reject")
            check(pending, [returned])
            initial = self.decide(fixed, "reject", change=change)
            self.assertEqual(self.journal()["blockers"]["count"], 0)
        completed = self.vote(pending)
        self.assertEqual(self.journal()["active"]["id"], completed["id"])
        locked = self.copy(completed)
        self.assertEqual(locked["count"], 1)
        self.assertEqual(self.accounts(locked), dict(receivable="600.00", prior="-600.00"))

    def test_partial_legacy_settlements_post_only_the_residual_by_currency(self):
        payable = self.line(
            direction="应付",
            currency="KWD",
            original="200.999",
            settled="50.500",
            credits="18.178",
            balance="132.321",
        )
        jpy = self.line(
            direction="AP",
            currency="JPY",
            external="sj",
            invoice="Yen bill",
            original="340",
            settled="40",
            balance="300",
        )
        total = {"AR:USD": "600.00", "AP:KWD": "132.321", "AP:JPY": "300"}
        draft = self.send(self.line(), payable, jpy, controls=total)
        self.assertEqual(self.journal(-8)["blockers"]["count"], 1)
        self.assertEqual(self.journal(-9)["blockers"]["count"], 0)
        self.call("post", "periods", self.application(self.journal(-8)["summary"]), 409)
        answer = self.call("post", "assist", dict(question="可以锁账吗"))
        self.assertEqual(answer["proof"]["rows"][0]["to"], "/" + self.record_path(draft))
        item = self.decide(draft)
        self.assertEqual(item["state"], "approved")
        self.decide(draft, status=409)
        self.assertEqual(Charge.objects.count(), 3)
        self.assertEqual(AccountEntry.objects.filter(event="opening").count(), 3)
        self.assertEqual(Audit.objects.filter(action="opening", resource="charge").count(), 3)
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(Charge.objects.filter(shipment__isnull=False).exists())
        self.assertEqual(self.accounts(self.journal()), dict(receivable="600.00", prior="-600.00"))
        self.assertEqual(
            self.accounts(self.journal(), "KWD"), dict(payable="-132.321", prior="132.321")
        )
        self.assertEqual(self.accounts(self.journal(), "JPY"), dict(payable="-300", prior="300"))
        self.period(end=-9, status=400)
        report = self.period()
        row = report["summary"]
        self.assertEqual(
            [
                row[k]
                for k in (
                    "opening",
                    "transfer",
                    "booked",
                    "credits",
                    "closing",
                    "late60",
                    "tax",
                    "cash",
                )
            ],
            ["0.00", "600.00", "0.00", "0.00", "600.00", "600.00", "0.00", "0.00"],
        )
        self.assertEqual(report["history"][0]["event"], "opening")
        self.assertEqual(report["open"][0]["issued"], self.date(-74))
        self.assertEqual(report["open"][0]["due"], self.date(-42))
        self.assertEqual(self.period(side="AP", code="KWD")["summary"]["closing"], "132.321")
        f = self.fee(item)
        charge = self.call("get", f"charges/{f['charge']}")
        self.assertEqual(charge["origin"]["link"], "/" + self.record_path(item))
        self.assertEqual(charge["outstanding"], "600.00")
        self.pay(f, -9, status=400)
        self.pay(f, -8, amount="600.01", status=400)
        paid = self.pay(f, -7, amount="400.50")
        self.assertEqual(paid["outstanding"], "199.50")
        self.undo(item, status=409)
        self.assertEqual(self.period(end=-8)["summary"]["closing"], "600.00")
        later = self.period(start=-7)["summary"]
        self.assertEqual(
            [later.get(k, "0.00") for k in ("opening", "transfer", "cash", "closing")],
            ["600.00", "0.00", "400.50", "199.50"],
        )
        archived = self.freeze(-8)
        self.assertEqual(self.accounts(self.copy(archived))["receivable"], "600.00")
        self.upload(self.table(self.line(invoice="new", external="new")), status=400)

    def test_reviewed_return_holds_settlement_preserves_history_and_allows_reissue(self):
        item = self.decide(self.send())
        fee = self.fee(item)
        self.call("post", f"charges/{fee['charge']}/void", dict(reason="No"), 400, fee["version"])
        self.undo(item, day=-9, status=400)
        self.undo(item, charge_version=99, status=409)
        first = self.undo(item, day=-2)
        row = self.detail(first)
        self.assertTrue(row["links"]["2"]["held"])
        self.assertEqual(self.journal(-2)["blockers"]["items"][0]["event"], "opening_return")
        self.pay(fee, 0, status=409)
        self.pay(self.fee(first), 0, status=400)
        self.assertEqual(self.call("get", "charges", dict(payable=1))["count"], 0)
        change = row["adjustments"][0]
        self.decide(first, change=change, actor=self.owner, status=403)
        again = self.decide(first, "reject", change=change)
        self.assertFalse(self.detail(again)["links"]["2"]["held"])
        retry = self.undo(again, day=-1)
        finished = self.decide(retry, change=self.detail(retry)["adjustments"][0])
        old = self.detail(finished)["links"]["2"]
        self.assertEqual(old["state"], "void")
        self.assertFalse(old["active"])
        self.assertEqual(self.period(end=-2)["summary"]["closing"], "600.00")
        report = self.period()
        self.assertEqual(report["summary"]["transfer"], "0.00")
        self.assertEqual(report["summary"]["credits"], "0.00")
        self.assertEqual(report["history"][1]["event"], "opening_return")
        self.assertEqual(self.accounts(self.journal())["prior"], "0.00")
        self.decide(
            self.send(self.line(settled="410", balance="590"), controls={"AR:USD": "590.00"})
        )
        self.assertEqual(self.period()["summary"]["closing"], "590.00")

    def test_management_aging_cash_and_assistant_distinguish_migration_from_trade(self):
        from ops.billing.cash_history import samples

        from .test_profit import values

        item = self.decide(self.send())
        f = self.fee(item)
        self.assertEqual(samples(self.workspace, self.today, {}), {})
        self.assertEqual(self.call("get", "cashflow")["count"], 1)
        self.pay(f, -2, amount="100")
        self.assertEqual(samples(self.workspace, self.today, {}), {})
        desk = self.call("get", "analytics")
        self.assertFalse(desk["totals"])
        self.assertFalse(desk["customers"])
        alltime = desk["all"]["USD"]
        self.assertEqual(
            (alltime["margin"], alltime["ar"], alltime["unpaid_ar"]), ("0.00", "0.00", "500.00")
        )
        self.assertEqual(self.call("get", "overview")["totals"], {})

        def report(name, **kw):
            return self.call(
                "get",
                "performance",
                dict(
                    report=name, currency="USD", from_on=self.date(-20), through=self.date(), **kw
                ),
            )

        self.assertEqual(values(report("profit"))["profit"], "0.00")
        self.assertEqual(report("costs")["current"]["count"], 0)
        self.assertEqual(report("billflow", by="created")["current"]["count"], 0)
        self.assertEqual(report("costs", by="due")["current"]["count"], 0)
        activity = values(report("postings"))
        for k, v in dict(
            cash="100.00",
            carried_AR="600.00",
            billed_AR="0.00",
            net_billed_AR="0.00",
            change_AR="500.00",
            tax_AR="0.00",
            settled_AR="100.00",
        ).items():
            self.assertEqual(activity[k], v, k)
        ar = report("aging")
        self.assertEqual(values(ar)["balance"], "500.00")
        self.assertIn(self.date(-74), str(ar["results"]))
        self.assertIn(self.date(-8), str(ar["results"]))
        for question, metric, value in [
            ("近30天美元应收期初迁入净额", "carried_AR", "600.00"),
            ("近30天美元净收款", "cash_AR", "100.00"),
            ("今天的应收余额", "balance", "500.00"),
            ("AR brought forward in USD in the last 30 days", "carried_AR", "600.00"),
        ]:
            r = self.call("post", "assist", dict(question=question))
            proof = r["proof"]["report"]
            self.assertEqual((proof["metric"], proof["value"]), (metric, value), question)

    def test_reserved_supplier_funds_and_closed_period_limit_corrections(self):
        item = self.decide(self.send(self.line(direction="AP"), controls={"AP:USD": "600.00"}))
        fee = self.fee(item)
        order = self.create("funds", self.payout(fee))
        self.undo(item, status=409)
        self.post(order, "cancel", reason="Check cutover first")
        closed = self.freeze(-5)
        original = self.copy(closed)
        source = dict(direction="AP", currency="USD", charge=fee["charge"], reference="INV-802")
        assert_voucher(
            self, original, "opening", dict(prior=600, payable=-600), day=self.date(-8), **source
        )
        self.undo(item, day=-5, status=400)
        self.assertFalse(self.detail(item)["adjustments"])
        self.assertFalse(AccountEntry.objects.filter(event="opening_return").exists())
        batch = self.undo(item, day=-4)
        self.assertEqual(
            self.call("get", "cashflow")["totals"][0]["buckets"]["held"]["AP"], "600.00"
        )
        self.call("post", "funds", self.payout(self.fee(batch)), 400)
        self.decide(batch, change=self.detail(batch)["adjustments"][0])
        current = self.journal()
        self.assertEqual(len(current["results"]), 1)
        assert_voucher(
            self,
            current,
            "opening_return",
            dict(prior=-600, payable=600),
            day=self.date(-4),
            **source,
        )
        self.assertEqual(self.accounts(current), dict(payable="0.00", prior="0.00"))
        unchanged = self.copy(closed)
        for key in ("results", "summary"):
            self.assertEqual(unchanged[key], original[key])

    def test_reviewer_inbox_resolves_after_each_decision(self):
        def work(user):
            self.use(user, self.workspace)
            data = self.call("get", "decisions", dict(scope="review", group="money"))
            self.use(self.owner, self.workspace)
            return [(x["number"], x["path"]) for x in data["results"]]

        item = self.send()
        self.assertFalse(work(self.owner))
        self.assertFalse(work(self.member(Role.SALES)))
        self.assertEqual(work(self.peer), [(item["number"], "/" + self.record_path(item))])
        row = self.decide(item)
        self.assertFalse(work(self.peer))
        returned = self.undo(row)
        adj = self.detail(returned)["adjustments"][0]
        self.assertEqual(work(self.peer), [(adj["number"], "/" + self.record_path(item))])
        self.decide(returned, change=adj)
        self.assertFalse(work(self.peer))

    def test_thousand_originals_one_decision_keeps_invoice_amounts_exact(self):
        rows = [
            self.line(
                external=f"old-{i}",
                invoice=f"note-{i}",
                original="2.11",
                balance="1.01",
                settled="1.10",
            )
            for i in range(1000)
        ]
        batch = self.send(*rows, controls={"AR:USD": "1010.00"})
        self.assertEqual(batch["summary"]["totals"][0]["count"], 1000)
        self.decide(batch)
        self.assertEqual(len(self.detail(batch)["links"]), 1000)
        self.assertEqual(AccountEntry.objects.filter(event="opening").count(), 1000)
        self.assertEqual(self.accounts(self.journal())["receivable"], "1010.00")
        self.assertEqual(self.period()["summary"]["closing"], "1010.00")
        self.upload(self.table(*rows, self.line()), status=400)


class CustomerPeriod(OpeningCase, ClientTools):
    def test_issue_balance_statement_without_internal_cutover_material(self):
        self.enter(self.customer, permissions=["billing"])
        batch = self.decide(self.send())
        p = self.period()
        saved = self.create("statements", dict(**p["period"], digest=p["digest"]))
        path = f"statements/{saved['id']}/portal"
        live = self.call("get", path)
        publish = self.call(
            "post",
            path,
            dict(
                action="publish",
                contact=self.access["id"],
                contact_version=self.access["version"],
                digest=live["digest"],
            ),
            version=live["version"],
        )
        route = f"statements/{publish['id']}"
        view = self.retrieve(route)
        self.assertEqual(view["report"]["summary"]["transfer"], "600.00")
        self.assertEqual(view["report"]["open"][0]["issued"], self.date(-74))
        file = load_workbook(BytesIO(self.retrieve(route + "/sheet?lang=en")))
        content = str(view) + str([[*sheet.values] for sheet in file])
        self.assertIn("Net carried in", content)
        self.assertIn("Balance brought forward", content)
        self.assertIn("INV-802", content)
        for private in (
            batch["number"],
            "source-002",
            "source.csv",
            "Reconciliation 70",
            "Old system",
            "old-773",
        ):
            self.assertNotIn(private, content)
