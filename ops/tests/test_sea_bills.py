# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Task
from ops.sea.models import BillEntry, Instructions

from .containers import BoxCase


class BillTests(BoxCase):
    def loading(self, **kw):
        j = self.job(**kw)
        r = self.confirmed(j)
        u = self.ready_unit(r)
        if self.lane["direction"] == "export":
            self.advance(j, "loaded")
            self.advance(j, "cleared")
        self.move(u, "board", -13)
        return j, r, u

    def test_draft_refresh_before_proof_approval_is_independent(self):
        j, r, u = self.loading()
        self.advance(j, "departed", 400)
        self.draft(r, kind="electronic", provider="", status=400)
        m = self.draft(r)
        self.proofed(m)
        part = self.extra(r)["references"][0]
        b = self.draft(r, part)
        doc = self.extra(b)
        self.assertEqual(doc["basis"]["contents"][0]["seal"], "SEAL-01")
        self.assertEqual(doc["basis"]["shipper"], "Factory")
        self.assertEqual(self.extra(m)["basis"]["shipper"], "Forwarding CN")
        self.patch(j, consignee="Buyer 2")
        self.assertFalse(self.extra(b)["valid"])
        self.assertFalse(self.view(b)["content"]["prints"])
        self.act(b, "send", self.proof(-14, flow="send"), 409)
        self.act(b, "revise", dict(self.terms(), evidence="Revised"))
        self.assertEqual(self.extra(b)["history"][1], doc["history"][0])
        self.assertEqual(self.extra(b)["basis"]["consignee"], "Buyer 2")
        self.act(b, "send", self.proof(-14, flow="send"))
        self.act(b, "review", self.proof(-14, decision="approve"), 400)
        self.reviewer()
        self.act(b, "review", self.proof(-14, decision="approve"))
        self.patch(j, 400, consignee="Buyer 3")
        self.author()
        self.advance(j, "departed")
        self.issue(b, n=-14, code=400)
        self.issue(b, reference="ISSUE-1")
        self.issue(m, code=400, reference="issue-1")
        self.issue(m)
        self.assertEqual(BillEntry.objects.filter(event="issue").count(), 2)
        self.assertEqual(Instructions.objects.count(), 3)

    def test_electronic_master_transfer_and_amendment_requires_issuer_recall(self):
        j, r, u = self.loading(direct=True, hbl="")
        b = self.draft(r, kind="electronic")
        self.draft(r, self.extra(r)["references"][0], status=400)
        self.proofed(b)
        self.issue(b, holder="Shipper")
        self.order(b, code=400)
        transfer = self.proof(-10, holder="Shipper", recipient="Bank", authority="Acknowledged")
        self.act(b, "transfer", dict(transfer, holder="Wrong"), 400)
        self.act(b, "transfer", transfer)
        self.assertEqual(self.extra(b)["holder"], "Bank")
        self.act(b, "transfer", transfer, 400)
        self.act(b, "amend", self.proof(-7), 400)
        self.act(
            b,
            "surrender",
            self.proof(
                -9, holder="Bank", recipient="Line", authority="Correction", purpose="amendment"
            ),
        )
        self.order(b, code=400)
        self.act(b, "amend", self.proof(-8))
        self.act(
            b,
            "revise",
            dict(self.terms(kind="electronic", notify="Additional office"), evidence="New SI"),
        )
        self.proofed(b, n=-7)
        self.issue(b, n=-6, holder="Shipper")
        self.act(
            b,
            "surrender",
            self.proof(
                -4, holder="Shipper", recipient="Importer", authority="Transfer", purpose="delivery"
            ),
        )
        self.order(b, recipient="Other", code=400)
        self.order(b, recipient="Importer")
        self.assertEqual(self.extra(b)["state"], "released")
        self.assertEqual(self.extra(b)["revision"], 2)
        self.assertEqual(BillEntry.objects.filter(event="issue", source="Provider").count(), 2)
        self.advance(j, "departed")
        self.arrived(u, [j])
        self.act(b, "recall", self.proof(0), 400)

    def test_paper_house_surrender_releases_individually_after_master_gate(self):
        j, r, u = self.loading()
        m = self.draft(r)
        self.proofed(m)
        self.issue(m)
        self.order(m)
        p = self.extra(r)["references"][0]
        b = self.draft(r, p, kind="paper", issuer="Forwarder")
        self.proofed(b)
        self.issue(b, holder="Bank")
        self.advance(j, "departed")
        self.arrived(u, [j])
        self.tally(u)
        self.advance(j, "delivered", 400)
        receipts = self.proof(
            -9, holder="Bank", purpose="delivery", recipient="Buyer", authority="Full set"
        )
        self.act(b, "surrender", dict(receipts, originals=1), 400)
        self.act(b, "surrender", dict(receipts, originals=3))
        self.order(b, method="electronic", code=400)
        self.order(b, method="telex")
        self.advance(j, "delivered")
        self.advance(j, "closed", 400)
        self.move(u, "return", 0)
        self.advance(j, "closed")
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_import_waybill_release_recall_on_expired_order(self):
        self.lane["direction"] = "import"
        self.service = self.sailing()
        j, r, u = self.loading(direct=True, hbl="")
        b = self.draft(r)
        self.proofed(b, flow="receive")
        self.advance(j, "departed")
        self.move(u, "land", 0)
        self.advance(j, "arrived")
        self.move(u, "out", 0, 400)
        self.issue(b, clause="received", issued_at=self.when(-19))
        self.order(b, recipient="Other", code=400)
        self.order(b, valid_until=self.when(-1))
        self.move(u, "out", 0, 400)
        self.act(b, "recall", self.proof(-1))
        self.order(b, n=-1, order="Clear-2")
        self.move(u, "out", 0, 400)
        self.advance(j, "delivered", 400)
        self.advance(j, "cleared")
        self.move(u, "out", 0)
        self.tally(u)
        self.advance(j, "delivered")
        self.move(u, "return", 0)
        self.advance(j, "closed")
        self.assertEqual(self.extra(b)["order"], "Clear-2")

    def test_preflight_requires_correlated_history_and_rechecks_load(self):
        from ops.sea.loads import check_digit
        from ops.sea.models import OceanBill

        for i in range(3):
            self.service = self.sailing()
            j = self.job()
            r = self.confirmed(j)
            prefix = "CSQU40000" + str(i)
            u = self.ready_unit(r, code=prefix + check_digit(prefix))
            p = self.extra(r)["references"][0]

            def suggest():
                return self.act(r, "preflight", dict(scope=p))["preview"]["options"][0]["values"]

            count = OceanBill.objects.count()
            proposal = suggest()
            self.assertEqual(OceanBill.objects.count(), count)
            self.assertNotIn("holder", proposal)
            self.assertNotIn("original_count", proposal)
            self.assertNotIn("evidence", proposal)
            if i < 2:
                self.assertNotIn("freight", proposal)
                self.assertNotIn("kind", proposal)
                self.sailed(u, [j])
            else:
                self.assertEqual(proposal["freight"], "prepaid")
                self.assertEqual(proposal["kind"], "waybill")
                self.assertEqual(proposal["notify"], "Consignee")
                self.patch(j, consignee="New named buyer")
                self.act(r, "draft-bill", dict(proposal, evidence="Accepted"), 409)
                self.assertNotIn("freight", suggest())
                self.patch(j, consignee="Consignee")
                x = self.act(
                    r, "draft-bill", dict(suggest(), evidence="Accepted", freight="collect")
                )
                self.assertEqual(self.extra(x)["terms"]["freight"], "collect")
                self.assertEqual(self.extra(x)["terms"]["issuer"], self.workspace.name)
                self.assertEqual(self.extra(x)["terms"]["clauses"], "Lamps")

    def test_withdraw_draft_and_void_unused_loading_before_cancelling(self):
        j = self.job()
        r = self.confirmed(j)
        u = self.box(r)
        self.fill(u)
        self.seal(u)
        b = self.draft(r)
        self.act(b, "void", self.proof(-19))
        self.act(u, "reopen", dict(at=self.when(-18), evidence="Error"))
        self.act(
            u, "unpack", dict(row=self.extra(u)["items"][0], at=self.when(-17), evidence="Recheck")
        )
        self.act(u, "void", dict(evidence="Released"))
        self.act(r, "cancel", dict(at=self.when(), evidence="Cancel request"))
        self.response(r, "accept", at=self.when())
        self.assertEqual(self.extra(b)["state"], "void")
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_electronic_house_can_extend_under_control_without_releasing_another(self):
        j, r, u = self.loading()
        m = self.draft(r)
        self.proofed(m)
        self.issue(m)
        self.order(m)
        p = self.extra(r)["references"][0]
        b = self.draft(r, p, kind="electronic", issuer="NVOCC")
        self.proofed(b)
        self.issue(b, holder="Consignor")
        self.act(
            b,
            "transfer",
            self.proof(-11, holder="Consignor", recipient="Bank", authority="Endorsed"),
        )
        self.act(
            b,
            "surrender",
            self.proof(
                -9, holder="Bank", purpose="delivery", recipient="Buyer", authority="Authorized"
            ),
        )
        self.order(b, method="electronic", valid_until=self.when(1))
        self.act(b, "extend", self.proof(-1, valid_until=self.when(0)), 400)
        self.act(b, "extend", self.proof(-1, valid_until=self.when(48)))
        self.assertTrue(BillEntry.objects.filter(event="extend", source="Provider").exists())
        self.advance(j, "departed")
        self.arrived(u, [j])
        self.tally(u)
        self.advance(j, "delivered")
        self.act(b, "extend", self.proof(0, valid_until=self.when(60)), 400)
