# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Historical charges can support reconciliation without creating job revenue."""

import json
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection

from ops.models import Charge, Role
from ops.opening.models import OpeningBalance, OpeningBatch, OpeningOrigin

from .test_opening import OpeningCase
from .test_questions import Ask
from .test_takeover import TransferCase


class PriorAccount(Ask, TransferCase):
    def receive(self, *, reference="A1"):
        self.path = TransferCase.path
        self.columns = TransferCase.columns
        raw = self.xlsx(
            jobs=[self.line(external=reference)],
            events=[dict(e, external=reference) for e in self.events],
        )
        batch = self.decide(self.submit(raw, TransferCase.totals), actor=self.boss)
        return OpeningOrigin.objects.get(batch_id=batch["id"]).shipment

    def invoice(self, **kw):
        return OpeningCase.line(self, **dict(dict(job_reference=" Ａ１ "), **kw))

    def accept(self, *rows, system="Old system", cutoff=-8, totals=None):
        self.path = OpeningCase.path
        self.columns = OpeningCase.columns
        raw = self.table(*rows)
        data = dict(cutoff=self.date(cutoff), system=system)
        preview = self.upload(raw, **data)
        self.assertFalse(preview["errors"])
        controls = json.dumps(totals or OpeningCase.totals)
        batch = self.upload(raw, ticket=preview["ticket"], controls=controls, **data)
        return self.decide(batch)

    def prior(self, job, page=1, status=200):
        return self.call(
            "get", "opening-balances/for-shipment", dict(shipment=job.pk, page=page), status
        )

    def test_two_sided_links_update_without_adding_revenue_and_trace_only_matched_parties(self):
        vendor = self.create("customers", dict(name="Origin Office"))
        old = self.accept(
            self.invoice(),
            self.invoice(
                external="V1",
                direction="AP",
                invoice="V-102",
                party=vendor["name"],
                party_number=vendor["number"],
                currency="JPY",
                original="2000",
                settled="120",
                balance="1880",
            ),
            totals={"AR:USD": "600", "AP:JPY": "1880"},
        )
        self.assertEqual(self.detail(old)["links"]["2"]["prior_job"]["state"], "unmatched")
        job = self.receive()
        self.path = OpeningCase.path
        links = self.detail(old)["links"]
        for record in links.values():
            self.assertEqual(record["prior_job"]["number"], job.number)
            charge = self.call("get", f"charges/{record['charge']}")
            self.assertIsNone(charge["shipment"])
            self.assertEqual(charge["origin"]["prior_job"]["shipment"], job.pk)
        self.assertFalse(Charge.objects.filter(shipment=job).exists())
        current = self.call("get", f"shipments/{job.pk}")
        self.assertFalse(current["totals"])
        accounts = self.prior(job)
        self.assertEqual([v["open"] for v in accounts["totals"]], ["1880", "600.00"])
        self.assertEqual(accounts["count"], 2)
        self.assertIn(vendor["name"], [r["party"] for r in accounts["results"]])
        first = self.ask(job.number + " 查看全部收付")
        self.assertIn("有效转入 600.00", first["answer"])
        self.assertIn("应付 JPY", first["answer"])
        self.assertEqual(
            {r["label"].split(" · ")[1] for r in first["proof"]["rows"]}, {"INV-802", "V-102"}
        )
        self.pay(self.fee(old), -2, "401.57")
        now = self.ask("只看应收", first)
        self.assertNotIn("JPY", now["answer"])
        self.assertIn("未结 198.43", now["answer"])
        self.assertIn("已核销 401.57", now["answer"])
        self.assertEqual(self.prior(job)["totals"][1]["late"], "198.43")
        self.assertFalse(self.call("get", f"shipments/{job.pk}")["totals"])
        pending = self.undo(old, number="3")
        self.assertIn("暂停 1880", self.ask("只看应付", now)["answer"])
        self.decide(pending, change=self.detail(pending)["adjustments"][0])
        last = self.ask("Payables only", now, lang="en")
        self.assertIn("Returned separately 1880", last["answer"])
        self.assertIn("open 0,", last["answer"])
        self.assertEqual(self.prior(job)["totals"][0]["open"], "0")
        self.assertEqual(self.detail(old)["links"]["3"]["prior_job"]["state"], "returned")

    def test_different_office_source_date_and_debtor_do_not_establish_an_association(self):
        job = self.receive()
        different = self.create("customers", dict(name="Unrelated customer"))
        for i, (inputs, kwargs, state) in enumerate(
            [
                (dict(job_reference="A2"), {}, "unmatched"),
                ({}, dict(system="Unrelated"), "unmatched"),
                ({}, dict(cutoff=-9), "date"),
                (dict(party=different["name"], party_number=different["number"]), {}, "customer"),
                ({}, dict(system="  OLD    SYSTEM  "), "matched"),
            ]
        ):
            record = self.invoice(external=f"ref{i}", invoice=f"inv{i}", **inputs)
            row = self.accept(record, **kwargs)
            link = self.detail(row)["links"]["2"]["prior_job"]
            self.assertEqual(link["state"], state)
            if state != "matched":
                self.assertNotIn("shipment", link)
                self.assertFalse(self.prior(job)["count"])
        self.assertEqual(self.prior(job)["count"], 1)
        self.use(self.owner, self.remote)
        self.prior(job, status=404)
        self.use(self.operator, self.workspace)
        self.prior(job, status=403)
        self.use(self.member(Role.SALES), self.workspace)
        self.prior(job, status=403)
        masked = self.ask(job.number + " 查看全部收付")
        self.assertNotIn("600.00", masked["answer"])
        self.assertNotIn("原业务号", masked["answer"])
        self.assertEqual(masked["proof"]["rows"], [])
        fee = OpeningBalance.objects.get(external="ref4")
        self.assertNotIn("prior_job", self.call("get", f"charges/{fee.charge_id}")["origin"])
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.assertEqual(self.prior(job)["count"], 1)
        self.assertIn("有效转入 600.00", self.ask(job.number + " 查看全部收付")["answer"])

    def test_page_totals_and_upgrade_use_original_rows_without_touching_approved_file(self):
        job = self.receive()
        old = self.accept(
            *[self.invoice(external=f"ref{i}", invoice=f"inv{i}") for i in range(37)],
            totals={"AR:USD": "22200"},
        )
        batch = OpeningBatch.objects.get(pk=old["id"])
        before = batch.checksum, batch.digest, batch.version, batch.rows
        OpeningBalance.objects.update(job_key="", job_reference="")
        self.assertFalse(self.prior(job)["count"])
        upgrade = import_module("ops.migrations.0162_opening_evidence")
        upgrade.recover_references(apps, SimpleNamespace(connection=connection))
        batch.refresh_from_db()
        self.assertEqual((batch.checksum, batch.digest, batch.version, batch.rows), before)
        from ops.opening.posting import links

        with self.assertNumQueries(3):
            self.assertEqual(links(batch)[38]["prior_job"]["number"], job.number)
        page1 = self.prior(job)
        page2 = self.prior(job, 2)
        self.assertEqual([len(p["results"]) for p in (page1, page2)], [30, 7])
        self.assertEqual(page1["totals"], page2["totals"])
        self.assertEqual(page1["totals"][0]["open"], "22200.00")
        self.assertTrue(
            set(r["charge"] for r in page1["results"]).isdisjoint(
                r["charge"] for r in page2["results"]
            )
        )
        self.prior(job, 0, 400)
        self.assertFalse(Charge.objects.filter(shipment__isnull=False).exists())
