# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.exceptions import ValidationError

from ops.models import Shipment, Stage
from ops.road.cartage import guard_step
from ops.road.models import RoadIssue, RoadOrder, RoadStop

from .haul import HaulCase, rule


class RecoveryTests(HaulCase):
    def rate_exception(self):
        self.tariff(
            terms=[rule("pieces", "1"), rule("km", "1"), rule("return", "10"), rule("repeat", "7")]
        )
        return self.cost()["title"][0]

    def issue(self, seq=2, minute=-94, kind="refused", **kw):
        self.point("report", seq, minute, kind=kind, **kw)
        self.assertEqual(self.extra(self.trip)["state"], "hold")
        key = RoadIssue.objects.get(state="open").pk
        self.incident = {"link": f"/work/road-issues/{key}"}

    def partial(self, kind="refused", **kw):
        self.dispatched(**kw)
        self.pick()
        self.point("arrive", 2, -101, km=32010)
        self.point("work", 2, -98)
        self.batch(2, -96, "PART1", 2)
        self.issue(kind=kind)
        self.assertEqual(self.extra(self.incident)["pending"], 3)
        self.point("leave", 2, -90, 400)
        self.batch(2, -90, "PART2", 3, 400)

    def options(self, **kw):
        params = dict(
            at=self.t(-90),
            earliest=self.t(-80),
            deadline=self.t(20),
            duration=7,
            via=self.c["id"],
            dwell=5,
        )
        return {
            o["values"]["decision"]: o["values"]
            for o in self.act(self.incident, "compare", dict(params, **kw))["preview"]["options"]
        }

    def choose(self, which="retry", **kw):
        self.party(self.supervisor)
        opts = self.options(**kw)
        self.assertIn(which, opts)
        self.act(self.incident, "resolve", dict(opts[which], **self.proof))
        self.party()
        self.assertEqual(self.extra(self.trip)["state"], "active")

    def test_rejected_balance_returned_to_sender_with_fresh_receipt(self):
        self.partial()
        self.act(self.incident, "compare", dict(at=self.t(-90)))
        vals = self.options()["return"]
        self.act(self.incident, "resolve", dict(vals, **self.proof), 400)
        self.choose("return")
        self.point("leave", 2, -89)
        self.point("arrive", 3, -74, km=32020)
        self.point("work", 3, -73)
        self.batch(3, -68, "RET", 4, 400)
        self.batch(3, -65, "RET", 3)
        self.point("leave", 3, -63)
        self.point("arrive", 4, -62, km=32020)
        o = RoadOrder.objects.get()
        self.assertEqual(
            (o.accepted, o.returned, o.shortage, o.disposition), (2, 3, 0, "partial_return")
        )
        self.assertEqual(self.extra(self.order)["state"], "complete")
        self.assertEqual(self.extra(self.trip)["state"], "complete")
        self.assertEqual(RoadStop.objects.get(sequence=2).packages, 2)
        self.assertEqual(RoadStop.objects.get(sequence=3).kind, "return")
        self.assertIn("GBP 32.00", self.rate_exception())

    def test_redelivery_stages_only_the_remaining_goods_and_replays_deadlines(self):
        self.partial()
        self.party(self.supervisor)
        self.assertNotIn("retry", self.options(deadline=self.t(-55)))
        self.assertNotIn("retry", self.options(via=None))
        old = self.options()["retry"]
        self.act(self.incident, "resolve", dict(old, dwell=10, **self.proof), 409)
        self.choose("retry")
        self.assertIn("经停", str(self.view(self.trip)))
        self.point("leave", 2, -88)
        self.point("arrive", 3, -76, site="C", km=32022)
        self.point("leave", 3, -72, 400, site="C")
        self.point("leave", 3, -70, site="C")
        self.point("arrive", 4, -56, site="B", km=32031)
        self.point("work", 4, -54, site="B")
        self.batch(4, -51, "R-3", 4, 400, site="B")
        self.batch(4, -48, "R-3", 3, site="B")
        self.point("leave", 4, -47, site="B")
        self.point("arrive", 5, -34, km=32043)
        o = RoadOrder.objects.get()
        self.assertEqual((o.accepted, o.returned, o.disposition), (5, 0, "signed"))
        self.assertEqual(
            list(
                o.stops.filter(kind="drop").order_by("sequence").values_list("packages", flat=True)
            ),
            [2, 3],
        )
        self.assertEqual(self.extra(self.trip)["state"], "complete")

        self.assertIn("GBP 43.00", self.rate_exception())

    def test_short_delivery_requires_review_and_is_never_marked_signed(self):
        job = self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                goods="Books",
                origin="GBLHR",
                destination="DEHAM",
                quantity=1,
                equipment="40HQ",
                packages=5,
                weight=300,
                volume="1.2",
            ),
        )
        self.partial("short", shipment=job["id"], purpose="first")
        self.choose("short")
        self.point("leave", 2, -89)
        self.point("arrive", 3, -75, km=32023)
        o = RoadOrder.objects.get()
        self.assertEqual((o.accepted, o.shortage, o.disposition), (2, 3, "short"))
        self.assertEqual(self.extra(self.incident)["state"], "resolved")
        with self.assertRaisesMessage(ValidationError, "退回或未确认"):
            guard_step(Shipment.objects.get(pk=job["id"]), Stage.DEPARTED, None)

    def test_partial_collection_and_zero_collection_do_not_invent_delivery(self):
        self.dispatched()
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -129)
        self.batch(1, -126, "P", 3)
        self.issue(1, -125, "short")
        self.choose("short", at=self.t(-124))
        self.point("leave", 1, -121)
        self.point("arrive", 2, -100, km=32010)
        self.point("work", 2, -98)
        self.batch(2, -96, "DROP", 4, 400)
        self.batch(2, -95, "DROP", 3)
        o = RoadOrder.objects.get()
        self.assertEqual((o.accepted, o.shortage, o.disposition), (3, 2, "short"))

    def test_empty_pickup_cancels_future_stop_without_losing_audit(self):
        self.dispatched()
        self.point("arrive", 1, -132, km=32000)
        self.issue(1, -125, "short")
        self.choose("short", at=self.t(-124))
        self.point("leave", 1, -121)
        self.assertEqual(self.extra(self.trip)["current"], 3)
        self.point("arrive", 3, -120, km=32000)
        self.assertEqual(RoadStop.objects.get(sequence=2).state, "void")
        self.assertEqual(RoadOrder.objects.get().shortage, 5)

    def test_resume_rechecks_road_version_and_continues_after_customer_approval(self):
        self.partial("delay")
        self.act(self.road, "revoke", self.proof)
        replacement = self.matrix("MAP-ALT")
        self.party(self.supervisor)
        self.assertEqual(self.options(), {})
        self.choose("resume", matrix=replacement["id"])
        self.batch(2, -83, "FIN", 3, 400)
        self.batch(2, -75, "FIN", 3)
        self.point("leave", 2, -70)
        self.point("arrive", 3, -57, km=32020)
        self.assertEqual(RoadOrder.objects.get().disposition, "signed")
        self.assertEqual(self.extra(self.schedule)["state"], "complete")

    def test_unplanned_stop_records_actual_distance_before_rerouting(self):
        self.dispatched()
        self.pick()
        self.point("interrupt", 2, -110, 400, km=32005)
        self.point("interrupt", 2, -110, 400, km=32000, site="C")
        self.point("interrupt", 2, -110, km=32005, site="C")
        issue = RoadIssue.objects.get()
        self.incident = {"link": f"/work/road-issues/{issue.pk}"}
        self.assertEqual(issue.stop.details["observed_drive"], 7)
        self.assertEqual(issue.stop.km, 5)
        self.assertEqual(self.extra(self.trip)["state"], "hold")
        self.choose("resume", at=self.t(-109))
        self.point("leave", 2, -108, site="C")
        self.point("arrive", 3, -95, site="B", km=32014)
        self.point("work", 3, -94, site="B")
        self.batch(3, -85, site="B")
        self.point("leave", 3, -84, site="B")
        self.point("arrive", 4, -70, site="A", km=32028)
        self.assertEqual(self.extra(self.trip)["state"], "complete")
        self.assertEqual(issue.stop.run.snapshot["actual_km"], "28")
