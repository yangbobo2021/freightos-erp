# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve reported, recovered and undelivered pieces by house and flight."""

from ops.air.models import AirIncident
from ops.carriage.models import DeliveryVariance
from ops.models import Audit, Role

from .air import GroundCase
from .portal import ClientTools


class AirShortDelivery(ClientTools, GroundCase):
    def setUp(self):
        super().setUp()
        self.manager = self.member(Role.MANAGER)
        self.route.update(direction="import", origin="DEFRA", destination="CNPVG")

    def item(self, order):
        event = AirIncident.objects.get(hop__booking_id=order["id"], kind="short")
        return {"link": f"/work/air-incidents/{event.pk}"}

    def first(self, order, depart, arrive, counts):
        self.packed(order)
        self.receipt(order, "receive", depart - 1)
        self.receipt(order, "depart", depart)
        loads = self.extra(order)["loads"]
        self.receipt(
            order,
            "arrive",
            arrive,
            tallies=[dict(load=x["id"], pieces=n) for x, n in zip(loads, counts, strict=True)],
        )
        return self.item(order)

    def authorize(self, r, pieces, at):
        self.receipt(r, "claim", at, pieces=pieces, reply="Final report")
        self.use(self.manager, self.workspace)
        self.receipt(r, "review-claim", at + 0.5, decision="approve")
        self.use(self.owner, self.workspace)

    def test_partial_recovery_never_becomes_a_fictitious_full_receipt(self):
        f = self.setup_file()
        self.review()
        flight = self.flight("PN91", "FRA", "PVG", -26, -14)
        b = self.history([flight])
        self.advance("booked", at=-29)
        r = self.first(b, -26, -14, [9])
        self.advance("departed", at=-26)
        path = f"shipments/{self.jobs[0]['id']}/air-trace"
        first = self.call("get", path)
        self.assertEqual(
            first["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=9,
                recovered=0,
                lost=0,
                missing=3,
                recorded=9,
                open=1,
            ),
        )
        self.assertEqual(first["issues"][0]["kind"], "short")
        self.assertFalse(first["issues"][0]["pending"])
        self.assertIsNone(first["issues"][0]["task"]["completed"])
        self.receipt(r, "recover", -13, pieces=1)
        self.receipt(r, "claim", -13, 400, pieces=3, reply="Gross not net")
        self.receipt(r, "claim", -13, 400, pieces=2)
        self.receipt(r, "claim", -13.5, 400, pieces=2, reply="Before recovery")
        self.receipt(r, "claim", -12, pieces=2, reply="Carrier tracing finished")
        self.assertTrue(self.extra(r)["review"])
        pending = self.call("get", path)
        self.assertTrue(pending["issues"][0]["pending"])
        self.assertEqual(
            pending["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=9,
                recovered=1,
                lost=0,
                missing=2,
                recorded=10,
                open=1,
            ),
        )
        self.receipt(r, "recover", -11, 400, pieces=1)
        self.receipt(r, "review-claim", -11, 400, decision="approve")
        self.receipt(b, "handover", code=400)
        self.use(self.manager, self.workspace)
        self.receipt(r, "withdraw-claim", -11, 400)
        self.receipt(r, "review-claim", -11, decision="return")
        self.use(self.owner, self.workspace)
        self.receipt(r, "claim", -10.5, pieces=2, reply="Carrier letter")
        self.receipt(r, "withdraw-claim", -10)
        self.receipt(r, "recover", -9.5, pieces=1)
        self.authorize(r, 1, -9)
        self.receipt(r, "recover", -8, 400, pieces=1)
        row = AirIncident.objects.get()
        self.assertEqual((row.pieces, row.recovered, row.state), (3, 2, "claim"))
        self.assertEqual(self.extra(r)["unrecovered"], 1)
        self.assertIsNotNone(row.task.completed_at)
        self.assertIn("Carrier tracing finished", str(self.view(r)))
        confirmed = self.call("get", path)
        self.assertEqual(
            confirmed["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=9,
                recovered=2,
                lost=1,
                missing=0,
                recorded=11,
                open=0,
            ),
        )
        (issue,) = confirmed["issues"]
        self.assertEqual(
            (issue["id"], issue["state"], issue["lost"], issue["task"]["id"]),
            (row.pk, "claim", 1, row.task_id),
        )
        self.assertTrue(issue["task"]["completed"])
        self.assertEqual(
            [(r["action"], r["pieces"]) for r in issue["history"]],
            [
                ("recover", 1),
                ("propose", 2),
                ("return", 2),
                ("propose", 2),
                ("withdraw", 2),
                ("recover", 1),
                ("propose", 1),
                ("approve", 1),
            ],
        )
        self.assertEqual(issue["history"][-1]["actor"], self.manager.username)
        self.assertEqual(issue["history"][-2]["actor"], self.owner.username)
        self.assertEqual(issue["history"][1]["reply"], "Carrier tracing finished")
        self.assertEqual(confirmed["batches"][0]["sectors"][0]["tally"]["pieces"], 9)
        self.receipt(b, "handover")
        self.advance("arrived", at=-8)
        self.receipt(f, "reconcile", code=400, received=self.t(-10))
        self.assertFalse(DeliveryVariance.objects.exists())
        self.receipt(f, "reconcile", received=self.t(-8))
        j = self.jobs[0]
        path = "shipments/" + str(j["id"])
        scope = {"link": self.call("get", path)["delivery_variance"]["link"]}
        self.assertIn(scope["link"], str(self.view(f)))
        self.assertEqual(self.extra(scope)["maximum"], 11)
        release = dict(house=self.allocations[0]["house"], release_to="Luce")
        self.receipt(f, "release", -5, 400, **release)
        self.advance("cleared", at=-7)
        self.receipt(f, "release", -5, 400, **release)
        self.act(
            scope,
            "propose",
            dict(
                packages=11,
                goods="Books",
                weight="110",
                volume="1.1",
                customer="Client approval",
                agreed_at=self.t(-6),
                evidence="Terminal weight",
            ),
        )
        self.use(self.manager, self.workspace)
        self.receipt(scope, "review", -4, decision="approve")
        self.receipt(f, "release", -5, 400, **release)
        self.receipt(f, "release", -3, **release)
        self.act(scope, "reopen", dict(evidence="After release"), 400)
        self.assertEqual(Audit.objects.get(action="air_release").changes["pieces"], 11)
        self.advance("delivered", code=400)
        sign = dict(pieces=11, reference="P-8", person="Recipient")
        self.receipt(scope, "sign", -3.5, 400, **sign)
        self.receipt(scope, "sign", -2, **sign)
        self.advance("closed")
        self.assertEqual(self.call("get", path)["delivery_variance"]["released"], 11)

    def test_terminal_claim_is_not_an_onward_transfer_or_short_shipment(self):
        self.setup_file()
        self.review()
        flights = [
            self.flight("PN101", "FRA", "HKG", -24, -13),
            self.flight("PN102", "HKG", "PVG", -7, -4),
        ]
        b = self.history(flights)
        r = self.first(b, -24, -13, [10])
        self.assertNotIn("claim", [c["code"] for c in self.view(r)["commands"]])
        self.receipt(r, "claim", -12, 400, pieces=2, reply="Transfer")
        self.receipt(b, "handover", code=400)
        self.receipt(r, "recover", -12, pieces=2)
        self.receipt(b, "handover")
        self.assertFalse(DeliveryVariance.objects.exists())

    def test_split_arrivals_add_missing_pieces_only_for_the_affected_house(self):
        f = self.setup_file(2)
        a, b = self.allocations
        for row in (a, b):
            self.review(row["house"])
        half = dict(a, pieces=6, weight="60", volume="0.6")
        early = self.history([self.flight("PN7", "FRA", "PVG", -39, -27)], allocations=[half, b])
        late = self.history(
            [self.flight("PN8", "FRA", "PVG", -24, -12)], "LATER", allocations=[half]
        )
        for j in self.jobs:
            self.advance("booked", j, at=-42)
        r1 = self.first(early, -39, -27, [5, 13])
        routes = [f"shipments/{j['id']}/air-trace" for j in self.jobs]
        first, second = [self.call("get", p) for p in routes]
        self.assertEqual(
            first["totals"],
            dict(
                assigned=12,
                untallied=6,
                received=5,
                recovered=0,
                lost=0,
                missing=1,
                recorded=5,
                open=1,
            ),
        )
        self.assertEqual(
            second["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=13,
                recovered=0,
                lost=0,
                missing=0,
                recorded=13,
                open=1,
            ),
        )
        self.assertEqual([d["id"] for d in first["batches"]], [early["id"], late["id"]])
        self.assertEqual([d["id"] for d in second["batches"]], [early["id"]])
        self.assertEqual([i["kind"] for i in first["issues"]], ["short"])
        self.assertEqual([i["kind"] for i in second["issues"]], ["extra"])
        extra = AirIncident.objects.get(kind="extra")
        self.receipt({"link": f"/work/air-incidents/{extra.pk}"}, "resolve", -25)
        self.authorize(r1, 1, -25)
        self.receipt(early, "handover")
        self.receipt(f, "reconcile", code=400, received=self.t(-24))
        r2 = self.first(late, -24, -12, [4])
        self.authorize(r2, 2, -11)
        self.receipt(late, "handover")
        self.receipt(f, "reconcile", received=self.t(-9))
        x, y = self.jobs
        first, second = [self.call("get", p) for p in routes]
        self.assertEqual(
            first["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=9,
                recovered=0,
                lost=3,
                missing=0,
                recorded=9,
                open=0,
            ),
        )
        self.assertEqual(
            [(i["flight"], i["lost"]) for i in first["issues"]], [("PN7", 1), ("PN8", 2)]
        )
        self.assertEqual(
            second["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=13,
                recovered=0,
                lost=0,
                missing=0,
                recorded=13,
                open=0,
            ),
        )
        v = DeliveryVariance.objects.get()
        self.assertEqual((v.shipment_id, v.basis["maximum"]), (x["id"], 9))
        self.assertEqual(len(v.basis["sources"][0]["rows"]), 2)
        for j in self.jobs:
            self.advance("departed", j, at=-24)
            self.advance("arrived", j, at=-9)
            self.advance("cleared", j, at=-8)
        self.receipt(f, "release", -6, house=b["house"], release_to="Independent consignee")
        self.advance("delivered", y, at=-5)
        self.enter(self.customer, permissions=["track"])
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 1)
        self.assertIsNone(self.retrieve("jobs/" + str(y["id"]))["approved_pieces"])
        self.assertNotIn("Final report", str(self.retrieve("jobs/" + str(x["id"]))))

    def test_zero_arrival_is_reported_while_an_unchecked_house_has_no_count(self):
        self.setup_file(2)
        for row in self.allocations:
            self.review(row["house"])
        booked = self.history([self.flight("PN91", "FRA", "PVG", -26, -14)])
        for job in self.jobs:
            self.advance("booked", job, at=-29)
        routes = [f"shipments/{job['id']}/air-trace" for job in self.jobs]
        self.packed(booked)
        self.receipt(booked, "receive", -27)
        self.receipt(booked, "depart", -26)
        for url in routes:
            pending = self.call("get", url)
            self.assertEqual(pending["totals"]["untallied"], 12)
            self.assertIsNone(pending["totals"]["received"])
            self.assertIsNone(pending["totals"]["recorded"])
            self.assertEqual(pending["issues"], [])
        self.assertFalse(AirIncident.objects.exists())
        loads = self.extra(booked)["loads"]
        self.receipt(
            booked,
            "arrive",
            -14,
            tallies=[
                dict(load=load["id"], pieces=n) for load, n in zip(loads, [0, 12], strict=True)
            ],
        )
        first, second = [self.call("get", url) for url in routes]
        for i, data in enumerate((first, second)):
            count = i * 12
            self.assertEqual(data["label"], self.jobs[i]["hbl"])
            self.assertEqual(data["batches"][0]["sectors"][0]["tally"]["pieces"], count)
            self.assertEqual(
                data["totals"],
                dict(
                    assigned=12,
                    untallied=0,
                    received=count,
                    recovered=0,
                    lost=0,
                    missing=12 - count,
                    recorded=count,
                    open=1 - i,
                ),
            )
        self.assertEqual(second["issues"], [])
        (issue,) = first["issues"]
        self.assertEqual(
            (issue["kind"], issue["flight"], issue["pieces"], issue["state"]),
            ("short", "PN91", 12, "open"),
        )
        event = AirIncident.objects.get()
        self.assertEqual(issue["id"], event.pk)
        self.assertEqual(event.hop.booking_id, booked["id"])
        self.assertEqual(event.house.shipment_id, self.jobs[0]["id"])
        self.assertEqual(issue["task"]["id"], event.task_id)
        self.assertEqual(event.task.shipment_id, self.jobs[0]["id"])
        self.assertIsNotNone(event.task.owner_id)
        self.assertIsNone(event.task.completed_at)
        self.receipt(booked, "handover", code=400)
