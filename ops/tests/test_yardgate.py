# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from ops.models import Task
from ops.yard.models import YardTicket, YardUse, YardVisit

from .yard import YardCase


class GateTests(YardCase):
    def setUp(self):
        super().setUp()
        self.lanes()
        self.grant()

    def pending(self, source):
        return Task.objects.filter(source="yard-" + source, completed_at=None).exists()

    def test_authority_credentials_and_tolerance_required_before_entry(self):
        r = self.book(trailer="X1")
        self.party(self.dispatch)
        self.checkin(r, code=403)
        self.party(self.gate)
        for bad in [
            dict(appointment="Another"),
            dict(plate="PLX"),
            dict(driver="Another"),
            dict(box="X"),
            dict(trailer="X2"),
            dict(m=-331),
            dict(m=-284),
        ]:
            self.checkin(r, code=400, **dict(dict(trailer="X1"), **bad))
        self.checkin(r, m=-330, trailer="x-1")
        self.assertEqual(self.extra(r)["state"], "waiting")
        self.assertNotIn("Spring", json.dumps(self.view(r)))
        self.act(r, "miss", self.receipt(-255), 403)
        self.party()
        self.act(r, "cancel", self.receipt(-250), 400)
        self.act(r, "refuse", self.receipt(-245))
        self.assertTrue(self.pending("access"))
        self.assertFalse(YardVisit.objects.get().plans.get().spans.filter(held=True).exists())
        self.act(r, "follow", self.receipt(-246), 400)
        self.act(r, "follow", self.receipt(-244))
        self.assertFalse(self.pending("access"))
        self.act(r, "follow", self.receipt(-240), 400)

    def test_queue_stages_vehicle_and_credits_actual_duration_on_departure(self):
        self.facility("H1", "hold")
        r = self.book()
        self.party(self.gate)
        self.inside(r)
        self.move(r, "H1", -293, "stage")
        self.assertIn("H1", json.dumps(self.call("get", "work/yard-visits")["overview"]))
        self.move(r, "G2", -286, code=400)
        self.move(r, "D1", -275)
        self.assertFalse(YardUse.objects.filter(point__code="H1", completed=None).exists())
        self.move(r, "D1", -270, code=400)
        self.finish(r, "D2", -240, 400)
        self.finish(r, "D1", -248)
        self.move(r, "G2", -249, code=400)
        self.move(r, "G2", -240, code=400, ref="D1--275")
        self.handle(r, "G2", -240)
        v = YardVisit.objects.get()
        self.assertEqual(v.measured, 27)
        self.assertEqual(v.state, "done")
        self.assertFalse(v.plans.get().spans.filter(held=True).exists())
        self.assertFalse(v.uses.filter(completed=None).exists())
        self.assertEqual(v.uses.count(), 4)
        self.assertIn(v.number, json.dumps(self.view(self.dock)))
        self.party()
        self.assertEqual(self.book("NEXT", -180)["slug"], "yard-visits")
        self.assertEqual(YardVisit.objects.last().plans.get().samples, 1)

    def test_active_dock_blocks_early_release_and_compatible_switch_is_audited(self):
        self.facility("D2", "dock")
        self.facility("D3", "dock", height="2")
        r = self.book()
        v = self.book("B", -200)
        self.inside(r)
        self.move(r, "D1", -290)
        self.inside(v, "B", -200)
        self.move(v, "D1", -190, code=400)
        self.block(self.dock, -208, 0)
        self.assertTrue(self.pending("stand"))
        self.party(self.gate)
        self.move(v, "D2", -190, code=400)
        self.party(self.keeper)
        self.move(v, "D3", -190, code=400)
        self.handle(v, "D2", -190, 20)
        self.finish(r, "D1", -175)
        use = YardUse.objects.get(visit_id=v["id"], span__phase="service")
        self.assertEqual((use.point.code, use.span.point.code), ("D2", "D1"))
        self.assertFalse(self.pending("stand"))
        self.assertFalse(use.span.held)
        self.assertEqual(self.options("Z", -200, 50), [])

    def test_stale_vehicle_still_inside_prevents_next_checkin_in_another_yard(self):
        r = self.book()
        east = self.site("EAST", self.location("NEW"))
        self.lanes(east)
        v = self.book("B", -200, plate="PLT1", yard=east["id"])
        self.inside(r)
        self.checkin(v, "B", -200, 400, plate="PLT1")
        self.party(self.gate)
        self.call("get", v["link"][1:], status=404)
        self.assertEqual(self.call("get", "work/yard-visits")["count"], 1)
        self.party()
        self.handle(r, "D1", -270)
        self.handle(r, "G2", -260)
        self.checkin(v, "B", -200, plate="PLT1")

    def test_entered_scale_requires_last_valid_ticket_and_independent_variance_review(self):
        r = self.book(weighing="pair")
        self.inside(r)
        self.move(r, "W1", -290)
        self.finish(r, "W1", -288, 400)
        self.weigh(r, "12000.001", -288, "E1")
        self.assess(r, "E1", -287, 400)
        self.party(self.lead)
        self.assess(r, "E1", -287, 400)
        self.assertTrue(self.pending("scale"))
        self.weigh(r, 11980, -287, "E2")
        self.assertFalse(self.pending("scale"))
        self.finish(r, "W1", -285)
        self.handle(r, "D1", -280, 30)
        self.move(r, "W1", -245)
        self.weigh(r, 11990, -244, "E2", 400)
        self.weigh(r, 11990, -244, "E3")
        self.assess(r, "E3", -243, 400)
        self.weigh(r, "9480.001", -243, "E4")
        self.finish(r, "W1", -242, 400)
        self.assess(r, "E4", -242, 400)
        self.party()
        self.assess(r, "E4", -242)
        self.assertFalse(self.pending("scale"))
        self.weigh(r, "9470", -241, "E5")
        self.finish(r, "W1", -240, 400)
        self.party(self.lead)
        self.assess(r, "E4", -240, 400)
        self.assess(r, "E5", -240, decision="return")
        self.weigh(r, 9480, -239, "E6")
        self.finish(r, "W1", -235)
        self.handle(r, "G2", -230)
        self.assertEqual(
            list(YardTicket.objects.order_by("pk").values_list("state", flat=True)),
            ["held", "clear", "held", "accepted", "returned", "clear"],
        )
        self.assertEqual(YardTicket.objects.last().net, 2500)
        self.assertFalse(self.pending("scale"))

    def test_load_uses_exit_minus_entry_and_single_weighing_needs_no_duplicate_reading(self):
        r = self.book(service="load", weighing="pair")
        self.inside(r)
        self.move(r, "W1", -290)
        self.weigh(r, 9400, -288, "A")
        self.finish(r, "W1", -285)
        self.handle(r, "D1", -280, 30)
        self.move(r, "W1", -245)
        self.weigh(r, 11900, -244, "B")
        self.finish(r, "W1", -240)
        self.assertEqual(YardTicket.objects.last().net, 2500)
        self.handle(r, "G2", -235)
        s = self.book("B", -200, service="weigh")
        self.inside(s, "B", -200)
        self.move(s, "W1", -190)
        self.weigh(s, 9800, -186, "C")
        self.finish(s, "W1", -160)
        self.handle(s, "G2", -155)
        self.assertIsNone(YardTicket.objects.last().net)
