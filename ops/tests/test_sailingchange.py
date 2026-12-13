# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Consol, Role, Task
from ops.sea.models import Instructions, OceanBill

from .air import AirCase
from .containers import BoxCase
from .test_advance import Flow


class SwitchTests(BoxCase):
    def request_change(self, notice="新船名：Ever Ridge\n新航次：ER209\nInternal 1200", **manual):
        return dict(consol=self.service["id"], notice=notice, manual=manual)

    def preview_change(self, data, status=200):
        return self.call("post", "schedule/preview", data, status, 1)

    def change(self, data, preview, status=201):
        return self.call("post", "schedule", dict(data, signature=preview["signature"]), status, 1)

    def test_identify_explicit_replacement_and_keep_private_notes_from_drafts(self):
        j = self.job(consol=self.service["id"], ready_on=self.date(1))
        self.call("patch", f"consols/{self.service['id']}", dict(voyage="Wrong"), 400, 1)
        self.preview_change(self.request_change("Vessel: Some Carrier"), 400)
        self.preview_change(self.request_change("New vessel: A → B"), 400)
        self.preview_change(self.request_change("New vessel: TBD"), 400)
        self.preview_change(self.request_change("New voyage: 23\nNew voyage: 24"), 400)
        self.preview_change(self.request_change(vessel="BROKEN\nLINE"), 400)
        self.preview_change(self.request_change(voyage="A" * 41), 400)
        data = self.request_change(
            "New vessel: Horizon\nNew voyage: 23\nNew voyage: 24\nConfidential", voyage="25"
        )
        preview = self.preview_change(data)
        self.assertEqual(set(preview["changes"]), {"vessel", "voyage"})
        self.assertTrue(preview["changes"]["voyage"]["manual"])
        self.assertFalse(preview["changes"]["vessel"]["manual"])
        self.assertEqual(preview["jobs"][0]["ready"], self.date(1))
        self.assertEqual(Consol.objects.get().vessel, "VJ")
        self.change(data, preview)
        c = Consol.objects.get()
        self.assertEqual((c.vessel, c.voyage), ("Horizon", "25"))
        history = self.call("get", "schedule", dict(consol=c.pk))
        self.assertIn("Confidential", history[0]["notice"])
        self.assertEqual(history[0]["changes"]["voyage"]["before"], "Q27")
        follow = Task.objects.get(shipment_id=j["id"], source__startswith="sailing-")
        for message in follow.customer_draft.values():
            self.assertIn("Horizon 25", message)
            self.assertNotIn("Confidential", message)
            self.assertIn(self.date(13), message)

    def test_draft_bill_and_booking_must_follow_changed_vessel_without_overwriting_original(self):
        r = self.confirmed(self.job())
        self.ready_unit(r)
        data = self.request_change()
        prior = self.preview_change(data)
        bill = self.draft(r)
        self.change(data, prior, 409)
        plan = self.preview_change(data)
        self.assertEqual(plan["affected"]["booking"]["id"], r["id"])
        self.assertEqual(plan["affected"]["papers"][0]["id"], bill["id"])
        self.act(bill, "send", self.proof(-11, flow="send"))
        self.change(data, plan, 409)
        self.assertEqual(Consol.objects.get().version, 1)
        self.change(data, self.preview_change(data))
        self.assertTrue(self.extra(r)["changed"])
        self.assertEqual(self.call("get", f"consols/{self.service['id']}")["sea_booking"], r["id"])
        self.assertEqual(OceanBill.objects.get().state, "change")
        self.assertEqual(Instructions.objects.get().basis["vessel"], "VJ")
        self.assertTrue(
            Task.objects.filter(
                source="bl-follow", completed_at=None, title__contains="修订"
            ).exists()
        )
        self.act(r, "reconcile", dict(evidence="Carrier revision received"))
        self.act(bill, "revise", dict(self.terms(), evidence="New vessel approved"))
        self.assertEqual(self.extra(bill)["basis"]["vessel"], "Ever Ridge")
        self.assertEqual(Instructions.objects.count(), 2)

    def test_proof_approval_and_on_board_receipt_prevent_switch_but_not_date_review(self):
        r = self.confirmed(self.job())
        u = self.ready_unit(r)
        b = self.draft(r)
        self.proofed(b)
        self.preview_change(self.request_change(), 400)
        self.preview_change(self.request_change("ETA: " + self.date(14)))
        self.issue(b, clause="received")
        self.preview_change(self.request_change(), 400)
        self.act(b, "amend", self.proof(-10))
        self.preview_change(self.request_change())
        self.move(u, "board", -9)
        self.preview_change(self.request_change(), 400)
        self.preview_change(self.request_change("ETA: " + self.date(14)))


class FilingChanges(Flow, BoxCase):
    def test_completed_advance_filing_returns_for_authorized_review_without_altering_it(self):
        self.job(consol=self.service["id"])
        self.rule(
            mode="ocean",
            flow="export",
            jurisdiction="CN",
            scheme="CN",
            reporting="combined",
            stage="depart",
            zone="Asia/Shanghai",
        )
        r = self.make(self.service, self.when(5))
        p = self.ready()[0]
        self.t = self.when
        self.event(p, "sent")
        self.event(p, "accepted", at=-23)
        self.confirm()
        self.use(self.member(Role.OPS), self.workspace)
        data = dict(consol=self.service["id"], notice="New voyage: BC16")
        preview = self.call("post", "schedule/preview", data, version=1)
        self.assertEqual(preview["affected"]["reports"], 1)
        self.assertNotIn("IDCENT", str(preview))
        self.create("schedule", dict(data, signature=preview["signature"]), version=1)
        self.use(self.owner, self.workspace)
        pending = Task.objects.filter(
            completed_at=None, work_link=r["link"], source="advance-change"
        )
        self.assertTrue(pending.exists())
        self.assertEqual(self.extra(r)["state"], "completed")
        self.act(r, "amend", dict(evidence="Amendment notification received"))
        self.assertFalse(pending.exists())


class AirChangeTests(AirCase):
    def test_a_covered_air_file_changes_only_through_air_operations(self):
        self.setup_file()
        c = Consol.objects.get()
        self.assertEqual(self.call("get", f"consols/{c.pk}")["air_file"], self.file["id"])
        for change in ("New vessel: VJ", "ETA: 2099-01-01"):
            self.call("post", "schedule/preview", dict(consol=c.pk, notice=change), 400, c.version)
        self.assertFalse(Task.objects.filter(source__startswith="sailing-").exists())
