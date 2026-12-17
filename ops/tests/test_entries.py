# SPDX-FileCopyrightText: 2026 yangbobo2021
from copy import deepcopy
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from ops.entries.guards import guard_step
from ops.entries.models import EntryRevision, TradeInvoice
from ops.entries.reading import extract
from ops.models import Role, Shipment, Stage, Task
from ops.ownership.inspection import inspect_office
from ops.ownership.models import DutySpan

from .entries import EntryCase


class DeclarationTests(EntryCase):
    def test_invoice_match_extracts_rows_freezes_approval_and_export(self):
        job = self.job(goods="Books and maps", packages=2, weight="16", volume="2")
        books = self.cargo(job)
        self.bind(self.cls, books)
        map_class = self.classify(
            name="Paper maps", sku="MAP", purpose="navigation", features="folded"
        )
        maps = self.cargo(job, goods="Paper maps", sku="MAP", weight="6", value="122")
        self.bind(map_class, maps)
        plan = self.add("entries", {"shipment": job["id"]}, 200, "plan")["preview"]["options"]
        self.assertEqual(
            [(o["values"]["jurisdiction"], o["values"]["flow"]) for o in plan],
            [("GB", "import"), ("CN", "export")],
        )
        e = self.entry(job)
        self.entry(job, code=400, partial=True)
        self.entry(job, code=400, jurisdiction="US")
        self.assertTrue(
            Task.objects.filter(work_link=e["link"], managed=True, completed_at=None).exists()
        )
        aa = self.doc(
            job,
            self.raw.replace(
                "Total: GBP 98.50", "8,MAP,Paper maps,2,KG,34,1.65,2,1\nTotal: GBP 132.50"
            ),
        )
        bb = self.doc(
            job,
            self.raw.replace("AA17", "BB23")
            .replace(
                "5,REF,Printed reference books,4,PCS,98.50,9.55,10,1",
                "12,MAP,Paper maps,4,KG,88,3.99,4,0",
            )
            .replace("Total: GBP 98.50", "Total: GBP 88"),
        )
        # Independently compare all stages with the three source lines.
        expected = {
            "AA17": (
                aa,
                "132.5",
                [
                    (
                        5,
                        books["id"],
                        "Printed reference books",
                        4,
                        "PCS",
                        "98.5",
                        "9.55",
                        "10",
                        1,
                        self.cls["number"],
                        "4901991100",
                    ),
                    (
                        8,
                        maps["id"],
                        "Paper maps",
                        2,
                        "KG",
                        "34",
                        "1.65",
                        "2",
                        1,
                        map_class["number"],
                        "4901992200",
                    ),
                ],
            ),
            "BB23": (
                bb,
                "88",
                [
                    (
                        12,
                        maps["id"],
                        "Paper maps",
                        4,
                        "KG",
                        "88",
                        "3.99",
                        "4",
                        0,
                        map_class["number"],
                        "4901992200",
                    ),
                ],
            ),
        }

        def actual(rows, *, frozen=False):
            return sorted(
                [
                    (
                        int(r["position"]),
                        r["cargo_id" if frozen else "cargo"],
                        r["description"],
                        Decimal(r["quantity"]),
                        r["unit"],
                        str(r["price"]),
                        str(r["net"]),
                        str(r["gross"]),
                        int(r["packages"]),
                    )
                    + ((r["classification"], r["code"]) if frozen else ())
                    for r in rows
                ]
            )

        for ref, (doc, total, rows) in expected.items():
            d = self.align(e, doc)
            self.assertEqual(
                (d["reference"], d["issued"], d["currency"], d["total"]),
                (ref, self.date, "GBP", total),
            )
            self.assertEqual(d["document"], doc["id"])
            self.assertEqual(actual(d["items"]), [x[:-2] for x in rows])
            self.act(e, "invoice", dict(d, **self.note))
        self.assertCountEqual(
            [
                (inv.reference, inv.document_id, inv.proposal["revised"])
                for inv in TradeInvoice.objects.filter(entry_id=e["id"])
            ],
            [("AA17", aa["id"], False), ("BB23", bb["id"], False)],
        )
        self.assertEqual(self.extra(e)["issues"], [])
        self.act(e, "submit", self.note)
        self.act(e, "review", self.ok, 400)
        self.use(self.broker, self.workspace)
        self.act(e, "review", self.ok, 403)
        self.review(e)
        self.assertEqual(self.extra(e)["state"], "approved")
        v = EntryRevision.objects.get(entry_id=e["id"])
        path = e["link"][1:] + "/download/v1"
        self.call("get", path, {"version": 1}, 409)
        data = self.call("get", path, {"version": self.view(e)["version"]})
        for record in (v.payload, data["payload"]):
            self.assertEqual(
                (record["shipment"]["number"], record["flow"], record["jurisdiction"]),
                (job["number"], "import", "GB"),
            )
            self.assertCountEqual(
                [(c["pk"], c["sku"], c["weight"]) for c in record["cargo"]],
                [(books["id"], "REF", "10"), (maps["id"], "MAP", "6")],
            )
            self.assertCountEqual([inv["reference"] for inv in record["invoices"]], expected.keys())
            for inv in record["invoices"]:
                doc, total, rows = expected[inv["reference"]]
                self.assertEqual(
                    (inv["document"]["number"], inv["document"]["version"]),
                    (doc["number"], doc["version"]),
                )
                self.assertEqual(
                    (inv["issued"], inv["currency"], Decimal(inv["total"])),
                    (self.date, "GBP", Decimal(total)),
                )
                self.assertEqual(actual(inv["items"], frozen=True), rows)
        self.assertEqual(data["payload"], v.payload)
        self.assertEqual(data["sha256"], v.digest)
        self.use(self.member(Role.SALES), self.workspace)
        self.call("get", path, {"version": 4}, 403)
        self.use(self.owner, self.remote)
        self.call("get", path, {"version": 4}, 404)
        self.use(self.owner, self.workspace)
        job = Shipment.objects.get(pk=job["id"])
        for target in (Stage.CANCELLED, Stage.CLEARED, Stage.DELIVERED, Stage.CLOSED):
            with self.assertRaises(ValidationError):
                guard_step(job, target, self.today)
        guard_step(job, Stage.DEPARTED, self.today)
        learned = self.add("entries", {"shipment": self.job()["id"]}, 200, "plan")["preview"][
            "options"
        ][0]["values"]
        self.assertEqual(learned["office"], "HQ")

    def test_invoice_split_balances_and_replacement_preserves_prior_evidence(self):
        e = self.entry()
        doc = self.doc()
        original = dict(self.align(e, doc), **self.note)
        for key, value in [
            ("net", "11"),
            ("quantity", 0),
            ("price", "98.501"),
            ("gross", 11),
            ("packages", 2),
            ("method", "fallback"),
            ("method", "export"),
            ("preference", "P"),
        ]:
            bad = deepcopy(original)
            bad["items"][0][key] = value
            self.act(e, "invoice", dict(bad, correction="Original checked"), 400)
        first = deepcopy(original)
        first["items"][0].update(price="58.50", net="5", gross="6")
        first["total"] = "58.50"
        self.act(e, "invoice", first, 400)
        first["correction"] = "On a separate invoice"
        self.act(e, "invoice", first)
        self.act(e, "submit", self.note, 400)
        self.assertEqual(self.extra(e)["issues"][0][1], "quantity")
        second = self.doc(
            raw=f"发票号码：BB17\n开票日期：{self.date}\n币种：GBP\n货号|品名|成交数量|单位|单价|净重|毛重|件数\nREF|图书|2|PCS|20|3.99|4|0\n总金额：40.00"
        )
        d = self.align(e, second)
        self.assertEqual(d["items"][0]["price"], "40")
        self.assertEqual(d["items"][0]["packages"], "0")
        self.act(e, "invoice", dict(d, **self.note))
        self.approval(e)
        before = self.extra(e)
        self.act(e, "recall", dict(evidence="Amend line split"))
        replace = before["invoices"][1]["id"]
        amended = dict(self.align(e, second, replaced=replace), **self.note)
        amended["items"][0]["net"] = "3.8"
        self.act(e, "invoice", amended, 400)
        self.act(e, "invoice", dict(amended, correction="Reweighed"))
        self.approval(e)
        self.assertEqual(TradeInvoice.objects.count(), 3)
        self.assertEqual(EntryRevision.objects.last().status, "recalled")
        self.assertIn("3.99", str(self.view(e)))
        self.assertEqual(self.extra(e)["digests"][1:], before["digests"])
        self.assertEqual(
            EntryRevision.objects.first().payload["invoices"][1]["items"][0]["net"], "3.8"
        )

    def test_reject_stale_document_binding_and_change(self):
        e = self.entry()
        for bad in [
            self.doc(kind="other"),
            self.doc(self.job()),
            self.doc(raw="Pending", review=False),
        ]:
            self.act(e, "align", dict(document=bad["id"]), 400)
        doc = self.doc()
        p = self.align(e, doc)
        doc = self.redo(doc)
        self.act(e, "invoice", dict(p, **self.note), 409)
        self.invoice(e, doc)
        self.act(e, "submit", self.note)
        self.redo(doc)
        self.review(e, 400)
        self.review(e, result="decline")
        self.act(e, "submit", self.note, 400)
        self.invoice(e, doc, replaced=self.extra(e)["invoices"][0]["id"], correction="New original")
        self.act(e, "submit", self.note)
        self.act(self.cls, "withdraw", dict(evidence="New ruling"))
        self.review(e, 400)
        self.act(e, "recall", self.note)
        self.act(e, "void", self.note)
        self.assertFalse(Task.objects.filter(work_link=e["link"], completed_at=None).exists())

    def test_partial_claims_conflicts_and_lot_ties(self):
        job = self.job(packages=2, weight="20", volume="2")
        a = self.cargo(job, lot="A")
        b = self.cargo(job, lot="B")
        self.bind(self.cls, a)
        self.bind(self.cls, b)
        one = self.entry(job, partial=True)
        two = self.entry(job, partial=True)
        doc = self.doc(job)
        p = self.align(one, doc)
        self.assertNotIn("cargo", p["items"][0])
        p["items"][0]["cargo"] = a["id"]
        self.act(one, "invoice", dict(p, **self.note))
        self.approval(one)
        self.act(two, "invoice", dict(p, snapshot="", **self.note), 400)
        second = self.doc(job, self.raw.replace("AA17", "CC17"))
        d = self.align(two, second)
        self.assertEqual(d["items"][0]["cargo"], b["id"])
        d["items"][0]["cargo"] = a["id"]
        self.act(two, "invoice", dict(d, correction="Double check", **self.note), 400)
        self.invoice(two, second)
        self.approval(two)

    def test_export_is_separate_from_import_and_requires_current_evidence(self):
        self.tariff(code="RIVER-CN", jurisdiction="CN", flow="export")
        c = self.classify(jurisdiction="CN", flow="export")
        self.bind(c, self.cargo0)
        imp = self.approved()
        exp = self.entry(jurisdiction="CN", flow="export", party="Exporter")
        doc = self.doc(raw=self.raw.replace("AA17", "X-001"))
        p = self.align(exp, doc)
        self.assertEqual(p["items"][0]["method"], "export")
        self.act(exp, "invoice", dict(p, **self.note))
        self.approval(exp)
        self.assertNotEqual(self.extra(imp)["digests"], self.extra(exp)["digests"])
        self.call(
            "patch",
            f"cargo/{self.cargo0['id']}",
            dict(goods="Changed"),
            200,
            self.cargo0["version"],
        )
        for e in (imp, exp):
            self.act(e, "recall", self.note)
            self.act(e, "submit", self.note, 400)

    def test_field_conflicts_and_country_discrepancy_need_resolution(self):
        report = extract(
            "Invoice # 49\nDate: 2026-01-01\n币种：USD\nTotal: 2,347.00 GBP\nSKU  Qty  Unit Price\nX5  100  2.50"
        )
        self.assertEqual(report["rows"][0]["price"], "250")
        self.assertNotIn("currency", report["header"])
        self.assertTrue(report["issues"])
        e = self.entry()
        doc = self.doc(raw=self.raw.replace("SKU,", "SKU,Origin,").replace("REF,", "REF,US,"))
        d = dict(self.align(e, doc), **self.note)
        self.act(e, "invoice", d, 400)
        self.act(e, "invoice", dict(d, correction="Correction note on origin verified"))
        self.act(e, "submit", self.note)

    def filed_with_origin_certificate(self):
        from datetime import timedelta

        c = self.add(
            "certificates",
            dict(
                shipment=self.job0["id"],
                kind="preference",
                country="CN",
                jurisdiction="GB",
                applicant="Exporter",
                authority="Issuer",
                scheme="Training agreement",
                required_by=self.date,
            ),
        )
        plan = self.act(c, "plan")["preview"]["options"][0]["values"]
        plan["items"][0].update(invoice="AA17 / 5", criterion="Origin", evidence="Checked")
        self.act(c, "prepare", dict(plan, **self.note))
        self.review(c)
        self.act(c, "file", dict(at=self.when(-5), reference="R1", **self.note))
        proof = self.doc(kind="other", raw="Certificate 75")
        self.act(
            c,
            "reply",
            dict(
                at=self.when(-2),
                decision="issue",
                reference="CERT-75",
                signatory="Issuer",
                issued=str(self.today - timedelta(days=1)),
                effective=self.date,
                expires=self.expiry,
                document=proof["id"],
                **self.note,
            ),
        )
        self.use(self.broker, self.workspace)
        self.act(c, "confirm", self.note)
        self.use(self.owner, self.workspace)
        e = self.entry()
        d = self.align(e, self.doc())
        d["items"][0].update(preference="TEST", origin_proof=c["id"])
        self.act(e, "invoice", dict(d, **self.note))
        self.act(e, "submit", self.note)
        self.assertEqual(
            EntryRevision.objects.get().payload["invoices"][0]["items"][0]["origin_proof"][
                "reference"
            ],
            "CERT-75",
        )
        return c, e

    def test_deactivating_customs_preserves_the_filed_declaration_review(self):
        from .profiles import change_scope

        c, e = self.filed_with_origin_certificate()
        duties = DutySpan.objects.filter(workspace=self.workspace, resource="entry", target=e["id"])
        start = duties.get(until=None)
        self.assertEqual(start.capacity, "review")
        self.assertNotEqual(start.owner.user_id, self.owner.pk)
        change_scope(self.workspace, "supply", reason="No new customs work")
        self.call("get", f"responsibilities/entry/{e['id']}", status=404)
        self.assertEqual(self.workspace.retained_extensions, ["customs"])
        self.call("get", e["link"].lstrip("/"), status=404)
        self.act(c, "withdraw", dict(evidence="Issuer confirmed revocation"))
        self.assertTrue(
            Task.objects.filter(
                workspace=self.workspace,
                work_link=e["link"],
                source="declaration-evidence",
                completed_at=None,
            ).exists()
        )
        self.assertEqual(duties.get(until=None).phase, start.phase)
        self.assertTrue(inspect_office(self.workspace)["ok"])
        change_scope(self.workspace, "supply", "customs", reason="Review old filing")
        current = duties.get(until=None)
        self.assertEqual((current.phase, current.expected), (start.phase, start.expected))
        self.assertTrue(inspect_office(self.workspace)["ok"])
        self.review(e, 400)
        self.assertIn("申报依据已变化", str(self.view(e)))

    def test_preferential_certificate_scope_and_revocation_reopen_evidence(self):
        c, e = self.filed_with_origin_certificate()
        self.act(c, "withdraw", dict(evidence="Revoked"))
        self.review(e, 400)
        self.assertIn("申报依据已变化", str(self.view(e)))
        self.act(e, "recall", self.note)
        self.act(e, "void", self.note)
        self.assertFalse(Task.objects.filter(work_link=e["link"], completed_at=None).exists())
