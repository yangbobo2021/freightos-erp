# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.hubs.models import HubPlan, ServiceRun
from ops.models import Role, Task

from .boards import BoardCase


class HubCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.bill = 0
        self.clock = timezone.localtime().replace(
            hour=6, minute=0, second=0, microsecond=0
        ) - timedelta(days=4)
        self.day = str(self.clock.date())
        self.customer = self.create("customers", {"name": "Vertex fabrics"})
        self.agents = [self.create("customers", {"name": x}) for x in ("Canyon", "Kerry", "Lakes")]
        self.stations = [
            self.add(
                "hub-stations",
                {
                    "code": "H" + str(i),
                    "agent": a["id"],
                    "name": "Terminal " + str(i),
                    "place": place,
                    "transfer": 30,
                },
            )
            for i, (a, place) in enumerate(zip(self.agents, ("CNPVG", "CNCAN", "USJFK")))
        ]
        self.lane = {
            "mode": "multimodal",
            "origin": "CNPVG",
            "destination": "USJFK",
            "direction": "transit",
        }
        self.c = self.create(
            "consols",
            dict(
                self.lane,
                vessel="Freight",
                carrier="Express",
                voyage="F",
                etd=self.day,
                eta=self.day,
                mbl="M205",
            ),
        )
        self.first = self.run_at(0, 1, 1, 2, "road", "BUS")
        self.second = self.run_at(1, 2, 3, 5, "air", "AIR")

    def at(self, h):
        return (self.clock + timedelta(hours=h)).isoformat()

    def run_at(self, a, b, start, end, mode, name, capacity=4):
        return self.add(
            "hub-runs",
            {
                "start": self.stations[a]["id"],
                "end": self.stations[b]["id"],
                "depart": self.at(start),
                "arrive": self.at(end),
                "mode": mode,
                "carrier": "Speed",
                "service": name,
                "capacity": capacity,
                "weight": "150",
                "volume": "100",
            },
        )

    def job(self, category="general"):
        self.bill += 1
        return self.create(
            "shipments",
            dict(
                self.lane,
                category=category,
                customer=self.customer["id"],
                consol=self.c["id"],
                booking="Hub",
                goods="T-Shirts",
                hbl=f"BR-{self.bill}",
                equipment="PALLET",
                quantity=1,
                weight="70.01",
                packages=2,
                volume="2",
            ),
        )

    def advance(self, job, stage, status=200):
        base = "shipments/" + str(job["id"])
        return self.call(
            "post",
            base + "/advance",
            {"stage": stage, "evidence": "ref", "occurred_on": self.day},
            status,
            self.call("get", base)["version"],
        )

    def pre(self, j):
        return {"shipment": j["id"], "ready": self.at(0), "deadline": self.at(7)}

    def propose(self, j):
        return self.add("hub-plans", self.pre(j), 200, "route")["preview"]["options"]

    def plan(self, j, next_run=None):
        return self.add(
            "hub-plans",
            dict(
                self.pre(j),
                evidence="reserve",
                route=[{"run": r["id"]} for r in [self.first, next_run or self.second]],
            ),
        )

    def depart(self, j):
        for s in ("booked", "loaded", "cleared", "departed"):
            self.advance(j, s)

    def send(self, r, t, status=200):
        self.act(r, "dispatch", {"sent_at": self.at(t), "evidence": "Departure record"}, status)

    def receive(self, r, j, t, n=2, mark="BOX", damage=0, status=200):
        p = next(
            x["id"] for x in self.extra(r)["items"] if x["job"] == j["id"] and x["state"] != "void"
        )
        self.act(
            r,
            "receive",
            {
                "passage": p,
                "packages": n,
                "mark": mark,
                "damaged": damage,
                "note": "Check",
                "received_at": self.at(t),
                "evidence": "Receipt",
            },
            status,
        )
        return p

    def close(self, r, p):
        self.act(r, "close", {"passage": p, "evidence": "Inbound tally"})

    def finish(self):
        j = self.job()
        plan = self.plan(j)
        self.depart(j)
        for r, t, u in [(self.first, 1, 2), (self.second, 3, 5)]:
            self.send(r, t)
            self.close(r, self.receive(r, j, u))
        self.advance(j, "arrived")
        return j, plan


