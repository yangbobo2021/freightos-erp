# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task
from ops.rail.models import RailLot, RailMessage, RailPart

from .rail import RailCase


class RailBookings(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def test_sources_balance_by_leg_and_recheck_recommendation_after_other_booking(self):
        j = self.job(quantity=2)

        def cargo(goods):
            return self.create(
                "cargo",
                dict(
                    shipment=j["id"],
                    goods=goods,
                    country="DE",
                    packages=6,
                    weight=12000,
                    volume=6,
                    package_type="PK",
                ),
            )

        co, cu = cargo("Coils"), cargo("Tubes")
        a, b = self.booking(j), self.booking(j, "RO2")
        self.lot(a, code=400)
        pending = self.act(b, "suggest", dict(mark="B"))["preview"]["options"][0]["values"]
        self.assertEqual(len(pending["items"]), 2)
        self.lot(a, "A", [self.portion(3, "5999.999", 3, co), self.portion(2, 4000, 2, cu)])
        self.act(b, "lot", dict(pending, **self.proof), 400)
        self.lot(
            b, items=[self.portion(3, "6000.001", 3, co), self.portion(4, 7999, 4, cu)], code=400
        )
        self.assertEqual(RailLot.objects.count(), 1)
        pack = self.act(b, "suggest", dict(mark="B"))["preview"]["options"][0]["values"]
        self.assertEqual(pack["items"][0]["weight"], "6000.001")
        self.act(b, "lot", dict(pack, **self.proof))
        self.assertEqual(RailPart.objects.count(), 4)
        self.booked(a)
        self.step_job(j, "booked", 400)
        self.booked(b, "K2")
        self.step_job(j, "booked")
        self.step_job(j, "loaded")
        self.step_job(j, "arrived", 400)
        self.act(a, "change", self.trace(-100, request="cancel"), 400)

    def test_operator_revisions_keep_manifest_and_wait_for_release_before_rebooking(self):
        j = self.job()
        r = self.booking(j)
        self.lot(r)
        self.act(r, "submit", self.trace(-12, "REQUEST"))
        self.act(r, "reply", self.trace(-13, decision="reject"), 400)
        self.act(r, "reply", self.trace(-11, "RETURN", decision="reject"))
        self.booked(r, "B", -9, "SECOND")
        self.assertEqual(self.extra(r)["revision"], 2)
        self.act(r, "change", self.trace(-8, "AMEND", request="amend"))
        release = dict(lot=self.extra(r)["lots"][0]["id"], **self.proof)
        self.act(r, "remove", release, 400)
        self.act(r, "resolution", self.trace(-7, "AUTH", decision="release"))
        self.act(r, "remove", release)
        self.lot(r, mark="REPLACED")
        new = dict(
            ready=self.at(2),
            deadline=self.at(40),
            transfers=2,
            corridor=[dict(station=self.c["id"])],
            **self.proof,
        )
        self.act(r, "terms", new)
        self.act(self.c, "withdraw", self.proof, 400)
        self.assertEqual(
            next(x for x in self.form(r, "terms")["fields"] if x["name"] == "corridor")["default"],
            [{"station": self.c["id"]}],
        )
        result = self.booked(r, "B2", -5, "THIRD")
        details = self.view(result)
        archive = self.client.get(
            "/api" + r["link"] + "/download/history/", {"version": details["version"]}
        )
        self.assertEqual(archive.json()["events"][-1]["reference"], "B2")
        self.assertEqual(archive.json()["events"][0]["content"]["lots"][0]["mark"], "LOT")
        old = RailMessage.objects.get(revision=2, action="submit")
        self.assertEqual(old.content["lots"][0]["mark"], "LOT")
        self.assertEqual(old.content["corridor"], [])
        self.act(r, "change", self.trace(-4, "ABORT", request="cancel"))
        self.act(r, "resolution", self.trace(-3, "DENY", decision="refuse"))
        self.assertEqual(self.extra(r)["booking"], "B2")
        self.act(r, "change", self.trace(-2, "ABORT2", request="cancel"))
        self.act(r, "resolution", self.trace(-1, "OK", decision="release"))
        self.assertEqual(self.extra(r)["state"], "void")
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        fresh = self.booking(j)
        self.lot(fresh)

    def test_container_seal_tare_reuse_and_cross_domain_locks(self):
        job = self.job(equipment="40HQ", quantity=2)
        boxes = [
            self.create("containers", dict(shipment=job["id"], code=code, seal="S1"))
            for code in ("MSCU1234567", "MSCU1234577")
        ]
        self.booking(job, code=400)

        def reserve(o, box, kg, code=200):
            self.lot(
                o, items=[self.portion(6, 12000, 6)], kind="well", box=box["id"], tare=kg, code=code
            )

        a, b = self.booking(job, service="box"), self.booking(job, "RO2", service="box")
        reserve(a, boxes[0], 0, 400)
        reserve(a, boxes[0], "2000.999")
        reserve(b, boxes[0], 2200, 400)
        self.assertEqual(self.extra(a)["lots"][0]["gross"], "14000.999")
        path = f"containers/{boxes[0]['id']}"
        self.call("patch", path, dict(seal="S2"), 400, boxes[0]["version"])
        self.call("post", path + "/release", dict(reason="Not yet"), 400, boxes[0]["version"])
        self.step_job(job, "cancelled", 400)
        path = f"shipments/{job['id']}"
        self.call("patch", path, dict(weight=18000), 400, self.call("get", path)["version"])
        reserve(b, boxes[1], 2200)
        self.act(b, "void", self.proof)
        self.booked(a)
        self.step_job(job, "booked")
        self.step_job(job, "loaded", 400)
        self.party(self.member(Role.VIEWER))
        self.call("get", a["link"][1:], status=403)
        self.party(ws=self.remote)
        self.call("get", a["link"][1:], status=404)

    def test_group_and_block_train_rules_and_foreign_station_scope(self):
        j = self.job(quantity=2, direction="export", destination="PLPOZ")

        def booking(**kw):
            return self.booking(j, destination=self.d["id"], **kw)

        self.booking(j, code=400)
        booking(code=400, service="train", transfers=1)
        booking(code=400, transfers=1, corridor=[dict(station=self.d["id"])])
        booking(code=400, restricted=True, excluded=[dict(carrier=self.carrier["id"])])
        r = booking(service="group")
        self.lot(r, "FIRST", [self.portion(6, 12000, 6)])
        self.act(r, "submit", self.trace(), 400)
        self.lot(r, "SECOND", [self.portion(6, 12000, 6)])
        self.booked(r)
        self.step_job(j, "booked")

    def test_multimodal_quantities_independent_across_two_rail_legs(self):
        j = self.job(mode="multimodal", origin="DEBRV", destination="PLPOZ", direction="transit")
        self.leg(j, 1, "road", "DEBRV", "DEBER", -10, -8)
        second = self.leg(j, 2, "rail", "DEBER", "DEHAM", -6, 6)
        self.leg(j, 3, "rail", "DEHAM", "PLPOZ", 7, 26)
        self.booking(j, code=400)
        self.booking(j, code=400, sequence=1)
        self.booking(j, code=400, sequence=2)
        a = self.booking(j, sequence=2, ready=self.at(-7), deadline=self.at(7))
        b = self.booking(
            j,
            "RO2",
            sequence=3,
            origin=self.b["id"],
            destination=self.d["id"],
            ready=self.at(7),
            deadline=self.at(28),
        )
        self.lot(a)
        self.lot(b)
        self.booked(a)
        self.booked(b, "NEXT")
        self.call("patch", f"legs/{second['id']}", dict(service="new"), 400, second["version"])
        self.call(
            "post",
            f"legs/{second['id']}/event",
            dict(kind="depart", when=self.at(-1), **self.proof),
            400,
            second["version"],
        )
        self.step_job(j, "booked")
        self.step_job(j, "loaded")
