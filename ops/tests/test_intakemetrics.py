# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check decision denominators and the changing state of each registered source."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.utils import timezone
from openpyxl import load_workbook

from ops.models import Audit, Payment, Remittance

from . import test_carrierchanges as carrier
from . import test_carrierproof as vessel
from . import test_creditnotes as credits
from . import test_questions as questions
from . import test_remitmail as remit
from .base import BusinessCase
from .test_payables import SourceCase
from .test_triage import Intake, email, mark


class RoutingReport(questions.Ask):
    checked = questions.Reporting.checked

    def report(self, **params):
        return self.call("get", "performance", dict(report="intake", **params))

    def totals(self, report, **expected):
        for name, amount in expected.items():
            self.assertEqual(
                report["current"]["measures"][name]["value"],
                str(amount) if amount is not None else None,
                name,
            )


class Decisions(RoutingReport, Intake, BusinessCase):
    def sample(self):
        accepted = email("RFQ from customer", "Please quote 15 pallets\nPrivate cargo contents")
        plan = self.read(accepted)
        self.assertEqual(plan["suggested"], "inbox")
        key = str(uuid4())
        choice = mark(plan, "inbox")
        a = self.send("inbox", accepted, code=201, key=key, **choice)
        self.assertEqual(self.send("inbox", accepted, code=201, key=key, **choice), a)
        self.send("inbox", accepted, code=409, **choice)
        first = "航班延误\nMAWB: 111-22220000"
        plan = self.read(first)
        self.send("inbox", first, code=400, subject="New enquiry", **mark(plan, "inbox"))
        b = self.send(
            "inbox",
            first,
            code=201,
            subject="New enquiry",
            **mark(plan, "inbox", "Sensitive override detail"),
        )
        user = self.member("ops")
        self.use(user, self.workspace)
        other = "航班计划待确认\nMAWB: 111-22224444"
        plan = self.read(other)
        self.assertIsNone(plan["suggested"])
        c = self.send(
            "carrier-notices", other, mode="air", code=201, **mark(plan, "air", "Expect a delay")
        )
        self.assertTrue(
            self.send("carrier-notices", other, mode="air", **mark(plan, "air", "Expect a delay"))[
                "duplicate"
            ]
        )
        self.use(self.owner, self.workspace)
        self.read("Please quote a shipper change")
        return a, b, c

    def test_receiving_a_reply_reopens_only_that_enquiry_and_preserves_the_workflow(self):
        a, b, _ = self.sample()
        for item in (a, b):
            self.call(
                "post",
                f"inbox/{item['id']}/review",
                dict(fields=item["fields"]),
                200,
                item["version"],
            )
        self.totals(self.report(), enquiries=2, waiting=1)
        self.call(
            "post",
            f"inbox/{a['id']}/reply",
            dict(
                evidence="Updated instructions",
                subject="Revised location",
                body="The delivery site has changed.",
            ),
            200,
            2,
        )
        self.totals(self.report(), enquiries=1, waiting=2, routed=3, adoption="50.00")
        restored = self.report(f_intake_progress="new")
        self.assertEqual([r["number"] for r in restored["results"]], [a["number"]])
        self.call("post", f"inbox/{b['id']}/archive", dict(reason="Customer withdrew"), 200, 2)
        self.totals(self.report(), enquiries=0, waiting=2, routed=3, changed=1)
        self.totals(self.report(f_intake_progress="archived"), enquiries=0, waiting=0, routed=1)

    def test_live_registration_denominator_date_source_and_bilingual_queries(self):
        a, b, c = self.sample()
        report = self.report()
        self.totals(
            report,
            routed=3,
            originals=3,
            offered=2,
            adopted=1,
            changed=1,
            manual=1,
            adoption="50.00",
            waiting=3,
            notices=0,
        )
        self.assertEqual(report["current"]["measures"]["adoption"]["denominator"], "2")
        self.assertEqual(
            {r["href"] for r in report["results"]},
            {f"/inbox/{a['id']}", f"/inbox/{b['id']}", f"/carrier-notices/{c['id']}"},
        )
        self.totals(self.report(f_intake_route="air"), routed=1, manual=1, adoption=None)
        self.totals(self.report(f_intake_hint="air"), routed=1, adoption="0.00", changed=1)
        self.totals(self.report(f_intake_medium="eml"), routed=1, adoption="100.00")
        self.totals(self.report(f_selection="manual"), waiting=1, adoption=None)
        for term, metric, value in (
            ("本月分办建议采纳率按办理用途", "adoption", "50.00"),
            ("来件办理数", "routed", "3"),
            ("unique intake sources this month", "originals", "3"),
            ("Intake overrides by suggested workflow", "changed", "1"),
            ("哪些来件还要处理", "waiting", "3"),
            ("无建议的来件数", "manual", "1"),
            ("intake adoption rate by processing status", "adoption", "50.00"),
        ):
            with self.subTest(term=term):
                result = self.ask(term, lang="en" if term.isascii() else "zh")
                args = self.checked(result, value)
                self.assertEqual((args["report"], args["metric"]), ("intake", metric))
                if metric == "changed":
                    self.assertEqual(args["group"], "intake_hint")
                    self.assertEqual(
                        [r["to"] for r in result["proof"]["records"]], [f"/inbox/{b['id']}"]
                    )
                    self.assertIn("Overridden", result["proof"]["records"][0]["note"])
                    self.assertIn("include=positive", result["proof"]["report"]["matching"])
                if metric == "manual":
                    self.assertEqual(
                        [r["to"] for r in result["proof"]["records"]],
                        [f"/carrier-notices/{c['id']}"],
                    )
                if metric == "adoption":
                    self.assertEqual(len(result["proof"]["records"]), 2)
        self.assertEqual(
            self.checked(self.ask("按办理进度", result), "50.00")["group"], "intake_progress"
        )
        # The report belongs to the registration day, including the very start of the office day.
        start = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")) - timedelta(days=7)
        boundary = datetime.combine(
            start, datetime.min.time(), ZoneInfo("Asia/Shanghai")
        ).astimezone(UTC)
        audit = Audit.objects.filter(
            workspace=self.workspace, resource="enquiry", action="route_inbound"
        )
        audit.filter(target=a["id"]).update(created_at=boundary)
        audit.filter(target=b["id"]).update(created_at=boundary - timedelta(microseconds=1))
        one = self.report(from_on=start, through=start)
        self.totals(one, routed=1, adoption="100.00")
        self.assertEqual(one["previous"]["measures"]["adoption"]["value"], "0.00")
        self.assertEqual(one["results"][0]["number"], a["number"])
        self.assertEqual(one["results"][0]["day"], str(start))

    def test_workbook_is_limited_to_permitted_decisions_and_contains_no_original_material(self):
        a, b, c = self.sample()
        self.use(self.member("manager"), self.workspace)
        raw = self.report(f_selection="changed", group="intake_route")
        params = dict(
            **raw["scope"], **raw["selection"], export="xlsx", lang="en", digest=raw["digest"]
        )
        result = self.client.get("/api/performance/", params)
        self.assertEqual(result.status_code, 200)
        book = load_workbook(BytesIO(b"".join(result.streaming_content)))
        lines = [str(x.value) for sheet in book for row in sheet.rows for x in row]
        self.assertIn(b["number"], lines)
        self.assertIn("Overridden", lines)
        self.assertIn("Air notice", lines)
        self.assertNotIn(a["number"], lines)
        self.assertNotIn(c["number"], lines)
        for secret in (
            "Private cargo contents",
            "Sensitive override detail",
            "111-22220000",
            *[r.changes["source"] for r in Audit.objects.filter(action="route_inbound")],
        ):
            self.assertNotIn(secret, str(lines))
            self.assertNotIn(secret, str(raw))
        self.call(
            "post",
            "performance/views",
            dict(
                title="Wrong scope", window="month", params=dict(report="intake"), audience="sales"
            ),
            400,
        )
        self.use(self.owner, self.remote)
        self.totals(self.report(), routed=0, adoption=None)
        for role in ("sales", "finance", "pricing", "auditor", "ops", "viewer"):
            self.use(self.member(role, username="test_" + role), self.workspace)
            self.assertNotIn(
                "intake",
                [v["key"] for v in self.call("get", "performance", dict(meta=1))["reports"]],
            )
            self.call("get", "performance", dict(report="intake"), 400)
            self.call("get", "performance", params, 400)
            self.ask("本月来件办理数", status=403)


