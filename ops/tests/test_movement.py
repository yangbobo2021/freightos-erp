# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise real API transitions without inferring a cargo or local regulatory approval."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from ops.models import Charge, Role, Shipment
from ops.movement import Direction, Mode

from .base import BusinessCase

UNITS = {
    "ocean": "LCL",
    "air": "ULD",
    "road": "FTL",
    "rail": "WAGON",
    "river": "BULK",
    "multimodal": "PALLET",
    "parcel": "PIECE",
}
ROUTES = {
    "export": "booked loaded cleared departed arrived delivered closed",
    "import": "booked departed arrived cleared delivered closed",
    "domestic": "booked loaded departed arrived delivered closed",
    "transit": "booked loaded cleared departed arrived released delivered closed",
    "cross_trade": "booked loaded cleared departed arrived released delivered closed",
}


class MovementTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "Mirasol"})
        self.day = timezone.localdate() - timedelta(days=2)
        self.time = timezone.localtime().replace(
            hour=8, minute=0, second=0, microsecond=0
        ) - timedelta(days=2)
        self.seq = 0

    def file(self, mode, direction, **extra):
        self.seq += 1
        lane = {
            "origin": "CNPVG",
            "destination": "CNPEK" if direction == "domestic" else "USJFK",
            "mode": mode,
            "direction": direction,
        }
        self.consol = self.create(
            "consols",
            dict(
                lane,
                carrier="C1",
                vessel="Unit 1",
                voyage="S2",
                mbl=f"M{self.seq}",
                etd=str(self.day),
                eta=str(self.day),
            ),
        )
        job = self.create(
            "shipments",
            dict(
                lane,
                customer=self.customer["id"],
                consol=self.consol["id"],
                equipment=UNITS[mode],
                quantity=1,
                booking="K",
                goods="Coffee",
                weight="60.1",
                volume="1.5",
                packages=2,
                **extra,
            ),
        )
        self.path = f"shipments/{job['id']}"
        self.job = job
        return job

    def advance(self, stage, code=200, day=None):
        job = self.call("get", self.path)
        return self.call(
            "post",
            self.path + "/advance",
            {"stage": stage, "occurred_on": str(day or self.day), "evidence": "Reference #17"},
            code,
            job["version"],
        )

    def itinerary(self):
        legs = []
        for i, mode in enumerate(["road", "air"]):
            route = [self.job["origin"], "CNCAN", self.job["destination"]]
            legs.append(
                self.create(
                    "legs",
                    {
                        "shipment": self.job["id"],
                        "mode": mode,
                        "carrier": "Transfer",
                        "service": "Connect",
                        "sequence": i + 1,
                        "origin": route[i],
                        "destination": route[i + 1],
                        "depart_at": (self.time + timedelta(hours=2 * i)).isoformat(),
                        "arrive_at": (self.time + timedelta(hours=2 * i + 1)).isoformat(),
                    },
                )
            )
        return legs

    def event(self, leg, hour, kind, code=200):
        return self.call(
            "post",
            f"legs/{leg['id']}/event",
            {
                "kind": kind,
                "when": (self.time + timedelta(hours=hour)).isoformat(),
                "evidence": "signed",
            },
            code,
            leg["version"],
        )

    def test_cross_product_directions_and_modes(self):
        self.assertEqual(set(Mode.values), set(UNITS))
        self.assertEqual(set(Direction.values), set(ROUTES))
        for mode in Mode.values:
            for direction, stages in ROUTES.items():
                with self.subTest(mode=mode, direction=direction):
                    self.file(mode, direction, direct=True)

                    def direct(data):
                        self.assertEqual(
                            (
                                data["mode"],
                                data["direction"],
                                data["direct"],
                                data["hbl"],
                                data["consol"],
                                data["sailing"]["mbl"],
                            ),
                            (mode, direction, True, "", self.consol["id"], f"M{self.seq}"),
                        )

                    direct(self.job)
                    self.assertFalse(self.job["requires_boxes"])
                    self.assertEqual(self.job["itinerary"], ["draft", *stages.split()])
                    if mode == "multimodal":
                        self.advance("booked", 400)
                        legs = self.itinerary()
                    expected = []
                    for stage in stages.split():
                        if direction == "import" and stage == "departed":
                            self.advance("cleared", 400)
                        check = self.call("get", self.path + "/readiness", dict(on=str(self.day)))
                        self.assertEqual(check["target"], stage)
                        self.assertTrue(check["ready"], check)
                        self.assertTrue(check["allowed"])
                        job = self.advance(stage)
                        self.assertEqual(job["stage"], stage)
                        expected.append(stage)
                        self.assertEqual([m["stage"] for m in job["milestones"]], expected)
                        direct(job)
                        if stage == "booked":
                            self.assertNotIn("equipment", [r["code"] for r in job["followups"]])
                        if stage == "departed" and mode == "multimodal":
                            self.advance("arrived", 400)
                            for i, leg in enumerate(legs):
                                self.event(self.event(leg, 2 * i, "depart"), 2 * i + 1, "arrive")
                    saved = self.call("get", self.path)
                    direct(saved)
                    self.assertEqual([m["stage"] for m in saved["milestones"]], stages.split())
                    self.assertEqual(
                        list(
                            Shipment.objects.filter(
                                workspace=self.workspace, consol_id=self.consol["id"]
                            ).values_list("pk", "direct", "mode", "direction", "hbl", "consol__mbl")
                        ),
                        [(self.job["id"], True, mode, direction, "", f"M{self.seq}")],
                    )

    def test_attachments_integrity_and_handoffs(self):
        self.file("multimodal", "export", direct=True)
        one, two = self.itinerary()
        self.call("post", "containers", {"shipment": self.job["id"], "code": "ZZZU1234567"}, 400)
        self.call("patch", self.path, {"direction": "import"}, 400, 3)
        self.call("patch", self.path, {"hbl": "House"}, 400, 3)
        self.call("patch", f"consols/{self.consol['id']}", {"mode": "road"}, 400, 1)
        self.call("patch", f"legs/{one['id']}", {"destination": "KRICN"}, 200, 1)
        self.advance("booked", 400)
        self.call(
            "patch",
            f"legs/{one['id']}",
            {"destination": "CNCAN", "arrive_at": two["arrive_at"]},
            200,
            2,
        )
        self.advance("booked", 400)
        one = self.call("patch", f"legs/{one['id']}", {"arrive_at": one["arrive_at"]}, 200, 3)
        self.advance("booked")
        self.call("post", f"legs/{one['id']}/void", {"reason": "retire"}, 400, 4)
        self.advance("loaded")
        self.advance("cleared")
        self.event(one, 0, "depart", 400)
        self.advance("departed")
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.event(two, 0, "depart", 400)
        one = self.event(one, 0, "depart")
        self.event(one, 1, "depart", 400)
        self.event(one, -1, "arrive", 400)
        self.event(one, 1, "arrive")
        self.event(two, 0, "depart", 400)
        self.event(two, 500, "depart", 400)
        self.event(self.event(two, 2, "depart"), 3, "arrive")
        self.use(self.owner, self.workspace)
        self.advance("arrived")

    def test_cold_cargo_breakdown_and_privileges(self):
        self.file("air", "import", direct=True, category="cold")
        self.advance("booked")
        self.advance("departed", 400)
        data = {
            "shipment": self.job["id"],
            "packages": 2,
            "goods": "Sample",
            "country": "JP",
            "category": "cold",
            "weight": "60.001",
            "package_type": "CTN",
            "length_cm": "150",
            "width_cm": "50",
            "height_cm": "100",
            "temp_min": "2",
            "temp_max": "5",
        }
        self.use(self.member(Role.VIEWER), self.workspace)
        self.call("post", "cargo", data, 403)
        self.use(self.owner, self.remote)
        self.call("post", "cargo", dict(data, clearance_ref="Review"), 400)
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.call("post", "cargo", data, 400)
        data["clearance_ref"] = "Check-17"
        self.call("post", "cargo", dict(data, temp_max="-6"), 400)
        self.call("post", "cargo", dict(data, value="15"), 400)
        self.call("post", "cargo", dict(data, country="??"), 400)
        line = self.create("cargo", data)
        self.assertEqual(line["volume"], "1.500")
        self.use(self.owner, self.workspace)
        self.advance("departed", 400)
        self.call("patch", f"cargo/{line['id']}", {"weight": "60.1"}, 200, 1)
        flight = self.advance("departed")
        self.assertEqual(flight["cargo_summary"]["weight"], "60.100")
        self.call("patch", f"cargo/{line['id']}", {"weight": "1"}, 400, 2)
        self.call("post", f"cargo/{line['id']}/void", {"reason": "edited"}, 400, 2)
        self.advance("arrived")
        done = self.advance("cleared")
        self.assertIn("pod", [f["code"] for f in done["followups"]])
        self.call(
            "post",
            "schedule/preview",
            {"consol": self.consol["id"], "notice": "ETA 2048-05-06"},
            400,
            1,
        )

    def test_quotation_chargeable_weight_and_conversion(self):
        day = str(timezone.localdate())
        offer = {
            "mode": "air",
            "direction": "import",
            "origin": "USJFK",
            "destination": "CNPVG",
            "equipment": "LOOSE",
            "basis": "chargeable",
            "buy": "2.13",
            "sell": "2.99",
            "minimum_sell": "800",
            "category": "electronics",
            "divisor": 6000,
            "increment": "0.5",
            "valid_until": day,
            "currency": "USD",
            "carrier": "Air Charter",
        }
        self.call(
            "post", "rates", dict(offer, valid_from=day, transit_days=1, equipment="40GP"), 400
        )
        rate = self.create("rates", dict(offer, valid_from=day, transit_days=1))
        self.assertEqual(self.call("get", "rates", {"direction": "export"})["count"], 0)
        data = dict(
            offer,
            customer=self.customer["id"],
            rate=rate["id"],
            quantity=3,
            volume="1.501",
            weight="180",
            surcharges=[
                {
                    "item": "Handling",
                    "basis": "freight",
                    "currency": "USD",
                    "sell": "0.27",
                    "buy": "0",
                }
            ],
        )
        for changes in [
            {"divisor": 4000},
            {"direction": "export"},
            {"weight": None},
            {"volume": None},
            {"category": "general"},
            {"minimum_sell": "400"},
        ]:
            self.call("post", "quotes", dict(data, **changes), 400)
        quote = self.create("quotes", data)
        self.assertEqual(quote["breakdown"][0]["units"], "250.500")
        self.assertEqual(
            quote["totals"]["USD"], {"buy": "533.57", "sell": "867.64", "margin": "334.07"}
        )
        url = f"quotes/{quote['id']}"
        self.call("post", url + "/review", {"decision": "approved"}, version=1)
        job = self.create(url + "/accept", {"evidence": "Customer signature"}, version=2)
        job = self.call("get", f"shipments/{job['id']}")
        self.assertEqual(
            (job["mode"], job["direction"], job["category"], job["weight"]),
            ("air", "import", "electronics", "180.000"),
        )
        self.assertEqual(job["consignee"], "Mirasol")
        self.assertEqual(Charge.objects.get(direction="AP").amount, Decimal("533.57"))
        self.assertEqual(job["totals"]["USD"]["ar"], "867.64")
        for basis, expected in [
            ("kg", "180.000"),
            ("wm", "2.000"),
            ("cbm", "2.000"),
            ("unit", "3"),
            ("job", "1"),
        ]:
            quote = self.create("quotes", dict(data, basis=basis, rate=None))
            self.assertEqual(quote["breakdown"][0]["units"], expected)

    def test_air_intake_codes_and_operational_handoffs(self):
        first = self.call("get", "airports", {"q": "PVG"})[0]
        self.assertEqual(first["code"], "CNPVG")
        self.assertEqual(first["time_zone"], "Asia/Shanghai")
        item = self.create(
            "inbox",
            {
                "subject": "空运进口委托",
                "body": "JFK → PVG，电子产品 1 x ULD\n毛重 805.5 kg，1.352 CBM",
            },
        )
        data = item["fields"]
        self.assertEqual(
            (data["origin"], data["destination"], data["mode"], data["direction"]),
            ("USJFK", "CNPVG", "air", "import"),
        )
        self.assertEqual(
            (data["category"], data["equipment"], data["weight"]), ("electronics", "ULD", "805.5")
        )
        data.update(customer=self.customer["id"], goods="Display", origin="jfk", destination="pvg")
        obj = self.create("shipments", data)
        self.assertEqual(obj["destination"], "CNPVG")
        self.assertEqual(self.call("get", "ports")["USJFK"]["kind"], "airport")
        self.file("air", "export", direct=True)
        self.advance("booked")
        self.use(self.member("warehouse"), self.workspace)
        self.advance("loaded")
        self.advance("cleared", 403)
        self.use(self.member("customs"), self.workspace)
        self.advance("cleared")
        self.use(self.member("dispatch"), self.workspace)
        for step in ["departed", "arrived", "delivered"]:
            self.advance(step)
        self.advance("closed", 403)
        self.use(self.owner, self.workspace)
        self.advance("closed")
