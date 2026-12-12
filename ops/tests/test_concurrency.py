# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business races over distinct connections in a real transactional database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import SkipTest
from uuid import uuid4

from django.contrib.auth.models import User
from django.db import connection, connections
from django.test import TransactionTestCase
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
                result = self.post(user, path, data, version=version, key=key)
                return result.status_code, result.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(commands)) as pool:
            return list(pool.map(perform, commands))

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
