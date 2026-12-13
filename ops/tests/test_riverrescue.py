# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.river.models import RiverLoad, RiverMovement, RiverRecovery

from .river import RiverCase


class RiverRescue(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()

    def report(self, r, run, h=-66, code=200, **kw):
        body = self.receipt(
            h,
            "FAIL",
            kind="roll",
            visit=f"{run['id']}-V1",
            custody="Q WH1",
            ready=self.at(h + 2),
            deadline=self.at(12),
            transfers=0,
            authority="Provider and client",
        )
        return self.act(r, "disrupt", dict(body, **kw), code)

    def release(self, issue, h=-65, code=200):
        return self.review(issue, code, at=self.at(h), reference="RELEASE")

    def complete_run(self, run, h, order=None):
        self.motion(run, 1, "arrive", h)
        if order:
            self.motion(run, 1, "load", h + 0.2, order)
        self.motion(run, 1, "depart", h + 0.5)
        self.motion(run, 2, "arrive", h + 2.8)
        if order:
            self.motion(run, 2, "unload", h + 3, order)
        self.motion(run, 2, "depart", h + 3.2)

    def choice(self, issue, h=-42, **kw):
        p = self.choices(issue, **kw)
        self.assertTrue(p["options"], p)
        return dict(p["options"][0]["values"], **self.receipt(h, "BOOK2"))

    def test_missed_connection_preserves_first_leg_and_custody(self):
        first = self.dry_run([self.a, self.b])
        failed = self.dry_run([self.b, self.c], -51, "MISS")
        later = self.dry_run([self.b, self.c], -30, "NEXT")
        j, r = self.dry_order(transfers=1)
        self.allocate(r, run=first["id"])
        self.shipped(j)
        self.complete_run(first, -60, r)
        self.report(r, failed, -58, 400, kind="miss")
        issue = self.report(r, failed, -54, kind="miss", ready=self.at(-48))
        self.assertEqual(self.extra(issue)["terminal"], self.b["id"])
        self.release(issue, -52)
        self.assertEqual(self.extra(r)["state"], "stranded")
        self.assertEqual(
            RiverLoad.objects.filter(hop__run_id=first["id"], active=True).get().state, "unloaded"
        )
        self.assertEqual(RiverLoad.objects.filter(hop__run_id=failed["id"]).get().state, "removed")
        self.assertFalse(self.choices(issue, run=failed["id"])["options"])
        opts = self.choice(issue)
        self.act(issue, "resume", dict(opts, at=self.at(-27)), 400)
        self.assertFalse(RiverLoad.objects.filter(hop__run_id=later["id"]).exists())
        self.act(issue, "resume", opts)
        self.assertEqual(self.extra(r)["state"], "moving")
        self.assertEqual(self.extra(issue)["state"], "done")
        self.complete_run(failed, -51)
        self.complete_run(later, -30, r)
        self.assertEqual(
            list(
                RiverMovement.objects.filter(kind="unload")
                .order_by("at")
                .values_list("run_id", flat=True)
            ),
            [first["id"], later["id"]],
        )
        self.assertEqual(self.extra(r)["state"], "arrived")
        self.step_job(j, "arrived", day=-1)
        self.signed(r)
        self.assertEqual(self.extra(r)["state"], "done")

    def test_reject_during_check_frees_original_dispatch_only(self):
        run = self.dry_run([self.a, self.c])
        j, r = self.dry_order()
        self.allocate(r)
        self.shipped(j)
        self.report(r, run, code=400, kind="miss")
        self.report(r, run, code=400, visit="OTHER")
        self.report(r, run, code=400, ready=self.at(-80))
        issue = self.report(r, run)
        self.act(issue, "review", dict(self.accept, at=self.at(-63), reference="R"), 400)
        self.release(issue, -67, 400)
        self.motion(run, 1, "arrive", -60)
        self.motion(run, 1, "load", -59.9, r, 400)
        self.review(issue, decision="decline")
        self.motion(run, 1, "load", -59.9, r)
        self.motion(run, 1, "depart", -59.6)
        self.report(r, run, -59.2, 400, reference="SECOND")
        self.assertEqual(RiverLoad.objects.get().state, "loaded")
        self.assertEqual(RiverRecovery.objects.get().state, "rejected")

    def test_occupancy_changes_invalidate_resume_and_exclude_original_voyage(self):
        run = self.dry_run([self.a, self.c])
        later = self.dry_run([self.a, self.c], -30, "NEXT", loose=25000)
        j, r = self.dry_order()
        self.allocate(r, run=run["id"])
        issue = self.report(r, run)
        self.release(issue)
        self.assertFalse(self.choices(issue, run=run["id"])["options"])
        plan = self.choice(issue)
        self.step_job(j, "booked", 400)
        _, other = self.dry_order("J2")
        self.allocate(other, run=later["id"])
        self.act(issue, "resume", plan, 400)
        self.assertFalse(self.choices(issue)["options"])
        self.act(other, "unplan", self.proof)
        self.act(issue, "resume", self.choice(issue))
        self.assertEqual(self.extra(r)["state"], "planned")
        self.step_job(j, "booked")
        self.act(r, "unplan", self.proof, 400)

    def test_release_waits_for_terminal_cancellation_and_rebuilds_both_notices(self):
        run = self.booked([self.a, self.c])
        self.booked([self.a, self.c], voyage="NEXT", h=-30)
        r = self.reposition()
        self.unit(r)
        self.contract(r)
        self.allocate(r, run=run["id"])
        n, _ = self.notices(r)
        self.admit(n, -60)
        issue = self.report(r, run, -60)
        self.release(issue, -58, 400)
        self.nt(n, "recall", -59, "C1", correlates="MSG")
        self.release(issue, -58, 400)
        self.nt(n, "cancel", -58, "YES", correlates="C1")
        self.release(issue, -57)
        self.assertEqual(self.extra(n)["state"], "void")
        self.act(issue, "resume", self.choice(issue))
        fresh = self.notices(r)
        self.assertEqual(len(fresh), 2)
        self.assertNotEqual(fresh[0]["id"], n["id"])

    def test_extend_after_exhausting_eligible_services(self):
        run = self.dry_run([self.a, self.c])
        self.dry_run([self.a, self.c], -30, "NEXT")
        j, r = self.dry_order()
        self.allocate(r)
        issue = self.report(r, run, deadline=self.at(-45))
        self.release(issue)
        self.assertFalse(self.choices(issue)["options"])
        data = self.receipt(-40, "MORE", deadline=self.at(-25))
        self.act(issue, "extend", data, 400)
        self.party(self.lead)
        self.act(issue, "extend", dict(data, deadline=self.at(-46)), 400)
        self.act(issue, "extend", data)
        self.act(issue, "extend", dict(data, deadline=self.at(0)), 400)
        self.party()
        self.act(issue, "resume", self.choice(issue), 400)
        self.act(issue, "resume", self.choice(issue, h=-38))
        self.assertEqual(RiverRecovery.objects.get().extensions[0]["before"], self.at(-45))
