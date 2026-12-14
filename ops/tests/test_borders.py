# SPDX-FileCopyrightText: 2026 yangbobo2021
from copy import deepcopy

from rest_framework.exceptions import ValidationError

from ops.access import Conflict
from ops.borders.library import EU
from ops.borders.models import Filing
from ops.borders.references import PUBLISHERS
from ops.entries.guards import guard_step
from ops.models import Role, Shipment, Stage, Task

from .borders import BorderCase


class MarketTests(BorderCase):
    def test_all_markets_support_both_direction_proposals_and_valid_forms(self):
        markets = (set(PUBLISHERS) - {"EU"}) | EU
        self.assertEqual(len(markets), 45)
        for market in sorted(markets):
            for flow in ["import", "export"]:
                with self.subTest(market=market, flow=flow):
                    d = self.market(market, flow)
                    self.assertEqual(
                        (d["jurisdiction"], d["flow"], d["mode"]), (market, flow, "air")
                    )
                    self.assertTrue(d["source"].startswith("https://"))
                    self.assertGreaterEqual(len(d["fields"]), 5)
                    p = self.add(
                        "border-profiles",
                        dict(
                            d,
                            recipient="Local office",
                            valid_from=self.date,
                            valid_until=self.expiry,
                            code=market + flow,
                            edition="1",
                            **self.note,
                        ),
                    )
                    self.assertEqual(self.extra(p)["state"], "draft")
        self.assertNotIn("source", self.market("NO"))
        self.profile(jurisdiction="NO", fields=[], authority="Agency", source="Local fixture")

    def test_edition_review_and_non_bypass_when_no_entry(self):
        p = self.add("border-profiles", self.settings(mandatory=True))
        self.act(p, "review", self.ok, 400)
        self.add("border-profiles", self.settings(), 400)
        self.review(p)
        job = Shipment.objects.get(pk=self.job0["id"])
        with self.assertRaises(Conflict):
            guard_step(job, Stage.CLEARED, self.today)
        with self.assertRaises(Conflict):
            guard_step(job, Stage.DELIVERED, self.today)
        guard_step(job, Stage.DEPARTED, self.today)
        job.mode = "ocean"
        guard_step(job, Stage.CLEARED, self.today)
        job.mode = "air"
        option = self.act(p, "copy", {"edition": "02"})["preview"]["options"][0]
        self.assertEqual(option["values"]["fields"], self.market()["fields"])
        newer = self.act(p, "edition", dict(option["values"], **self.note))
        self.review(newer)
        self.assertEqual(self.extra(p)["state"], "superseded")
        with self.assertRaises(Conflict):
            guard_step(job, Stage.CLEARED, self.today)
        self.act(newer, "withdraw", self.note)
        guard_step(job, Stage.CLEARED, self.today)

    def test_wrong_versions_scopes_and_malformed_field_definitions(self):
        fields = self.market()["fields"]
        for change in (
            dict(key="A.B"),
            dict(allowed="A,A"),
            dict(source="sku"),
            dict(condition="permit"),
        ):
            b = deepcopy(fields)
            b[0].update(change)
            self.add("border-profiles", self.settings(fields=b), 400)
        self.add("border-profiles", self.settings(fields=fields * 2), 400)
        e = self.approved()
        for i, changes in enumerate(
            [dict(mode="ocean"), dict(flow="export"), dict(jurisdiction="CA"), dict(code_digits=8)]
        ):
            bad = self.profile(code=str(i), **changes)
            self.prepare(e, bad, 400)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", "work/border-profiles", status=403)
        self.call("get", "work/filings", status=403)


class FilingTests(BorderCase):
    def test_approved_fields_tied_to_frozen_goods_and_open_tasks(self):
        e = self.approved()
        p = self.profile(code_digits=10, documents=[dict(kind="packing")])
        candidates = self.add("filings", dict(entry=e["id"]), 200, "find")["preview"]["options"]
        self.assertEqual(candidates[0]["values"]["profile"], p["id"])
        f = self.prepare(e, p)
        self.prepare(e, p, 400)
        self.act(e, "recall", self.note, 400)
        d = self.parts(f)
        self.assertEqual(d["v_PARTY"], "PARTY-25")
        self.assertEqual(d["goods"][0]["v_PROCEDURE"], "TEST")
        self.act(f, "complete", d, 400)
        doc = self.doc(kind="packing", raw="Original packing record")
        self.act(f, "complete", d, 409)
        d = self.parts(f)
        self.assertEqual(d["documents"][0]["document"], doc["id"])
        self.act(f, "complete", dict(d, goods=[]), 400)
        self.act(f, "complete", dict(d, goods=[dict(d["goods"][0], line="10000")]), 400)
        self.act(f, "complete", dict(d, v_DECL="IMP"), 400)
        self.act(f, "complete", dict(d, v_FILER="override"), 400)
        self.act(f, "complete", dict(d, v_FILER="override", correction="Updated reference"))
        self.assertEqual(self.extra(f)["proposal"]["changed"], ["v_FILER"])
        self.act(f, "review", self.ok, 400)
        self.review(f)
        self.assertTrue(
            Task.objects.filter(work_link=f["link"], completed_at__isnull=True).exists()
        )
        self.assertEqual(Filing.objects.get().sources.count(), 2)
        self.assertIn(f["number"], str(self.view(e)))
        self.act(f, "abandon", self.note)
        self.assertTrue(
            Task.objects.filter(work_link=e["link"], completed_at__isnull=True).exists()
        )
        self.act(e, "recall", self.note)
        self.assertEqual(self.extra(e)["state"], "correction")

    def test_gates_on_changed_local_document_or_withdrawn_profile(self):
        doc = self.doc(kind="packing", raw="Packing")
        p = self.profile(documents=[dict(kind="packing")])
        e = self.approved()
        f = self.prepare(e, p)
        self.act(f, "complete", self.parts(f))
        self.redo(doc)
        self.review(f, 409)
        self.review(f, result="decline")
        self.assertEqual(self.extra(f)["state"], "returned")
        next_file = self.prepare(e, p)
        self.act(next_file, "complete", self.parts(next_file))
        self.act(p, "withdraw", self.note)
        self.review(next_file, 400)
        self.act(next_file, "abandon", self.note)
        with self.assertRaises(ValidationError):
            guard_step(Shipment.objects.get(pk=self.job0["id"]), Stage.CLEARED, self.today)

    def test_review_restricts_code_lists_and_documents_to_declared_shipment(self):
        e = self.approved()
        data = self.market()
        fields = data["fields"]
        fields[3]["allowed"] = "IM,EX"
        fields[4]["kind"] = "digits"
        p = self.profile(fields=fields)
        f = self.prepare(e, p)
        d = self.parts(f)
        self.act(f, "complete", d, 400)
        d["v_ADDITIONAL"] = "8"
        elsewhere = self.doc(self.job(), kind="packing")
        self.act(
            f, "complete", dict(d, documents=[dict(document=elsewhere["id"], purpose="Extra")]), 400
        )
        self.act(f, "complete", dict(d, v_DECL="XX"), 400)
        self.act(f, "complete", d)
        self.review(f)
        self.use(self.owner, self.remote)
        self.call("get", f["link"][1:], status=404)
