# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role
from ops.river.models import RiverLot, RiverOrderLog, RiverPart

from .river import RiverCase


class RiverBooking(RiverCase):
    def setUp(self):
        super().setUp()
        self.route()

    def test_per_line_split_across_orders_and_exact_remainder(self):
        j = self.job()

        def line(name):
            return self.create(
                "cargo",
                dict(
                    shipment=j["id"],
                    goods=name,
                    country="NL",
                    packages=6,
                    weight=12000,
                    volume=6,
                    package_type="PK",
                ),
            )

        x, y = line("Red"), line("Blue")
        a, b = self.order(j), self.order(j, "IW2")
        stale = self.pack(b)
        self.assertEqual(len(stale["items"]), 2)
        self.lot(a, code=400)
        self.lot(
            a,
            items=[
                dict(cargo=x["id"], packages=3, weight="5999.999", volume=3),
                dict(cargo=y["id"], packages=6, weight=12000, volume=6),
            ],
        )
        self.act(b, "lot", dict(stale, **self.proof), 400)
        next_ = self.pack(b)
        self.assertEqual(
            next_["items"], [dict(cargo=x["id"], packages=3, weight="6000.001", volume="3")]
        )
        self.lot(b, items=[dict(cargo=x["id"], packages=3, weight=6000, volume=3)], code=400)
        self.assertEqual(RiverLot.objects.count(), 1)
        self.act(b, "lot", dict(next_, **self.proof))
        self.assertEqual(RiverPart.objects.count(), 3)
        self.contract(a)
        self.step_job(j, "booked", 400)
        self.contract(b)
        self.step_job(j, "booked")
        self.step_job(j, "loaded")
        self.act(a, "recall", self.receipt(-91), 400)
        self.step_job(j, "cleared")
        self.step_job(j, "departed", 400)

    def test_seal_tare_and_box_ownership_locked_across_workbenches(self):
        j = self.job(equipment="45HQ", direction="import")
        b = self.box(j)
        self.order(j, code=400)
        r = self.order(j, service="box")
        self.lot(r, code=400)
        self.lot(r, b, 400, gross_limit=26499)
        self.lot(r, b, 400, powered=True)
        self.lot(r, b, extras="0.123")
        item = self.extra(r)["lots"][0]
        self.assertEqual((item["gross"], item["teu"]), ("26500.123", "2.25"))
        self.step_job(j, "cancelled", 400)
        self.call("patch", f"containers/{b['id']}", dict(seal="OTHER"), 400, b["version"])
        self.call("post", f"containers/{b['id']}/release", dict(reason="TEST"), 400, b["version"])
        path = f"shipments/{j['id']}"
        self.call("patch", path, dict(weight=1), 400, self.call("get", path)["version"])
        self.assertEqual(self.call("get", "work/river-orders", {"container": b["id"]})["count"], 1)
        self.contract(r)
        self.step_job(j, "booked")
        self.step_job(j, "departed", 400)

    def test_empty_reposition_excludes_live_boxes_and_invalid_digits(self):
        j = self.job(equipment="40GP")
        r = self.reposition()
        self.unit(r, "CSQU3054384", 400)
        self.unit(r)
        self.assertEqual("2500", self.extra(r)["lots"][0]["gross"])
        self.unit(self.reposition("E2"), code=400)
        self.call("post", "containers", dict(shipment=j["id"], code="CSQU3054383"), 400)
        self.act(r, "void", self.proof)
        self.box(j)
        self.unit(self.reposition("E3"), code=400)

    def test_rejection_removal_and_cancel_requires_acknowledgement(self):
        j = self.job()
        r = self.order(j)
        self.act(r, "submit", self.receipt(-105), 400)
        self.lot(r)
        self.act(r, "submit", self.receipt(-105))
        removal = dict(lot=self.extra(r)["lots"][0]["id"], **self.proof)
        self.act(r, "remove", removal, 400)
        self.act(r, "accept", self.receipt(-106), 400)
        self.act(r, "reject", self.receipt(-104))
        self.act(r, "remove", removal)
        self.lot(r, mark="NEW")
        self.contract(r, -100)
        self.act(r, "recall", self.receipt(-92))
        self.step_job(j, "booked", 400)
        self.act(r, "response", self.receipt(-91, decision="keep"))
        self.assertTrue(self.extra(r)["booking"])
        self.act(r, "recall", self.receipt(-90))
        self.act(r, "response", self.receipt(-89, decision="cancel"))
        self.assertEqual(self.extra(r)["state"], "void")
        self.assertEqual(len(self.pack(self.order(j))["items"]), 1)
        self.assertEqual(RiverOrderLog.objects.filter(order_id=r["id"]).count(), 8)

    def test_multimodal_handoff_uses_per_leg_balance_and_rejects_skipped_river_leg(self):
        j = self.job(mode="multimodal", origin="NLAMS")
        self.leg(j, 1, "road", "NLAMS", "NLRTM", -110, -99)
        x = self.leg(j, 2, "river", "NLRTM", "BEANR", -65, -50)
        self.leg(j, 3, "river", "BEANR", "DEDUI", -40, -24)
        self.order(j, code=400)
        self.order(j, code=400, sequence=1)
        self.order(j, code=400, sequence=2, destination=self.b["id"])
        r = self.order(j, sequence=2, destination=self.b["id"], deadline=self.at(-42))
        self.lot(r)
        self.contract(r)
        self.step_job(j, "booked")
        self.step_job(j, "loaded", 400)
        t = self.order(j, "IW2", sequence=3, origin=self.b["id"], ready=self.at(-48))
        self.lot(t)
        self.contract(t)
        self.step_job(j, "loaded")
        self.call("patch", f"legs/{x['id']}", dict(service="outside"), 400, x["version"])
        self.call(
            "post",
            f"legs/{x['id']}/event",
            dict(kind="depart", when=self.at(-64), **self.proof),
            400,
            x["version"],
        )

    def test_customer_authority_guard(self):
        r = self.order(self.job())
        self.party(self.member(Role.AUDITOR))
        self.lot(r, code=403)
        self.party(ws=self.remote)
        self.call("get", r["link"].lstrip("/"), status=404)
