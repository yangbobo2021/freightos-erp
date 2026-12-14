# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import date, timedelta
from decimal import Decimal

from ops.dwell.followup import CHECK, CLAIM, VERIFY
from ops.dwell.models import Assessment, FeeDispute, PortInvoice
from ops.models import Charge, Membership, Role, Task
from ops.teamwork.access import requirements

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
                        *x.get("extra_lines", []),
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

    def active(self, a, kind):
        items = Task.objects.filter(
            workspace=self.workspace, work_link=a["link"], managed=True, completed_at=None
        )
        if kind is None:
            self.assertFalse(items.exists())
            return None
        row = items.get()
        self.assertEqual(row.source, kind)
        return row

    def claim_input(self, **change):
        return dict(
            dict(
                reference="D1",
                subject="Invoice issue",
                amount="12.00",
                evidence="Received application",
                raised=self.date(-1),
            ),
            **change,
        )

    def test_excess_before_posting_and_independent_work_items_leave_net_unchanged(self):
        a = self.precheck()
        d = self.invoice_fields(a, issued=self.date(-25), received=self.date(-23))
        actual = Decimal(d["net"])
        held = self.enter(a, dict(d, net=str(actual * 3)))
        check = self.active(a, CHECK)
        who = Membership.objects.get(workspace=self.workspace, user=self.owner)
        self.assertEqual(check.owner_id, who.pk)
        self.assertEqual(requirements(check).operation, "inspect")
        self.assertNotIn(d["invoice"], check.notes)
        self.assertEqual(str(check.due_on), self.date(5))
        self.act(a, "extend-window", dict(through=self.date(7), evidence="Written agreement"))
        later = self.active(a, CHECK)
        self.assertEqual(later.pk, check.pk)
        self.assertEqual(str(later.due_on), self.date(7))
        self.assertGreater(later.version, check.version)
        base = self.claim_input(amount=str(actual * 2), filed=self.date(-16), raised=self.date(-12))
        self.act(a, "dispute", dict(base, amount=str(actual * 4)), 400)
        self.act(a, "dispute", dict(base, filed=self.date(-10)), 400)
        self.act(a, "dispute", base)
        duty = self.active(a, CLAIM)
        self.assertEqual(str(duty.due_on), self.date(18))
        self.assertIn(who.pk, requirements(duty).blocked)
        claim = FeeDispute.objects.get()
        self.assertEqual(claim.inspected.edition, held["edition"])
        self.assertEqual(str(claim.file_by), self.date(7))
        self.act(a, "extend", dict(through=self.date(21), evidence="Both parties agreed"))
        self.assertEqual(str(self.active(a, CLAIM).due_on), self.date(21))
        reply = dict(attempted=self.date(-4), evidence="Contact with billing office")
        self.act(a, "attempt", dict(reply, attempted=self.date(-13)), 400)
        self.act(a, "attempt", dict(reply, attempted=self.date(1)), 400)
        self.act(a, "attempt", reply)
        self.act(a, "attempt", reply, 400)
        self.assertEqual(self.active(a, CLAIM).pk, duty.pk)
        self.assertEqual(self.extra(a)["claims"][0]["attempts"][0]["deadline"], self.date(21))
        decision = dict(
            answered=self.date(-2),
            correction=str(actual * 2),
            reduction=0,
            evidence="Correct excess only",
        )
        self.act(a, "resolve", decision, 400)
        self.reviewer()
        self.act(a, "resolve", dict(decision, answered=self.date(-5)), 400)
        self.act(a, "resolve", dict(decision, reduction=10), 400)
        self.act(a, "resolve", decision)
        self.assertEqual(str(self.active(a, CHECK).due_on), self.date(7))
        record = self.back(a)["claims"][0]
        self.assertEqual(Decimal(record["correction"]), actual * 2)
        self.assertEqual(Decimal(record["reduction"]), 0)
        self.assertFalse(Charge.objects.exists())
        self.author()
        clean = self.enter(a, d)
        self.assertEqual(self.extra(a)["filing_deadline"], self.date(5))
        review = self.active(a, VERIFY)
        self.assertIn(who.pk, requirements(review).blocked)
        self.assertNotIn(Role.PRICING, requirements(review).roles)
        self.reviewer()
        self.act(a, "post", self.posting(a, clean))
        self.active(a, None)
        self.assertEqual(Charge.objects.get().amount, actual)
        self.assertEqual(self.back(a)["extensions"][0]["inspection"], 1)
        self.assertEqual(self.back(a)["claims"][0]["inspection"], 1)

    def test_late_receipt_does_not_replace_real_filing_or_unfreeze_after_an_attempt(self):
        a = self.precheck("fmc", start=-70, end=-62)
        item = self.enter(a, self.invoice_fields(a, issued=self.date(-55), received=self.date(-54)))
        self.reviewer()
        self.act(a, "post", self.posting(a, item))
        self.author()
        for n, (day, status) in enumerate(
            ((-25, "on_time"), (None, "receipt_late"), (-24, "late"))
        ):
            self.act(
                a,
                "dispute",
                self.claim_input(
                    reference="AP" + str(n),
                    filed=self.date(day) if day else None,
                    raised=self.date(-23),
                ),
            )
            case = self.extra(a)["claims"][0]
            self.assertEqual(case["filing_status"], status)
            self.assertEqual(case["file_by"], self.date(-25))
            self.assertEqual(case["reply_by"], self.date(7))
            self.act(a, "attempt", dict(attempted=self.date(-21), evidence="Private reference"))
            c = Charge.objects.get()
            self.assertTrue(self.call("get", f"charges/{c.pk}")["origin"]["held"])
            self.reviewer()
            self.act(a, "resolve", dict(answered=self.date(-3), reduction=0, evidence="Denied"))
            self.author()
            self.active(a, None)
        self.assertEqual(len(self.back(a)["claims"]), 3)
        self.use(self.member(Role.SALES), self.workspace)
        self.assertFalse(self.back(a)["claims"])
        self.assertNotIn("Private reference", str(self.view(a)))

    def test_upstream_notice_ties_both_invoices_and_occurs_once_for_the_edition(self):
        ap = self.precheck("fmc")
        pay = self.invoice_fields(
            ap, issued=self.date(-32), received=self.date(-31), invoice="AP-746"
        )
        self.enter(ap, dict(pay, contact=""))
        row = Assessment.objects.get(pk=ap["id"])
        ar = self.assess({"id": row.unit_id}, {"id": row.tariff_id}, side="AR", regime="nvocc")
        self.act(ar, "anchors", self.changes(start=self.date(-50), end=self.date(-42)))
        self.confirm(ar)
        due = self.invoice_fields(
            ar,
            invoice="AR-42",
            upstream=pay["invoice"],
            issued=self.date(-24),
            received=self.date(-23),
        )
        match = self.enter(ar, due)
        self.reviewer()
        self.act(ar, "post", self.posting(ar, match))
        self.author()
        self.act(ar, "dispute", self.claim_input(raised=self.date(-20)))
        case = FeeDispute.objects.get()
        self.assertNotIn("pass-notice", [item["code"] for item in self.view(ar)["commands"]])
        notice = dict(
            upstream=pay["invoice"],
            downstream=due["invoice"],
            dual_role=True,
            request=case.reference,
            case=case.pk,
            received=self.date(-20),
            notified=self.date(-19),
            through=self.date(28),
            evidence="Both role and notice records",
        )
        for bad in [
            dict(dual_role=False),
            dict(downstream="AR-99"),
            dict(received=self.date(-18)),
            dict(notified=self.date(-21)),
            dict(notified=self.date(2)),
            dict(upstream="AP-X"),
            dict(through=self.date(27)),
        ]:
            self.act(ap, "pass-notice", dict(notice, **bad), 400)
        self.act(ap, "pass-notice", notice)
        self.assertEqual(str(self.active(ap, CHECK).due_on), self.date(28))
        self.act(ap, "pass-notice", dict(notice, through=self.date(58)), 400)
        self.act(
            ap, "extend-window", dict(through=self.date(29), evidence="Another day by agreement")
        )
        ext = self.back(ap)["extensions"]
        self.assertEqual([i["kind"] for i in ext], ["notice", "agreement"])
        self.assertEqual(ext[0]["related"], ar["id"])
        self.assertEqual(str(self.active(ap, CHECK).due_on), self.date(29))
        self.assertEqual(str(self.active(ar, CLAIM).due_on), self.date(10))
        self.reviewer()
        self.act(ap, "void", dict(evidence="Invoice withdrawn"))
        self.active(ap, None)
        self.active(ar, CLAIM)

    def test_bilingual_conflicts_and_ambiguous_values_never_copy_the_approved_calculation(self):
        a = self.precheck()
        d = self.invoice_fields(a)
        lines = [
            "箱号：" + d["unit"],
            "Container number: QHSU6578932",
            "Free time: 2 calendar days",
            "免费天数：3 天",
            "免费起日：03/06/2026",
            "可提箱日：" + d["earliest"],
            "Earliest return: " + self.date(-7),
            "计费区间：" + self.date(-48) + " 至 " + self.date(-47) + " 每日 USD 13.01",
            "Charge period: " + self.date(-46) + " to " + self.date(-42) + " @ EUR 41.15/day",
            "Dispute URL: available on request",
            "Contact: recorded by carrier",
            "Reply: 30 days",
            "Dispute period: 30 business days",
            "Total: USD 10.00",
            "Non-contribution certification: issuing party's statement",
        ]
        original = self.source(d, extra_lines=lines)
        preview = self.act(a, "read-invoice", dict(packet=original["id"]))["preview"]["options"][0]
        suggested = preview["values"]
        unresolved = {"unit", "free", "free_start", "bands", "procedure", "window", "net"}
        self.assertTrue(unresolved.isdisjoint(suggested))
        self.assertEqual(suggested["earliest"], d["earliest"])
        self.assertNotIn("contribution", suggested)
        self.assertNotIn("agreement", suggested)
        self.assertIn("QHSU6578932", str(preview["sections"]))
        data = dict(suggested, **d)
        self.act(a, "inspect", data, 400)
        record = self.enter(
            a, dict(data, changed="Checked conflicting headers, dates, rates and total")
        )
        evidence = record["source"]
        self.assertEqual(set(evidence["ambiguous"]), unresolved)
        self.assertEqual(evidence["lines"][-1]["excerpt"], "Total: USD 10.00")
        self.assertEqual(
            [line["line"] for line in evidence["lines"] if line["field"] == "unit"], [8, 9]
        )
        self.assertFalse(record["held"])
        self.reviewer()
        self.act(a, "post", self.posting(a, record))
        self.assertEqual(self.back(a)["inspections"][0]["source"]["lines"], evidence["lines"])

    def test_original_rates_stay_observed_even_when_higher_than_the_contract(self):
        a = self.precheck()
        d = self.invoice_fields(a)
        one = f"收费区间：{self.date(-48)} 至 {self.date(-47)} 每天 15.01"
        two = f"Rate period: {self.date(-46)} to {self.date(-42)} @ USD 41.15/day"
        p = self.source(d, extra_lines=[one, two, "免费天数：2 自然日", "Port of discharge: USLAX"])
        preview = self.act(a, "read-invoice", dict(packet=p["id"]))["preview"]["options"][0][
            "values"
        ]
        self.assertEqual(preview["bands"][0]["rate"], "15.01")
        self.assertEqual(preview["free"], 2)
        self.assertEqual(preview["port"], "USLAX")
        values = dict(d, **preview)
        seen = self.enter(a, values)
        self.assertIn("rates", seen["issues"])
        self.assertIn("gross", seen["issues"])
        self.assertFalse(Charge.objects.exists())
        correction = self.act(a, "copy-invoice")["preview"]["options"][0]["values"]
        replacement = [dict(correction["bands"][0], rate="13.01"), *correction["bands"][1:]]
        updated = dict(correction, bands=replacement, evidence="Staff verified")
        self.act(a, "inspect", updated, 400)
        clean = self.enter(
            a, dict(updated, changed="Rate verified on original image and issuer amendment")
        )
        self.assertFalse(clean["held"])
        self.assertEqual(clean["source"]["values"]["bands"][0]["rate"], "15.01")
        self.assertEqual(Decimal(clean["observed"]["bands"][0]["rate"]), Decimal("13.01"))
