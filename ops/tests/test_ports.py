# SPDX-FileCopyrightText: 2026 yangbobo2021

from ops.liner.models import CallLog, PortCall, PortManifest, Tally
from ops.models import Task

from .ports import PortCase


class PortTests(PortCase):
    def test_actual_sequence_service_negotiation_and_interruption(self):
        v = self.liner()
        a, b, c = self.visits(v)
        self.progress(b, -194, 400)
        request = dict(
            event="alongside",
            at=self.when(-189),
            source="Terminal",
            timing="planned",
            evidence="Request",
        )
        self.act(a, "time", request, 400)
        self.act(a, "time", dict(request, timing="estimated"))
        self.act(a, "time", dict(request, timing="requested"))
        self.act(a, "time", dict(request, at=self.when(-188)), 400)
        self.act(a, "time", request)
        self.act(
            a,
            "service",
            dict(
                name="Water service",
                vendor=self.other["id"],
                reference="H1",
                evidence="Agent order",
            ),
        )
        s = self.extra(a)["services"][0]
        position = dict(
            event="started",
            timing="actual",
            service=s,
            source="Vendor",
            at=self.when(-188),
            evidence="Attended",
        )
        self.act(a, "update-service", dict(position, event="finished"), 400)
        self.alongside(a, -192)
        self.progress(a, -193, 400)
        self.progress(a, -190)
        self.act(a, "update-service", position)
        stop = dict(
            start=self.when(-188),
            end=self.when(-186),
            reason="Operating interruption",
            evidence="SOF",
        )
        self.act(a, "stop", stop)
        self.act(a, "stop", stop, 400)
        self.progress(a, -187, 400)
        self.progress(a, -183)
        self.progress(a, -182, 400)
        self.act(a, "update-service", dict(position, event="finished", at=self.when(-185)))
        self.progress(a, -182)
        self.assertEqual(
            self.extra(a)["stats"], dict(dwell=600, wait=60, minutes=300, interruption=120, late=0)
        )
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.assertEqual(CallLog.objects.count(), 10)
        self.act(b, "omit", dict(evidence="Authorized"))
        self.assertEqual(self.extra(b)["state"], "omitted")
        self.cruise(c, -60)
        self.assertEqual(self.extra(v)["state"], "complete")
        self.progress(c, -30, 400)

    def test_identifiers_and_manifest_staleness_require_new_approval(self):
        v = self.liner()
        a, _, _ = self.visits(v)
        x = self.space(v, kind="roro", equipment="", teu=0, quantity=1, area=9, category="vehicle")
        y = self.space(v, kind="roro", equipment="", teu=0, quantity=1, area=9, category="vehicle")
        self.firm(x)
        self.firm(y)
        vin = "1HGCM82633A004352"
        self.identify(x, "bad-id", 400, kind="vin")
        self.identify(x, vin, kind="vin")
        self.identify(y, vin, 400, kind="vin")
        self.identify(y, "Chassis-421", kind="serial")
        m = self.draft_manifest(a)
        self.act(m, "review", dict(decision="approved", evidence="Same user"), 400)
        self.identify(x, "Replacement", kind="serial")
        self.assertFalse(self.extra(m)["valid"])
        self.approve_manifest(m, 409)
        self.approve_manifest(m, decision="rejected")
        m2 = self.draft_manifest(a)
        self.approve_manifest(m2)
        self.act(m2, "file", self.proof(-193))
        self.act(m2, "answer", self.proof(-194, decision="accepted"), 400)
        self.act(m2, "answer", self.proof(-191, decision="rejected"))
        m3 = self.received_manifest(a)
        self.assertEqual(self.extra(m3)["revision"], 3)
        self.assertFalse(self.extra(m)["live"])
        self.assertEqual(self.extra(m)["lines"][0]["marks"][0]["code"], vin)
        self.assertEqual(PortManifest.objects.count(), 3)

    def test_loading_transit_discharge_and_discrepancy_hold(self):
        v = self.liner()
        a, b, c = self.visits(v)
        r = self.space(v)
        self.firm(r)
        self.identify(r, "CSQU3054380", 400)
        self.identify(r)
        self.count_at(r, "load", -189, 400)
        self.alongside(a, -192)
        self.progress(a, -190)
        self.progress(a, -185, 400)
        self.count_at(r, "load", -189, 400, counted=0)
        self.count_at(r, "load", -189)
        self.progress(a, -183)
        self.progress(a, -182, 400)
        self.received_manifest(a)
        self.progress(a, -182)
        self.alongside(b, -130)
        self.progress(b, -128, 400)
        arrival = self.received_manifest(b, "arrival", -140)
        self.assertEqual(self.extra(arrival)["lines"][0]["move"], "through")
        self.progress(b, -128)
        self.progress(b, -124)
        self.received_manifest(b, "departure", -130)
        self.progress(b, -120)
        self.received_manifest(c, "arrival", -70)
        self.alongside(c, -60)
        self.progress(c, -58)
        self.count_at(r, "unload", -57, 400, damaged=1)
        self.count_at(r, "unload", -57, damaged=1, exceptions="Seal damaged")
        self.progress(c, -52, 400)
        self.count_at(r, "handover", -55, 400, authority="Delivery order")
        self.act(r, "resolve", dict(evidence="Self"), 400)
        self.reviewer()
        self.act(r, "resolve", dict(evidence="Joint survey"))
        self.author()
        self.progress(c, -52)
        self.progress(c, -50)
        self.count_at(r, "handover", -42, authority="Release")
        self.assertTrue(Tally.objects.filter(damaged=1, resolution="Joint survey").exists())
        self.assertEqual(self.extra(v)["state"], "complete")
        self.assertEqual(self.extra(r)["state"], "delivered")
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_forecast_separates_estimate_operator_override_and_actual(self):
        v = self.liner()
        a = self.visits(v)[0]
        self.assertFalse(self.act(a, "forecast")["preview"]["options"])
        for i, n in enumerate((8, 10, 15)):
            earlier = self.liner(voyage="TEST" + str(i), calls=self.rotation(-300))
            self.cruise(self.visits(earlier)[0], -492, n)
        data = self.act(a, "forecast")["preview"]["options"]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["values"]["target"], self.when(-182))
        self.assertEqual(data[1]["values"]["target"], self.when(-177))
        d = dict(data[0]["values"], target=self.when(-181), evidence="Buffer added")
        self.act(a, "retain", dict(d, snapshot="edited"), 409)
        self.act(a, "retain", d)
        self.assertEqual(self.extra(a)["prediction"]["chosen"], "adjusted")
        self.assertEqual(PortCall.objects.get(pk=a["id"]).state, "planned")
        self.cruise(a, -192, 12)
        latest = self.extra(a)["prediction"]
        self.assertEqual(latest["model_error"], 120)
        self.assertEqual(latest["chosen_error"], 60)
        self.assertEqual(len(latest["basis"]["sample"]), 3)

    def test_cross_role_job_advancement_follows_actual_port_authority(self):
        j = self.job()
        booking = self.confirmed(j)
        u = self.ready_unit(booking)
        calls = self.rotation()
        calls = [
            dict(calls[0], eta=self.when(-18), etd=self.when(-10)),
            dict(calls[2], eta=self.when(-5), etd=self.when(-1)),
        ]
        v = self.liner(calls=calls)
        r = self.space(v, end=2, booking=booking["id"])
        self.firm(r, reference=self.refresh(j)["booking"])
        self.identify(r, bill=self.service["mbl"])
        a, c = self.visits(v)
        self.alongside(a, -18)
        self.progress(a, -16)
        self.received_manifest(a, n=-16)
        self.advance(j, "loaded")
        self.advance(j, "cleared")
        self.count_at(r, "load", -14, 400)
        self.move(u, "board", -13)
        self.papers(u)
        self.advance(j, "departed", 400)
        self.count_at(r, "load", -13)
        self.progress(a, -11)
        self.progress(a, -10)
        self.advance(j, "departed")
        self.received_manifest(c, "arrival", -8)
        self.alongside(c, -5)
        self.progress(c, -3)
        self.move(u, "land", 0)
        self.advance(j, "arrived", 400)
        self.count_at(r, "unload", 0)
        self.advance(j, "arrived")
        self.move(u, "out", 0)
        self.tally(u)
        self.advance(j, "delivered", 400)
        self.count_at(r, "handover", 0, authority="Verified release")
        self.advance(j, "delivered")
        self.progress(c, 0)
        self.progress(c, 0)
        self.move(u, "return", 0)
        self.advance(j, "closed")