class SupplierProgress(RoutingReport, Intake, SourceCase):
    def test_two_invoices_share_an_original_approval_return_and_archive_change_the_live_state(self):
        line = self.charge(direction="AP", item="Delivery")
        a = self.source(ref="IN-A").encode()
        b = self.source(ref="IN-B").encode()
        raw = email("Supplier invoices", "Review the two attachments", ("a.txt", a), ("b.txt", b))
        plan = self.read(raw)
        choice = mark(plan, "payable")
        p, q = [self.send("payables", raw, code=201, source_part=n, **choice) for n in (1, 2)]
        self.send("payables", raw, code=409, source_part=2, **choice)
        self.upload("other-filename.txt", a, 409)
        # A direct entry has no intake decision and must stay out of these counts.
        self.ingest(ref="IN-C")
        first = self.report()
        self.totals(first, routed=2, originals=1, adopted=2, waiting=2, posted=0)
        self.assertEqual(first["current"]["measures"]["originals"]["n"], 2)
        self.assertEqual(
            {r["href"] for r in first["results"]}, {f"/payables/{p['id']}", f"/payables/{q['id']}"}
        )
        self.assertEqual(len(self.ask("来件原件数")["proof"]["records"]), 1)
        proposal = self.match(p)
        result = self.submit(p, proposal, [line])
        pending = self.call("get", f"bills/{result['id']}")
        in_review = self.report(f_intake_progress="ap_review")
        self.totals(in_review, routed=1, waiting=1, posted=0)
        self.assertEqual(
            in_review["results"][0]["details"][0][1:], [pending["number"], f"/bills/{result['id']}"]
        )
        self.assertNotEqual(self.report()["digest"], first["digest"])
        self.call("get", "performance", dict(report="intake", digest=first["digest"]), 409)
        self.use(self.peer, self.workspace)
        returned = self.act(pending, "reject", reason="Check references")
        self.use(self.owner, self.workspace)
        self.totals(self.report(f_intake_progress="ap_returned"), routed=1, waiting=1, posted=0)
        self.act(returned, "cancel", reason="Rematch to original")
        self.totals(self.report(f_intake_progress="ap_new"), routed=2, waiting=2, posted=0)
        packet = self.call("get", f"payables/{p['id']}")
        new = self.submit(packet, self.match(packet), [line])
        pending = self.call("get", f"bills/{new['id']}")
        self.use(self.peer, self.workspace)
        self.act(pending, "approve")
        self.use(self.owner, self.workspace)
        self.totals(self.report(), routed=2, waiting=1, posted=1, originals=1, adoption="100.00")
        paid = self.report(f_intake_progress="ap_issued")
        self.assertEqual([r["number"] for r in paid["results"]], [p["number"]])
        self.assertEqual([x[2] for x in paid["results"][0]["details"]], [f"/bills/{new['id']}"])
        self.assertNotEqual(new["id"], result["id"])
        self.assertEqual(
            [x["label"] for x in self.ask("来件应付入账数")["proof"]["records"]], [p["number"]]
        )
        self.act_source(q, "archive", reason="Document sent for another account")
        self.totals(self.report(), routed=2, waiting=0, posted=1)
        self.totals(self.report(f_intake_progress="ap_archived"), routed=1, posted=0)


