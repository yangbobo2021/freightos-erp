# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from zoneinfo import ZoneInfo

from ops.models import Role
from ops.road.haul_facts import price
from ops.road.models import RoadOrder, RoadRun

from .haul import HaulCase, rule


class HaulTests(HaulCase):
    def test_approval_precision_and_matching_scope_do_not_silently_tie_break(self):
        self.mount()
        self.card(code=400, terms=[rule("wait"), rule("dwell")])
        self.card(code=400, terms=[rule("km"), rule("mile")])
        self.card(code=400, terms=[rule("fuel")])
        self.card(code=400, terms=[rule("km", threshold=2)])
        self.card(code=400, terms=[rule("km", cap=5, floor=6)])
        self.card(code=400, currency="JPY", minimum="22.5")
        self.card(code=400, side="carrier", fleet=self.fleet["id"])
        self.card(
            code=400,
            side="driver",
            fleet=self.fleet["id"],
            driver=self.driver["id"],
            terms=[rule("km")],
        )
        base = self.card()
        self.act(base, "review", self.agree, 400)
        self.cost(code=400)
        self.review(base)
        overlap = self.card("OVERLAP", currency="USD")
        self.review(overlap, code=400)
        self.assertEqual(self.extra(base)["state"], "active")
        self.assertIn("BASE · GBP 40.00", str(self.cost()))
        self.tariff("PICKUP", loading=self.a["id"])
        self.assertIn("PICKUP", str(self.cost()))
        peer = self.tariff("DELIVERY", unloading=self.b["id"])
        self.cost(code=400)
        self.act(peer, "retire", self.proof)
        self.assertIn("PICKUP", str(self.cost()))
        self.party(self.desk)
        self.cost(code=403)
        self.party(self.member(Role.DRIVER))
        self.call("get", "work/road-tariffs", status=403)

    def test_actual_wait_per_visit_and_increment_tiers_match_preview_base(self):
        self.mount()
        self.tariff(
            terms=[
                rule(),
                rule("km", "1.5", threshold=6, excess="1"),
                rule("fuel", "10"),
                rule("wait", "1.755", free="2", step="2"),
            ]
        )
        self.assertIn("GBP 58.30", self.cost()["title"][0])
        self.offer()
        self.start_run()
        self.cost(code=400)
        self.delivered()
        option = self.cost()
        self.assertIn("GBP 61.82", option["title"][0])
        r = RoadRun.objects.get()
        o = RoadOrder.objects.get()
        _, data, digest = price(r, o)
        self.assertEqual(digest, option["values"]["snapshot"])
        self.assertEqual(data["baseline"], "58.30")
        self.assertEqual([s["wait"] for s in data["waits"]], [3, 3])
        self.assertEqual(
            [x["amount"] for x in data["lines"]], ["40.00", "13.00", "1.76", "1.76", "5.30"]
        )
        self.assertEqual(data["gaps"], [])
        self.assertEqual(
            data["date"],
            r.stops.get(sequence=1)
            .arrived.astimezone(ZoneInfo("Europe/London"))
            .date()
            .isoformat(),
        )
        self.assertEqual(len(data["proofs"]), 2)

    def test_shared_laden_meters_are_conserved_for_mixed_weight_shipments(self):
        self.tariff(terms=[rule("shared", "0.001", step="0.001")], currency="BHD")
        orders = self.pooled()
        self.cost(code=400)
        vals = [self.cost(order=x["id"])["title"][0].split()[-1] for x in orders]
        self.assertEqual(vals, ["3.333", "6.667"])
        self.assertEqual(sum(Decimal(x) for x in vals), 10)

    def test_subcontracted_run_allocates_empty_and_loaded_costs_once(self):
        self.contract_fleet()
        self.tariff(
            side="carrier",
            party=self.vendor["id"],
            fleet=self.fleet["id"],
            terms=[rule("loaded", "2"), rule("empty", "0.75"), rule("drop", "5")],
        )
        orders = self.pooled()
        self.cost("carrier", orders[0]["id"], 400)
        self.assertIn("GBP 39.00", self.cost("carrier")["title"][0])
        card, d, _ = price(RoadRun.objects.get())
        self.assertEqual(card.party_id, self.vendor["id"])
        self.assertEqual([x["amount"] for x in d["shares"]], ["13.00", "26.00"])
        self.assertEqual(d["baseline"], "37.50")

    def test_driver_uses_attributed_minutes_and_cannot_post_with_missing_proof(self):
        vendor = self.create("customers", dict(name="Contract driver"))
        self.tariff(
            side="driver",
            party=vendor["id"],
            fleet=self.fleet["id"],
            driver=self.driver["id"],
            terms=[rule("drive", "1.35", step="5", floor="5", cap="7.51")],
            documents="signature",
        )
        self.dispatched()
        self.delivered()
        self.assertIn("GBP 7.51", self.cost("driver")["title"][0])
        self.cost("partner", code=400)
        r = RoadRun.objects.get()
        _, data, _ = price(r, driver=r.shift.driver)
        self.assertEqual(data["lines"][0]["quantity"], "28")
        self.assertEqual(len(data["gaps"]), 3)
        self.finish(self.duty, km=32024)
        self.assertNotIn("需班次收车", str(self.cost("driver")))
        self.assertIn("缺签名", str(self.cost("driver")))

    def test_subminute_and_early_arrival_follow_agreed_clock(self):
        self.dispatched()
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -128.999)
        self.batch(1, -119)
        self.point("leave", 1, -117)
        self.point("arrive", 2, -101, km=32010)
        self.point("work", 2, -98)
        self.batch(2, -89)
        self.point("leave", 2, -87)
        self.point("arrive", 3, -75, km=32024)
        for i, (partial, clock, expected) in enumerate(
            [
                ("complete", "arrive", "6.00"),
                ("start", "arrive", "7.00"),
                ("complete", "slot", "5.00"),
            ]
        ):
            self.tariff(
                f"ROUND{i}",
                priority=100 + i,
                terms=[rule("wait", rate="1", clock=clock, partial=partial)],
            )
            self.assertIn("GBP " + expected, self.cost()["title"][0])
