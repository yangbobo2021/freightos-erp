# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile confirmed service work to its own share of multi-job bills."""

from decimal import Decimal
from importlib import import_module
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

from django.apps import apps
from django.db import connection
from openpyxl import load_workbook

from ops.care.models import ServicePosting
from ops.models import Charge, Payment

from .test_branches import amounts
from .test_care import CaseDesk
from .test_questions import Ask


class ServiceAccounts(Ask, CaseDesk):
    def finish_work(self, reference="Extra-22", included=False):
        row = self.open(reference=reference)
        if included:
            self.act(row, "pricing", self.proof)
            self.act(row, "price", dict(self.price, included=True, costs=[]))
        else:
            self.quote(row)
        self.approve(row)
        self.act(row, "send", self.send)
        self.act(row, "answer", self.accept)
        self.work(row)
        self.act(row, "finish", self.ack)
        return row

    def bill(self, ticket):
        other = self.finish_work("Extra-23")
        fees = Charge.objects.filter(direction="AR", currency="USD")
        first, second = (fees.get(service_posting__plan__case_id=x["id"]) for x in [ticket, other])
        separate = self.create(
            "charges",
            dict(
                shipment=self.make()["id"],
                party=first.party,
                item="Main freight",
                direction="AR",
                currency="USD",
                amount="400",
            ),
        )
        draft = self.create(
            "bills",
            dict(
                issue_on=self.when,
                due_on=self.when,
                submit=True,
                evidence="Three charges",
                lines=[
                    dict(
                        charge=first.pk,
                        version=first.version,
                        amount="265",
                        tax="15",
                        reason="Agreed final amount",
                    ),
                    dict(charge=second.pk, version=second.version, amount="250"),
                    dict(charge=separate["id"], version=separate["version"], amount="400"),
                ],
            ),
        )
        self.use(self.manager, self.workspace)
        invoice = self.call("post", f"bills/{draft['id']}/approve", {}, version=draft["version"])
        first.refresh_from_db()
        self.assertEqual(invoice["balance"], "915.00")
        return first, invoice, other

    def credit(self, line, amount="65"):
        row = self.call(
            "post",
            f"charges/{line.pk}/pay",
            dict(amount=amount, reference="BANK-CHECK-253", paid_on=self.when),
            version=line.version,
        )
        line.refresh_from_db()
        return row

    def totals(self, ticket):
        lines = self.extra(ticket)["settlement"]["groups"]
        return {(r["currency"], r["side"]): r for r in lines}

    def test_confirmed_service_amounts_exclude_the_rest_of_a_bill_and_track_reversal(self):
        item = self.finish_work()
        initial = self.totals(item)
        self.assertEqual(len(initial), 4)
        self.assertEqual(initial["KWD", "AR"]["unbilled"], "1.125")
        self.assertEqual(initial["JPY", "AP"]["confirmed"], "2000")
        self.assertEqual(initial["USD", "AR"]["billed"], "0.00")
        ar, bill, other = self.bill(item)
        self.credit(ar)
        row = self.totals(item)["USD", "AR"]
        self.assertEqual(
            [
                row[k]
                for k in (
                    "confirmed",
                    "unbilled",
                    "billed",
                    "tax",
                    "variance",
                    "settled",
                    "open",
                    "late",
                )
            ],
            ["250.00", "0.00", "265.00", "15.00", "15.00", "65.00", "200.00", "0.00"],
        )
        self.assertEqual(self.totals(other)["USD", "AR"]["open"], "250.00")
        self.assertIn(f"/bills/{bill['id']}", str(self.view(item)))
        self.assertEqual(self.call("get", f"bills/{bill['id']}")["balance"], "850.00")
        self.call(
            "post",
            f"charges/{ar.pk}/reverse",
            dict(payment=Payment.objects.get().pk, reason="Wrong date"),
            version=ar.version,
        )
        self.assertEqual(self.totals(item)["USD", "AR"]["open"], "265.00")
        self.assertEqual(self.totals(item)["USD", "AR"]["settled"], "0.00")

    def test_service_cost_and_aging_reports_keep_other_work_separate_on_the_same_job(self):
        item = self.finish_work()
        ar, bill, other = self.bill(item)
        self.credit(ar)
        group = self.totals(item)["USD", "AR"]
        path = urlsplit(group["report"])
        self.assertEqual(path.path, "/analytics")
        query = dict(parse_qsl(path.query))
        self.assertEqual(query["f_service_case"], str(item["id"]))
        data = self.call("get", "performance", query)
        checks = amounts(data)
        self.assertEqual(data["current"]["count"], 2)
        self.assertEqual(checks["unpaid_AR"], "200.00")
        self.assertEqual(checks["billed_AR"], "265.00")
        self.assertEqual(checks["settled_AR"], "65.00")
        self.assertEqual(checks["variance"], "15.00")
        self.assertEqual(checks["ar_tax"], "15.00")
        self.assertEqual(checks["net_sale"], "250.00")
        self.assertEqual(checks["estimated_AP"], "180.00")
        values = self.call(
            "get",
            "performance",
            dict(
                report="aging",
                group="service_case",
                currency="USD",
                from_on=self.when,
                through=self.when,
            ),
        )
        self.assertEqual(amounts(values)["balance"], "850.00")
        self.assertEqual(
            {g["key"] for g in values["groups"]}, {str(item["id"]), str(other["id"]), "~"}
        )
        for ticket, remaining in [(item, "200.00"), (other, "250.00")]:
            sub = self.call(
                "get",
                "performance",
                dict(
                    report="aging",
                    group="service_case",
                    f_service_case=ticket["id"],
                    currency="USD",
                    from_on=self.when,
                    through=self.when,
                ),
            )
            self.assertEqual(amounts(sub)["balance"], remaining)
            self.assertIn(ticket["link"], str(sub["results"]))
        args = dict(
            **data["scope"], **data["selection"], lang="en", digest=data["digest"], export="xlsx"
        )
        response = self.client.get("/api/performance/", args)
        self.assertEqual(response.status_code, 200)
        book = load_workbook(BytesIO(b"".join(response.streaming_content)), read_only=True)
        try:
            cells = str(list(book["Evidence"].values))
            self.assertIn(item["link"], cells)
            self.assertNotIn(other["link"], cells)
            self.assertIn(f"/bills/{bill['id']}", cells)
            self.assertIn(item["number"] + " V1", cells)
            self.assertNotIn("Internal vault", cells)
        finally:
            book.close()

    def test_included_unfinished_and_voided_work_are_not_receipts(self):
        included = self.finish_work(included=True)
        self.assertEqual(
            self.extra(included)["settlement"], dict(groups=[], lines=[], status="included")
        )
        row = self.open(reference="Extra-25")
        self.quote(row)
        self.assertNotIn("settlement", self.extra(row))
        pending = self.ask(row["number"] + " 的追加服务费用")
        self.assertIn("未完成", pending["answer"])
        self.assertNotIn("250", pending["answer"])
        other = self.finish_work("Extra-26")
        kwd = Charge.objects.get(currency="KWD")
        self.call(
            "post", f"charges/{kwd.pk}/void", dict(reason="Credit decision"), version=kwd.version
        )
        group = self.totals(other)["KWD", "AR"]
        self.assertEqual(group["void"], "1.125")
        self.assertEqual(group["open"], "0.000")
        self.assertEqual(group["unbilled"], "0.000")
        self.assertNotIn("report", group)
        self.assertIn("已包含", self.ask(included["number"] + " 的工单收付")["answer"])
        self.assertIn("作废", self.ask(other["number"] + " 工单费用")["answer"])

    def test_service_assistant_refetches_allocations_then_explicitly_opens_the_whole_bill(self):
        item = self.finish_work()
        ar, bill, other = self.bill(item)
        start = self.ask(item["number"] + " 的费用和回款")
        self.assertIn("265.00", start["answer"])
        self.assertIn("KWD", start["answer"])
        self.assertNotIn("915.00", str(start))
        self.assertNotIn(other["number"], str(start))
        self.credit(ar)
        latest = self.ask("再查一次", start)
        self.assertTrue(latest["proof"]["changed"])
        self.assertIn("200.00", latest["answer"])
        self.assertNotIn("850.00", str(latest))
        self.assertIn(f"/bills/{bill['id']}", str(latest["proof"]["rows"]))
        ar_only = self.ask("Service receivables only", latest, lang="en")
        self.assertIn("KWD", ar_only["answer"])
        self.assertNotIn("JPY", ar_only["answer"])
        self.assertIn("65.00", ar_only["answer"])
        shipment = self.ask("单票全部收付", ar_only)
        self.assertIn("未结 450.00", shipment["answer"])
        self.assertIn("应付", shipment["answer"])
        self.assertNotIn("850.00", str(shipment))
        whole = self.ask(bill["number"], ar_only)
        self.assertIn("850.00", str(whole))
        self.assertNotIn("850.00", str(latest))
        self.use(self.operator, self.workspace)
        self.ask("再查一次", latest, status=403)
        self.ask(item["number"] + " 的收款", status=403)
        self.assertNotIn("settlement", self.extra(item))
        self.assertNotIn("USD", str(self.view(item)))
        self.use(self.owner, self.remote)
        self.ask(item["number"] + " 的收款", status=404)

    def test_supplier_actual_follows_currency_selection_posting_and_reversal(self):
        ticket = self.finish_work()
        line = Charge.objects.get(direction="AP", currency="USD")
        bill = self.create(
            "bills",
            dict(
                reference="V-0701",
                issue_on=self.when,
                due_on=self.when,
                submit=True,
                evidence="Supplier confirmed reduction",
                lines=[
                    dict(
                        charge=line.pk, version=line.version, amount="175", reason="Negotiated cost"
                    )
                ],
            ),
        )
        reserved = self.totals(ticket)["USD", "AP"]
        self.assertEqual((reserved["unbilled"], reserved["open"]), ("180.00", "0.00"))
        self.use(self.manager, self.workspace)
        self.call("post", f"bills/{bill['id']}/approve", {}, version=bill["version"])
        line.refresh_from_db()
        self.credit(line, "60")
        row = self.totals(ticket)["USD", "AP"]
        self.assertEqual(
            (row["confirmed"], row["variance"], row["settled"], row["open"]),
            ("180.00", "-5.00", "60.00", "115.00"),
        )
        args = dict(
            report="payable_age",
            group="service_case",
            f_service_case=ticket["id"],
            currency="USD",
            from_on=self.when,
            through=self.when,
        )
        self.assertEqual(amounts(self.call("get", "performance", args))["balance"], "115.00")
        answer = self.ask(ticket["number"] + " 只看工单应付")
        self.assertIn("JPY", answer["answer"])
        usd = self.ask("USD", answer)
        self.assertIn("115.00", usd["answer"])
        self.assertNotIn("JPY", usd["answer"])
        self.assertNotIn("250.00", usd["answer"])
        both = self.ask("工单全部收付", usd)
        self.assertIn("250.00", both["answer"])
        self.assertNotIn("KWD", both["answer"])
        units = self.ask("All currencies", usd, lang="en")
        self.assertIn("JPY", units["answer"])
        self.assertNotIn("KWD", units["answer"])
        self.call(
            "post",
            f"charges/{line.pk}/reverse",
            dict(payment=Payment.objects.get().pk, reason="Bank returned funds"),
            version=line.version,
        )
        current = self.ask("刷新", usd)
        self.assertTrue(current["proof"]["changed"])
        self.assertIn("175.00", current["answer"])
        self.assertNotIn("115.00", current["answer"])
        self.assertEqual(amounts(self.call("get", "performance", args))["balance"], "175.00")

    def test_reissued_service_follows_only_the_approved_chain_and_restores_historical_links(self):
        ticket = self.finish_work()
        old, bill, other = self.bill(ticket)
        prior = []
        for turn, amount in enumerate(("247.00", "245.00"), 1):
            path = f"bills/{bill['id']}"
            pending = self.call(
                "post",
                path + "/credit",
                dict(
                    kind="replace",
                    issued_on=self.when,
                    reference=f"FIX-{turn}",
                    reason="Corrected terms",
                    evidence="Signed",
                ),
                version=bill["version"],
            )
            summary = self.totals(ticket)["USD", "AR"]
            self.assertEqual(summary["held"], str(old.amount.quantize(Decimal(".01"))))
            self.assertEqual(summary["billed"], summary["held"])
            decision = dict(decision="approve", reason="Confirmed")
            self.call("post", path + "/decide", decision, 403, version=pending["version"])
            self.use(self.owner, self.workspace)
            prior.append(dict(number=old.number, to=f"/charges/{old.pk}"))
            self.call("post", path + "/decide", decision, version=pending["version"])
            now = Charge.objects.get(service_posting__replaces=old)
            row = self.totals(ticket)["USD", "AR"]
            self.assertEqual(
                (row["confirmed"], row["unbilled"], row["billed"], row["void"]),
                ("250.00", "265.00" if turn == 1 else "247.00", "0.00", "0.00"),
            )
            self.assertIn(now.pk, self.extra(ticket)["charges"])
            self.assertNotIn(old.pk, self.extra(ticket)["charges"])
            self.assertEqual(
                self.call("get", f"charges/{now.pk}")["service"]["link"], ticket["link"]
            )
            self.assertEqual(
                self.call("get", f"charges/{old.pk}")["service"]["link"], ticket["link"]
            )
            draft = self.create(
                "bills",
                dict(
                    issue_on=self.when,
                    due_on=self.when,
                    submit=True,
                    evidence="Corrected bill",
                    lines=[
                        dict(charge=now.pk, version=now.version, amount=amount, reason="Agreed")
                    ],
                ),
            )
            self.use(self.manager, self.workspace)
            bill = self.call("post", f"bills/{draft['id']}/approve", {}, version=draft["version"])
            now.refresh_from_db()
            old = now

        result = self.extra(ticket)["settlement"]
        row = next(r for r in result["lines"] if r["number"] == old.number)
        self.assertEqual(row["prior"], prior)
        self.assertEqual((row["open"], row["variance"]), ("245.00", "-5.00"))
        self.assertEqual(self.totals(other)["USD", "AR"]["unbilled"], "250.00")
        self.assertEqual(
            amounts(
                self.call(
                    "get",
                    "performance",
                    dict(
                        report="aging",
                        group="service_case",
                        currency="USD",
                        f_service_case=ticket["id"],
                        from_on=self.when,
                        through=self.when,
                    ),
                )
            )["balance"],
            "245.00",
        )
        query = dict(parse_qsl(urlsplit(self.totals(ticket)["USD", "AR"]["report"]).query))
        report = amounts(self.call("get", "performance", query))
        self.assertEqual((report["unpaid_AR"], report["variance"]), ("245.00", "-2.00"))
        answer = self.ask(ticket["number"] + " USD service receivables only")
        self.assertIn("245.00", answer["answer"])
        self.assertNotIn("265.00", answer["answer"])
        self.assertIn("-5.00", answer["answer"])

        # Rebuild the links exactly as on an upgrade from 0185, twice for safe replay.
        migration = import_module("ops.migrations.0186_service_reissues")
        editor = SimpleNamespace(connection=connection)
        migration.unbind(apps, editor)
        self.assertFalse(ServicePosting.objects.filter(replaces__isnull=False).exists())
        migration.recover(apps, editor)
        migration.recover(apps, editor)
        self.assertEqual(self.extra(ticket)["settlement"], result)
        self.assertEqual(self.totals(other)["USD", "AR"]["unbilled"], "250.00")