class PaymentProgress(RoutingReport, Intake, remit.BillingClient):
    act_on = remit.MailReview.act_on
    inspect = remit.MailReview.inspect
    source = remit.MailReview.source
    form = remit.MailReview.form
    confirm = remit.MailReview.confirm

    def test_a_routed_receipt_has_one_current_outcome_regardless_of_allocations_or_reversals(self):
        b = self.approved([self.charge(), self.charge(1)])
        source = self.source(b, amount="200.00")
        choice = mark(self.read(source), "remit")
        data = self.form(source)
        preview = self.inspect("assess", source, data)
        self.totals(self.report(), routed=0, offered=0)
        r = self.confirm(source, data, preview, **choice)
        path = f"receipts/{r['id']}"

        def check(expected, waiting=0, allocated=0, partial=0, reversed=0):
            ledger = self.call("get", path)
            self.assertEqual(ledger["state"], expected)
            report = self.report()
            self.totals(
                report,
                routed=1,
                adoption="100.00",
                waiting=waiting,
                allocated=allocated,
                partial=partial,
                reversed=reversed,
            )
            self.assertEqual(report["results"][0]["dimensions"]["intake_progress"]["key"], expected)
            self.assertEqual(report["results"][0]["href"], "/" + path)
            return report["digest"]

        signatures = {check("pending", waiting=1)}
        self.act_on(path)
        signatures.add(check("confirmed", allocated=1))
        part = Payment.objects.get(amount="34.22")
        self.call(
            "post",
            f"charges/{part.charge_id}/reverse",
            dict(payment=part.pk, reason="Reconcile the second allocation"),
            version=part.charge.version,
        )
        signatures.add(check("partial", partial=1))
        rem = Remittance.objects.get()
        self.call(
            "post",
            f"remittances/{rem.pk}/reverse",
            dict(reason="Bank correction"),
            version=rem.version,
        )
        signatures.add(check("reversed", reversed=1))
        self.assertEqual(len(signatures), 4)
        self.checked(self.ask("来件报付全额冲回数"), "1")
        empty = self.ask("intake payments fully allocated", lang="en")
        self.checked(empty, "0")
        self.assertFalse(empty["proof"]["records"])


