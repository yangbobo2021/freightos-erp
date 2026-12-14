# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The forwarding office uses no dedicated truck, airline, depot or customs system."""

from decimal import Decimal

from ops.carriage.models import CarrierPrice
from ops.hubs.models import HubPlan, ServiceRun
from ops.models import Leg

from .boundary import watch_operations
from .corridor import PairedOffices
from .test_brokerage import BrokerActions
from .test_carriage import SLUG, CarriageCase
from .test_carriercost import CarrierCostCase
from .test_hubs import HubCase
from .trade import TradeCase


class HubsAndCarriers(PairedOffices, HubCase, CarrierCostCase):
    def test_shared_road_air_transfer_dispatch_receipt_carrier_cost_and_closure(self):
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        touched, operators = self.queries
        jobs = [self.job(), self.job()]
        self.assertEqual(len({j["id"] for j in jobs}), 2)
        plans = [self.plan(j) for j in jobs]
        self.j = jobs[-1]["id"]
        pickup = self.add(
            SLUG,
            self.data("Collection", ready_at=self.at(0), collect_by=self.at(0), due_at=self.at(1)),
        )
        self.move(pickup, "send", -2, person="Origin desk")
        self.move(pickup, "accept", -1, tracking="P-1")
        self.pickup(pickup, 0)

        keys = [p["id"] for p in plans]
        self.assertEqual(len(set(keys)), 2)
        routes = {p["id"]: [leg["id"] for leg in self.extra(p)["legs"]] for p in plans}
        self.assertEqual(len({k for route in routes.values() for k in route}), 4)

        def still_reserved():
            self.assertFalse(Leg.objects.filter(departed_at__isnull=False).exists())
            for run in [self.first, self.second]:
                current = ServiceRun.objects.get(workspace=self.workspace, pk=run["id"])
                self.assertEqual(
                    (current.state, current.sent_at, current.sent_by_id, current.evidence),
                    ("open", None, None, ""),
                )
            for j, plan in zip(jobs, plans, strict=True):
                current = HubPlan.objects.get(workspace=self.workspace, pk=plan["id"])
                self.assertEqual((current.shipment_id, current.state), (j["id"], "reserved"))
                legs = self.extra(plan)["legs"]
                self.assertEqual([leg["id"] for leg in legs], routes[plan["id"]])
                self.assertEqual(
                    [(leg["run"], leg["state"]) for leg in legs],
                    [(self.first["id"], "reserved"), (self.second["id"], "reserved")],
                )
                self.assertEqual(
                    list(
                        current.passages.order_by("leg__sequence").values_list(
                            "leg_id",
                            "leg__shipment_id",
                            "run_id",
                            "state",
                            "leg__dispatch_evidence",
                            "leg__departed_by_id",
                        )
                    ),
                    [
                        (leg, j["id"], r["id"], "reserved", "", None)
                        for leg, r in zip(
                            routes[plan["id"]], [self.first, self.second], strict=True
                        )
                    ],
                )

        self.advance(jobs[1], "booked")
        self.advance(jobs[1], "loaded", 400)
        self.assertEqual(self.call("get", f"shipments/{self.j}")["stage"], "booked")
        still_reserved()
        self.pod(pickup, 0.5, pieces=2)
        deliveries = {}
        for j in jobs:
            self.j = j["id"]
            final = self.setup_order("Final")
            deliveries[self.j] = final
            self.verify(final)
            self.post(final)
            if j is jobs[1]:
                for step in ("loaded", "cleared", "departed"):
                    self.advance(j, step)
            else:
                self.depart(j)
            self.assertFalse(self.choices())
        # The second house blocks the whole manifest, including the first one.
        self.send(self.first, 0.25, 400)
        still_reserved()
        for r, start, end in [(self.first, 1, 2), (self.second, 3, 5)]:
            self.send(r, start)
            for j in jobs:
                self.close(r, self.receive(r, j, end))
        for j in jobs:
            self.advance(j, "arrived")
            final = deliveries[j["id"]]
            self.pickup(final, 6, 400)
            self.advance(j, "released")
            self.pickup(final, 4.75, 400)
            self.pickup(final, 6)
            self.pod(final, 7, pieces=1)
            self.advance(j, "delivered", 400)
            self.pod(final, 8, pieces=1, receipt="pod-2")
        self.base = self.clock
        self.active_office = self.workspace
        lines = dict(CarrierPrice.objects.values_list("order__shipment_id", "charge_id"))
        self.assertEqual(set(lines), set(deliveries))
        self.account(list(deliveries), currency="USD", sale="91.01", cost="27.20", payables=lines)
        r = self.call("get", "performance", dict(report="carriercost", currency="USD"))["current"]
        self.assertEqual(r["count"], 2)
        for key, value in [
            ("approved", "54.40"),
            ("actual", "54.40"),
            ("outstanding", "0"),
            ("delta", "0"),
        ]:
            self.assertEqual(Decimal(r["measures"][key]["value"]), Decimal(value))
        moves = self.call("get", "performance", dict(report="carriage", by="received_at"))[
            "current"
        ]
        self.assertEqual((moves["count"], moves["measures"]["jobs"]["value"]), (3, "2"))
        for job in jobs:
            saved = self.call("get", f"shipments/{job['id']}")
            self.assertEqual(
                (saved["id"], saved["number"], saved["hbl"], saved["stage"]),
                (job["id"], job["number"], job["hbl"], "closed"),
            )
        self.workspace.refresh_from_db()
        self.assertEqual((self.workspace.extensions, self.workspace.retained_extensions), ([], []))
        self.assertTrue({"ops_shipment", "ops_milestone"} <= touched)
        self.assertFalse(touched & operators, touched & operators)


