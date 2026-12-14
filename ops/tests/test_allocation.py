# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from ops.access import Conflict
from ops.contracts import allocation
from ops.contracts.models import AllocationPlan, Draw
from ops.models import Audit, Charge, Membership, Milestone, Role, Shipment

from .contracts import AllocationCase


class AllocationTests(AllocationCase):
    def test_two_customers_trade_a_cheaper_seat_for_total_coverage(self):
        open_quota = self.lane_contract()
        private = self.lane_contract(
            "South",
            88,
            customer=self.client_org,
            extras=[dict(item="Terminal", party="Wharf", basis="job", buy=5, sell=6)],
        )
        flexible, only_open = self.shipment(), self.shipment(customer=self.other)
        before = Audit.objects.count()
        preview = self.plan(flexible, only_open)
        proposal = preview["proposal"]
        self.assertEqual(Audit.objects.count(), before)
        self.assertFalse(Draw.objects.exists())
        self.assertEqual(proposal["status"], "optimal")
        self.assertEqual(proposal["summary"]["buy"], "143.00")
        first, second = proposal["rows"]
        self.assertEqual([first["choice"], second["choice"]], [private["id"], open_quota["id"]])
        self.assertEqual((first["id"], second["id"]), (flexible["id"], only_open["id"]))
        self.assertEqual([x["id"] for x in first["options"]], [open_quota["id"], private["id"]])
        self.assertEqual([x["id"] for x in second["options"]], [open_quota["id"]])
        self.assertEqual(len(second["options"]), 1)
        self.assertEqual(first["options"][0]["shortfall"], "1")
        self.assertEqual(first["options"][0]["competing"], [only_open["number"]])
        self.assertEqual(first["options"][0]["difference"], "-43.00")
        self.assertEqual(first["options"][1]["lines"][1]["item"], "Terminal")
        for option, expected in (
            (first["options"][0], ["50.00"]),
            (first["options"][1], ["88.00", "5.00"]),
            (second["options"][0], ["50.00"]),
        ):
            self.assertEqual([line["buy"] for line in option["lines"]], expected)
            self.assertEqual(Decimal(option["buy"]), sum(map(Decimal, expected)))
        key = uuid4()
        result = self.approve(preview, key=key)
        self.assertEqual(self.approve(preview, key=key), result)
        self.approve(preview, 409)
        self.assertEqual(len(result["draws"]), 2)
        saved = AllocationPlan.objects.get()
        self.assertEqual(saved.proposal, proposal)
        self.assertEqual(saved.pk, result["id"])
        wanted = {flexible["id"]: private["id"], only_open["id"]: open_quota["id"]}
        self.assertCountEqual([x["shipment"] for x in result["draws"]], wanted.keys())
        for line in result["draws"]:
            draw = Draw.objects.get(pk=line["id"])
            self.assertEqual(
                (draw.shipment_id, draw.number, draw.plan_id),
                (line["shipment"], line["number"], saved.pk),
            )
            self.assertEqual(
                (draw.quota_id, draw.state, draw.quantity), (wanted[draw.shipment_id], "held", 1)
            )
        self.assertEqual(Draw.objects.filter(state="held").count(), 2)
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.call("get", "capacity")["total"], 0)

    def test_pins_skips_and_priority_protect_real_customer_reservations(self):
        pool = self.pool(total=8)
        named = self.quota(pool, self.client_org, ceiling=6, reserved=5)
        shared = self.quota(pool, ceiling=8)
        self.tariff(named, buy=63)
        self.tariff(shared, buy=40)
        own = self.shipment(6)
        x = self.shipment(2, self.other)
        y = self.shipment(2, self.other)
        urgent = dict(shipment=y["id"], priority=True)
        result = self.plan(own, x, urgent)["proposal"]
        self.assertEqual([r["choice"] for r in result["rows"]], [named["id"], None, shared["id"]])
        self.assertEqual(result["rows"][1]["status"], "contested")
        self.assertEqual(result["summary"]["pools"][0]["after"], "0")
        self.plan(dict(urgent, pin=shared["id"]), code=400)
        pin = dict(urgent, pin=shared["id"], reason="Booked by consignee")
        self.plan(dict(pin, skip=True), code=400)
        self.plan(pin, dict(pin, shipment=x["id"]), code=400)
        self.plan(dict(pin, pin=named["id"]), code=400)
        skip = dict(shipment=own["id"], skip=True, reason="Waiting")
        preview = self.plan(skip, x, pin)
        result = preview["proposal"]
        self.assertEqual([r["status"] for r in result["rows"]], ["skip", "contested", "pin"])
        self.assertEqual(result["summary"]["pools"][0]["shared"], "1")
        self.approve(preview)
        self.assertEqual(self.extra(named)["available"], "6")
        self.assertEqual(self.extra(shared)["available"], "1")
        self.assertEqual(AllocationPlan.objects.get().proposal["rows"][0]["reason"], "Waiting")

    def test_fixed_consol_honours_sailing_and_latest_arrival_instead_of_earliest_service(self):
        quota = self.lane_contract()
        self.lane_contract("Other", 40)
        group = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                carrier="North",
                vessel="Wind",
                voyage="42",
                etd=self.date(4),
                eta=self.date(16),
                cutoff=self.date(2),
            ),
        )
        job = self.shipment(consol=group["id"], booking="Booked", hbl="H1")
        blocked = self.plan(dict(shipment=job["id"], deadline=self.date(15)))
        self.assertFalse(blocked["ticket"])
        north, other = blocked["proposal"]["rows"][0]["options"]
        self.assertEqual(north["reasons"], ["deadline"])
        self.assertEqual(north["projection"]["arrival"], self.date(16))
        self.assertEqual(other["reasons"], ["carrier"])
        terms = f"shipments/{job['id']}/arrival-term/change"
        self.call(
            "post",
            terms,
            dict(date=self.date(15), evidence="Written deadline"),
            version=job["version"],
        )
        slower = self.plan(dict(shipment=job["id"], deadline=self.date(19)))
        self.assertFalse(slower["ticket"])
        self.assertEqual(slower["proposal"]["rows"][0]["deadline"], self.date(15))
        self.call(
            "post",
            terms,
            dict(date=None, evidence="Withdrawn by buyer"),
            version=job["version"] + 1,
        )
        late = self.shipment(
            consol=group["id"], booking="Too late", hbl="H2", ready_on=self.date(3)
        )
        self.assertIn("cutoff", self.plan(late)["proposal"]["rows"][0]["options"][0]["reasons"])
        rated = self.plan(dict(shipment=job["id"], deadline=self.date(16)))
        self.assertEqual(rated["proposal"]["rows"][0]["choice"], quota["id"])
        self.approve(rated)
        draw = Draw.objects.get()
        self.assertEqual(str(draw.departure), self.date(4))
        self.assertEqual(str(draw.arrival), self.date(16))

    def test_air_import_keeps_weight_break_and_capacity_basis_separate(self):
        self.lane = dict(
            mode="air", origin="CNPVG", destination="DEFRA", direction="import", equipment="LOOSE"
        )
        pool = self.pool(
            **{k: v for k, v in self.lane.items() if k != "destination"},
            carrier="Alto",
            measure="chargeable",
            increment="0.5",
            divisor=6000,
            total=201,
            segments=[
                dict(
                    mode="air", calendar=self.a["id"], service="AL1", destination="DEFRA", transit=2
                )
            ],
        )
        q = self.quota(pool, ceiling=201)
        self.tariff(
            q,
            basis="kg",
            increment="0.5",
            buy=5,
            sell=6,
            breaks=[dict(threshold=100, buy=4, sell=5, higher=True)],
            extras=[
                dict(item="Inspection", party="Transfer", basis="freight", buy="0.50", sell="0.60")
            ],
        )
        a = self.shipment(weight="98.1", volume="0.601")
        b = self.shipment(weight="98.1", volume="0.601")
        jobs = self.plan(a, b)
        row = jobs["proposal"]["rows"][0]["options"][0]
        self.assertEqual(row["projection"]["amount"], "100.5")
        self.assertEqual(row["lines"][0]["rated"]["units"], "100.000")
        self.assertTrue(row["lines"][0]["rated"]["higher"])
        self.assertEqual(row["lines"][1]["units"], "98.5")
        self.assertEqual(row["buy"], "449.25")
        record = self.approve(jobs)
        before, after = Draw.objects.order_by("id")
        # One earlier supplier selection may predate the compact copy in each draw.
        before.basis["allocation"].pop("lines")
        before.basis["allocation"].pop("cargo")
        before.save(update_fields=["basis"])
        checked = self.call("get", f"capacity/{record['id']}/costs")["rows"]
        self.assertEqual([r["expected"] for r in checked], ["400.00", "49.25"] * 2)
        self.assertFalse(any(r["changed"] for r in checked))
        rated = checked[0]["lines"][0]["rated"]
        self.assertEqual((rated["units"], rated["unit"]), ("100.000", "4.00"))
        self.assertEqual(checked[1]["lines"][0]["units"], "98.5")
        first = checked[0]
        ap = self.create(
            "charges",
            dict(
                shipment=first["shipment"],
                currency="USD",
                item=first["lines"][0]["item"],
                party="Alto",
                amount="400",
                direction="AP",
            ),
        )
        path = f"capacity/{record['id']}/costs"
        first = self.call("get", path)["rows"][0]
        self.assertEqual(first["suggested"], [ap["id"]])
        self.call(
            "post",
            path,
            dict(
                checked=True,
                evidence="Air invoice",
                action="link",
                ticket=first["ticket"],
                charges=[ap["id"]],
            ),
            201,
        )
        charge = f"charges/{ap['id']}"
        self.call(
            "post",
            charge + "/invoice",
            dict(invoice="AERO-4409", due_on=self.date(20)),
            version=ap["version"],
        )
        after_invoice = self.call("get", path)["rows"]
        self.assertEqual(after_invoice[0]["summary"]["outstanding"], "400.00")
        self.assertEqual(after_invoice[0]["summary"]["variance"], "0.00")
        self.assertIsNone(after_invoice[2]["summary"]["actual"])
        self.call(
            "post",
            charge + "/pay",
            dict(reference="BANK-45", paid_on=self.date(), amount=400),
            version=self.call("get", charge)["version"],
        )
        settled = self.call("get", path)["rows"][0]["summary"]
        self.assertEqual((settled["paid"], settled["outstanding"]), ("400.00", "0.00"))
        self.assertEqual(before.basis["after"], "100.5")
        self.assertEqual(after.basis["remaining"], "100.5")
        self.assertEqual(after.basis["after"], "0")
        self.assertEqual(self.extra(q)["available"], "0")

    def test_delivery_price_competition_uses_historical_departures_and_no_implicit_fx(self):
        cheap = self.lane_contract()
        quick = self.lane_contract("Express", 89, transit=3)
        familiar = self.lane_contract("Proven", 70)
        foreign = self.lane_contract("Overseas", 18, currency="EUR")
        self.quota(self.pool(carrier="Unreviewed"))
        job = self.shipment()
        actor = Membership.objects.get(workspace=self.workspace, user=self.owner)
        for i in range(5):
            date = self.day - timedelta(days=i + 2)
            group = self.create(
                "consols",
                dict(
                    origin="CNSHA",
                    destination="DEHAM",
                    carrier="Proven",
                    vessel="R1",
                    voyage=str(i),
                    etd=str(date - timedelta(days=7)),
                    eta=str(date),
                ),
            )
            history = self.shipment(consol=group["id"], ready_on=None)
            Milestone.objects.create(
                workspace=self.workspace,
                shipment_id=history["id"],
                actor=actor,
                stage="arrived",
                occurred_on=date,
                evidence="Arrival scan",
            )

        def route(**kw):
            return self.plan(job, **kw)["proposal"]["rows"][0]

        baseline = route()
        self.assertEqual(baseline["choice"], cheap["id"])
        self.assertEqual(baseline["options"][3]["reasons"], ["currency"])
        self.assertEqual(baseline["options"][4]["reasons"], ["unrated"])
        self.assertEqual(route(strategy="speed")["choice"], quick["id"])
        reliable = route(strategy="reliability")
        self.assertEqual(reliable["choice"], familiar["id"])
        self.assertIsNone(reliable["options"][0]["history"]["risk"])
        self.assertEqual(reliable["options"][2]["history"]["risk"], 14.3)
        self.assertEqual(route(currency="EUR")["choice"], foreign["id"])
        self.assertEqual(
            self.plan(dict(shipment=job["id"], deadline=self.date(4)))["proposal"]["rows"][0][
                "choice"
            ],
            quick["id"],
        )

    def test_first_draw_rolls_back_if_second_reservation_cannot_complete(self):
        q = self.lane_contract(total=2)
        one, two = self.shipment(), self.shipment()
        packet = self.plan(one, two)
        original = allocation.reserve
        attempted = []

        def fail(*args):
            attempted.append(args[2].pk)
            if args[2].pk == two["id"]:
                self.assertEqual(Draw.objects.get().shipment_id, one["id"])
                raise Conflict()
            return original(*args)

        before = Audit.objects.count()
        with patch("ops.contracts.allocation.reserve", side_effect=fail):
            self.approve(packet, 409)
        self.assertEqual(attempted, [one["id"], two["id"]])
        self.assertEqual(Audit.objects.count(), before)
        self.assertFalse(AllocationPlan.objects.exists())
        self.assertFalse(Draw.objects.exists())
        for job in (one, two):
            self.assertEqual(Shipment.objects.get(pk=job["id"]).version, job["version"])
        self.assertEqual(self.extra(q)["available"], "2")
        self.assertFalse(Charge.objects.exists())
        result = self.approve(packet)
        self.assertCountEqual(
            [entry["shipment"] for entry in result["draws"]], [one["id"], two["id"]]
        )
        self.assertEqual(self.extra(q)["available"], "0")
        self.assertEqual(AllocationPlan.objects.get().pk, result["id"])
        self.assertCountEqual(
            [(entry["id"], entry["number"], entry["shipment"]) for entry in result["draws"]],
            Draw.objects.values_list("id", "number", "shipment_id"),
        )
        self.assertCountEqual(
            list(
                Draw.objects.values_list("shipment_id", "quota_id", "quantity", "state", "plan_id")
            ),
            [(job["id"], q["id"], 1, "held", result["id"]) for job in (one, two)],
        )

    def test_ticket_cannot_cross_actor_office_or_revised_evidence(self):
        q = self.lane_contract(total=2)
        job = self.shipment()
        self.plan(job, job, code=400)
        self.plan(*[dict(shipment=n + 1) for n in range(25)], code=400)
        original = self.plan(job)
        self.approve(original, 400, checked=False)
        self.approve(original, 409, ticket=original["ticket"] + "!")
        with patch("django.core.signing.time.time", return_value=9_000_000_000):
            self.approve(original, 409)
        self.use(self.reviewer, self.workspace)
        self.approve(original, 409)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", "capacity", status=403)
        self.plan(job, code=403)
        self.approve(original, 403)
        self.use(self.owner, self.remote)
        self.plan(job, code=404)
        self.approve(original, 409)
        self.use(self.owner, self.workspace)
        self.act(
            self.a,
            "exceptions",
            {"items": [dict(day=self.date(1), working=False, reason="Closure")]},
        )
        self.approve(original, 409)
        self.assertFalse(AllocationPlan.objects.exists() or Draw.objects.exists())
        old = self.plan(job)
        self.tariff(q, buy=63)
        self.approve(old, 409)
        self.assertFalse(AllocationPlan.objects.exists() or Draw.objects.exists())
        fresh = self.plan(job)
        alternative = self.shipment()
        self.reserve(q, alternative)
        self.approve(fresh, 409)
        self.assertFalse(AllocationPlan.objects.exists())
        self.assertEqual(
            list(
                Draw.objects.values_list("shipment_id", "quota_id", "quantity", "state", "plan_id")
            ),
            [(alternative["id"], q["id"], 1, "held", None)],
        )
        self.assertEqual(self.extra(q)["available"], "1")
        self.assertFalse(Charge.objects.exists())

    def test_underconstrained_cases_do_not_invent_deadlines_or_optimality(self):
        job = self.shipment()
        self.assertEqual(self.plan(job)["proposal"]["rows"][0]["status"], "none")
        self.lane_contract()
        with patch("ops.contracts.optimizer.optimize", return_value=(None, "timeout")):
            preview = self.plan(job)
        self.assertFalse(preview["ticket"])
        self.assertEqual(preview["proposal"]["status"], "timeout")
        self.assertEqual(preview["proposal"]["rows"][0]["status"], "unresolved")

    def test_plan_history_keeps_original_hold_and_live_status_after_release_and_resize(self):
        q = self.lane_contract(total=8)
        a, b = self.shipment(), self.shipment(2)
        original = self.plan(a, b)
        decision = self.approve(original)
        path = decision["link"][1:]
        hold_a, hold_b = [dict(link="/work/draws/" + str(r["id"])) for r in decision["draws"]]
        self.act(hold_a, "release", dict(evidence="Cancelled booking"))
        self.act(hold_b, "resize", dict(amount=5, evidence="Buffer"))
        self.assertEqual(self.extra(q)["available"], "3")
        self.assertEqual(self.call("get", "capacity", dict(q=a["number"]))["total"], 1)
        self.assertIn(
            "capacity-plans", [i["slug"] for i in self.call("get", f"related/shipments/{a['id']}")]
        )
        self.use(self.member(Role.FINANCE), self.workspace)
        listed = self.call("get", "work/capacity-plans", dict(shipment=a["id"], q=a["number"]))
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["rows"][0]["cells"][5], "1 / 0 / 1")
        detail = self.call("get", path)["content"]
        self.assertEqual(detail["extra"]["proposal"], original["proposal"])
        self.assertEqual(detail["sections"][1]["rows"][1][4:6], ["2", "5"])
        self.approve(original, 403)
        self.use(self.member(Role.SERVICE), self.workspace)
        self.call("get", path, status=403)
        self.use(self.owner, self.remote)
        self.call("get", path, status=404)

    def test_road_delegate_and_contracted_legs_bind_the_choice(self):
        self.lane = dict(
            mode="road", origin="CNSHA", destination="CNCAN", direction="domestic", equipment="FTL"
        )
        quotas = []
        for name in ("Arrow", "Brook"):
            pool = self.pool(
                carrier=name,
                delivery=self.a["id"],
                mode="road",
                equipment="FTL",
                direction="domestic",
                segments=[
                    dict(
                        mode="road",
                        calendar=self.a["id"],
                        destination="CNCAN",
                        service="Road",
                        transit=1,
                    )
                ],
            )
            q = self.quota(pool)
            self.tariff(q)
            quotas.append(q["id"])
        line = self.shipment()

        def at(n):
            return self.date(n) + "T12:00:00+08:00"

        choices = self.add("carrier-orders", {"shipment": line["id"]}, 200, op="prepare")[
            "preview"
        ]["options"]
        chosen = next(p for p in choices if "Direct" in p["title"][1])
        self.add(
            "carrier-orders",
            dict(
                chosen["values"],
                carrier="Arrow",
                service="Express",
                collect="Factory",
                deliver="Shop",
                contact="Foreman",
                ready_at=at(1),
                collect_by=at(2),
                due_at=at(5),
            ),
        )
        first = self.plan(line)["proposal"]["rows"][0]
        self.assertEqual(first["choice"], quotas[0])
        self.assertEqual(first["options"][1]["reasons"], ["delegated"])
        self.assertEqual(first["options"][0]["projection"]["departure"], self.date(1))
        routed = self.shipment()
        leg = self.create(
            "legs",
            dict(
                shipment=routed["id"],
                sequence=1,
                mode="road",
                origin="CNSHA",
                destination="CNCAN",
                carrier="Brook",
                service="Road",
                depart_at=at(2),
                arrive_at=at(4),
            ),
        )
        p = self.plan(routed)
        second = p["proposal"]["rows"][0]
        self.assertEqual(second["choice"], quotas[1])
        self.assertEqual(second["options"][1]["projection"]["arrival"], self.date(4))
        self.call("patch", "legs/" + str(leg["id"]), dict(arrive_at=at(5)), version=leg["version"])
        self.approve(p, 409)

    def test_ocean_change_requires_review_and_current_commitment_is_commercial_only(self):
        from django.utils import timezone

        self.lane_contract()
        group = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                carrier="North",
                vessel="Blue",
                voyage="311",
                mbl="B-1",
                etd=self.date(2),
                eta=self.date(14),
                cutoff=self.date(1),
            ),
        )
        order = self.add(
            "ocean-bookings",
            dict(
                consol=group["id"],
                service_ref="R-1",
                shipper="Forwarder",
                consignee="Office",
                max_weight=1000,
                max_volume=20,
                equipment="20GP",
                service="lcl",
                terms="Booking",
            ),
        )
        j = self.shipment(hbl="H-301", shipper="Factory", consignee="Receiver")
        self.act(order, "attach", dict(items=[dict(shipment=j["id"])], evidence="Space"))
        proposal = self.plan(j)
        now = timezone.now()
        self.act(
            order, "request", dict(at=(now - timedelta(hours=2)).isoformat(), evidence="Request")
        )
        self.act(
            order,
            "reply",
            dict(
                reply="change",
                at=(now - timedelta(hours=1)).isoformat(),
                reference="B2",
                evidence="Revise",
            ),
        )
        self.approve(proposal, 409)
        pending = self.plan(j)
        self.assertFalse(pending["ticket"])
        self.assertEqual(pending["proposal"]["rows"][0]["options"][0]["reasons"], ["ocean"])
        other = self.shipment()
        current = self.approve(self.plan(other))
        path = f"shipments/{other['id']}"
        slot = self.call("get", path)["capacity"]
        self.assertEqual(slot["plan"], current["id"])
        self.use(self.member(Role.OPS), self.workspace)
        self.assertIsNone(self.call("get", path)["capacity"])