class NoticeProgress(RoutingReport, Intake, carrier.ChangeCase):
    def test_correcting_the_carrier_desk_preserves_the_original_decision_across_both_changes(self):
        body = "Flight delayed NT001 / shipment withheld"
        plan = self.read(body)
        self.assertEqual(plan["suggested"], "air")
        row = self.receive(body, **mark(plan, "air"))
        first = self.report()
        self.totals(first, routed=1, adoption="100.00", waiting=1)
        row = self.edit(
            row,
            "decide",
            operation="reroute",
            mode="ocean",
            reason="Ocean service needs the notice",
        )
        cross = self.report()
        self.totals(cross, routed=1, adoption="100.00", changed=0, waiting=1)
        self.assertNotEqual(first["digest"], cross["digest"])
        live = self.ask("承运通知改分差异数按当前用途")
        self.assertEqual(self.checked(live, "1")["group"], "intake_current")
        self.assertIn("空运通知 → 水运通知", live["proof"]["records"][0]["note"])
        self.totals(
            self.report(f_intake_current="ocean", f_intake_route="air"), rerouted=1, routed=1
        )
        self.totals(self.report(f_intake_current="air"), routed=0, adoption=None)
        row = self.edit(
            row, "decide", operation="reroute", mode="air", reason="Flight change is confirmed"
        )
        self.totals(self.report(f_intake_current="air"), routed=1, adoption="100.00", rerouted=0)
        self.edit(row, "decide", operation="dismiss", reason="No action depends on this flight")
        self.totals(self.report(), routed=1, adoption="100.00", rerouted=0, waiting=0, notices=0)

    def test_applied_once_to_two_masters_while_distinguishing_pending_and_finished(self):
        first, _ = self.sea()
        last, _ = self.sea("GLL-302")
        body = f"Vessel Pacific Glory\nVoyage 996E\nRevised ETA {self.day(33)}"
        plan = self.read(body)
        self.assertEqual(plan["suggested"], "ocean")
        row = self.receive(body, "ocean", **mark(plan, "ocean"))
        self.totals(self.report(f_intake_route="ocean"), routed=1, waiting=1, notices=0)
        for target, more, progress in ((first, True, "more"), (last, False, "posted")):
            data = self.instruction(row, target)
            options = self.compare(row, target)["fields"][2]["options"]
            data["choices"]["eta"] = dict(method="source", index=options[0]["index"])
            data.update(reason="Checked each master", more=more)
            row = self.apply(row, data, self.edit(row, "preview", **data))
            status = self.report(f_intake_progress=progress)
            self.totals(status, routed=1, waiting=int(more), notices=1, originals=1)
            self.assertEqual(status["results"][0]["href"], f"/carrier-notices/{row['id']}")
        self.edit(row, "decide", operation="reopen", reason="Another sailing to check")
        self.totals(self.report(), routed=1, waiting=1, notices=1)


