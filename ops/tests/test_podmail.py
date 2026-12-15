# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An original proof, a reviewed posting and the actual handover remain distinct."""

from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.billing.models import FreightBill
from ops.carriage.models import CarrierEvent, CarrierOrder
from ops.models import Audit, Leg, Membership, Milestone, Role, Shipment
from ops.notices.models import CarrierNotice, ProofPosting, ProofReading

from . import test_questions as questions
from .test_carriage import CarriageCase
from .test_profit import values
from .test_triage import Intake, email, mark


class MailCase(Intake, CarriageCase):
    def final_mile(self, name="AW-A", tracking="FL-A", mode="air"):
        job = self.job(mode, "import", True, mbl=name)
        order = self.add("carrier-orders", self.data("Final"))
        self.move(order, "send", 1, person="Terminal")
        self.move(order, "accept", 2, tracking=tracking)
        for stage in ("booked", "departed", "arrived", "cleared"):
            self.advance(stage)
        self.pickup(order)
        return job, order

    def letter(self, r, ref="CN-254", pcs=7, at=10, who="J. Chan"):
        return "\n".join(
            [
                "凭单号：" + ref,
                "承运委托号：" + r["number"],
                "实收件数：" + str(pcs) + " 件",
                "签收人：" + who,
                "签收时间：" + self.at(at),
            ]
        )

    def save(self, raw, route=True):
        picked = {}
        if route:
            info = self.read(raw)
            self.assertEqual(info["suggested"], "pod")
            picked = mark(info, "pod")
        rec = self.send("carrier-notices", raw, code=201, mode="pod", **picked)
        self.base = f"carrier-notices/{rec['id']}"
        self.assertFalse(rec["duplicate"])
        return self.view_notice()

    def view_notice(self):
        return self.call("get", self.base)

    def choice(self, row, **kw):
        return dict(
            row=row["key"], order=row["match"]["id"], revision=row["match"]["version"], **kw
        )

    def prepare(self, doc, items, code=200, more=False):
        self.data_in = dict(items=items, evidence="Compared against delivery record", more=more)
        self.v = doc["version"]
        result = self.call("post", self.base + "/check-pod", self.data_in, code, self.v)
        if code == 200:
            self.confirmed = dict(self.data_in, checked=True, signature=result["signature"])
            return result["proposal"]

    def confirm(self, code=201, data=None, key=None):
        return self.call(
            "post",
            self.base + "/confirm-pod",
            data or self.confirmed,
            code,
            self.v,
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def actual(self, job, order, n, state):
        self.assertEqual(Shipment.objects.get(pk=job["id"]).stage, state)
        obj = CarrierOrder.objects.get(pk=order["id"])
        self.assertEqual(obj.received, n)
        self.assertEqual(
            sum(obj.history.filter(action="receive").values_list("pieces", flat=True)), n
        )


class MailHandover(MailCase):
    def test_air_import_two_real_receipts_in_one_email_require_confirmation(self):
        j, r = self.final_mile()
        late = self.letter(r, ref="P-2", pcs=5, at=12, who="周欣")
        early = self.letter(r, ref="P-1", pcs=2, at=9)
        raw = email(
            "Proof of delivery",
            "See both attachments",
            ("last.txt", late.encode()),
            ("first.txt", early.encode()),
        )
        doc = self.save(raw)
        self.assertEqual(doc["checksum"], sha256(raw).hexdigest())
        self.assertEqual(self.get_file(self.base + "/original"), raw)
        self.assertEqual((doc["state"], doc["mode"], doc["applied"]), ("open", "pod", 0))
        rows = doc["pod"]["rows"]
        self.assertEqual([x["values"]["receipt"] for x in rows], ["P-2", "P-1"])
        self.assertEqual([x["section"] for x in rows], [2, 3])
        self.assertEqual([x["marks"]["pieces"]["line"] for x in rows], [3, 3])
        plan = self.prepare(doc, [self.choice(x) for x in rows])
        self.assertEqual(
            [
                (x["receipt"], x["before"], x["after"], x["remaining"], x["stage"])
                for x in plan["entries"]
            ],
            [("P-1", 0, 2, 5, ""), ("P-2", 2, 7, 0, "delivered")],
        )
        self.actual(j, r, 0, "cleared")
        self.confirm(409, dict(self.confirmed, checked=False))
        self.actual(j, r, 0, "cleared")
        key = str(uuid4())
        result = self.confirm(key=key)
        self.assertEqual(self.confirm(key=key), result)
        self.confirm(409)
        self.actual(j, r, 7, "delivered")
        self.assertEqual(
            list(
                CarrierEvent.objects.filter(order_id=r["id"], action="receive").values_list(
                    "person", "receipt", "pieces"
                )
            ),
            [("J. Chan", "P-1", 2), ("周欣", "P-2", 5)],
        )
        self.assertEqual(
            Milestone.objects.filter(shipment_id=j["id"], stage="delivered").count(), 1
        )
        after = self.view_notice()
        self.assertEqual((after["state"], after["applied"]), ("posted", 2))
        self.assertEqual([x["receipt"] for x in after["pod"]["posted"]], ["P-1", "P-2"])
        self.assertTrue(all(x["recorded"] for x in after["pod"]["rows"]))
        duplicate = self.send("carrier-notices", raw, mode="pod")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(CarrierNotice.objects.count(), 1)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.call("get", self.base, status=403)

    def test_partial_receipt_competes_with_manual_desk_and_preserves_remaining(self):
        job, r = self.final_mile()
        doc = self.save(self.letter(r, pcs=5))
        (row,) = doc["pod"]["rows"]
        preview = self.prepare(doc, [self.choice(row)])
        self.assertEqual(preview["entries"][0]["remaining"], 2)
        self.pod(r, 9, receipt="R0", pieces=2)
        self.confirm(409)
        self.actual(job, r, 2, "cleared")
        doc = self.view_notice()
        plan = self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.assertEqual(plan["entries"][0]["before"], 2)
        self.confirm()
        self.actual(job, r, 7, "delivered")


class ReceiptReview(MailCase):
    def batch(self, *orders):
        return "\n".join(
            ["Carrier order,Tracking number,POD no.,Signed by,Delivered at,Pieces received"]
            + [
                f'{r["number"]},{tracking},{receipt},"{person}",{self.at(at)},{pieces}'
                for r, tracking, receipt, person, at, pieces in orders
            ]
        )

    def test_spreadsheet_selection_and_actual_confirmation_across_two_jobs_roll_back_together(self):
        from ops.carriage import service

        j, r = self.final_mile()
        k, s = self.final_mile("AW-B", "FL-B")
        text = self.batch(
            (s, "FL-B", "BB-71", "Lee, Su", 12, 7), (r, "FL-A", "AA-24", "Anita", 11, 7)
        )
        doc = self.save(text)
        second, first = doc["pod"]["rows"]
        self.assertEqual(second["values"]["person"], "Lee, Su")
        self.assertEqual(first["marks"]["tracking"]["line"], 3)
        self.assertEqual(
            [x["match"]["number"] for x in (second, first)], [s["number"], r["number"]]
        )
        items = [self.choice(second), self.choice(first)]
        self.prepare(doc, [items[0], items[0]], 400)
        self.prepare(doc, [dict(items[0], order=r["id"])], 409)
        plan = self.prepare(doc, items)
        self.assertEqual(
            [(e["order"]["id"], e["stage"]) for e in plan["entries"]],
            [(r["id"], "delivered"), (s["id"], "delivered")],
        )
        # A downstream posting fails only after the first handover really happened.
        original = service.receive

        def stop(board, order, fields):
            if order.pk == s["id"]:
                self.actual(j, r, 7, "delivered")
                self.assertEqual(ProofPosting.objects.get().event.order_id, r["id"])
                raise ValidationError("Second handover refused")
            original(board, order, fields)

        with patch("ops.carriage.service.receive", side_effect=stop):
            self.confirm(400)
        self.actual(j, r, 0, "cleared")
        self.actual(k, s, 0, "cleared")
        self.assertFalse(ProofPosting.objects.exists())
        self.assertEqual(self.view_notice()["version"], doc["version"])
        self.confirm()
        self.actual(j, r, 7, "delivered")
        self.actual(k, s, 7, "delivered")
        self.assertCountEqual(
            ProofPosting.objects.values_list("row", "event__order_id", "event__receipt"),
            [(first["key"], r["id"], "AA-24"), (second["key"], s["id"], "BB-71")],
        )

    def test_no_borrowing_from_quotes_conflicting_labels_or_unrelated_records(self):
        j, r = self.final_mile()
        original = self.letter(r)
        text = (
            original.replace("签收人：J. Chan", "签收人：")
            + "\n---\n签收人：J. Chan\nOn Monday a@b.example wrote:\n"
            + original
        )
        doc = self.save(text)
        a, b = doc["pod"]["rows"]
        self.assertIn("quoted", doc["pod"]["flags"])
        self.assertEqual(a["missing"], ["person"])
        self.assertNotIn("receipt", b["values"])
        self.prepare(
            doc, [self.choice(a, edits={"person": "J. Chan"}, reason="Copied elsewhere")], 400
        )
        for tail, flag in (
            ("实收件数：3", "conflict:pieces"),
            ("跟踪号：ABC\n跟踪号：FL-A", "conflict:tracking"),
            ("签收人：乙", "conflict:person"),
            ("This is not yet signed", "caution"),
            ("短少 1 件", "caution"),
            ("预计交付", "caution"),
            ("Delivery failed", "caution"),
            ("This document will be signed by Anne", "caution"),
            ("交接时拟由王女士签收", "caution"),
            ("To be delivered at 10 am", "caution"),
        ):
            notice = self.save(original + "\n" + tail, False)
            (row,) = notice["pod"]["rows"]
            self.assertIn(flag, row["issues"])
            self.prepare(
                notice, [dict(row=row["key"], order=r["id"], revision=self.view(r)["version"])], 400
            )
        for bad in (
            "2026-05-15 09:01",
            "2026-05-15T02:01:00-00:00",
            "2026-02-31T10:00Z",
            "2026-05-15T10:00+14:47",
        ):
            notice = self.save(original.replace(self.at(10), bad))
            self.assertIn("invalid:at", notice["pod"]["rows"][0]["issues"])
        self.actual(j, r, 0, "cleared")
        self.assertNotEqual(
            self.read("POD: NLRTM\nPOL: CNSHA\nETA: 2027-02-03")["suggested"], "pod"
        )

    def test_cover_notes_do_not_hold_open_an_accepted_delivery_or_hide_a_denial(self):
        job, order = self.final_mile()
        raw = self.letter(order).encode()
        for subject, cover in [
            ("派送签收回单", "请查收签收回单，第二件破损。"),
            ("POD receipt", "No delivery was made. See attachment."),
            ("POD", "Please ignore the attached delivery receipt."),
            ("本次交接不成立", "回单见附件。"),
        ]:
            notice = self.save(email(subject, cover, ("receipt.txt", raw)), False)
            candidate = next(r for r in notice["pod"]["rows"] if r["values"].get("receipt"))
            self.assertIn("caution", candidate["issues"])
            self.prepare(notice, [self.choice(candidate)], 400)
        for cover in ("请查收附件中的签收回单。", "Please see the attached delivery receipt."):
            notice = self.save(email("Proof of delivery", cover, ("receipt.txt", raw)), False)
            self.assertEqual(len(notice["pod"]["rows"]), 1)
            (row,) = notice["pod"]["rows"]
            self.assertEqual((row["section"], row["values"]["receipt"]), (2, "CN-254"))
            preview = self.prepare(notice, [self.choice(row)])
            self.assertFalse(preview["more"])
        self.assertEqual(self.confirm()["state"], "posted")
        self.actual(job, order, 7, "delivered")

    def test_cautions_on_table_headings_and_overflow_cannot_be_bypassed_by_selecting_one_row(self):
        job, order = self.final_mile()
        batch = self.batch((order, "FL-A", "TT1", "J. Chan", 11, 7))
        for heading in ("Draft only", "签收记录暂不生效", "Deliveries pending"):
            notice = self.save(
                batch.replace("POD no.", f"POD no.,{heading}").replace("TT1,", "TT1,ref,"), False
            )
            (row,) = notice["pod"]["rows"]
            self.assertIn("caution", row["issues"])
            self.prepare(notice, [self.choice(row)], 400)
        notice = self.save(
            self.batch(*[(order, "FL-A", f"TT{i}", "Receiver", 11, 1) for i in range(101)]), False
        )
        self.assertEqual(len(notice["pod"]["rows"]), 100)
        self.assertIn("overflow", notice["pod"]["flags"])
        self.prepare(notice, [self.choice(notice["pod"]["rows"][0])], 400)
        self.actual(job, order, 0, "cleared")

    def test_tracking_must_be_unambiguous_even_after_an_order_completes(self):
        j, r = self.final_mile()
        k, s = self.final_mile("AW-B", "FL-A")
        common = self.letter(r).replace("承运委托号：" + r["number"], "跟踪号：FL-A")
        doc = self.save(common)
        (row,) = doc["pod"]["rows"]
        self.assertEqual((row["match"], row["problem"]), (None, "ambiguous"))
        self.pod(s, 10)
        self.assertIsNone(self.view_notice()["pod"]["rows"][0]["match"])
        self.prepare(
            doc, [dict(row=row["key"], order=r["id"], revision=self.view(r)["version"])], 400
        )
        for tail in ("跟踪号：FL-B", "单票号：" + k["number"]):
            conflict = self.save(self.letter(r) + "\n" + tail)["pod"]["rows"][0]
            self.assertEqual(conflict["problem"], "mismatch")
            self.assertIsNone(conflict["match"])
        doc = self.save(common + "\n单票号：" + j["number"])
        self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.confirm()
        self.actual(j, r, 7, "delivered")
        self.actual(k, s, 7, "delivered")

    def test_tracking_and_shipment_identify_each_reuse_beyond_the_first_pair(self):
        jobs = [self.final_mile("M-" + name, "TRACK-11") for name in ["A", "B", "C", "D"]]
        other, _ = self.final_mile("M-E", "TRACK-22")
        rows = [
            self.letter(r, ref=f"R-{n}").replace(
                f"承运委托号：{r['number']}", "承运跟踪号：track-11"
            )
            for n, (_, r) in enumerate(jobs)
        ]
        body = "\n---\n".join(
            [
                *(
                    f"{source}\n单票号：{j['number']}"
                    for source, (j, r) in zip(rows, jobs, strict=True)
                ),
                rows[0],
                rows[1] + "\n单票号：" + other["number"],
                rows[2].replace("track-11", "track-00"),
            ]
        )
        doc = self.save(body, False)
        received = doc["pod"]["rows"]
        self.assertEqual([x["match"]["id"] for x in received[:4]], [r["id"] for j, r in jobs])
        self.assertEqual(
            [(x["problem"], x["match"]) for x in received[4:]],
            [("ambiguous", None), ("mismatch", None), ("unknown", None)],
        )
        self.prepare(doc, [self.choice(received[3]), self.choice(received[1])], more=True)
        self.confirm()
        for i, (job, order) in enumerate(jobs):
            self.actual(
                job, order, 7 if i in {1, 3} else 0, "delivered" if i in {1, 3} else "cleared"
            )

    def test_explicit_signer_is_not_joined_to_a_copied_contact_or_an_alternative(self):
        job, order = self.final_mile()
        for signer in (
            "Nina Perez / Carlos Vega",
            "梁师傅或陈女士",
            "Nina Perez or Carlos Vega",
            "王先生、黄先生",
            "Nina Perez & Carlos Vega",
            "林先生（代收人待核）",
        ):
            doc = self.save(self.letter(order, who=signer), False)
            (row,) = doc["pod"]["rows"]
            self.assertTrue(row["issues"], signer)
            self.prepare(doc, [self.choice(row)], 400)
        self.actual(job, order, 0, "cleared")
        for signer, expected in (
            ("Nina Perez, copy to Carlos Vega", "Nina Perez"),
            ("王女士，抄送李四", "王女士"),
            ("Chan, Mei Lin", "Chan, Mei Lin"),
        ):
            doc = self.save(self.letter(order, who=signer), False)
            (row,) = doc["pod"]["rows"]
            self.assertEqual(row["values"]["person"], expected)
            self.assertIn(signer, row["marks"]["person"]["quote"])
            self.assertEqual(row["issues"], [])
            self.prepare(doc, [self.choice(row)])
        self.actual(job, order, 0, "cleared")

    def test_identity_authority_file_and_order_versions_are_bound_to_the_preview(self):
        j, r = self.final_mile()
        doc = self.save(self.letter(r))
        plan = self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.assertFalse(plan["more"])
        operator = self.member(Role.DISPATCH)
        self.use(operator, self.workspace)
        self.confirm(409)
        self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.use(operator, self.remote)
        self.confirm(403)
        self.use(self.owner, self.remote)
        remote = self.save(self.letter(r))
        self.assertIsNone(remote["pod"]["rows"][0]["match"])
        self.base = f"carrier-notices/{doc['id']}"
        self.use(operator, self.workspace)
        user = Membership.objects.get(workspace=self.workspace, user=operator)
        user.role = Role.FINANCE
        user.save()
        self.confirm(403)
        self.call("get", self.base, status=403)
        user.role = Role.DISPATCH
        user.version += 1
        user.save()
        self.confirm(409)
        self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.confirm(409, dict(self.confirmed, evidence="substituted reason"))
        self.confirm(409, dict(self.confirmed, checked=1))
        self.confirm(409, dict(self.confirmed, signature="其他"))
        self.confirm(
            409,
            dict(
                self.confirmed,
                items=[self.choice(doc["pod"]["rows"][0], edits=dict(pieces=2), reason="Miscount")],
            ),
        )
        original = CarrierNotice.objects.get(pk=doc["id"])
        CarrierNotice.objects.filter(pk=doc["id"]).update(data=b"tampered")
        self.confirm(409)
        CarrierNotice.objects.filter(pk=doc["id"]).update(data=original.data)
        Shipment.objects.filter(pk=j["id"]).update(
            version=plan["entries"][0]["order"]["shipment"]["version"] + 1
        )
        self.confirm(409)
        self.actual(j, r, 0, "cleared")

    def test_count_time_duplicate_and_hold_guards_cannot_be_skipped(self):
        j, r = self.final_mile()

        def cases(*entries):
            return self.save("\n---\n".join(self.letter(r, *e) for e in entries))

        for notice in (
            cases(("R1", 5), ("R2", 3)),
            cases(("R-1", 4), ("r-1", 2)),
            cases(
                ("R3", 1, 4),
            ),
            cases(
                ("R4", 2, 580),
            ),
        ):
            self.prepare(notice, list(map(self.choice, notice["pod"]["rows"])), 400)
        self.pod(r, 9, receipt="already", pieces=1)
        doc = cases(
            ("already", 2),
        )
        self.prepare(doc, [self.choice(doc["pod"]["rows"][0])], 400)
        doc = cases(
            ("RH", 6),
        )
        self.prepare(doc, [self.choice(doc["pod"]["rows"][0])])
        self.move(r, "issue", 10, incident="damage")
        self.confirm(409)
        self.actual(j, r, 1, "cleared")
        self.assertFalse(ProofPosting.objects.exists())


class AnnotatedMail(MailCase):
    def annotated(self):
        j, r = self.final_mile()
        text = "\n".join(
            [
                f"Carrier order: {r['number']}",
                "POD number: P-77",
                "The delivery note was signed by Nina Perez",
                "Pieces received: 7",
                f"Signed at: {self.at(10)}",
            ]
        )
        doc = self.save(
            email(
                "Delivery receipt",
                "Internal account information: 567",
                ("handover.txt", text.encode()),
                ("private.txt", b"Referral - redacted memo"),
            )
        )
        (row,) = doc["pod"]["rows"]
        self.assertEqual(row["missing"], ["person"])
        self.req = dict(row=row["key"], consent=True)
        return j, r, text, doc, row

    def read_ai(self, doc, code=200, **opts):
        return self.call(
            "post", self.base + "/read-pod", {**self.req, **opts}, code, doc["version"]
        )

    def enable(self, ok=True):
        self.workspace.ai_enabled = ok
        self.workspace.save(update_fields=["ai_enabled"])

    def field(
        self, key="person", value="Nina Perez", quote="signed by Nina Perez", certainty="explicit"
    ):
        return dict(field=key, value=value, quote=quote, certainty=certainty)


@override_settings(OPENAI_API_KEY="contract-only")
class GroundedReading(AnnotatedMail):
    @patch("ops.assistant.model_response")
    def test_opt_in_selected_fragment_only_never_posts_and_each_correction_is_preserved(
        self, model
    ):
        j, r, text, doc, row = self.annotated()
        self.read_ai(doc, 403)
        self.enable()
        self.read_ai(doc, 403, consent="true")
        self.read_ai(doc, 403, consent=False)
        self.read_ai(doc, 400, row="4.888")
        model.assert_not_called()
        model.return_value = dict(
            items=[self.field(), self.field("pieces", "7", "Pieces received: 7")]
        )
        suggested = self.read_ai(doc)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.args[1], dict(source=text))
        self.assertNotIn("567", str(model.call_args))
        self.assertNotIn("redacted memo", str(model.call_args))
        self.assertEqual(suggested["checks"]["person"]["status"], "located")
        self.assertEqual(suggested["checks"]["pieces"]["status"], "agrees")
        proposed = suggested["candidate"]
        self.assertEqual(
            proposed["marks"]["person"],
            dict(raw="Nina Perez", quote="signed by Nina Perez", section=2, line=3),
        )
        self.assertEqual(self.view_notice()["pod"]["rows"][0]["missing"], ["person"])
        self.actual(j, r, 0, "cleared")
        self.prepare(doc, [self.choice(row)], 400)
        corrections = dict(person="Nina Pérez")
        self.prepare(doc, [self.choice(row, reading=suggested["id"], edits=corrections)], 400)
        picked = self.choice(
            row, reading=suggested["id"], edits=corrections, reason="Compared with signed copy"
        )
        plan = self.prepare(doc, [picked])
        self.assertEqual(plan["entries"][0]["person"], "Nina Pérez")
        self.actual(j, r, 0, "cleared")
        self.confirm()
        self.assertEqual(model.call_count, 1)
        self.actual(j, r, 7, "delivered")
        proof = ProofPosting.objects.get()
        self.assertEqual((proof.reading_id, proof.event.person), (suggested["id"], "Nina Pérez"))
        self.assertEqual(proof.decision["original"]["person"], "Nina Perez")
        self.assertEqual(proof.decision["reason"], picked["reason"])
        self.assertTrue(Audit.objects.filter(resource="carriernotice", action="read-pod").exists())
        counts = values(self.call("get", "performance", dict(report="intake")))
        self.assertEqual(
            [counts[k] for k in ("assisted", "corrected", "deliveries")], ["1", "1", "1"]
        )
        self.read_ai(self.view_notice(), 409)

    @patch("ops.assistant.model_response")
    def test_unfounded_ambiguous_or_conflicting_output_and_bad_schemas_are_not_authority(
        self, model
    ):
        self.enable()
        j, r, text, doc, row = self.annotated()
        for proposal, status in (
            (self.field(value="Ali"), "unsupported"),
            (self.field(quote="signed by Nina Perez in person"), "unsupported"),
            (self.field(certainty="uncertain"), "uncertain"),
            (self.field("pieces", "7", "POD number: P-77"), "unsupported"),
            (self.field("receipt", "P-7", "POD number: P-77"), "unsupported"),
            (self.field("person", "P-77", "POD number: P-77"), "unsupported"),
        ):
            model.return_value = dict(items=[proposal])
            read = self.read_ai(doc)
            self.assertEqual(read["checks"][proposal["field"]]["status"], status)
            self.assertEqual(read["candidate"]["missing"], ["person"])
            self.prepare(doc, [self.choice(row, reading=read["id"])], 400)
        duplicate = self.field()
        for items in (
            [duplicate, duplicate],
            [self.field("post")],
            [self.field(certainty="certain")],
            [{"person": "Ali"}],
            None,
        ):
            model.return_value = dict(items=items)
            self.read_ai(doc, 502)
        doc = self.save(text + "\nCorrection to receipt P-79")
        (row,) = doc["pod"]["rows"]
        self.read_ai(doc, 400)
        self.req["row"] = row["key"]
        model.return_value = dict(
            items=[self.field(), self.field("receipt", "P-79", "receipt P-79")]
        )
        result = self.read_ai(doc)
        self.assertEqual(result["checks"]["receipt"]["status"], "different")
        self.assertIn("model_conflict", result["candidate"]["issues"])
        self.prepare(doc, [self.choice(row, reading=result["id"])], 400)
        self.actual(j, r, 0, "cleared")

    @patch("ops.assistant.model_response")
    def test_exact_snippet_cannot_lend_a_name_or_quantity_to_the_wrong_role(self, model):
        self.enable()
        j, r, text, doc, _ = self.annotated()
        for fragment, field, raw in [
            ("Signed by Nina Perez, copy to Carlos Vega", "person", "Carlos Vega"),
            ("Signed by Nina Perez", "person", "Nina"),
            ("Assigned by Nina Perez", "person", "Nina Perez"),
            ("Signed by Nina Perez or Carlos Vega", "person", "Nina Perez or Carlos Vega"),
            (
                "Signed by Nina Perez, cc: Carlos Vega",
                "person",
                "Nina Perez, cc: Carlos Vega",
            ),
            ("Signed by Nina Perez / Carlos Vega", "person", "Nina Perez"),
            ("We received 4 pieces of 7 dispatched", "pieces", "7"),
            ("Carrier order ZZ-781, contact Julia", "order", "Julia"),
            ("Signed by Nina Perez. Receipt number P-40.", "receipt", "Nina Perez"),
        ]:
            note = text.replace("The delivery note was signed by Nina Perez", fragment)
            note = note.replace("Pieces received: 7", "").replace("POD number: P-77", "")
            if field == "order":
                note = note.replace(f"Carrier order: {r['number']}", "")
            doc = self.save(note, False)
            (row,) = doc["pod"]["rows"]
            self.req["row"] = row["key"]
            model.return_value = dict(items=[self.field(field, raw, fragment)])
            result = self.read_ai(doc)
            self.assertEqual(result["checks"][field], dict(status="unsupported"), fragment)
            self.assertNotIn(field, result["candidate"]["values"])
            if fragment.startswith("Assigned by"):
                model.return_value = dict(items=[self.field(quote="signed by Nina Perez")])
                self.assertEqual(self.read_ai(doc)["checks"]["person"], dict(status="unsupported"))
        self.actual(j, r, 0, "cleared")

    @patch("ops.assistant.model_response")
    def test_signed_name_in_chinese_and_actual_not_dispatched_count_preserve_direct_evidence(
        self, model
    ):
        self.enable()
        job, order = self.final_mile()
        for n, (fragment, name, receipt, pieces, stamp) in enumerate(
            [
                ("到货后由王女士签收。", "王女士", "F-125", 4, 10),
                ("Signed by Nina Perez, copy to Carlos Vega", "Nina Perez", "F-126", 3, 11),
            ]
        ):
            count = f"We received {pieces} pieces of 7 dispatched"
            note = f"Carrier order: {order['number']}\nPOD number: {receipt}\n{fragment}\n{count}\nSigned at: {self.at(stamp)}"
            doc = self.save(note, False)
            (source,) = doc["pod"]["rows"]
            self.assertCountEqual(source["missing"], ["person", "pieces"])
            self.req = dict(row=source["key"], consent=True)
            model.return_value = dict(
                items=[
                    self.field("person", name, fragment),
                    self.field("pieces", str(pieces), count),
                ]
            )
            result = self.read_ai(doc)
            for field, wanted, quote, line in (
                ("person", name, fragment, 3),
                ("pieces", pieces, count, 4),
            ):
                check = result["checks"][field]
                self.assertEqual(check["status"], "located")
                self.assertEqual(check["value"], wanted)
                self.assertEqual((check["mark"]["quote"], check["mark"]["line"]), (quote, line))
            self.actual(job, order, 0 if n == 0 else 4, "cleared")
            self.prepare(doc, [self.choice(source, reading=result["id"])])
            self.confirm()
            self.actual(job, order, 4 if n == 0 else 7, "cleared" if n == 0 else "delivered")
            self.assertTrue(
                CarrierOrder.objects.get(pk=order["id"])
                .history.filter(action="receive", person=name, pieces=pieces, receipt=receipt)
                .exists()
            )

    @patch("ops.assistant.model_response")
    def test_author_and_version_rechecked_when_adopting_a_reading_or_a_delayed_response(
        self, model
    ):
        self.enable()
        j, r, text, doc, row = self.annotated()
        model.return_value = dict(items=[self.field()])
        read = self.read_ai(doc)
        picked = self.choice(row, reading=read["id"])
        self.use(self.member(Role.OPS), self.workspace)
        self.prepare(doc, [picked], 409)
        self.use(self.owner, self.workspace)

        def moved(*a, **kw):
            CarrierNotice.objects.filter(pk=doc["id"]).update(version=doc["version"] + 1)
            return dict(items=[self.field()])

        model.side_effect = moved
        self.read_ai(doc, 409)
        self.prepare(self.view_notice(), [picked], 409)

        def disabled(*a, **kw):
            self.enable(False)
            return dict(items=[self.field()])

        model.side_effect = disabled
        self.read_ai(self.view_notice(), 403)
        self.assertEqual(ProofReading.objects.count(), 1)
        self.actual(j, r, 0, "cleared")


