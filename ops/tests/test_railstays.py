# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta, timezone

from ops.models import Role, Task
from ops.rail.models import RailStay

from .railstay import StationCase


class Placement(StationCase):
    def test_actual_loading_and_release_require_traceable_events(self):
        self.freight()
        self.stay("WRONG", -90, "load", 400)
        self.stay("LATE", -81.2, "load", 400, "departure")
        self.stay("EARLY", -200, "load", 400, "departure")
        r = self.stay("LOAD", -92, "load", kind="departure")
        self.act(r, "release", self.trace(-82), 400)
        self.act(r, "release", self.trace(-80), 400)
        self.released(r, -81.1)
        self.assertIn(r["number"], str(self.view(self.w)))
        self.assertIn(r["number"], str(self.view(self.r)))
        self.assertEqual(self.extra(r)["facts"]["cargo"][0]["bill"], "WBJ1")
        self.stay("LOAD2", -92, "load", 400, "departure")
        self.stay("WAIT", -77, "wait", 400)
        self.stay("ARR", -78, status=400)
        u = self.stay()
        self.act(u, "release", self.trace(-70), 400)
        self.unload()
        self.released(u)
        self.assertEqual(RailStay.objects.get(pk=u["id"]).shares.get().packages, 12)
        self.assertFalse(Task.objects.filter(source="rail-stay", completed_at=None).exists())

    def test_constructive_notice_order_and_release_corrections(self):
        self.freight()
        source = dict(
            constructive=self.at(-76),
            notified=self.at(-74),
            notification="Receivers 023",
            ordered=self.at(-73),
        )
        for options in [
            dict(constructive=self.at(-78)),
            dict(notification=""),
            dict(ordered=self.at(-75)),
            dict(interchange=self.at(-70)),
        ]:
            self.stay(placed=-72, status=400, **(source | options))
        local = (self.now - timedelta(hours=73)).astimezone(timezone(timedelta(hours=8)))
        s = self.stay(placed=-72, **(source | dict(ordered=local.isoformat())))
        self.stay("DUPE", status=400)
        self.board_hop(self.t, self.r, -76, key="unload", code=400)
        self.unload(-71)
        self.act(s, "release", self.trace(-40))
        self.act(s, "review", self.accept, 400)
        self.review(s, decision="decline")
        self.assertEqual(self.extra(s)["state"], "open")
        self.released(s)
        self.assertEqual(RailStay.objects.get().releases.count(), 2)
        self.act(s, "withdraw", self.proof)
        self.assertEqual(self.extra(s)["state"], "void")
        self.stay("LATE", -68, status=400, **source)
        self.stay("NEW", -72, **source)

    def test_container_occupancy_continues_after_wagon_release(self):
        self.cars()
        left, right = self.boxes
        whole = self.released(self.stay("W1"), -72)
        self.assertEqual(len(self.extra(whole)["facts"]["cargo"]), 2)
        first = self.stay("C1", box=left[2]["id"])
        self.stay("CX", status=400, box=left[2]["id"])
        self.act(self.w, "release", self.trace(-74, "EARLY"), 400)
        self.act(self.w, "release", self.trace(-70, "TIME"))
        self.released(first, -52)
        self.assertEqual(self.extra(first)["facts"]["cargo"][0]["weight"], "12000")
        second = self.released(self.stay("C2", box=right[2]["id"]), -10)
        self.assertEqual(self.extra(second)["facts"]["device"], right[2]["code"])
        self.assertEqual(
            RailStay.objects.get(pk=second["id"]).shares.get().order_id, right[1]["id"]
        )

    def test_empty_limits_history_forecast_and_no_future_sampling(self):
        for i, h in enumerate((2, 4, 6, 8, 21)):
            r = self.released(self.empty("H" + str(i), -155 + i * 5), -155 + i * 5 + h)
            self.assertLess(self.extra(r)["forecast"]["count"], 5)
        self.released(self.empty("LATER", -40), -2)
        new = self.empty("N", -103)
        forecast = self.extra(new)["forecast"]
        self.assertEqual((forecast["count"], forecast["median"], forecast["p80"]), (5, 360, 480))
        self.act(self.w, "release", self.trace(-108), 400)
        self.act(self.w, "release", self.trace(-97))
        self.act(new, "release", self.trace(-91), 400)
        self.released(new, -98)
        self.assertEqual(self.extra(new)["forecast"], forecast)

    def test_occupancy_blocks_closing_and_respects_role_and_workspace(self):
        self.freight()
        self.unload()
        s = self.stay()
        self.step_job(self.j, "arrived", day=-2)
        info = dict(place="Gate", authority="Consignee")
        self.act(self.r, "notify", self.trace(-32, "Notify", channel="mail", **info))
        self.act(
            self.r,
            "collect",
            self.trace(
                -20,
                "PICK",
                lines=[dict(lot=self.extra(self.r)["lots"][0]["id"], packages=12, damaged=0)],
                **info,
            ),
        )
        self.step_job(self.j, "delivered", day=0)
        self.step_job(self.j, "closed", 400, day=0)
        self.party(self.member(Role.ACCOUNTANT))
        self.act(s, "release", self.trace(-24), 403)
        self.party(ws=self.remote)
        self.call("get", s["link"][1:], status=404)
        self.party()
        self.released(s)
        self.step_job(self.j, "closed", day=0)
        self.act(s, "withdraw", self.proof, 400)