class NoteProgress(RoutingReport, Intake, credits.EarningsCase):
    billed = credits.Credits.billed
    step = credits.Credits.step
    packet = credits.Credits.packet
    match = credits.Credits.match
    submit_note = credits.Credits.send
    vote = credits.Credits.vote

    def test_a_supplier_credit_is_not_a_second_invoice_and_needs_approval(self):
        self.billed()
        text = "\n".join(
            [
                "供应商：" + self.party,
                "贷项通知单号：CN-1",
                "原发票号：EXT01",
                "贷项日期：" + self.date(),
                "币种：USD",
                self.jobs[0]["number"] + " | Cartage | -22 | -2",
                "冲减合计：-22",
                "税额合计：-2",
            ]
        )
        plan = self.read(text)
        packet = self.send(
            "payables",
            text,
            code=201,
            kind="credit",
            **mark(plan, "payable", "Verified supplier credit"),
        )
        self.assertEqual(packet["kind"], "credit")
        self.submit_note(packet)
        self.totals(
            self.report(f_intake_progress="credit_pending"),
            routed=1,
            waiting=1,
            posted=0,
            credited=0,
        )
        ready = self.packet(packet)
        self.vote(ready, status=403)
        self.use(self.peer, self.workspace)
        self.vote(ready)
        self.use(self.owner, self.workspace)
        self.totals(self.report(), routed=1, waiting=0, posted=0, credited=1)


class PortProgress(RoutingReport, carrier.NoticeClient, vessel.OceanAdviceCase):
    check = vessel.VesselInbox.check
    post = vessel.VesselInbox.post
    loaded_import = vessel.VesselInbox.loaded_import
    call_at = vessel.VesselInbox.call_at
    selection = vessel.VesselInbox.selection
    publish = vessel.VesselInbox.publish

    def test_a_vessel_receipt_contributes_once_across_multiple_events(self):
        self.loaded_import()
        original = f"MBL BELL-M-301\nVessel: Core\n航次: NW39\nATD CNSHA: {self.when(-341)}\n实际到港 DEHAM：{self.when(-8)}"
        plan = self.call("post", "studio/triage", {"body": original})
        self.assertEqual(plan["suggested"], "ocean")
        row = self.receive(original, "ocean", **mark(plan, "ocean"))
        self.totals(self.report(), waiting=1, notices=0)
        for index in (0, 1):
            current = self.detail(row)
            data = self.selection(current, index=index, more=not index)
            checked = self.edit(current, "check-call", **data)
            self.publish(current, data, checked)
            self.totals(self.report(), waiting=1 - index, notices=1, routed=1, originals=1)
