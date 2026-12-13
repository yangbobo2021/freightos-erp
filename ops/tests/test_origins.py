# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Follow the provenance of a plan in the reverse direction, from its exact output."""

from ops.models import Membership, Role

from .base import BusinessCase
from .test_impact import Impact
from .test_results import EvaluationSetup


class Origins(Impact, EvaluationSetup, BusinessCase):
    def linked(self, kind, pk, status=200, **kw):
        return self.call("get", "briefs/related", dict(kind=kind, target=pk, **kw), status)

    def test_requested_requote_and_follow_up_stay_distinct_from_accepted_origin(self):
        first = self.execute(self.request_plan(), 1, reason="Earlier arrival")
        old = self.issue(self.act(self.quote(first), "review", dict(decision="approved")))
        self.reply(old, "change")
        second = self.execute(self.create("briefs", dict(source=first["enquiry"], strategy="cost")))
        job = self.win(self.quote(second))
        third = self.follow(second, self.check(second))
        rows = self.linked("inbox", first["enquiry"])
        self.assertIsNone(rows["origin"])
        self.assertEqual([p["id"] for p in rows["entries"]], [second["id"], first["id"]])
        self.assertEqual([p["recommended"] for p in rows["entries"]], [True, False])
        self.assertTrue(all(p["relation"] == "source" for p in rows["entries"]))
        self.assertNotIn("Earlier arrival", str(rows))
        for p in (first, second):
            source = self.linked("quotes", p["quote"])
            self.assertEqual([r["id"] for r in source["entries"]], [p["id"]])
            self.assertEqual(source["entries"][0]["relation"], "created")
        job = self.call("get", f"shipments/{job['id']}")
        job_link = self.linked("shipments", job["id"], version=job["version"])
        self.assertEqual(job_link["origin"]["id"], second["id"])
        self.assertEqual(job_link["origin"]["relation"], "accepted")
        self.assertEqual([r["id"] for r in job_link["entries"]], [third["id"]])
        self.assertNotIn(first["number"], str(job_link))
        self.linked("shipments", job["id"], 409, version=job["version"] + 1)
        fresh = self.create(
            "shipments", dict(self.lane, customer=self.c["id"], quantity=1, equipment="LOOSE")
        )
        self.assertEqual(
            self.linked("shipments", fresh["id"]), dict(origin=None, entries=[], before=None)
        )
        self.use(self.owner, self.remote)
        self.linked("shipments", job["id"], 404)
        self.linked("quotes", second["quote"], 404)

    def test_crew_feedback_separate_from_supervisor_and_scope_rechecked(self):
        sales = self.member(Role.SALES)
        self.use(sales, self.workspace)
        p = self.execute(self.request_plan())
        p = self.call(
            "post",
            f"briefs/{p['id']}/feedback",
            dict(outcome="useful", feedback="Ready"),
            version=p["version"],
        )
        self.use(self.owner, self.workspace)
        job = self.win(self.quote(p))
        self.assess(p, self.view(p), verdict="partial", comment="Check contract comments here")
        result = self.linked("shipments", job["id"])["origin"]
        self.assertEqual((result["feedback"], result["verdict"]), ("useful", "partial"))
        self.assertNotIn("Check contract", str(result))
        self.use(sales, self.workspace)
        origin = self.linked("shipments", job["id"])["origin"]
        self.assertEqual(origin["feedback"], "useful")
        self.assertNotIn("verdict", origin)
        self.assertNotIn("instruction", origin)
        self.assertNotIn("brief", origin)
        self.assertNotIn("inputs", origin)
        self.use(self.member(Role.PRICING), self.workspace)
        self.assertFalse(self.linked("quotes", p["quote"])["entries"])
        self.assertIsNone(self.linked("shipments", job["id"])["origin"])
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.assertEqual(self.linked("shipments", job["id"])["origin"]["verdict"], "partial")
        Membership.objects.filter(workspace=self.workspace, user=sales).update(role=Role.OPS)
        self.use(sales, self.workspace)
        self.linked("quotes", p["quote"], 403)
        self.assertIsNone(self.linked("shipments", job["id"])["origin"])
        self.assertFalse(self.linked("inbox", p["enquiry"])["entries"])

    def test_bidirectional_task_link_after_withdrawal_and_cursor_pages(self):
        job = self.create(
            "shipments", dict(self.lane, customer=self.c["id"], quantity=1, equipment="LOOSE")
        )

        def follow():
            return self.create("briefs", dict(shipment=job["id"]))

        p = self.execute(follow())
        self.assertEqual(self.linked("tasks", p["task"])["entries"][0]["state"], "done")
        self.call(
            "post",
            f"briefs/{p['id']}/withdraw",
            dict(reason="Dispatch resolved"),
            version=p["version"],
        )
        row = self.linked("tasks", p["task"])["entries"][0]
        self.assertTrue(row["recommended"])
        self.assertEqual(row["state"], "withdrawn")
        ids = [p["id"]] + [follow()["id"] for _ in range(9)]
        page = self.linked("shipments", job["id"])
        latest = follow()
        more = self.linked("shipments", job["id"], before=page["before"])
        self.assertIsNone(more["before"])
        self.assertEqual([p["id"] for p in page["entries"] + more["entries"]], list(reversed(ids)))
        fresh = self.linked("shipments", job["id"])
        self.assertEqual(fresh["entries"][0]["id"], latest["id"])
        self.linked("shipments", job["id"], 400, before=0)
        self.linked("customers", self.c["id"], 404)
