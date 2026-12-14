# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import date, timedelta
from decimal import Decimal

from ops.dwell.models import PortInvoice
from ops.models import Charge, Role

from .contracts import calendar
from .test_dwell import DwellCase


class InvoiceTesting(DwellCase):
    def back(self, a, version=1):
        v = self.view(a)["version"]
        response = self.client.get(f"/api{a['link']}/download/v{version}/", dict(version=v))
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def posting(self, a, entry):
        return dict(
            inspection=entry["signature"],
            evidence="Checked supporting documentation and statements",
        )

    def source(self, info, **kw):
        x = dict(info, **kw)
        return self.create(
            "payables",
            dict(
                text="\n".join(
                    [
                        f"供应商：{x['party']}",
                        f"Invoice No: {x['invoice']}",
                        f"开票日期：{x['issued']}",
                        f"Due date: {x['due']}",
                        "Currency: USD",
                        f"{x['bills']} | Demurrage | {x['net']} | 0",
                        f"Grand total: USD {x['net']}",
                    ]
                )
            ),
        )

    def test_structural_discrepancies_and_missing_values_are_retained_without_a_payable(self):
        a = self.precheck()
        blank = self.enter(a, dict(received=self.date(-1), evidence="Only cover received"))
        self.assertTrue(blank["held"])
        self.assertIn("invoice", blank["issues"])
        self.assertIn("gross", blank["issues"])
        self.assertIsNone(blank["file_by"])
        d = self.invoice_fields(a)
        bands = d["bands"]
        mixed = self.enter(
            a,
            dict(
                d,
                bills="Unrelated," + d["bills"],
                unit="CSQU0000000",
                port="CNSHA",
                party="Other Inc",
                agreement="3X",
                rule="3",
                free=5,
                free_end=self.date(-40),
                net="88.00",
                currency="CNY",
                liability="",
                procedure="no site",
                bands=[*bands[:-1], dict(bands[0], rate="2.95")],
            ),
        )
        for k in (
            "unit",
            "port",
            "bills",
            "party",
            "agreement",
            "rule",
            "free",
            "free_end",
            "net",
            "currency",
            "liability",
            "procedure",
            "periods",
            "missing",
            "rates",
            "gross",
        ):
            self.assertIn(k, mixed["issues"])
        self.assertNotIn("post", [v["code"] for v in self.view(a)["commands"]])
        self.act(a, "post", self.posting(a, mixed), 400)
        outside = self.enter(a, dict(d, bands=[*bands, dict(first=self.date(-50), rate="0")]))
        self.assertIn("outside", outside["issues"])
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(len(self.back(a)["inspections"]), 3)
        self.assertEqual(self.back(a)["inspections"][-1]["signature"], blank["signature"])
        self.assertEqual(PortInvoice.objects.count(), 3)

    def test_ap_original_and_ocr_corrections_trace_to_the_checked_statement(self):
        a = self.precheck()
        d = self.invoice_fields(a)
        source = self.source(d, net="10.00")
        preview = self.act(a, "read-invoice", dict(packet=source["id"]))["preview"]
        before = preview["options"][0]["values"]
        self.assertEqual(before["net"], "10.00")
        data = dict(before, **d)
        self.act(a, "inspect", data, 400)
        data["changed"] = "Supplier statement confirms total"
        record = self.enter(a, data)
        self.assertFalse(record["held"])
        self.assertEqual(record["source"]["values"]["net"], "10.00")
        self.assertEqual(Decimal(record["observed"]["net"]), Decimal(d["net"]))
        endpoint = f"payables/{source['id']}"
        locked = self.call("get", endpoint)
        self.assertTrue(locked["linked"])
        self.assertEqual(locked["inspections"][0]["id"], a["id"])
        self.assertGreater(locked["version"], source["version"])
        self.call("post", endpoint + "/archive", dict(reason="Duplicate"), 400, locked["version"])
        self.call(
            "post", endpoint + "/match", dict(document=locked["extracted"]), 400, locked["version"]
        )
        self.act(a, "inspect", data, 409)
        self.reviewer()
        self.act(a, "post", self.posting(a, record))
        self.assertEqual(Charge.objects.get().invoice, d["invoice"])
        self.assertEqual(Charge.objects.get().amount, Decimal(d["net"]))
        self.assertEqual(self.extra(a)["invoice"]["inspection"], 1)
        self.assertEqual(self.back(a)["inspections"][0]["source"]["checksum"], source["checksum"])
        self.use(self.member(Role.SALES), self.workspace)
        self.assertIsNone(self.extra(a)["inspection"])
        self.assertNotIn("Supplier statement", str(self.view(a)))
        self.assertFalse(self.back(a)["inspections"])
        self.assertNotIn("conformity", self.back(a)["invoice"])
        self.call("get", endpoint, status=403)
        self.use(self.owner, self.remote)
        self.call("get", a["link"].lstrip("/"), status=404)
        self.call("get", endpoint, status=404)

    def test_ordinary_carrier_clock_corrections_and_intervals_use_the_last_charge_day(self):
        a = self.precheck("fmc", side="AR", start=-40, end=-33)
        x = self.extra(a)["calculation"]
        deadline = date.fromisoformat(x["last_charge"]) + timedelta(days=30)
        d = self.invoice_fields(a, issued=str(deadline))
        bands = d["bands"]
        combined = []
        for row in bands:
            if combined and combined[-1]["rate"] == row["rate"]:
                combined[-1]["last"] = row["first"]
            else:
                combined.append(row.copy())
        self.assertLess(len(combined), len(bands))
        original = self.enter(a, dict(d, bands=combined))
        self.assertFalse(original["issues"])
        self.assertEqual(original["issue_by"], str(deadline))
        late = self.enter(
            a,
            dict(
                d,
                issued=str(deadline + timedelta(days=1)),
                party_correction="Correct payer after review",
            ),
        )
        self.assertIn("issue_by", late["issues"])
        self.assertFalse(Charge.objects.exists())
        clean = self.enter(a, dict(d, party_correction="Correction on day thirty"))
        self.reviewer()
        self.act(a, "post", self.posting(a, original), 409)
        self.act(a, "post", self.posting(a, clean))
        self.assertEqual(Charge.objects.get().direction, "AR")
        self.assertEqual(len(self.back(a)["inspections"]), 3)

    def test_discrepancy_cannot_be_reused_after_assessment_replacement(self):
        a = self.precheck()
        first = self.enter(a, self.invoice_fields(a))
        correction = self.act(a, "copy-invoice")["preview"]["options"][0]["values"]
        self.assertFalse(correction["evidence"])
        self.assertEqual(correction["invoice"], first["invoice"])
        self.act(a, "reopen", dict(evidence="New rate basis"))
        self.confirm(a)
        self.assertIsNone(self.extra(a)["inspection"])
        self.act(a, "post", self.posting(a, first), 400)
        self.assertEqual(self.back(a)["inspections"][0]["signature"], first["signature"])
        self.assertFalse(self.back(a, 2)["inspections"])

    def test_export_earliest_return_zero_free_time_requires_explicit_evidence(self):
        self.lane.update(origin="USLAX", destination="DEHAM")
        self.service = self.sailing()
        u = self.ready_unit(self.confirmed(self.job()))
        us = self.add("calendars", calendar("LAE", "US", "America/Los_Angeles"))
        a = self.assess(
            u,
            self.tariff(
                location="USLAX", calendar=us["id"], start_event="earliest", stop_event="contract"
            ),
            regime="fmc",
            side="AR",
        )
        self.act(a, "anchors", self.changes(start=self.date(-7), end=self.date(-3)))
        self.confirm(a)
        d = self.invoice_fields(a)
        missing = self.enter(a, dict(d, no_free="", earliest=self.date(-8)))
        self.assertIn("no_free", missing["issues"])
        self.assertIn("earliest", missing["issues"])
        self.assertNotIn("port", missing["observed"])
        complete = self.enter(a, d)
        self.assertFalse(complete["issues"])
        self.assertEqual(complete["issue_by"], self.date(27))
        self.reviewer()
        self.act(a, "post", self.posting(a, complete))
        self.assertEqual(Charge.objects.get().direction, "AR")

    def test_reclaimed_packet_needs_a_change_and_shows_its_actual_status(self):
        a = self.precheck()
        d = self.invoice_fields(a)
        source = self.source(d)

        def materialize(item):
            return dict(
                self.act(a, "read-invoice", dict(packet=item["id"]))["preview"]["options"][0][
                    "values"
                ],
                **d,
                changed="Invoice read against signed original",
            )

        original = self.enter(a, materialize(source))
        self.assertFalse(original["held"])
        self.act(a, "inspect", materialize(source), 400)
        newer = self.source(d, net="60.00")
        after = self.enter(a, materialize(newer))
        self.assertFalse(after["held"])
        self.assertEqual(after["edition"], 2)
        for item, status in ((source, False), (newer, True)):
            record = self.call("get", f"payables/{item['id']}")
            self.assertEqual(record["inspections"][0]["current"], status)
            self.assertTrue(record["linked"])
        self.reviewer()
        self.act(a, "post", self.posting(a, original), 409)
        entry = PortInvoice.objects.get(edition=2)
        entry.document["evidence"] = "Different edition"
        entry.save(update_fields=["document"])
        self.act(a, "post", self.posting(a, after), 409)
        self.assertFalse(Charge.objects.exists())

    def test_checked_single_charge_statement_excludes_prior_manual_invoice(self):
        a = self.precheck()
        d = self.invoice_fields(a)
        source = self.source(d)
        suggested = self.act(a, "read-invoice", dict(packet=source["id"]))["preview"]["options"][0][
            "values"
        ]
        match = self.enter(a, dict(suggested, **d, changed="Reference verified"))
        job = self.extra(a)["calculation"]["jobs"][0]["job"]
        Charge.objects.create(
            workspace=self.workspace,
            number="AP-100",
            shipment_id=job,
            direction="AP",
            item="Origin",
            party=d["party"],
            currency="USD",
            amount="20",
            invoice=d["invoice"].lower(),
            state="invoiced",
        )
        self.reviewer()
        self.act(a, "post", self.posting(a, match), 409)
        self.assertEqual(Charge.objects.count(), 1)
