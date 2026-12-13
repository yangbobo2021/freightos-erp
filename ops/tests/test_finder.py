# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db import connection
from django.test.utils import CaptureQueriesContext

from ops.models import Container, Customer

from .air import AirCase
from .test_billing import BillCase


class Finder(AirCase):
    def search(self, text, **kwargs):
        return self.call("get", "search", dict(q=text, **kwargs))

    def test_master_house_flight_and_issued_document_have_direct_sources(self):
        self.setup_file(n=2)
        code = self.master_row["mbl"]
        with CaptureQueriesContext(connection) as queries:
            rows = self.search(code.replace("-", " "), section="freight")
        self.assertLessEqual(len(queries), 6)
        self.assertEqual(rows[0]["number"], code)
        self.assertEqual(
            {r["kind"] for r in rows}, {"shipments", "consols", "work/waybills", "work/air-files"}
        )
        self.assertEqual(rows, self.search(code.replace("-", ""), section="freight"))
        self.assertEqual(sum(1 for r in rows if r["path"] == self.file["link"]), 1)
        for r in rows:
            self.call("get", r["path"].lstrip("/"))
        self.assertEqual(len(self.search("PF1", kind="work/air-files")), 1)
        flight = self.flight()
        self.assertEqual(self.search("pn001")[0]["path"], flight["link"])
        self.assertFalse(self.search(code, section="money"))
        self.use(self.owner, self.remote)
        self.assertFalse(self.search(code))
        self.assertFalse(self.search("PF1"))
        self.assertFalse(self.search("pn001"))

    def test_exact_numbers_outrank_substrings_and_page_without_duplicates(self):
        name = "Lark 123"
        exact = self.customer["number"]
        Customer.objects.bulk_create(
            [
                Customer(
                    workspace=self.workspace, number="DOC" + str(i), name=f"{name} {exact} {i}"
                )
                for i in range(40)
            ]
        )
        results = self.search(exact)
        self.assertEqual(len(results), 6)
        self.assertEqual(results[0]["number"], exact)
        self.assertTrue(all(r["more"] for r in results))
        start = self.search(exact, kind="customers")
        end = self.search(exact, kind="customers", page=2)
        self.assertEqual(len(start), 24)
        self.assertEqual(len(end), 17)
        self.assertEqual(len({r["path"] for r in start + end}), 41)
        self.assertFalse(end[0]["more"])
        self.assertFalse(self.search("  "))
        self.call("get", "search", dict(q=name, page=0), 400)
        self.call("get", "search", dict(q=name, section="unknown"), 400)


class FinanceFinder(BillCase):
    def test_bill_and_source_obey_distinct_roles(self):
        code = "SUP-24578"
        saved = self.create("bills", self.draft(self.charge(), reference=code))
        self.create(
            "payables",
            dict(text="Supplier: Vendor\nInvoice No: " + code + "\nCurrency: USD\nTotal: 300.00"),
        )

        def lookup():
            return self.call("get", "search", dict(q=code, section="money"))

        rows = lookup()
        self.assertEqual({r["kind"] for r in rows}, {"bills", "payables"})
        self.assertEqual(rows[0]["path"], "/bills/" + str(saved["id"]))
        self.use(self.member("sales"), self.workspace)
        self.assertEqual([r["kind"] for r in lookup()], ["bills"])
        for role in ("ops", "viewer"):
            self.use(self.member(role), self.workspace)
            self.assertEqual(lookup(), [])
            self.assertEqual(self.call("get", "search", dict(q=code, kind="payables")), [])

    def test_container_and_seal_open_matching_records(self):
        Container.objects.create(
            workspace=self.workspace,
            shipment_id=self.jobs[0]["id"],
            code="ABCU0000001",
            seal="S-40006",
        )
        rows = self.call("get", "search", dict(q="abcu 000000-1"))
        self.assertEqual([r["kind"] for r in rows], ["containers", "shipments"])
        self.assertEqual(self.call("get", "search", dict(q="S-40006"))[0], rows[0])
