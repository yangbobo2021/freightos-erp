# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only real links, and only the house or settlement shares for the selected file."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from ops.billing.models import BillLine
from ops.facts.models import Original
from ops.models import Document, Membership, Payment
from ops.sea.models import OceanBill, Stuffing

from .containers import BoxCase
from .test_billing import BillCase


def path(job):
    return f"evidence/shipments/{job['id']}/chain"


def ids(data, kind):
    return [r["id"] for r in data["results"] if r["kind"] == kind]


class SharedCash(BillCase):
    def test_one_cash_movement_and_a_shared_invoice_only_show_this_jobs_allocations(self):
        a, b = self.jobs
        first = self.charge(item="Handling for A")
        second = self.charge(1, item="Coding supplies for B", amount="48.23")
        draft = self.create("bills", self.draft(first, second, submit=True))
        self.use(self.peer, self.workspace)
        bill = self.act(draft, "approve")
        self.use(self.owner, self.workspace)
        group = [
            {k: v for k, v in row.items() if k in ("charge", "amount", "version")}
            for row in bill["lines"]
        ]
        bank = self.create(
            "remittances",
            dict(
                items=group,
                amount=bill["amount"],
                reference="Test bank reference",
                paid_on=str(self.today),
            ),
        )
        self.create("inbox", dict(body=a["number"], subject="Printed number is not evidence"))
        self.create(
            "documents", dict(shipment=b["id"], kind="other", text="Only for B " + a["number"])
        )
        for job, charge in ((a, first), (b, second)):
            work = self.call("get", path(job))
            self.assertEqual(ids(work, "remittances"), [bank["id"]])
            self.assertEqual(ids(work, "bills"), [bill["id"]])
            self.assertEqual(ids(work, "charges"), [charge["charge"]])
            self.assertEqual(
                ids(work, "bill-lines"), [BillLine.objects.get(charge_id=charge["charge"]).pk]
            )
            self.assertEqual(
                ids(work, "payments"), [Payment.objects.get(charge_id=charge["charge"]).pk]
            )
            for item in work["results"]:
                if item["kind"] in ("bills", "remittances"):
                    self.assertEqual(item["scope"], "document")
                    self.assertIsNone(item["amount"])
                if item["kind"] in ("charges", "bill-lines", "payments"):
                    self.assertEqual(item["scope"], "job")
                    self.assertEqual(item["amount"], "165.78" if job == a else "48.23")
                    self.assertEqual(item["currency"], "USD")
                    self.assertEqual(item["direction"], "AR")
            if job == a:
                self.assertFalse(ids(work, "inbox") or ids(work, "documents"))
                self.assertNotIn("Coding supplies", str(work))
        lead = self.member("manager")
        self.use(lead, self.workspace)
        stamp = self.call("get", path(a))["stamp"]
        Membership.objects.filter(user=lead, workspace=self.workspace).update(role="ops", version=2)
        self.call("get", path(a), dict(stamp=stamp), 409)
        now = self.call("get", path(a))
        self.assertFalse({"accounting", "cash"} & now["sections"].keys())
        self.assertNotIn("bank reference", str(now))
        self.call("get", f"evidence/remittances/{bank['id']}", status=404)
        self.use(self.owner, self.remote)
        self.call("get", path(a), status=404)

    def test_stable_sections_paging_and_missing_evidence_do_not_claim_verification(self):
        job = self.jobs[0]

        def add_doc(index):
            return self.create(
                "documents", dict(shipment=job["id"], kind="other", text=f"Packing slip {index}")
            )

        doc = add_doc(0)
        Document.objects.create(
            workspace=self.workspace,
            shipment_id=job["id"],
            kind="other",
            filename="before-history.txt",
            number="LEGACY",
            data=b"old",
            mime="text/plain",
            checksum="a" * 64,
        )
        with CaptureQueriesContext(connection) as before:
            small = self.call("get", path(job))
        legacy = next(i for i in small["results"] if i["caption"] == "LEGACY")
        self.assertIsNone(legacy["revision"])
        self.assertIsNone(legacy["actor"])
        self.assertFalse(legacy["files"])
        for index in range(1, small["limit"] + 1):
            add_doc(index)
        with CaptureQueriesContext(connection) as after:
            first = self.call("get", path(job), dict(section="documents"))
        self.assertLessEqual(len(after), len(before) + 1)
        self.assertEqual(first["count"], first["limit"] + 2)
        self.assertEqual(len(first["results"]), first["limit"])
        self.call("get", path(job), dict(section="documents", page=2), 409)
        params = dict(section="documents", stamp=first["stamp"], page=2)
        second = self.call("get", path(job), params)
        self.assertEqual(len(second["results"]), 2)
        last = second["results"][-1]
        recovered = self.call(
            "get", path(job), dict(section="documents", focus=f"documents.{last['id']}")
        )
        self.assertEqual(recovered, second)
        self.call("get", path(job), dict(section="documents", focus="shipments.1"), 404)
        filtered = self.call("get", path(job), dict(files=True, section="documents"))
        self.assertEqual(filtered["count"], first["limit"] + 1)
        self.assertEqual(filtered["with_files"], filtered["count"])
        self.assertTrue(all(r["files"] and r["caption"] != "LEGACY" for r in filtered["results"]))
        self.assertFalse(set(ids(first, "documents")) & set(ids(second, "documents")))
        self.assertTrue(all(r["revision"] == 1 for r in second["results"]))
        touched = Original.objects.filter(
            workspace=self.workspace, resource="document", target=doc["id"]
        ).update(hold="Customs inspection", version=2)
        self.assertEqual(touched, 1)
        self.call("get", path(job), params, 409)
        params["stamp"] = self.call("get", path(job))["stamp"]
        add_doc(99)
        self.call("get", path(job), params, 409)
        self.call("get", path(job), dict(section="missing"), 404)


class CommonBox(BoxCase):
    def test_shared_master_and_unit_cannot_pull_in_another_house_or_its_loading_rows(self):
        jobs = [self.job(), self.job(customer=self.other["id"])]
        book = self.confirmed(*jobs)
        unit = self.ready_unit(book)
        self.sailed(unit, jobs)
        master = OceanBill.objects.get(part__isnull=True)
        for j in jobs:
            sources = self.call("get", path(j), dict(section="documents"))
            paper = OceanBill.objects.get(part__shipment_id=j["id"])
            self.assertCountEqual(ids(sources, "ocean-bills"), [master.pk, paper.pk])
            self.assertEqual(
                {r["id"]: r["scope"] for r in sources["results"] if r["kind"] == "ocean-bills"},
                {master.pk: "master", paper.pk: "job"},
            )
            box = self.call("get", path(j), dict(section="freight"))
            self.assertEqual(ids(box, "sea-units"), [unit["id"]])
            self.assertEqual(
                ids(box, "stuffing"), [Stuffing.objects.get(part__shipment_id=j["id"]).pk]
            )
