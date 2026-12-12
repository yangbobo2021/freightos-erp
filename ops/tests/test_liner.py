# SPDX-FileCopyrightText: 2026 yangbobo2021

from django.utils.dateparse import parse_datetime

from ops.liner.models import PortCall, SlotEvent, SpaceRequest
from ops.models import Role, Task

from .liner import LinerCase


class LinerTests(LinerCase):
    def test_rotation_copy_uses_local_day_and_assigns_a_new_identity(self):
        self.add("liner-voyages", self.vessel(calls=self.rotation()[::-1]), 400)
        rows = self.rotation()
        rows[2].update(
            eta="2027-03-27T08:00:00+01:00", etd="2027-03-27T10:45:00+01:00", cutoff=None
        )
        rows[0].update(
            eta="2027-02-19T06:00:00+08:00", etd="2027-02-20T06:00:00+08:00", cutoff=None
        )
        rows[1].update(
            eta="2027-03-16T03:00:00+08:00", etd="2027-03-17T08:00:00+08:00", cutoff=None
        )
        v = self.liner(calls=rows)
        self.add("liner-voyages", self.vessel(), 400)
        n = self.act(
            v,
            "repeat",
            dict(vessel="VJ", registry="REG001", voyage="Q28", days=7, evidence="Repeat"),
        )
        self.assertEqual(self.extra(n)["state"], "draft")
        self.assertEqual(self.extra(n)["queue"], [])
        target = PortCall.objects.get(voyage_id=n["id"], seq=3)
        self.assertEqual(target.etd, parse_datetime("2027-04-03T10:45:00+02:00"))
        self.space(n, status=400)
        self.publish(n)
        self.amend(n, 0)
        self.assertEqual(self.extra(n)["edition"], 3)
        self.assertEqual(len(self.view(n)["downloads"]), 1)
        self.act(n, "cancel", dict(evidence="Omitted"))
        self.assertFalse(self.view(n)["downloads"])

    def test_per_segment_capacity_and_scoped_allotments(self):
        v = self.liner()
        rule = dict(
            title="Origin",
            first=1,
            last=2,
            country="CN",
            kind="box",
            principal=self.other["id"],
            plugs=1,
            evidence="Contract",
        )
        self.act(v, "limit", dict(rule, port="SGSIN"), 400)
        self.act(v, "limit", rule)
        a = self.space(v, end=2, equipment="40RF", teu=2, plugs=1)
        self.firm(a)
        b = self.space(v, equipment="40RF", teu=2, plugs=1)
        self.assertEqual(self.extra(b)["shortage"][0]["key"], "plugs")
        self.firm(b, 400)
        self.act(v, "limit", dict(rule, title="invalid", plugs=0), 400)
        self.firm(self.space(v, start=2, equipment="40RF", teu=4, quantity=2, plugs=2))
        self.assertEqual(
            [x["free"] for x in self.extra(v)["limits"] if x["key"] == "teu"], ["2", "0"]
        )
        self.assertEqual({x["seq"] for x in self.extra(b)["shortage"]}, {1, 2})
        self.space(v, start=3, end=2, status=400)
        self.space(v, equipment="20GP", plugs=1, status=400)
        self.space(v, ready=self.when(-12), status=400)
        self.use(self.member(Role.OPS), self.workspace)
        self.act(v, "limit", dict(rule, title="new"), 403)
        self.act(b, "standby", dict(evidence="Test"), 403)

    def test_optimize_queued_lots_and_revalidate_before_committing(self):
        v = self.liner(teu=2, overbook=0)
        a = self.space(v, teu=2, priority=1)
        b, c = (self.space(v, teu=1) for _ in range(2))
        p = self.plan_slots(v, "service")
        self.assertEqual([x["lot"] for x in p["items"]], [str(a["id"])])
        proposal = self.plan_slots(v, "count")
        self.assertEqual({x["lot"] for x in proposal["items"]}, {str(b["id"]), str(c["id"])})
        self.act(v, "allocate", dict(proposal, items=proposal["items"][:1]), 409)
        self.amend(v, 2)
        self.assertTrue(self.extra(b)["needs_review"])
        self.act(v, "allocate", proposal, 409)
        refreshed = self.plan_slots(v, "count")
        self.act(v, "allocate", refreshed)
        self.assertFalse(self.extra(b)["needs_review"])
        self.assertEqual(len(self.extra(v)["committed"]), 2)
        self.assertEqual(Task.objects.filter(completed_at=None, source="liner-queue").count(), 1)
        self.assertEqual(
            len(self.act(v, "recommend", dict(method="count"))["preview"]["options"]), 0
        )

    def test_conditional_standby_roll_and_cancellation_are_atomic(self):
        v = self.liner(teu=2)
        a = self.space(v, teu=2)
        self.firm(a)
        b = self.space(v)
        c = self.space(v)
        self.act(b, "standby", dict(evidence="Sales authority"))
        self.act(c, "standby", dict(evidence="Over cap"), 400)
        self.firm(b, 400)
        self.cancel_lot(a)
        self.firm(b)
        self.act(v, "cancel", dict(evidence="Pending"), 400)
        other = self.liner(voyage="V2", calls=self.rotation(1))
        roll = dict(voyage=other["id"], origin=1, destination=2, evidence="Rollover confirmed")
        self.act(b, "roll", roll, 400)
        self.assertEqual(self.extra(b)["state"], "accepted")
        d = self.act(b, "roll", dict(roll, destination=3))
        self.assertEqual(self.extra(b)["state"], "rolled")
        self.assertEqual(self.extra(d)["state"], "wait")
        self.assertEqual(SpaceRequest.objects.get(pk=d["id"]).prior_id, b["id"])
        self.cancel_lot(c)
        self.act(v, "cancel", dict(evidence="Rerouted"))
        self.assertEqual(SlotEvent.objects.filter(lot_id=b["id"]).count(), 4)
        self.use(self.owner, self.remote)
        self.call("get", d["link"][1:], status=404)

    def test_break_bulk_roro_and_liquid_capacity(self):
        v = self.liner(area=15)
        opts = dict(teu=0, equipment="")
        self.space(v, kind="roro", category="vehicle", status=400, **opts)
        self.space(v, kind="liquid", category="liquid", status=400)
        o = self.space(v, kind="roro", area=14, category="vehicle", **opts)
        self.firm(o)
        self.firm(self.space(v, kind="break", area=2, **opts), 400)
        self.firm(self.space(v, kind="liquid", category="liquid", **opts))
        self.firm(self.space(v, kind="bulk", category="bulk", **opts))
        self.space(v, category="medical", status=400)
        self.assertEqual(len(self.extra(v)["committed"]), 3)

    def test_linked_forwarding_confirmation_and_gate(self):
        j = self.job()
        booking = self.confirmed(j)
        b = self.refresh(j)
        v = self.liner()
        self.space(v, booking=booking["id"], kg=100, status=400)
        a = self.space(v, booking=booking["id"])
        self.space(v, booking=booking["id"], status=400)
        self.act(booking, "cancel", dict(at=self.when(-23), evidence="Undo"), 400)
        u = self.ready_unit(booking)
        self.move(u, "board", -13, 400)
        self.firm(a, 400)
        self.firm(a, reference=b["booking"])
        self.amend(v, 1)
        self.move(u, "board", -13, 400)
        self.act(a, "change", dict(evidence="Accepted new plan"))
        self.move(u, "board", -13)
        self.cancel_lot(a, 400)