class CrossBorderRelease(BrokerActions, CarriageCase, TradeCase):
    def when(self, n=0):
        return self.at(n)

    def authority(self, j, at):
        c = self.appoint(j)
        self.collect(j, c)
        self.filing(c)
        self.receipt(c, at=at)
        self.verify_notice(c)
        return self.extra(c)

    def test_direct_carrier_cannot_precede_the_actual_broker_release(self):
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        touched, operators = watch_operations(self)
        j = self.job("road", "cross_trade", True)
        direct = self.setup_order()
        last = self.setup_order("Final")
        self.advance("booked")
        self.advance("loaded")
        self.assertEqual(self.authority(j, 5)["side"], "export")
        self.advance("cleared")
        self.pickup(direct, 4.5, 400)
        self.assertEqual(self.current()["stage"], "cleared")
        self.pickup(direct, 5)
        self.pod(direct, 6)
        self.assertEqual(self.authority(j, 8)["side"], "import")
        self.advance("released")
        self.pickup(last, 7, 400)
        self.pickup(last, 8)
        self.pod(last, 10)
        self.advance("closed")
        final = self.current()
        self.assertEqual(
            (final["id"], final["number"], final["stage"], final["direction"]),
            (j["id"], j["number"], "closed", "cross_trade"),
        )
        self.workspace.refresh_from_db()
        self.assertEqual((self.workspace.extensions, self.workspace.retained_extensions), ([], []))
        self.assertTrue({"ops_shipment", "ops_milestone"} <= touched)
        self.assertFalse(touched & operators, touched & operators)

    def test_first_leg_follows_both_collection_and_brokerage_within_the_same_day(self):
        j = self.job("multimodal", "cross_trade", True)
        nodes = [j["origin"], "CNHGH", j["destination"]]
        legs = [
            self.create(
                "legs",
                dict(
                    shipment=self.j,
                    sequence=i + 1,
                    mode=mode,
                    origin=nodes[i],
                    destination=nodes[i + 1],
                    carrier="Freight",
                    service="Cross",
                    depart_at=self.at(6 + 2 * i),
                    arrive_at=self.at(7 + 2 * i),
                ),
            )
            for i, mode in enumerate(("road", "rail"))
        ]
        first = self.setup_order("Collection")
        self.advance("booked")
        self.pickup(first, 3)
        self.pod(first, 4)
        self.advance("loaded")
        self.authority(j, 5)
        self.advance("cleared")
        self.advance("departed")
        leg = legs[0]
        for hour, code in [(3.5, 400), (4.5, 400), (5, 200)]:
            self.call(
                "post",
                f"legs/{leg['id']}/event",
                dict(kind="depart", when=self.at(hour), evidence="Carrier report"),
                code,
                leg["version"],
            )
