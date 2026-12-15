# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business races over distinct connections in a real transactional database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import SkipTest
from uuid import uuid4

from django.contrib.auth.models import User
from django.db import connection, connections
from django.test import TransactionTestCase, tag
from django.utils import timezone
from rest_framework.test import APIClient

from ops.accounts import initialize
from ops.models import Audit, Charge, Customer, Membership, Payment, Receipt, Remittance, Shipment


class ConcurrentOperations(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor == "sqlite" and connection.is_in_memory_db():
            raise SkipTest("Run on PostgreSQL or file-backed SQLite for independent writers.")
        super().setUpClass()

    def setUp(self):
        self.owner = User.objects.create_user("manager")
        self.peer = User.objects.create_user("other")
        self.space = initialize("Forwarder", self.owner)
        Membership.objects.create(workspace=self.space, user=self.peer, role="manager")

    def post(self, user, path, data, version=1, key=None):
        client = APIClient()
        client.force_authenticate(user)
        return client.post(
            f"/api/{path}/",
            data,
            format="json",
            HTTP_X_WORKSPACE=str(self.space.pk),
            HTTP_IF_MATCH=str(version),
            HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )

    def race(self, path, commands, version=1):
        barrier = Barrier(len(commands), timeout=10)

        def perform(command):
            user, data, key = command
            try:
                barrier.wait()
                result = self.post(
                    user, path(user) if callable(path) else path, data, version=version, key=key
                )
                return result.status_code, result.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(commands)) as pool:
            return list(pool.map(perform, commands))

    def test_two_devices_confirm_one_preview_with_distinct_transport_keys(self):
        packet = dict(action="customers.create", arguments={"name": "Reef Logistics"}, channel="ai")
        request = uuid4()
        previews = self.race("actions/preview", [(self.owner, packet, request)] * 2)
        self.assertEqual(previews[0][0], 201, previews)
        self.assertEqual(previews[0], previews[1])
        plan = previews[0][1]
        self.assertFalse(Customer.objects.exists())
        yes = dict(confirm=True, fingerprint=plan["fingerprint"])
        posted = self.race("actions/" + plan["uid"], [(self.owner, yes, uuid4()) for _ in range(3)])
        self.assertTrue(all(value == posted[0] for value in posted), posted)
        self.assertEqual(posted[0][0], 200)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="action_execute").count(), 1)

    def test_repeated_request_and_independent_commands(self):
        key = uuid4()
        requests = [(self.owner, {"name": "Supplier"}, key)] * 4
        results = self.race("customers", requests)
        self.assertTrue(all(item == results[0] for item in results), results)
        self.assertEqual(results[0][0], 201)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Receipt.objects.count(), 1)
        results = self.race(
            "customers", [(self.peer, {"name": f"Agency {i}"}, None) for i in range(6)]
        )
        self.assertEqual([s for s, _ in results], [201] * 6, results)
        self.assertEqual(Customer.objects.values("number").distinct().count(), 7)

    def test_concurrent_quote_conversion_and_settlement(self):
        today = timezone.localdate()
        customer = self.post(self.owner, "customers", {"name": "Importer"}).json()
        price = dict(
            customer=customer["id"],
            origin="CNSHA",
            destination="NLRTM",
            carrier="Vessel",
            quantity=1,
            equipment="20GP",
            currency="USD",
            buy="900",
            sell="1000",
            valid_until=str(today + timedelta(days=2)),
        )
        quote = self.post(self.owner, "quotes", price)
        self.assertEqual(quote.status_code, 201, quote.data)
        prefix = f"quotes/{quote.json()['id']}"
        approved = self.post(self.owner, prefix + "/review", {"decision": "approved"})
        self.assertEqual(approved.status_code, 200)
        pair = [self.owner, self.peer]
        conversions = self.race(
            prefix + "/accept", [(u, {"evidence": "Customer email"}, None) for u in pair], 2
        )
        self.assertEqual(sorted(s for s, _ in conversions), [201, 409], conversions)
        self.assertEqual(Shipment.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="conversion").count(), 1)
        self.assertEqual(Charge.objects.count(), 2)
        charge = Charge.objects.get(direction="AR")
        prefix = f"charges/{charge.pk}"
        invoice = self.post(
            self.owner, prefix + "/invoice", dict(invoice="INV-1", due_on=str(today))
        )
        self.assertEqual(invoice.status_code, 200)
        payments = self.race(
            prefix + "/pay",
            [
                (u, dict(amount="1000", paid_on=str(today), reference=f"RC-{u.pk}"), None)
                for u in pair
            ],
            2,
        )
        self.assertEqual(sorted(s for s, _ in payments), [200, 409], payments)
        self.assertEqual(Remittance.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Payment.objects.get().amount, charge.amount)

    def space_requests(self):
        from ops.air.guards import waybill_code
        from ops.air.models import House

        now = timezone.now()

        def when(n):
            return (now + timedelta(hours=n)).isoformat()

        def create(path, data):
            response = self.post(self.owner, path, data)
            self.assertEqual(response.status_code, 201, response.data)
            return response.json()

        customer = create("customers", {"name": "Events"})
        lane = {"origin": "CNPVG", "destination": "DEFRA"}
        capacity = {"pieces": 5, "weight": "50", "volume": "0.3"}
        flight = create(
            "work/flights/0/new",
            dict(
                lane,
                **capacity,
                code="PN101",
                carrier="Pine Air",
                depart=when(10),
                arrive=when(18),
                cutoff=when(4),
                aircraft="A330",
                reference="A",
            ),
        )
        paths = {}
        commands = []
        for i, user in enumerate([self.owner, self.peer]):
            c = create(
                "consols",
                dict(
                    lane,
                    mode="air",
                    carrier="Pine Air",
                    voyage="PN101",
                    vessel="A330",
                    mbl=waybill_code("953", 10 + i),
                    etd=when(10)[:10],
                    eta=when(18)[:10],
                ),
            )
            create(
                "shipments",
                dict(
                    lane,
                    mode="air",
                    customer=customer["id"],
                    consol=c["id"],
                    direct=True,
                    equipment="LOOSE",
                    quantity=1,
                    packages=5,
                    weight="50",
                    volume="0.3",
                    goods="Books",
                ),
            )
            file = create(
                "work/air-files/0/new",
                dict(
                    capacity,
                    consol=c["id"],
                    prealert=f"P{i}",
                    origin_agent="A",
                    destination_agent="B",
                ),
            )
            house = House.objects.get(file_id=file["id"])
            paths[user.pk] = f"work/air-files/{file['id']}/request"
            commands.append(
                (
                    user,
                    dict(
                        request_ref=f"R{i}",
                        allocations=[{"house": house.pk, **capacity}],
                        flights=[{"flight": flight["id"]}],
                    ),
                    None,
                )
            )

        return create, when, lane, capacity, flight, paths, commands

    def test_two_disruptions_cannot_take_the_same_air_capacity(self):
        from ops.air.models import AirBooking, AirRecovery, Flight, Hop
        from ops.models import Task

        create, when, lane, capacity, alt, requests, pending = self.space_requests()
        affected = {}
        booked = {}
        for i, (user, payload, _) in enumerate(pending):
            f = create(
                "work/flights/0/new",
                dict(
                    lane,
                    **capacity,
                    code=f"PN{120 + i}",
                    carrier="Pine Air",
                    depart=when(12 + i),
                    arrive=when(21 + i),
                    cutoff=when(4),
                    aircraft="A330",
                    reference=f"BA{i}",
                ),
            )
            result = self.post(
                user, requests[user.pk], dict(payload, flights=[{"flight": f["id"]}])
            )
            self.assertEqual(result.status_code, 200, result.data)
            booked[user.pk] = result.json()["id"]
            flight = Flight.objects.get(pk=f["id"])
            review = self.post(
                user,
                f"work/flights/{flight.pk}/impact",
                dict(operation="cancel", evidence="Service withdrawn"),
                flight.version,
            )
            self.assertEqual(review.status_code, 200, review.data)
            decision = review.json()["preview"]["options"][0]["values"]
            answer = self.post(user, f"work/flights/{flight.pk}/apply", decision, flight.version)
            self.assertEqual(answer.status_code, 200, answer.data)
            flight.refresh_from_db()
            affected[user.pk] = flight
        actions = []
        paths = {}
        self.assertEqual(len({f.version for f in affected.values()}), 1)
        for user in (self.owner, self.peer):
            flight = affected[user.pk]
            paths[user.pk] = path = f"flight-recovery/{flight.pk}"
            proposal = self.post(
                user, path + "/preview", dict(ids=[booked[user.pk]]), flight.version
            )
            self.assertEqual(proposal.status_code, 200, proposal.data)
            row = proposal.json()
            self.assertEqual(row["proposal"]["rows"][0]["choice"]["flights"], [alt["id"]])
            approvals = [
                dict(
                    booking=booked[user.pk],
                    operation="replace",
                    evidence=f"Provider receipt {user.pk}",
                )
            ]
            actions.append(
                (user, dict(ticket=row["ticket"], approvals=approvals, checked=True), None)
            )
        results = self.race(lambda user: paths[user.pk], actions, flight.version)
        self.assertEqual(sorted(code for code, _ in results), [201, 409], results)
        self.assertEqual(AirRecovery.objects.count(), 1)
        self.assertEqual(Hop.objects.filter(active=True, flight_id=alt["id"]).count(), 1)
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 1)
        self.assertEqual(AirBooking.objects.filter(review=True).count(), 1)

    def test_last_flight_space_between_two_airfiles(self):
        from ops.air.models import AirBooking, Hop

        *_, paths, commands = self.space_requests()
        results = self.race(lambda who: paths[who.pk], commands)
        self.assertEqual(sorted(code for code, _ in results), [200, 400], results)
        self.assertEqual(AirBooking.objects.count(), 1)
        self.assertEqual(Hop.objects.count(), 1)

    def one_contract_unit(self):
        from .contracts import agreement, calendar, price

        start = timezone.localdate()
        end = start + timedelta(days=60)

        def send(path, data, version=1, as_peer=False):
            result = self.post(self.peer if as_peer else self.owner, path, data, version=version)
            self.assertIn(result.status_code, (200, 201), result.data)
            return result.json()

        customer = send("customers", {"name": "Sand"})
        origin = send("work/calendars/0/new", calendar("SHA"))
        dest = send("work/calendars/0/new", calendar("HAM", "DE", "Europe/Berlin"))
        pool = send(
            "work/allotments/0/new",
            agreement(origin["id"], dest["id"], str(start), str(end), total=1),
        )
        quota = send(
            pool["link"][1:] + "/allocate",
            dict(customer=customer["id"], reserved=1, ceiling=1, evidence="Contract"),
        )
        base = quota["link"][1:]
        send(base + "/tariff", price(str(start), str(end)))
        send(base + "/review", dict(decision="approve", evidence="Release"), 2, True)
        tariff = quota["id"]
        from ops.contracts.models import Quota

        rate = Quota.objects.get(pk=tariff).tariffs.get().rate
        return send, customer, rate, start, end

    def test_joint_plans_compete_for_the_last_quota(self):
        from ops.contracts.models import AllocationPlan, Draw

        send, customer, _, start, _ = self.one_contract_unit()
        commands = []
        jobs = []
        for who in (self.owner, self.peer):
            job = send(
                "shipments",
                dict(
                    ready_on=str(start + timedelta(days=1)),
                    customer=customer["id"],
                    origin="CNSHA",
                    destination="DEHAM",
                    equipment="LCL",
                    goods="Silk",
                    quantity=1,
                ),
            )
            jobs.append(job)
            proposal = send(
                "capacity/preview",
                dict(currency="USD", jobs=[dict(shipment=job["id"])]),
                as_peer=who == self.peer,
            )
            commands.append(
                (
                    who,
                    dict(ticket=proposal["ticket"], checked=True, evidence="Signed decision"),
                    None,
                )
            )
        results = self.race("capacity", commands)
        self.assertEqual(sorted(code for code, _ in results), [201, 409], results)
        ((winner, receipt),) = [(n, data) for n, (code, data) in enumerate(results) if code == 201]
        decision = AllocationPlan.objects.get()
        draw = Draw.objects.get()
        self.assertEqual(decision.pk, receipt["id"])
        self.assertEqual(decision.actor.user_id, commands[winner][0].pk)
        self.assertEqual(
            receipt["draws"], [dict(id=draw.pk, shipment=jobs[winner]["id"], number=draw.number)]
        )
        self.assertEqual(
            (draw.plan_id, draw.shipment_id, draw.quantity, draw.state),
            (decision.pk, jobs[winner]["id"], 1, "held"),
        )
        loser = jobs[1 - winner]
        self.assertEqual(Shipment.objects.get(pk=loser["id"]).version, loser["version"])
        self.assertFalse(Charge.objects.exists())

    def test_finance_cannot_double_match_a_contract_payable(self):
        from ops.contracts.models import ProcurementCheck, ProcurementLine

        send, customer, _, start, _ = self.one_contract_unit()
        job = send(
            "shipments",
            dict(
                ready_on=str(start + timedelta(days=1)),
                customer=customer["id"],
                origin="CNSHA",
                destination="DEHAM",
                equipment="LCL",
                goods="Silk",
                quantity=1,
            ),
        )
        proposal = send("capacity/preview", dict(currency="USD", jobs=[dict(shipment=job["id"])]))
        plan = send("capacity", dict(ticket=proposal["ticket"], checked=True, evidence="Reuse"))
        fee = send(
            "charges",
            dict(
                shipment=job["id"],
                currency="USD",
                direction="AP",
                party="Vessel",
                item="Ocean freight",
                amount=85,
            ),
        )
        path = f"capacity/{plan['id']}/costs"
        commands = []
        for who in (self.owner, self.peer):
            client = APIClient()
            client.force_authenticate(who)
            result = client.get(f"/api/{path}/", HTTP_X_WORKSPACE=str(self.space.pk))
            row = result.json()["rows"][0]
            self.assertEqual(row["suggested"], [fee["id"]])
            commands.append(
                (
                    who,
                    dict(
                        ticket=row["ticket"],
                        action="link",
                        charges=[fee["id"]],
                        checked=True,
                        evidence="Settlement",
                    ),
                    None,
                )
            )
        results = self.race(path, commands)
        self.assertEqual(sorted(code for code, _ in results), [201, 409], results)
        self.assertEqual(ProcurementCheck.objects.filter(active=True).count(), 1)
        self.assertEqual(ProcurementLine.objects.filter(active=True).get().charge_id, fee["id"])
        self.assertEqual(Charge.objects.count(), 1)

    def test_last_contract_unit_between_two_approved_quotes(self):
        from ops.contracts.models import Draw
        from ops.models import Quote

        send, customer, rate, start, end = self.one_contract_unit()
        commands = []
        proposals = []
        routes = {}
        for user in (self.owner, self.peer):
            proposal = send(
                "quotes",
                dict(
                    customer=customer["id"],
                    rate=rate.pk,
                    quantity=1,
                    origin="CNSHA",
                    destination="DEHAM",
                    equipment="LCL",
                    carrier="Vessel",
                    currency="USD",
                    buy=85,
                    sell=99,
                    valid_until=str(end),
                    ready_on=str(start + timedelta(days=1)),
                ),
            )
            path = f"quotes/{proposal['id']}"
            proposals.append(proposal["id"])
            send(path + "/review", {"decision": "approved"})
            routes[user.pk] = path + "/accept"
            commands.append((user, dict(evidence="Customer accepted"), None))
        results = self.race(lambda u: routes[u.pk], commands, 2)
        self.assertEqual(sorted(s for s, _ in results), [201, 400], results)
        ((winner, receipt),) = [(n, data) for n, (code, data) in enumerate(results) if code == 201]
        single = Shipment.objects.get()
        self.assertEqual((single.pk, single.quote_id), (receipt["id"], proposals[winner]))
        self.assertEqual(Quote.objects.get(state="won").pk, proposals[winner])
        self.assertEqual(Quote.objects.get(state="approved").pk, proposals[1 - winner])
        draw = Draw.objects.get()
        self.assertEqual((draw.shipment_id, draw.quantity, draw.state), (single.pk, 1, "held"))
        self.assertCountEqual(
            list(
                Charge.objects.values_list(
                    "shipment_id", "currency", "state", "direction", "amount"
                )
            ),
            [(single.pk, "USD", "estimated", "AP", 85), (single.pk, "USD", "estimated", "AR", 99)],
        )

    @tag("operator")
    def test_last_guarantee_capacity_between_transit_movements(self):
        self.space.extensions = ["customs"]
        self.space.save(update_fields=["extensions"])
        from ops.transit.models import GuaranteeEntry, TransitMovement

        from .transit import guarantee_input, job_input, transit_input

        now = timezone.now()

        def create(user, path, data):
            out = self.post(user, path, data)
            self.assertEqual(out.status_code, 201, out.data)
            return out.json()

        customer = create(self.owner, "customers", {"name": "Receiver"})
        guarantee = create(self.owner, "work/transit-guarantees/0/new", guarantee_input(now))
        approval = dict(decision="accept", evidence="Original checked")
        self.assertEqual(
            self.post(self.peer, guarantee["link"][1:] + "/review", approval).status_code, 200
        )
        paths = {}
        # Each supervisor reviews a different file prepared by the other.
        for user, other in [(self.owner, self.peer), (self.peer, self.owner)]:
            j = create(user, "shipments", job_input(customer["id"]))
            r = create(
                user,
                "work/transit-movements/0/new",
                transit_input(now, guarantee, [j], "L" + str(user.pk)),
            )
            paths[other] = r["link"][1:] + "/review"
        result = self.race(lambda u: paths[u], [(u, approval, None) for u in paths])
        self.assertEqual(sorted(x[0] for x in result), [200, 400], result)
        self.assertEqual(TransitMovement.objects.filter(state="approved").count(), 1)
        self.assertEqual(str(GuaranteeEntry.objects.get().available), "299.900")

    @tag("operator")
    def test_bonded_shipments_compete_for_site_exposure(self):
        self.space.extensions = ["customs", "supply"]
        self.space.save(update_fields=["extensions"])
        from ops.bonded.models import BondLot

        from .bonded import admission_data, product_data, site_data
        from .transit import job_input

        def create(path, data):
            out = self.post(self.owner, path, data)
            self.assertEqual(out.status_code, 201, out.data)
            return out.json()

        party = create("customers", {"name": "Library"})
        site = create("work/bond-sites/0/new", site_data())
        out = self.post(
            self.peer, site["link"][1:] + "/review", dict(decision="accept", evidence="Verified")
        )
        self.assertEqual(out.status_code, 200, out.data)
        prod = create("work/products/0/new", product_data(party["id"]))
        choices = []
        for user in [self.owner, self.peer]:
            job = create("shipments", job_input(party["id"]))
            line = create(
                "cargo",
                dict(
                    shipment=job["id"],
                    goods="Books",
                    sku="REF",
                    country="CN",
                    packages=10,
                    package_type="PCS",
                    weight=50,
                    volume=2,
                ),
            )
            choices.append(
                (
                    user,
                    admission_data(site["id"], line["id"], prod["id"], reference=job["number"]),
                    None,
                )
            )
        result = self.race("work/bond-lots/0/new", choices)
        self.assertEqual(sorted(s for s, _ in result), [201, 400], result)
        self.assertEqual(str(BondLot.objects.get().duty), "100.010")

    @tag("operator")
    def test_last_stock_between_outbound_orders(self):
        self.space.extensions = ["stock", "supply"]
        self.space.save(update_fields=["extensions"])
        from ops.warehouse.audit import audit
        from ops.warehouse.models import StockPosition

        from .bonded import product_data
        from .outbound import outward
        from .warehouse import ago, bin_data, house_data, terms_data

        def create(path, data):
            out = self.post(self.owner, path, data)
            self.assertEqual(out.status_code, 201, out.data)
            return out.json()

        owner = create("customers", dict(name="Lot owner"))
        product = create("work/products/0/new", product_data(owner["id"]))
        site = create("work/warehouses/0/new", house_data())
        cn = create("work/storage-contracts/0/new", terms_data(site, owner))
        b = create("work/bins/0/new", bin_data(site))
        draft = create(
            "work/stock-opening/0/new",
            dict(
                contract=cn["id"],
                reference="Open",
                at=ago(60),
                evidence="Count",
                items=[dict(bin=b["id"], product=product["id"], quantity=10)],
            ),
        )
        review = self.post(
            self.peer, draft["link"][1:] + "/review", dict(decision="accept", evidence="OK")
        )
        self.assertEqual(review.status_code, 200, review.data)
        paths = {}
        commands = []
        for u in (self.owner, self.peer):
            order = create("work/outbound/0/new", outward(cn, product, reference=u.username))
            path = order["link"][1:]
            plan = self.post(u, path + "/plan", {})
            self.assertEqual(plan.status_code, 200, plan.data)
            paths[u.pk] = path + "/reserve"
            commands.append(
                (u, dict(plan.json()["preview"]["options"][0]["values"], evidence="Approve"), None)
            )
        result = self.race(lambda u: paths[u.pk], commands)
        self.assertEqual(sorted(status for status, _ in result), [200, 409], result)
        self.assertEqual(StockPosition.objects.get().reserved, 10)
        self.assertEqual(audit(self.space)["errors"], 0)

    def test_period_approval_and_new_invoice_cannot_commit_in_the_same_window(self):
        from ops.billing.models import AccountEntry, PeriodReview

        today = str(timezone.localdate())
        customer = self.post(self.owner, "customers", dict(name="Ocean desk")).json()
        job = self.post(
            self.owner,
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                quantity=1,
                equipment="20GP",
            ),
        ).json()
        line = self.post(
            self.owner,
            "charges",
            dict(
                shipment=job["id"],
                party="Ocean desk",
                item="Pickup",
                direction="AR",
                currency="USD",
                amount="12.14",
            ),
        ).json()
        client = APIClient()
        client.force_authenticate(self.owner)
        facts = client.get("/api/periods/current/", HTTP_X_WORKSPACE=str(self.space.pk)).json()[
            "summary"
        ]
        request = self.post(
            self.owner,
            "periods",
            dict(
                operation="close",
                through=today,
                digest=facts["digest"],
                reason="Matched through today",
            ),
        ).json()
        results = self.race(
            lambda u: (
                f"charges/{line['id']}/invoice"
                if u == self.owner
                else f"periods/{request['id']}/decide"
            ),
            [
                (self.owner, dict(invoice="LAST", issue_on=today, due_on=today), None),
                (
                    self.peer,
                    dict(decision="approve", digest=request["digest"], comment="Checked"),
                    None,
                ),
            ],
        )
        self.assertIn([s for s, _ in results], ([400, 200], [200, 409]), results)
        from decimal import Decimal

        review = PeriodReview.objects.get()
        charge = Charge.objects.get()
        self.assertEqual(
            (review.pk, review.digest, str(review.through)), (request["id"], facts["digest"], today)
        )
        self.assertEqual(
            (charge.pk, charge.shipment_id, charge.amount),
            (line["id"], job["id"], Decimal("12.14")),
        )
        if results[1][0] == 200:
            self.assertEqual((review.state, review.reviewer.user_id), ("approved", self.peer.pk))
            self.assertEqual(charge.state, "estimated")
            self.assertFalse(AccountEntry.objects.exists())
        else:
            self.assertEqual(review.state, "pending")
            self.assertEqual(charge.state, "invoiced")
            entry = AccountEntry.objects.get()
            self.assertEqual(
                (
                    entry.charge_id,
                    entry.event,
                    entry.reference,
                    str(entry.effective_on),
                    entry.delta,
                ),
                (line["id"], "invoice", "LAST", today, Decimal("12.14")),
            )
            updated = client.get(
                "/api/periods/current/", HTTP_X_WORKSPACE=str(self.space.pk)
            ).json()["summary"]
            self.assertNotEqual(updated["digest"], review.digest)
            (book,) = updated["books"]
            self.assertEqual(
                (book["currency"], book["debit"], book["credit"]), ("USD", "12.14", "12.14")
            )

    def test_two_drafts_compete_for_an_estimate(self):
        today = str(timezone.localdate())
        name = "Importer"
        customer = self.post(self.owner, "customers", dict(name=name)).json()
        job = self.post(
            self.owner,
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                quantity=1,
                equipment="20GP",
            ),
        ).json()
        line = self.post(
            self.owner,
            "charges",
            dict(
                shipment=job["id"],
                party=name,
                item="FREIGHT",
                direction="AR",
                currency="JPY",
                amount="35100",
            ),
        ).json()
        payload = dict(
            issue_on=today,
            due_on=today,
            lines=[dict(charge=line["id"], version=1, amount=line["amount"])],
        )
        results = self.race("bills", [(u, payload, None) for u in [self.owner, self.peer]])
        self.assertEqual(sorted(code for code, _ in results), [201, 400], results)
        self.assertEqual(Charge.objects.get().bill_lines.filter(reserved=True).count(), 1)
        self.assertEqual(Audit.objects.filter(resource="freightbill", action="create").count(), 1)

    def test_refund_races_offset_without_using_same_deposit_twice(self):
        from ops.billing.models import FundsOrder

        today = str(timezone.localdate())
        customer = self.post(self.owner, "customers", dict(name="Buyer")).json()
        job = self.post(
            self.owner,
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNSHA",
                destination="NLRTM",
                quantity=1,
                equipment="20GP",
            ),
        ).json()
        identity = dict(shipment=job["id"], party="Buyer", direction="AR", currency="EUR")
        details = dict(amount="120", planned_on=today, evidence="Freight agreed", reason="Deposit")
        fee = self.post(
            self.owner, "charges", dict(**identity, amount="120", item="FREIGHT")
        ).json()
        self.post(
            self.owner,
            f"charges/{fee['id']}/invoice",
            dict(invoice="TEST", issue_on=today, due_on=today),
        )
        req = self.post(self.owner, "funds", dict(kind="advance", **details, **identity)).json()
        url = f"funds/{req['id']}"
        self.post(self.peer, url + "/decide", dict(approve=True, opinion="Agreed"))
        saved = self.post(
            self.owner,
            url + "/record",
            dict(amount="120", reference="BANK", paid_on=today, evidence="Received"),
            version=2,
        )
        self.assertEqual(saved.status_code, 200, saved.json())
        apply = dict(
            items=[dict(charge=fee["id"], version=2, amount="120")],
            applied_on=today,
            evidence="Delivery",
        )
        results = self.race(
            lambda u: url + ("/refund" if u == self.owner else "/offset"),
            [(self.owner, details, None), (self.peer, apply, None)],
            version=3,
        )
        self.assertIn(sorted(code for code, _ in results), [[200, 409], [201, 409]], results)
        parent = FundsOrder.objects.get(pk=req["id"])
        self.assertEqual(Payment.objects.count() + parent.refunds.count(), 1)
        self.assertEqual(
            (parent.currency, parent.amount, parent.shipment_id), ("EUR", 120, job["id"])
        )
        if results[0][0] == 201:
            self.assertEqual(results[1][0], 409)
            self.assertFalse(Payment.objects.exists())
            refund = parent.refunds.get()
            self.assertEqual(
                (
                    refund.pk,
                    refund.shipment_id,
                    refund.amount,
                    refund.direction,
                    refund.currency,
                    refund.state,
                ),
                (results[0][1]["id"], job["id"], 120, "AP", "EUR", "review"),
            )
            self.assertEqual(parent.remaining, 120)
        else:
            self.assertEqual((results[0][0], results[1][0]), (409, 200))
            self.assertFalse(parent.refunds.exists())
            payment = Payment.objects.get()
            self.assertEqual(
                (
                    payment.charge_id,
                    payment.amount,
                    payment.remittance.currency,
                    payment.actor.user_id,
                ),
                (fee["id"], 120, "EUR", self.peer.pk),
            )
            self.assertEqual(parent.remaining, 0)

    def test_two_different_tasks_compete_for_last_team_seat(self):
        from ops.teamwork.models import TaskAllocation

        member = Membership.objects.get(workspace=self.space, user=self.peer)
        team = self.post(
            self.owner,
            "teams",
            dict(name="Desk", minutes=60, urgent=15, seats=[dict(member=member.pk, capacity=1)]),
        ).json()
        path = f"teams/{team['id']}/"
        commands = []
        for user in (self.owner, self.peer):
            task = self.post(
                user, "tasks", dict(title="Return empty", due_on=str(timezone.localdate()))
            ).json()
            items = [dict(task=task["id"], version=task["version"])]
            preview = self.post(user, path + "preview", dict(items=items)).json()
            self.assertEqual(preview["results"][0]["member"], member.pk)
            commands.append((user, dict(items=items, digest=preview["digest"]), None))
        responses = self.race(path + "assign", commands)
        self.assertEqual(sorted(r[0] for r in responses), [200, 409])
        self.assertEqual(TaskAllocation.objects.filter(member=member).count(), 1)

    def test_two_alternative_offers_can_only_create_one_job(self):
        from ops.sales.models import Opportunity

        today = timezone.localdate()
        customer = self.post(self.owner, "customers", {"name": "Oakton"}).json()
        item = self.post(
            self.owner,
            "pipeline",
            dict(
                customer=customer["id"],
                source="Buyer request",
                title="DDP",
                requirement="Port to door",
                next_on=str(today),
                next_step="Wait for written confirmation",
            ),
        ).json()
        paths = {}
        for contact, carrier in [(self.owner, "One"), (self.peer, "Two")]:
            quote = self.post(
                contact,
                "quotes",
                dict(
                    customer=customer["id"],
                    origin="CNSHA",
                    destination="NLRTM",
                    carrier=carrier,
                    quantity=1,
                    equipment="20GP",
                    currency="USD",
                    buy="900",
                    sell="1000",
                    valid_until=str(today + timedelta(days=2)),
                    opportunity=item["id"],
                    opportunity_version=Opportunity.objects.get().version,
                ),
            )
            self.assertEqual(quote.status_code, 201, quote.data)
            key = f"quotes/{quote.json()['id']}"
            self.assertEqual(
                self.post(contact, key + "/review", {"decision": "approved"}).status_code, 200
            )
            paths[contact.pk] = key + "/accept"
        rev = Opportunity.objects.get().version
        results = self.race(
            lambda actor: paths[actor.pk],
            [
                (actor, dict(evidence="Booking confirmed", opportunity_version=rev), None)
                for actor in [self.owner, self.peer]
            ],
            2,
        )
        self.assertEqual(sorted(r[0] for r in results), [201, 409], results)
        self.assertEqual(Opportunity.objects.get().shipment_id, Shipment.objects.get().pk)
        self.assertEqual(Charge.objects.count(), 2)

    def test_two_planners_assemble_against_the_same_available_space(self):
        from ops.air.guards import waybill_code
        from ops.air.models import AirBooking, AirFile, Waybill
        from ops.models import Consol

        now = timezone.now()

        def at(n):
            return (now + timedelta(hours=n)).isoformat()

        customer = self.post(self.owner, "customers", dict(name="Air")).json()
        lane = dict(origin="CNPVG", destination="DEFRA")
        flight = self.post(
            self.owner,
            "work/flights/0/new",
            dict(
                **lane,
                pieces=5,
                weight="50",
                volume="0.8",
                code="PT703",
                carrier="Pine",
                depart=at(8),
                arrive=at(23),
                cutoff=at(4),
                aircraft="A330",
                reference="Flight capacity",
            ),
        )
        self.assertEqual(flight.status_code, 201)
        commands = []
        for i, user in enumerate((self.owner, self.peer)):
            job = self.post(
                user,
                "shipments",
                dict(
                    **lane,
                    mode="air",
                    customer=customer["id"],
                    direct=True,
                    equipment="LOOSE",
                    quantity=1,
                    packages=5,
                    weight="50",
                    volume="0.8",
                    goods="Pens",
                ),
            ).json()
            selection = self.post(
                user, "work/air-files/0/match", dict(jobs=[dict(shipment=job["id"])])
            )
            self.assertEqual(selection.status_code, 200, selection.data)
            option = selection.json()["preview"]["options"][0]
            commands.append(
                (
                    user,
                    dict(
                        option["values"],
                        external=waybill_code("924", 17 + i),
                        request_ref=f"P-{i}",
                        origin_agent="P",
                        destination_agent="D",
                        prealert=f"Alert {i}",
                        evidence="Instructions",
                    ),
                    None,
                )
            )
        results = self.race("work/air-files/0/assemble", commands)
        self.assertEqual(sorted(code for code, _ in results), [201, 409], results)
        for model in (Waybill, AirFile, Consol, AirBooking):
            self.assertEqual(model.objects.count(), 1)
        self.assertEqual(Shipment.objects.filter(consol=None).count(), 1)
        self.assertEqual(AirBooking.objects.get().pieces, 5)

    def test_verified_import_and_manual_booking_do_not_post_same_milestone_twice(self):
        from ops.air.guards import waybill_code
        from ops.models import Milestone, Rule, Task

        self.post(self.owner, "customers", dict(name="Air client"))
        now = timezone.now()
        payload = dict(
            mawb=waybill_code("903", 435),
            carrier="Pine",
            origin_agent="Origin",
            destination_agent="Agent",
            prealert="IN-115",
            pieces=4,
            weight="50",
            volume="0.25",
            confirmation="Confirmed air booking",
            manifest="customer,hawb,shipper,consignee,pieces,weight,volume,goods,category,equipment,quantity\nAir client,H-451,Shipper,Client,4,50,0.25,Books,general,LOOSE,1",
            sectors=[
                dict(
                    code="PN021",
                    origin="PVG",
                    destination="FRA",
                    carrier="Pine",
                    depart=(now + timedelta(hours=7)).isoformat(),
                    arrive=(now + timedelta(hours=22)).isoformat(),
                )
            ],
        )
        original = self.post(self.owner, "work/air-files/0/read-advice", payload)
        self.assertEqual(original.status_code, 200, original.data)
        verified = original.json()["preview"]["options"][0]["values"]
        file = self.post(
            self.owner, "work/air-files/0/import-advice", dict(verified, evidence="Verified file")
        ).json()
        Rule.objects.create(workspace=self.space, stage="booked", title="Co-ordinate uplift")
        link = file["link"].strip("/")
        j = Shipment.objects.get()
        # Both paths carry their own parent versions, so serializing the file alone would not suffice.
        today = str((now - timedelta(days=1)).date())
        proposed = self.post(
            self.owner, link + "/progress", dict(booked_on=today), version=file["version"]
        )
        values = proposed.json()["preview"]["options"][0]["values"]
        barrier = Barrier(2, timeout=10)

        def write(item):
            try:
                barrier.wait()
                return self.post(*item).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(
                pool.map(
                    write,
                    [
                        (
                            self.owner,
                            link + "/post-progress",
                            dict(values, evidence="Confirmed"),
                            file["version"],
                        ),
                        (
                            self.peer,
                            f"shipments/{j.pk}/advance",
                            dict(stage="booked", occurred_on=today, evidence="Manual"),
                            j.version,
                        ),
                    ],
                )
            )
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(Milestone.objects.filter(shipment=j).count(), 1)
        self.assertEqual(Task.objects.filter(shipment=j, title="Co-ordinate uplift").count(), 1)

    def test_departure_waits_for_inflight_settlement_and_rejects_old_status(self):
        from threading import Event

        from django.core.management.base import CommandError
        from django.db.models.signals import post_save

        from ops.continuity.departure import change, current

        day = timezone.localdate()
        client = Customer.objects.create(workspace=self.space, number="C-D", name="North")
        shipment = Shipment.objects.create(
            workspace=self.space,
            number="S-D",
            customer=client,
            customer_name=client.name,
            origin="CNSHA",
            destination="DEHAM",
            equipment="20GP",
            quantity=1,
        )
        fee = Charge.objects.create(
            workspace=self.space,
            shipment=shipment,
            number="C-DEP",
            currency="USD",
            amount="1000.00",
            party=client.name,
            item="Freight",
            direction="AR",
        )
        issued = self.post(
            self.owner, f"charges/{fee.pk}/invoice", dict(invoice="INV-DEP", due_on=str(day))
        )
        self.assertEqual(issued.status_code, 200, issued.data)
        plan = current()
        self.assertEqual(plan["workspaces"][0]["open_receivables"], 1)
        halfway = Event()
        release = Event()
        requested = Event()

        def pending(**kw):
            halfway.set()
            if not release.wait(15):
                raise AssertionError("Coordinator failed to release the payment")

        post_save.connect(pending, sender=Payment, weak=False)
        self.addCleanup(post_save.disconnect, pending, sender=Payment)

        def collect():
            try:
                response = self.post(
                    self.owner,
                    f"charges/{fee.pk}/pay",
                    dict(paid_on=str(day), reference="BANK-DEP", amount="1000.00"),
                    version=2,
                )
                self.assertEqual(response.status_code, 200, response.data)
            finally:
                connections.close_all()

        def pause():
            try:
                requested.set()
                change("pause", plan["confirm"], "Approved downtime")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            posting = pool.submit(collect)
            try:
                self.assertTrue(halfway.wait(10))
                retiring = pool.submit(pause)
                self.assertTrue(requested.wait(10))
                with self.assertRaises(TimeoutError):
                    retiring.result(timeout=0.2)
            finally:
                release.set()
            posting.result(timeout=15)
            with self.assertRaisesMessage(CommandError, "latest"):
                retiring.result(timeout=15)
        refreshed = current()
        self.assertEqual(refreshed["state"], "active")
        self.assertEqual(refreshed["workspaces"][0]["open_receivables"], 0)
        change("pause", refreshed["confirm"], "Confirmed after bank receipt")
        self.assertEqual(self.post(self.owner, "customers", dict(name="Too late")).status_code, 503)
        self.assertEqual(Payment.objects.get().amount, 1000)
        self.assertEqual(Customer.objects.count(), 1)

    def test_two_finance_users_confirm_overlapping_receivable_runs(self):
        from ops.billing.models import BillLine, FreightBill, ReceivableRun

        account = self.post(self.owner, "customers", dict(name="Textiles")).json()
        job = self.post(
            self.owner,
            "shipments",
            dict(
                customer=account["id"],
                origin="CNSHA",
                destination="NLRTM",
                quantity=1,
                equipment="20GP",
            ),
        ).json()
        expected = {}
        for item, amount, currency in [("Freight", "150", "USD"), ("Delivery", "30500", "JPY")]:
            line = self.post(
                self.owner,
                "charges",
                dict(
                    shipment=job["id"],
                    party=account["name"],
                    direction="AR",
                    item=item,
                    currency=currency,
                    amount=amount,
                ),
            )
            self.assertEqual(line.status_code, 201, line.data)
            expected[line.json()["id"]] = (item, int(amount), currency)
        requests = []
        for u in [self.owner, self.peer]:
            client = APIClient()
            client.force_authenticate(u)
            listing = client.get(
                "/api/bill-runs/candidates/", HTTP_X_WORKSPACE=str(self.space.pk)
            ).json()
            plan = dict(
                submit=True,
                scope=listing["scope"],
                token=listing["token"],
                items=[dict(id=row["id"]) for g in listing["documents"] for row in g["rows"]],
            )
            trial = self.post(u, "bill-runs/preview", plan)
            self.assertEqual(trial.status_code, 200, trial.data)
            requests.append(
                (
                    u,
                    dict(
                        plan, digest=trial.json()["digest"], checked=True, evidence="Team signoff"
                    ),
                    uuid4(),
                )
            )
        results = self.race("bill-runs", requests)
        self.assertEqual(sorted(code for code, _ in results), [201, 409], results)
        ((winner, receipt),) = [(i, data) for i, (code, data) in enumerate(results) if code == 201]
        run = ReceivableRun.objects.get()
        self.assertEqual(receipt, dict(id=run.pk, number=run.number, bills=2, lines=2))
        self.assertEqual(
            (run.actor.user_id, run.submitted, run.bills_count, run.lines_count),
            (requests[winner][0].pk, True, 2, 2),
        )
        self.assertEqual(FreightBill.objects.count(), 2)
        actual = {}
        for bill in FreightBill.objects.all():
            self.assertEqual(
                (bill.state, bill.run_id, bill.direction, bill.party, bill.preparer_id),
                ("review", run.pk, "AR", "Textiles", run.actor_id),
            )
            row = bill.lines.get(reserved=True)
            self.assertEqual(
                (row.shipment["id"], row.charge.shipment_id, row.tax), (job["id"], job["id"], 0)
            )
            actual[row.charge_id] = (row.item, row.amount, bill.currency)
        self.assertEqual(actual, expected)
        self.assertEqual(BillLine.objects.count(), 2)
        self.assertEqual(Charge.objects.filter(state="estimated").count(), 2)
        from ops.billing.models import AccountEntry

        self.assertFalse(AccountEntry.objects.exists())
        self.assertEqual(Audit.objects.filter(action="bill_run").count(), 2)

    def test_identical_delivered_charge_in_manual_and_advised_runs_is_reserved_once(self):
        from ops.billing.models import BillLine, FreightBill, ReceivableRun
        from ops.models import Brief, Milestone, Stage

        client = APIClient()
        client.force_authenticate(self.owner)
        header = {"HTTP_X_WORKSPACE": str(self.space.pk)}
        account = self.post(self.owner, "customers", dict(name="Independent")).json()
        job = self.post(
            self.owner,
            "shipments",
            dict(
                customer=account["id"],
                origin="CNSHA",
                destination="NLRTM",
                quantity=1,
                equipment="20GP",
            ),
        ).json()
        c = self.post(
            self.owner,
            "charges",
            dict(
                party=account["name"],
                shipment=job["id"],
                item="Transport",
                direction="AR",
                amount="756",
                currency="USD",
            ),
        ).json()
        Shipment.objects.filter(pk=job["id"]).update(stage=Stage.DELIVERED)
        Milestone.objects.create(
            workspace=self.space,
            shipment_id=job["id"],
            stage=Stage.DELIVERED,
            actor=Membership.objects.get(user=self.owner, workspace=self.space),
            occurred_on=timezone.localdate(),
            evidence="Signed",
        )
        view = client.get("/api/performance/", dict(report="billflow"), **header).json()
        p = self.post(
            self.owner,
            "briefs/prebill",
            dict(scope={**view["scope"], **view["selection"]}, digest=view["digest"]),
        ).json()
        action = dict(choice="observed", items=[dict(id=c["id"], tax="0")], deferred=[])
        subject = f"briefs/{p['id']}"
        proposal = self.post(self.owner, subject + "/preparation", action).json()
        client.force_authenticate(self.peer)
        listing = client.get("/api/bill-runs/candidates/", **header).json()
        form = dict(
            submit=False, scope=listing["scope"], token=listing["token"], items=[dict(id=c["id"])]
        )
        manual = self.post(self.peer, "bill-runs/preview", form).json()
        results = self.race(
            lambda u: subject + "/execute" if u == self.owner else "bill-runs",
            [
                (
                    self.owner,
                    dict(
                        action,
                        digest=proposal["digest"],
                        checked=True,
                        reason="Consolidated AR approval",
                    ),
                    None,
                ),
                (self.peer, dict(form, digest=manual["digest"], evidence="Monthly cycle"), None),
            ],
        )
        self.assertIn([s for s, _ in results], ([200, 409], [409, 201]), results)
        self.assertEqual(FreightBill.objects.count(), 1)
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 1)
        self.assertEqual(ReceivableRun.objects.count(), 1)
        self.assertEqual(Brief.objects.get().run_id is not None, results[0][0] == 200)
        self.assertEqual(Charge.objects.get().state, "estimated")

    def test_one_confirmation_wins_when_two_people_diagnose_the_same_missing_weight(self):
        from ops.models import Brief, Task

        customer = self.post(self.owner, "customers", {"name": "Importer"}).json()
        j = self.post(
            self.owner,
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNSHA",
                destination="DEHAM",
                quantity=1,
                equipment="LCL",
                goods="Panels",
            ),
        )
        self.assertEqual(j.status_code, 201, j.data)
        commands = []
        for user in (self.owner, self.peer):
            api = APIClient()
            api.force_authenticate(user)
            report = api.get(
                "/api/performance/",
                dict(report="volume", metric="missing_kg", include="positive"),
                HTTP_X_WORKSPACE=str(self.space.pk),
            ).json()
            base = dict(
                scope={**report["scope"], **report["selection"]}, digest=report["digest"], lang="en"
            )
            preview = self.post(user, "performance/followups", base)
            self.assertEqual(preview.status_code, 200, preview.data)
            item = preview.data["rows"][0]
            self.assertEqual(item["action"]["code"], "cargo")
            commands.append(
                (
                    user,
                    dict(
                        base,
                        ticket=preview.data["ticket"],
                        checked=True,
                        reason="Missing weight on manifest",
                        items=[dict(shipment=item["shipment"], choice=item["action"]["key"])],
                    ),
                    None,
                )
            )
        self.assertNotEqual(commands[0][1]["ticket"], commands[1][1]["ticket"])
        results = self.race("performance/followups/confirm", commands)
        self.assertEqual(sorted(s for s, _ in results), [201, 409], results)
        self.assertEqual(Brief.objects.get().task, Task.objects.get())
        self.assertEqual(Task.objects.get().shipment_id, j.data["id"])
        self.assertEqual(Audit.objects.filter(action="report_followup").count(), 1)