class TransferTests(HubCase):
    def test_suggest_recheck_cancel_and_protect(self):
        self.run_at(1, 2, 2.2, 4, "road", "Too early")
        self.run_at(1, 2, 3, 4, "air", "Too small", 1)
        j = self.job()
        k = self.job()
        self.assertEqual(self.propose(self.job("cold")), [])
        options = self.propose(j)
        self.assertEqual(len(options), 1)
        reserve = dict(options[0]["values"], evidence="confirmed")
        self.assertEqual(reserve["route"], [{"run": self.first["id"]}, {"run": self.second["id"]}])
        plan = self.plan(k)
        self.add("hub-plans", reserve, 409)
        base = "shipments/" + str(k["id"])
        self.call("patch", base, {"weight": "77"}, 400, self.call("get", base)["version"])
        self.advance(k, "cancelled", 400)
        self.assertEqual(self.extra(self.first)["free"][0], "2")
        self.act(plan, "void", {"evidence": "cancel instruction"})
        self.assertEqual(self.extra(self.first)["free"][0], "4")
        self.advance(k, "cancelled")
        self.add("hub-plans", dict(self.propose(j)[0]["values"], evidence="book"))
        self.use(self.owner, self.remote)
        self.add("hub-plans", reserve, 400)
        self.call("get", plan["link"].lstrip("/"), status=404)

    def test_consolidate_split_and_hold_one_bill(self):
        a, b = self.job(), self.job()
        first = self.plan(a)
        separate = self.run_at(1, 2, 4, 6, "rail", "Rail")
        second = self.plan(b, separate)
        self.assertEqual(self.extra(self.first)["free"][0], "0")
        self.assertEqual(self.propose(self.job()), [])
        self.depart(a)
        self.send(self.first, 1, 400)
        self.assertEqual(self.extra(first)["legs"][0]["state"], "reserved")
        self.depart(b)
        leg = self.extra(first)["legs"][0]
        route = "legs/" + str(leg["id"])
        self.call(
            "post",
            route + "/event",
            {"when": self.at(1), "kind": "depart", "evidence": "duplicate"},
            400,
            self.call("get", route)["version"],
        )
        self.send(self.first, 1)
        self.send(self.second, 3, 400)
        p = self.receive(self.first, a, 1.8, 1)
        self.receive(self.first, a, 2, 1, status=400)
        self.receive(self.first, a, 2, 1, "BOX-2")
        self.close(self.first, p)
        self.close(self.first, self.receive(self.first, b, 2, 1, damage=1))
        self.send(self.second, 3)
        self.send(separate, 4, 400)
        self.close(self.second, self.receive(self.second, a, 5))
        self.advance(a, "arrived")
        self.assertEqual(HubPlan.objects.get(pk=second["id"]).state, "hold")
        self.advance(b, "arrived", 400)
        d = {"released": self.at(2.5), "forwarded": 1, "evidence": "Survey and recovery authority"}
        self.act(second, "release", d, 400)
        self.use(self.member(Role.MANAGER), self.workspace)
        self.act(second, "release", dict(d, forwarded=2), 400)
        self.act(second, "release", d)
        self.send(separate, 4)
        self.close(separate, self.receive(separate, b, 6, 1))
        self.advance(b, "arrived")
        self.assertEqual(self.extra(second)["legs"][-1]["released"], 1)
        self.assertFalse(Task.objects.filter(source="tally", completed_at=None).exists())

    def test_missed_connection_reroutes_remainder(self):
        j = self.job()
        plan = self.plan(j)
        self.depart(j)
        self.send(self.first, 1)
        self.close(self.first, self.receive(self.first, j, 3))
        self.send(self.second, 3, 400)
        self.assertTrue(Task.objects.filter(source="missed", completed_at=None).exists())
        alt = self.run_at(1, 2, 4, 6, "air", "New")
        preview = self.act(plan, "rebook", {"ready": self.at(3.5), "deadline": self.at(6)})
        d = preview["preview"]["options"][0]["values"]
        self.act(plan, "change", dict(d, evidence="new schedule"))
        self.assertEqual(self.extra(self.second)["free"][0], "4")
        self.assertEqual(
            [x["state"] for x in self.extra(plan)["legs"]], ["done", "void", "reserved"]
        )
        self.send(alt, 4)
        self.close(alt, self.receive(alt, j, 6))
        self.advance(j, "arrived")
        self.assertFalse(Task.objects.filter(source="missed", completed_at=None).exists())
        # A 60-minute first-leg delay now moves a later conservative routing off the tight connection.
        self.run_at(0, 1, 25, 26, "road", "BUS2")
        self.run_at(1, 2, 27, 29, "air", "AIR2")
        fast = self.add(
            "hub-plans",
            {"shipment": self.job()["id"], "ready": self.at(24), "policy": "fast"},
            200,
            "route",
        )["preview"]
        self.assertEqual(len(fast["options"]), 1)
        reliable = self.add(
            "hub-plans", {"shipment": self.job()["id"], "ready": self.at(24)}, 200, "route"
        )["preview"]
        self.assertEqual(len(reliable["options"]), 0)

    def test_withdraw_after_booking_never_skips_multimodal_requirement(self):
        job = self.job()
        plan = self.plan(job)
        self.advance(job, "booked")
        self.act(plan, "void", {"evidence": "Rebook"})
        self.advance(job, "loaded", 400)
        self.plan(job)
        self.advance(job, "loaded")

    def test_recount_and_cancel_downstream(self):
        j = self.job()
        plan = self.plan(j)
        self.depart(j)
        self.send(self.first, 1)
        self.act(self.second, "cancel", {"evidence": "Carrier cancellation"})
        p = self.receive(self.first, j, 2, n=3)
        self.close(self.first, p)
        self.act(plan, "recount", {"evidence": "Transposition"})
        self.act(
            self.first,
            "reverse",
            {
                "receipt": self.extra(self.first)["items"][0]["receipts"][0],
                "evidence": "Duplicate box",
            },
        )
        self.close(self.first, self.receive(self.first, j, 2))
        self.assertEqual(HubPlan.objects.get().state, "missed")
        self.assertEqual(ServiceRun.objects.get(pk=self.first["id"]).state, "done")
        self.assertFalse(Task.objects.filter(source="tally", completed_at=None).exists())
