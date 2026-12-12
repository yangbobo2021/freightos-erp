# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.exceptions import ValidationError

from ops.models import Role, Shipment, Stage, Task
from ops.transit.coverage import COVER, FILES
from ops.transit.models import TransitMovement
from ops.transit.process import guard_step

from .transit import TransitCase, guarantee_input, route_input, transit_input


class TransitTests(TransitCase):
    def test_guarantee_terms_candidate_and_approval_conflict(self):
        g = self.add(COVER, guarantee_input(self.now))
        self.act(g, "review", self.ok, 400)
        self.review(g)
        self.guarantee(reference="IND", kind="individual", limit=900)
        q = route_input(self.now)

        def plans(**kw):
            return self.add(FILES, {**q, **kw}, 200, "plan")["preview"]["options"]

        self.assertEqual(len(plans()), 2)
        self.assertEqual(plans()[0]["title"][0], "IND · GBP")
        for changes in [
            dict(amount=1500),
            dict(currency="EUR"),
            dict(destination="ITMIL"),
            dict(mode="air"),
            dict(holder_code="OTHER"),
        ]:
            self.assertFalse(plans(**changes))
        a, b = self.truck(), self.truck()
        r = self.add(FILES, transit_input(self.now, g, [a]))
        self.add(FILES, transit_input(self.now, g, [a], "DUP"), 400)
        second = self.add(FILES, transit_input(self.now, g, [b], "LRN2"))
        self.act(r, "review", self.ok, 400)
        self.review(r)
        self.review(second, 400)
        self.act(g, "withdraw", dict(evidence="Expiry"), 400)
        self.assertEqual(self.extra(g)["free"], "299.90")
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.call("get", r["link"][1:], status=403)

    def test_transit_release_and_discharge_distinct_deadlines_and_recovery(self):
        r = self.create_trip()
        j = Shipment.objects.get(pk=self.j["id"])
        self.step(self.j, "loaded", -20)
        self.step(self.j, "cleared", -20)
        self.step(self.j, "departed", code=400)
        self.transit()
        self.step(self.j, "departed", -12)
        self.step(self.j, "arrived", -8)
        self.step(self.j, "released", code=400)
        items = self.tally_data()
        self.act_at("tally", -6, condition="ok", items=items)
        self.tell("release", -5, "FR01")
        self.act_at("verify", -5, code=400)
        self.act_at("verify", -5, peer=True)
        self.step(self.j, "released", -4)
        guard_step(j, Stage.DELIVERED, self.today)
        self.assertEqual(self.extra(self.g)["reserved"], "700.10")
        self.tell("discharge", -3)
        self.assertEqual(self.extra(self.g)["reserved"], "700.10")
        with self.assertRaises(ValidationError):
            guard_step(j, Stage.CLOSED, self.today)
        self.act_at("settle", -2, code=400, called=0)
        self.act_at("settle", -2, peer=True, code=400, called=50)
        self.act_at("settle", -2, peer=True, called=50, claim="Demand letter")
        guard_step(j, Stage.CLOSED, self.today)
        self.assertEqual(self.extra(r)["held"], "0.00")
        self.assertEqual(self.extra(self.g)["free"], "950.00")
        self.act_at("restore", -1, amount=60, code=400)
        self.act_at("restore", -1, amount=40)
        self.assertEqual(self.extra(self.g)["free"], "990.00")
        self.assertFalse(Task.objects.filter(source="transit", completed_at=None).exists())

    def test_holds_diversion_late_arrival_partial_and_unloading(self):
        self.create_trip(arrival_due=self.t(-8))
        self.begin()
        self.tell("depart", -12)
        self.tell("arrive", -11, "FR01", code=400)
        self.tell("incident", -11)
        self.tell("cross", -10, "BE01", code=400)
        self.tell("respond", -10)
        self.tell("resume", -9, code=400)
        self.tell("resume", -9, peer=True)
        self.tell("divert", -9, "DE02", destination="DEHAM", code=400)
        self.tell("divert", -9, "FR02", destination="FRLYS")
        self.tell("arrive", -7, "FR01", code=400)
        self.tell("arrive", -7, "FR02")
        self.assertTrue(self.extra(self.r)["blocked"])
        self.tell("resume", -7, "FR02", peer=True)
        self.tell("unload", -6, "FR02")
        rows = self.tally_data()
        rows[0]["received"] = 8
        self.act_at("tally", -5, condition="difference", items=rows, code=400)
        rows[0]["difference"] = "Short delivery"
        self.act_at("tally", -5, condition="difference", items=rows)
        self.tell("release", -4, "FR02", code=400)
        self.tell("resume", -4, "FR02", peer=True)
        self.tell("release", -3, "FR02")
        self.assertEqual(self.extra(self.r)["state"], "permission")

    def test_denial_amendment_and_authorized_adjustment(self):
        r = self.create_trip()
        self.tell("file", -20)
        self.act_at("adjust", -19, amount="1001", code=400)
        self.act_at("adjust", -19, amount="940")
        self.assertEqual(self.extra(self.g)["free"], "60.00")
        self.tell("deny", -18)
        self.assertEqual(self.extra(self.g)["reserved"], "940.00")
        self.act_at("cancel", -16, peer=True)
        self.assertEqual(self.extra(self.g)["free"], "1000.00")
        other = self.add(
            FILES, dict(transit_input(self.now, self.g, [self.j], "R2"), prior=r["id"])
        )
        self.review(other)
        self.assertEqual(TransitMovement.objects.get(pk=other["id"]).prior_id, r["id"])
        self.assertEqual(self.extra(self.g)["reserved"], "700.10")

    def test_inland_arrival_before_deferred_transit_and_delivery(self):
        from ops.air.guards import waybill_code

        g = self.guarantee()
        c = self.create(
            "consols",
            dict(
                mode="air",
                direction="import",
                origin="CNPVG",
                destination="GBLHR",
                carrier="Test",
                vessel="A330",
                voyage="X100",
                mbl=waybill_code("112", 888),
                etd=self.date,
                eta=self.expiry,
            ),
        )
        j = self.job(consol=c["id"], hbl="H01")
        self.step(j, "booked", -25)
        self.r = self.add(
            FILES,
            dict(
                transit_input(self.now, g, [j]),
                phase="inland",
                origin="GBLHR",
                destination="GBMAN",
                destination_office="GB02",
                stops=[],
            ),
        )
        self.review(self.r)
        self.begin()
        self.tell("depart", -12, code=400)
        self.step(j, "departed", -18)
        self.step(j, "arrived", -16)
        self.tell("depart", -12)
        self.step(j, "cleared", code=400)
        self.tell("arrive", -9, "GB02")
        self.tell("unload", -8, "GB02")
        self.act_at("tally", -7, condition="ok", items=self.tally_data())
        self.tell("release", -6, "GB02")
        self.act_at("verify", -5, peer=True)
        self.step(j, "cleared")

    def test_edited_shipment_blocks_review_and_old_handover(self):
        g = self.guarantee()
        j = self.truck()
        r = self.add(FILES, transit_input(self.now, g, [j]))
        path = "shipments/" + str(j["id"])
        self.call("patch", path, {"shipper": "Changed"}, version=self.call("get", path)["version"])
        self.review(r, 409)
        self.assertEqual(self.extra(g)["free"], "1000.00")
        self.review(r, result="decline")
        new = self.add(FILES, dict(transit_input(self.now, g, [j], "REVISED"), prior=r["id"]))
        self.review(new)
        response = self.client.get(
            f"/api{new['link']}/download/handoff/?version={self.view(new)['version']}"
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()["reviewed"]["loads"][0]
        self.assertNotIn("customer_id", payload)
        self.assertEqual(payload["shipper"], "Changed")
        self.call(
            "patch", path, {"shipper": "Corrected again"}, version=self.call("get", path)["version"]
        )
        response = self.client.get(
            f"/api{new['link']}/download/handoff/?version={self.view(new)['version']}"
        )
        self.assertEqual(response.status_code, 409)
