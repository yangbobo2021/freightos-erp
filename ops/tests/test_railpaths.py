# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from unittest.mock import patch

from ops.models import Role
from ops.rail.models import RailCall, RailLoad, RailPlan, RailStation, RailTrain

from .rail import RailCase


class RailPaths(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def one(self, tag="J1", **kw):
        job = self.job(tag)
        r = self.booking(job, tag, **kw)
        self.lot(r)
        return self.booked(r, tag + "-CONF")

    def shared(
        self, tag, origin=None, destination=None, pool="P1", kg=12000, service="part", **job
    ):
        orig = origin or self.a
        dest = destination or self.b
        record = self.job(
            tag,
            origin=RailStation.objects.get(pk=orig["id"]).place,
            destination=RailStation.objects.get(pk=dest["id"]).place,
            weight=kg,
            equipment="LCL",
            **job,
        )
        r = self.booking(
            record, tag, origin=orig["id"], destination=dest["id"], service=service, pool=pool
        )
        self.lot(r, items=[self.portion(12, kg, 12)])
        return self.booked(r, tag + "-CONF")

    def test_recommendation_never_writes_stale_identity_and_release_returns_capacity(self):
        train = self.train(gross=55000)
        w = self.wagon()
        self.place(train, self.slot(w, reserve=14000))
        booking = self.one()
        d = self.path(booking)
        self.assertFalse(RailLoad.objects.exists())
        self.act(w, "hold", self.trace(-2))
        self.assertFalse(self.routes(booking)["options"])
        self.act(booking, "allocate", d, 400)
        self.party(self.lead)
        self.act(w, "resume", self.trace(-1))
        self.party()
        self.act(booking, "allocate", d, 400)
        self.assertFalse(RailPlan.objects.exists())
        self.allocate(booking)
        self.assertEqual(self.extra(train)["available"][0]["gross"], "16000")
        self.assertEqual(self.extra(booking)["state"], "planned")
        slot = self.extra(train)["slots"][0]["id"]
        self.act(train, "remove", dict(rows=[dict(slot=slot)], **self.proof), 400)
        self.act(train, "change", dict(first=1, minutes=60, reference="R", **self.proof), 400)
        self.act(train, "cancel", dict(reference="R", **self.proof), 400)
        self.assertEqual(
            self.call(
                "get", "work/rail-trains", dict(shipment=RailPlan.objects.get().order.shipment_id)
            )["count"],
            1,
        )
        self.act(booking, "unplan", self.proof)
        self.assertEqual(self.extra(train)["available"][0]["gross"], "26000")
        self.assertEqual(RailPlan.objects.get().state, "void")
        self.act(train, "remove", dict(rows=[dict(slot=slot)], **self.proof))

    def test_shared_net_weight_segment_reuse_and_competing_approvals(self):
        train = self.train(self.a, self.b, self.c, gross=41000)
        self.place(train, self.slot(self.wagon(shared=True), last=3, reserve=10000))
        r = self.shared("J0")
        self.allocate(r)
        incompatible = self.shared("J1", pool="P2")
        self.assertFalse(self.routes(incompatible)["options"])
        extra = self.shared("J2", kg="14000.001")
        self.assertFalse(self.routes(extra)["options"])
        one, two = self.shared("J3", kg=14000), self.shared("J4", kg=14000)
        d = self.path(two)
        self.allocate(one)
        self.act(two, "allocate", d, 400)
        self.assertEqual(self.extra(train)["available"][0]["gross"], "0")
        last = self.shared("J5", self.b, self.c, kg=26000)
        self.allocate(last)
        self.assertEqual(self.extra(train)["available"][1]["gross"], "0")
        self.assertEqual(RailLoad.objects.count(), 3)

    def test_through_wagon_or_authorized_reload_and_gauge_change(self):
        first = self.train()
        second = self.train(self.b, self.d, gauge=1520, start=13, reference="R2")
        self.place(first, self.slot(self.wagon()))
        self.place(second, self.slot(self.wagon("W2", self.b, gauge=1520)))
        job = self.job(destination="PLPOZ", direction="export")
        r = self.booking(job, destination=self.d["id"], transfers=1)
        self.lot(r)
        self.booked(r)
        self.assertFalse(self.routes(r)["options"])
        other = self.job("J2", destination="PLPOZ", direction="export")
        c = self.booking(
            other,
            "RO2",
            destination=self.d["id"],
            transfers=1,
            reload=True,
            corridor=[dict(station=self.b["id"])],
        )
        self.lot(c)
        self.booked(c, "B2")
        self.assertFalse(self.routes(c, [second, first])["options"])
        self.assertFalse(self.routes(c, slack=400)["options"])
        self.allocate(c, [first, second])
        self.assertEqual(
            list(RailLoad.objects.order_by("hop__seq").values_list("transfer", flat=True)),
            ["start", "reload"],
        )

    def test_through_wagon_follows_both_trains_before_empty_wagon_and_carrier_limits(self):
        first = self.train()
        second = self.train(self.b, self.c, start=13, reference="R2", carrier=self.vendor["id"])
        through = self.wagon("Z")
        self.place(first, self.slot(self.wagon("A")), self.slot(through, 2))
        self.place(second, self.slot(self.wagon("B", self.b)), self.slot(through, 2))
        job = self.job(destination="DEBRV")
        r = self.booking(job, destination=self.c["id"], transfers=1)
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        self.assertEqual(
            list(RailLoad.objects.order_by("hop__seq").values_list("slot__wagon_id", flat=True)),
            [through["id"], through["id"]],
        )
        other = self.booking(
            self.job("J2", destination="DEBRV"),
            "RO2",
            destination=self.c["id"],
            transfers=1,
            restricted=True,
            reload=True,
        )
        self.lot(other)
        self.booked(other, "B2")
        self.assertFalse(self.routes(other)["options"])

    def test_box_layout_accounts_for_existing_boxes_and_exclusive_train(self):
        train = self.train(gross=150000)
        well = self.wagon(
            "W1",
            kind="well",
            patterns=[dict(pattern="20GP+20GP"), dict(pattern="40HQ")],
            shared=True,
        )
        self.place(train, self.slot(well), self.slot(self.wagon("W2"), 2))

        def boxed(i, equipment):
            j = self.job(str(i), equipment=equipment, weight=9000)
            box = self.create("containers", dict(shipment=j["id"], code=f"ABCU123456{i}", seal="S"))
            b = self.booking(j, str(i), service="box", pool="P")
            self.lot(b, kind="well", box=box["id"], tare=2000, items=[self.portion(12, 9000, 12)])
            return self.booked(b, "CF" + str(i))

        self.allocate(boxed(1, "20GP"))
        self.assertFalse(self.routes(boxed(2, "40HQ"))["options"])
        self.allocate(boxed(3, "20GP"))
        self.assertFalse(self.routes(boxed(4, "20GP"))["options"])
        self.assertFalse(self.routes(self.one("BL", service="train"))["options"])
        self.assertEqual(self.extra(train)["available"][0]["gross"], "98000")

    def test_historical_ranking_uses_prior_actuals_only_and_rechecks_inputs(self):
        a = self.train(start=3, service="Fast")
        b = self.train(start=4, service="Steady", reference="R2")
        self.place(a, self.slot(self.wagon()))
        self.place(b, self.slot(self.wagon("W2")))
        r = self.one(deadline=self.at(11))

        def observation(label, service, minutes, days):
            current = self.now - timedelta(days=days)
            source = RailTrain.objects.get(pk=a["id"])
            source.pk = None
            source.number = source.reference = label
            source.service = service.upper()
            source.state = "finished"
            source.save()
            RailCall.objects.create(
                workspace=self.workspace,
                train=source,
                seq=2,
                station=source.destination,
                start=current - timedelta(minutes=minutes),
                end=current,
                inbound=current,
            )

        for i in range(5):
            observation("F" + str(i), "Fast", [5, 5, 185, 200, 3][i], i + 1)
            observation("S" + str(i), "Steady", 10, i + 1)
        observation("OLD", "Steady", 900, 400)
        observation("LATE", "Steady", 990, -1)
        fast = self.path(r, policy="early")
        self.act(r, "allocate", fast)
        plan = RailPlan.objects.get()
        self.assertEqual(plan.hops.get().train_id, a["id"])
        self.assertEqual(plan.analysis["metrics"]["shortfall"], 5)
        self.act(r, "unplan", self.proof)
        proposal = self.path(r)
        observation("NEW", "Steady", 4, 11)
        self.act(r, "allocate", proposal, 400)
        self.allocate(r)
        plan = RailPlan.objects.get(state="active")
        self.assertEqual(plan.hops.get().train_id, b["id"])
        self.assertEqual(plan.analysis["metrics"]["history"][0]["n"], 6)

    def test_deadline_booking_reply_cutoff_permission_and_timeout(self):
        run = self.train()
        self.place(run, self.slot(self.wagon()))
        r = self.one()
        with patch("ops.rail.packing.optimize", return_value=(None, "timeout")):
            result = self.routes(r)
            self.assertFalse(result["options"])
            self.assertIn("时限", result["notes"][0]["text"][0])
        self.party(self.member(Role.OPS))
        self.act(r, "routes", {}, 403)
        self.party()
        self.assertFalse(self.routes(self.one("J2", deadline=self.at(10)))["options"])
        self.act(run, "change", dict(first=1, minutes=-15, reference="early", **self.proof))
        train = RailTrain.objects.get()
        start = train.calls.first()
        start.cutoff = self.now - timedelta(hours=161)
        start.save()
        self.assertFalse(self.routes(r)["options"])