class DeliveryAnalysis(questions.Ask, MailCase):
    checked = questions.Reporting.checked

    def fee(self, j, label, gross):
        c = self.create(
            "charges",
            dict(
                shipment=j["id"],
                direction="AR",
                currency="USD",
                amount=gross,
                party="Raven Foods",
                item=label,
            ),
        )
        return dict(charge=c["id"], version=c["version"], amount=gross)

    def report(self, key="intake", **params):
        return self.call("get", "performance", dict(report=key, **params))

    def compare(self, key="intake", **expected):
        data = self.report(key, **({"currency": "USD"} if key == "billflow" else {}))
        scoped = values(data)
        self.assertEqual({k: scoped[k] for k in expected}, {k: str(v) for k, v in expected.items()})
        return data

    def sign(self, r, ref, stage, at, pcs=7):
        doc = self.save(self.letter(r, ref, pcs=pcs, at=at))
        (row,) = doc["pod"]["rows"]
        plan = self.prepare(doc, [self.choice(row)])
        self.assertEqual(plan["entries"][0]["stage"], stage)
        self.confirm()
        return doc

    def test_final_receipts_drive_only_their_real_ar_once_not_each_source_or_piece(self):
        j, r = self.final_mile()
        a = self.fee(j, "Freight", "103.45")
        self.fee(j, "Handling", "14.10")
        note = self.letter(r, "D-01", 2, 10) + "\n---\n" + self.letter(r, "D-02", 5, 11)
        doc = self.save(note)
        first, last = doc["pod"]["rows"]
        preview = self.prepare(doc, [self.choice(first)])
        self.assertTrue(preview["unreviewed"])
        self.compare(proofs=0, handovers=0, deliveries=0, notices=0, waiting=1)
        self.assertEqual(self.confirm()["state"], "open")
        report = self.compare(proofs=1, handovers=0, deliveries=0, notices=1, waiting=1)
        self.assertEqual(report["results"][0]["dimensions"]["intake_progress"]["key"], "more")
        self.compare(
            "carriage", orders=1, partial=1, receipts=1, from_notice=1, signed_pieces=2, received=0
        )
        self.assertEqual(self.report("billflow", currency="USD")["current"]["count"], 0)
        doc = self.view_notice()
        first, last = doc["pod"]["rows"]
        self.prepare(doc, [self.choice(first)], 400)
        plan = self.prepare(doc, [self.choice(last)])
        self.assertFalse(plan["more"])
        self.confirm()
        self.assertFalse(FreightBill.objects.exists())
        raw = self.compare(
            proofs=2, handovers=1, deliveries=1, notices=1, waiting=0, corrected=0, assisted=0
        )
        self.assertNotIn("J. Chan", str(raw))
        self.assertNotIn(doc["checksum"], str(raw))
        (record,) = raw["results"]
        self.assertEqual(record["href"], "/" + self.base)
        self.assertIn(r["link"], [d[2] for d in record["details"]])
        self.assertIn("/" + self.base, str(self.view(r)["content"]))
        self.compare(
            "carriage", orders=1, partial=0, receipts=2, from_notice=2, signed_pieces=7, received=1
        )
        flow = self.compare("billflow", jobs=1, lines=2, unbilled="117.55", proof_pending="117.55")
        for row in flow["results"]:
            self.assertIn(r["link"], [a[2] for a in row["details"]])
        self.assertEqual(self.checked(self.ask("来件已登签收凭单数"), "2")["report"], "intake")
        self.checked(self.ask("Final deliveries from notices", lang="en"), "1")
        self.checked(self.ask("回单签妥待开金额 USD"), "117.55")
        self.checked(self.ask("Unbilled AR after delivery by receipt USD", lang="en"), "117.55")
        day = timezone.localdate()
        bill = self.create(
            "bills",
            dict(issue_on=str(day), due_on=str(day + timedelta(days=15)), lines=[a], submit=True),
        )
        self.compare("billflow", proof_pending="117.55", review="103.45", unassigned="14.10")
        self.use(self.member(Role.ACCOUNTANT), self.workspace)
        self.assertNotIn("/" + self.base, str(self.view(r)["content"]))
        self.call("get", self.base, status=403)
        self.call("post", f"bills/{bill['id']}/approve", {}, 200, bill["version"])
        self.compare("billflow", proof_pending="14.10", unbilled="14.10", billed_AR="103.45")
        self.call("get", "performance", dict(report="intake"), 400)
        self.ask("来件已登签收凭单数", status=403)
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.call("get", "performance", dict(report="billflow", currency="USD"), 400)
        self.ask("回单签妥待开金额 USD", status=403)
        self.assertIn("/" + self.base, str(self.view(r)["content"]))

    def test_collection_and_main_handover_are_not_delivery_or_ar_even_with_actual_receipts(self):
        j = self.job()
        self.fee(j, "Service", "317.90")
        first = self.setup_order("Collection")
        main = self.setup_order()
        last = self.setup_order("Final")
        self.book(main)
        self.pickup(first, 3)
        self.sign(first, "P-01", "", 4)
        self.actual(j, first, 7, "booked")
        self.advance("loaded")
        self.pickup(main)
        self.sign(main, "P-02", "arrived", 8)
        self.actual(j, main, 7, "arrived")
        self.pickup(last, 9)
        self.sign(last, "P-03", "", 10, 3)
        self.compare(proofs=3, handovers=2, deliveries=0, notices=3, waiting=0)
        self.assertEqual(self.report("billflow", currency="USD")["current"]["count"], 0)
        self.pod(last, 11, receipt="P-04", pieces=4)
        self.actual(j, last, 7, "delivered")
        self.compare("billflow", unbilled="317.90", proof_pending="0.00")
        self.compare(
            "carriage", orders=3, partial=0, receipts=4, from_notice=3, signed_pieces=21, received=3
        )
        self.compare(proofs=3, handovers=2, deliveries=0)

    def test_road_rail_river_legs_record_actual_arrivals_without_prematurely_completing_the_job(
        self,
    ):
        j = self.job("multimodal", "cross_trade", True)
        nodes = ["CNCAN", "CNHGH", "CNNGB", "SGSIN"]
        for i, mode in enumerate(("road", "rail", "river")):
            self.create(
                "legs",
                dict(
                    shipment=j["id"],
                    mode=mode,
                    sequence=i + 1,
                    origin=nodes[i],
                    destination=nodes[i + 1],
                    carrier="Relay " + mode,
                    service="Transfer",
                    depart_at=self.at(6 + i * 2),
                    arrive_at=self.at(7 + i * 2),
                ),
            )
        orders = [self.setup_order("leg " + str(i)) for i in (1, 2, 3)]
        for stage in ("booked", "loaded", "cleared"):
            self.advance(stage)
        for n, r in enumerate(orders):
            self.pickup(r, 6 + n * 2)
            self.sign(r, f"LG-{n}", "arrived" if n == 2 else "", 7 + n * 2)
            self.actual(j, r, 7, "arrived" if n == 2 else "departed")
            self.assertEqual(Leg.objects.filter(arrived_at__isnull=False).count(), n + 1)
        self.compare(proofs=3, handovers=3, deliveries=0)
        self.assertFalse(Milestone.objects.filter(stage="delivered").exists())
