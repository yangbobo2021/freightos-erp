# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.contracts.models import Draw
from ops.models import Charge, Role

from .contracts import ContractCase, calendar, price


class ContractTests(ContractCase):
    def test_calendars_reverse_lead_time_with_exceptions_and_transfer(self):
        first = self.add("calendars", calendar("Station", weekdays="12345"))
        via = self.add("calendars", calendar("Rail", "NL", "Europe/Amsterdam", "12345"))

        def on(n):
            return str(self.day + timedelta(days=8 - self.day.isoweekday() + n))

        self.act(first, "exceptions", {"items": [dict(day=on(1), working=False, reason="Closed")]})
        self.act(
            first, "exceptions", {"items": [dict(day=on(5), working=True, reason="Extra shift")]}
        )
        data = {"start": on(0), "direction": "after", "length": 1}
        self.assertEqual(self.act(first, "count", data)["preview"]["options"][0]["title"][0], on(2))
        data.update(start=on(4))
        self.assertEqual(self.act(first, "count", data)["preview"]["options"][0]["title"][0], on(5))
        route = [
            dict(
                mode="ocean",
                service="S",
                calendar=first["id"],
                destination="NLRTM",
                transit=3,
                preparation=1,
                weekdays="345",
            ),
            dict(
                mode="rail",
                service="R",
                calendar=via["id"],
                destination="DEHAM",
                transit=2,
                preparation=1,
                weekdays="24",
            ),
        ]
        pool = self.pool(segments=route, delivery_days=1)

        def plan(deadline):
            return self.act(pool, "preview", dict(ready=on(0), deadline=on(deadline)))["preview"][
                "options"
            ][0]["values"]

        report = plan(11)
        self.assertEqual(report["departure"], on(2))
        self.assertEqual(report["schedule"][0]["arrive"], on(5))
        self.assertEqual(report["schedule"][1]["depart"], on(8))
        self.assertEqual(report["arrival"], on(11))
        self.assertEqual(report["latest"], on(3))
        self.assertTrue(report["on_time"])
        self.assertFalse(plan(10)["on_time"])
        self.act(first, "exceptions", {"items": [dict(day=on(1), working=True, reason="Reopened")]})
        self.assertEqual(self.extra(first)["exceptions"], 2)
        self.assertEqual(
            self.act(first, "count", dict(data, start=on(0)))["preview"]["options"][0]["title"][0],
            on(1),
        )
        self.add("calendars", calendar("Zero", weekdays="111"), 400)

    def test_shared_balance_guarantees_partial_release_and_consumption(self):
        pool = self.pool()
        named = self.quota(pool, self.client_org, reserved=7, ceiling=8)
        shared = self.quota(pool)
        self.assertEqual(self.extra(shared)["available"], "3")
        self.quota(pool, self.other, 400, reserved=4)
        self.act(pool, "resize", dict(total=8, evidence="Invalid"), 400)
        j = self.shipment(4, self.other)
        self.reserve(shared, j, 400)
        self.reserve(named, j, 400)
        k = self.shipment(3, self.other)
        entry = self.reserve(shared, k)
        self.assertEqual(self.extra(shared)["available"], "0")
        self.assertEqual(self.extra(named)["available"], "7")
        self.act(shared, "close", dict(evidence="Still in use"), 400)
        self.advance(k, "cancelled")
        self.assertEqual(self.extra(entry)["state"], "released")
        self.assertEqual(self.extra(shared)["available"], "3")
        self.reserve(named, self.shipment(9), 400)
        sale = self.shipment(6)
        entry = self.reserve(named, sale)
        related = f"related/shipments/{sale['id']}"
        self.assertEqual({x["slug"] for x in self.call("get", related)}, {"quotas", "draws"})
        self.use(self.member(Role.OPS), self.workspace)
        self.assertEqual(self.call("get", related), [])
        self.use(self.owner, self.remote)
        self.call("get", related, status=404)
        self.use(self.owner, self.workspace)
        self.assertEqual(self.extra(pool)["protected"], "1")
        self.act(entry, "resize", dict(amount=5, evidence="Too little"), 400)
        self.act(entry, "resize", dict(amount=7, evidence="Hold more"))
        self.assertEqual(self.extra(pool)["remaining"], "3")
        self.assertEqual(self.extra(named)["available"], "1")
        group = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                carrier="Vessel",
                vessel="A",
                voyage="34",
                etd=self.date(),
                eta=self.date(7),
                mbl="B1",
            ),
        )
        latest = self.call("get", f"shipments/{sale['id']}")
        self.call(
            "patch",
            f"shipments/{sale['id']}",
            dict(booking="Booking", hbl="H1", consol=group["id"]),
            version=latest["version"],
        )
        self.call("patch", f"consols/{group['id']}", dict(carrier="Wrong carrier"), 400, 1)
        for stage in ("booked", "loaded", "cleared", "departed"):
            self.advance(sale, stage)
        self.assertEqual(self.extra(entry)["state"], "used")
        self.assertEqual(self.extra(entry)["quantity"], "6")
        self.assertEqual(self.extra(pool)["remaining"], "4")
        self.act(entry, "release", dict(evidence="Already used"), 400)
        after = self.extra(entry)
        self.assertEqual((after["state"], after["quantity"]), ("used", "6"))
        self.assertEqual(self.extra(pool)["remaining"], "4")
        saved = Draw.objects.get(pk=entry["id"])
        self.assertEqual(
            (saved.state, saved.quantity, saved.shipment_id, saved.quota_id),
            ("used", 6, sale["id"], named["id"]),
        )

    def test_contract_only_for_assigned_customer_and_versioned_independent_approval(self):
        pool = self.pool()
        q = self.quota(pool, self.client_org, reserved=2)
        self.act(q, "tariff", price(self.date(), self.date(30)))
        self.act(q, "review", dict(decision="approve", evidence="Self"), 400)
        self.assertIsNone(self.extra(q)["rate"])
        self.use(self.reviewer, self.workspace)
        self.act(q, "review", dict(decision="approve", evidence="Verified"))
        self.use(self.owner, self.workspace)
        original = self.call("get", "rates/" + str(self.extra(q)["rate"]))
        self.call("patch", f"rates/{original['id']}", {"sell": "300"}, 400, original["version"])
        self.offer(original, 400, customer=self.other["id"])
        self.offer(original, 400, sell=120)
        self.assertEqual(self.call("get", "rates", {"current": 1})["count"], 0)
        self.assertEqual(
            self.call("get", "rates", {"customer": self.other["id"], "current": 1})["count"], 0
        )
        self.assertEqual(
            self.call("get", "rates", {"customer": self.client_org["id"], "current": 1})["count"], 1
        )
        draft = self.offer(original)
        revised = self.tariff(q, sell=150)
        self.assertNotEqual(original["number"], revised["number"])
        self.assertEqual(revised["contract"]["revision"], 2)
        self.call("post", f"quotes/{draft['id']}/review", {"decision": "approved"}, 400, 1)
        self.offer(original, 400)
        self.offer(revised)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", q["link"][1:], status=403)
        self.call("get", "rates", status=403)

    def test_ai_compares_price_with_services_space_and_working_times(self):
        pool = self.pool()
        q = self.quota(pool, self.client_org, reserved=5, ceiling=7)
        rate = self.tariff(
            q, extras=[dict(item="Handling", party="Quay", basis="job", buy=20, sell=30)]
        )
        self.offer(rate, 400, surcharges=[])
        text = "Kestrel 海运出口 上海到汉堡 普货 2 x LCL 品名：布料"
        data = dict(
            text=text,
            customer=self.client_org["id"],
            fields=dict(self.lane, goods="Textiles", quantity="2", category="general"),
            deadline=self.date(12),
        )
        other = self.create(
            "briefs", {**data, "customer": self.other["id"], "text": "Rate request"}
        )
        self.assertEqual(other["brief"]["offers"], [])

        def propose():
            return self.create("briefs", data)

        plan = propose()
        o = plan["brief"]["offers"][0]
        self.assertEqual(o["buy"], "190.00")
        self.assertEqual(o["sell"], "228.00")
        self.assertEqual(o["contract"]["after"], "5")
        self.assertEqual(o["contract"]["latest"], self.date(5))
        j = self.shipment(6)
        self.reserve(q, j)
        self.call("post", f"briefs/{plan['id']}/execute", {"choice": o["key"]}, 409, 1)
        blocked = propose()["brief"]
        self.assertEqual(blocked["block"], "capacity")
        self.assertFalse(blocked["offers"][0]["eligible"])
        self.advance(j, "cancelled")
        plan = propose()
        applied = self.call("post", f"briefs/{plan['id']}/execute", {"choice": o["key"]}, version=1)
        path = f"quotes/{applied['quote']}"
        quote = self.call("get", path)
        self.assertEqual(quote["contract_snapshot"]["amount"], "2")
        self.assertEqual(quote["surcharges"][0]["item"], "Handling")
        self.call("post", path + "/review", dict(decision="approved"), version=1)
        self.assertEqual(self.extra(q)["available"], "7")
        converted = self.call("post", path + "/accept", dict(evidence="Approved"), 201, 2)
        self.assertEqual(self.extra(q)["available"], "5")
        self.assertEqual(Charge.objects.filter(shipment_id=converted["id"]).count(), 4)
        self.assertEqual(Draw.objects.get(shipment_id=converted["id"]).tariff.rate_id, rate["id"])
        self.advance(converted, "cancelled")
        self.assertEqual(self.extra(q)["available"], "7")

    def test_kg_allocation_changes_and_old_quotes_blocked_by_calendar(self):
        pool = self.pool(measure="chargeable", total="500", increment="0.5")
        q = self.quota(pool, self.client_org, reserved=0, ceiling=500)
        j = self.shipment(1, weight=60, volume="1.501")
        hold = self.reserve(q, j)
        self.assertEqual(self.extra(q)["used"], "250.5")
        self.call("patch", f"shipments/{j['id']}", dict(weight=300), 400, 2)
        self.act(hold, "resize", dict(amount=305, evidence="Increase"))
        self.call("patch", f"shipments/{j['id']}", dict(weight=300), version=3)
        self.act(hold, "release", dict(evidence="Other carrier"))
        self.assertEqual(self.extra(pool)["remaining"], "500")
        rate = self.tariff(
            q,
            basis="chargeable",
            increment="0.5",
            buy=3,
            sell=4,
            breaks=[dict(threshold=300, buy=2, sell=3)],
        )
        quote = self.offer(rate, weight=60, volume="1.501")
        self.assertEqual(quote["totals"]["USD"]["buy"], "600.00")
        self.assertEqual(quote["contract_snapshot"]["amount"], "250.5")
        self.act(
            self.a,
            "exceptions",
            dict(items=[dict(day=self.date(), working=False, reason="Weather")]),
        )
        self.call("post", f"quotes/{quote['id']}/review", {"decision": "approved"}, 409, 1)
        self.assertFalse(Draw.objects.filter(state="held").exists())
