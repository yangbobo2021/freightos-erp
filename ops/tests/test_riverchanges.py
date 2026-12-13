# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime

from ops.models import Task
from ops.river.models import RiverChange

from .river import RiverCase


class LateCalls(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()
        self.run = self.booked([self.a, self.c])

    def test_revision_requires_second_author_and_every_terminal_receipt(self):
        old = self.extra(self.run)["calls"]
        pending = self.shift(self.run, -67, -52)
        self.assertEqual(self.extra(self.run)["calls"], old)
        self.act(pending, "review", self.accept, 400)
        self.approve_shift(pending, -66, 400, confirmations=[])
        self.motion(self.run, 1, "arrive", -60, code=400)
        self.approve_shift(pending, -66)
        changed = self.extra(self.run)["calls"]
        self.assertNotEqual(old, changed)
        self.assertEqual(self.extra(pending)["state"], "active")
        before = RiverChange.objects.get().before
        self.assertEqual(
            datetime.fromisoformat(before[0]["start"]), datetime.fromisoformat(self.at(-60))
        )
        self.motion(self.run, 1, "arrive", -60, code=400)
        self.motion(self.run, 1, "arrive", -52)

    def test_closed_window_invalidates_pending_recalculation(self):
        pending = self.shift(self.run, -63, -54)
        self.act(self.wc, "pause", self.proof)
        self.approve_shift(pending, -62, 400)
        self.assertEqual(self.extra(pending)["state"], "draft")
        self.review(pending, decision="decline")
        self.assertEqual(self.extra(pending)["state"], "rejected")
        self.act(self.wc, "resume", self.proof)
        self.motion(self.run, 1, "arrive", -60)

    def test_alongside_extension_then_delay_remaining_port_only(self):
        self.motion(self.run, 1, "arrive", -60)
        shift = self.shift(self.run, -59.8, -58)
        self.approve_shift(shift, -59.7)
        self.motion(self.run, 1, "depart", -58.1)
        original = self.extra(self.run)["calls"][0]
        second = self.shift(self.run, -57, -54, ref="SECOND")
        self.assertEqual(len(self.extra(second)["after"]), 1)
        self.approve_shift(second, -56.5)
        self.motion(self.run, 2, "arrive", -54)
        self.motion(self.run, 2, "depart", -53.2)
        self.assertEqual(original, self.extra(self.run)["calls"][0])

    def test_extension_cannot_overlap_another_boat(self):
        solo = self.craft("01114678")
        contract = self.review(self.add("river-sets", self.formation(solo)))
        self.booked([self.a, self.c], h=-59, voyage="OTHER", formation=contract["id"])
        self.motion(self.run, 1, "arrive", -60)
        self.act(
            self.run,
            "shift",
            dict(notified=self.at(-59.9), earliest=self.at(-58), latest=self.at(-52)),
            400,
        )

    def test_effect_on_reserved_cargo_and_nominations_is_visible(self):
        r = self.reposition(deadline=self.at(-55))
        self.unit(r)
        self.contract(r)
        self.allocate(r)
        n, _ = self.notices(r)
        self.admit(n)
        change = self.shift(self.run, -59, -48)
        issues = self.extra(change)["risks"]
        self.assertIn([r["number"], "due"], issues)
        self.assertIn([r["number"], "notice"], issues)
        self.approve_shift(change, -58)
        self.assertTrue(
            Task.objects.filter(
                work_link=r["link"], source="river-risk", completed_at=None
            ).exists()
        )
        self.motion(self.run, 1, "arrive", -48)
        self.motion(self.run, 1, "load", -47.9, r, 400)

    def test_replan_around_blocked_quay_frees_hold_task(self):
        new = self.window(self.c, berth="Q9")
        self.act(self.wc, "pause", self.proof)
        change = self.shift(self.run, -66, -59)
        self.approve_shift(change, -65)
        self.assertEqual(self.extra(self.run)["calls"][1]["window"], new["id"])
        self.assertFalse(
            Task.objects.filter(work_link=self.run["link"], completed_at=None).exists()
        )
