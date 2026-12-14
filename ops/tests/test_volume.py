# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Repeatable staff workload. Only run through Django's disposable test database.

The generated population exercises reads. The corridor tests separately create
real records through commands and check their transitions and validation.
"""

import os
import time
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256

from django.db import connection
from django.utils import timezone

from ops.billing.models import AccountEntry
from ops.models import (
    Charge,
    Consol,
    Customer,
    Document,
    Membership,
    Milestone,
    Payment,
    Remittance,
    Shipment,
    Task,
)

from .base import BusinessCase

SIZE = 100


def build(ws, member, clients, block):
    today = timezone.localdate()
    issued = today - timedelta(days=4)
    lanes = [
        ("air", "export", "CNPVG", "DEHAM"),
        ("air", "import", "USLAX", "CNCAN"),
        ("ocean", "export", "CNSHA", "NLRTM"),
        ("ocean", "import", "USLAX", "CNNGB"),
    ]
    offset = block * SIZE
    masters = []
    for n in range(offset, offset + SIZE, 5):
        mode, flow, start, end = lanes[(n // 5) % 4]
        masters.append(
            Consol(
                workspace=ws,
                number=f"M{n:09d}",
                mbl=f"MASTER{n:09d}",
                carrier=f"Service {n % 7}",
                voyage=f"TR{n}",
                vessel="Unit",
                origin=start,
                destination=end,
                mode=mode,
                direction=flow,
                etd=today - timedelta(days=2),
                eta=today + timedelta(days=3),
            )
        )
    Consol.objects.bulk_create(masters)
    jobs = []
    for i in range(SIZE):
        c = clients[i % len(clients)]
        m = masters[i // 5]
        n = offset + i
        jobs.append(
            Shipment(
                workspace=ws,
                number=f"S{n:09d}",
                reference=f"REF{n:09d}",
                consol=m,
                owner=member,
                customer=c,
                customer_name=c.name,
                origin=m.origin,
                destination=m.destination,
                mode=m.mode,
                direction=m.direction,
                packages=3,
                weight=Decimal("14.12"),
                volume=Decimal("0.12"),
                quantity=1,
                equipment="LOOSE" if m.mode == "air" else "LCL",
                hbl=f"HOUSE{n:09d}",
                goods="Accessories",
                booking=f"BK{n:09d}",
                stage="departed",
            )
        )
    Shipment.objects.bulk_create(jobs)
    milestones = []
    charges = []
    docs = []
    tasks = []
    for i, j in enumerate(jobs):
        n = offset + i
        stages = (
            ["booked", "departed"]
            if j.direction == "import"
            else ["booked", "loaded", "cleared", "departed"]
        )
        milestones += [
            Milestone(
                shipment=j,
                workspace=ws,
                actor=member,
                stage=stage,
                occurred_on=j.consol.etd,
                evidence="Handover",
            )
            for stage in stages
        ]
        if n % 5 == 0:
            tasks.append(
                Task(
                    workspace=ws,
                    shipment=j,
                    owner=member,
                    number=f"T{n:09d}",
                    title="Check routing",
                    due_on=today,
                    source="manual",
                )
            )
        if n % 4 == 0:
            docs.append(
                Document(
                    workspace=ws,
                    shipment=j,
                    number=f"D{n:09d}",
                    kind="invoice",
                    mime="text/plain",
                    filename="order.txt",
                    checksum=sha256(b"Training").hexdigest(),
                    data=b"Training",
                    text="Training",
                )
            )
        for side, value, name in [
            ("AR", "121.37", j.customer_name),
            ("AP", "82.14", j.consol.carrier),
        ]:
            charges.append(
                Charge(
                    workspace=ws,
                    shipment=j,
                    number=f"{side}{n:09d}",
                    party=name,
                    direction=side,
                    item="Freight",
                    currency="USD",
                    amount=Decimal(value),
                    state="invoiced",
                    invoice=f"INV{side}{n:09d}",
                    due_on=today + timedelta(days=i % 7 - 2),
                )
            )
    Milestone.objects.bulk_create(milestones)
    Document.objects.bulk_create(docs)
    Task.objects.bulk_create(tasks)
    Charge.objects.bulk_create(charges)
    entries = [
        AccountEntry(
            workspace=ws,
            charge=c,
            actor=member,
            event="invoice",
            key="original",
            effective_on=issued,
            reference=c.invoice,
            delta=c.amount,
        )
        for c in charges
    ]
    partial = charges[::4]
    groups = [
        Remittance(
            workspace=ws,
            actor=member,
            number=f"TX{c.number}",
            party=c.party,
            direction="AR",
            currency="USD",
            amount=Decimal("40.00"),
            reference="TR" + c.number,
            paid_on=today,
        )
        for c in partial
    ]
    Remittance.objects.bulk_create(groups)
    payments = [
        Payment(
            workspace=ws,
            charge=c,
            remittance=tx,
            amount=tx.amount,
            reference=tx.reference,
            paid_on=today,
            actor=member,
        )
        for c, tx in zip(partial, groups, strict=True)
    ]
    Payment.objects.bulk_create(payments)
    entries.extend(
        AccountEntry(
            workspace=ws,
            charge=p.charge,
            actor=member,
            event="payment",
            key=str(p.pk),
            payment=p,
            effective_on=today,
            reference=p.reference,
            delta=-p.amount,
        )
        for p in payments
    )
    AccountEntry.objects.bulk_create(entries)
    return jobs[-1]


class OfficeVolume(BusinessCase):
    def measure(self, name, path, params=None, method="get"):
        counts = Counter()

        def count(execute, sql, params, many, context):
            table = (
                sql.split(' FROM "', 1)[-1].split('"', 1)[0][:45] if ' FROM "' in sql else sql[:8]
            )
            counts[table] += 1
            return execute(sql, params, many, context)

        begin = time.perf_counter()
        with connection.execute_wrapper(count):
            r = getattr(self.client, method)(f"/api/{path}/", params)
        elapsed = (time.perf_counter() - begin) * 1000
        self.assertEqual(r.status_code, 200, r.content[:280])
        # Enforce query growth, not wall time. Only batches of source facts
        # may grow here, never one follow-up read per job or charge.
        jobs = (self.total + 799) // 800
        charges = (2 * self.total + 799) // 800
        budgets = {
            "overview": 70,
            "agenda": 50,
            "account": 12,
            "volume": 12 + 3 * jobs,
            "ask": 12 + 3 * jobs,
            "profit": 16 + jobs,
            "costs": 16 + charges,
            "billflow": 12,
        }
        if name in budgets:
            self.assertLessEqual(counts.total(), budgets[name], f"{name}: {counts}")
        if self.printing:
            frequent = " ".join(f"{k}={v}" for k, v in counts.most_common(4))
            print(
                f"DESK {connection.vendor} {self.total} {name} {elapsed:.1f}ms {counts.total()}sql {len(r.content)}bytes {frequent}",
                flush=True,
            )
        return r.json()

    def test_office_workload_balances_everyday_views_with_source_records(self):
        self.printing = bool(os.getenv("PORTFOLD_VOLUME"))
        blocks = int(os.getenv("PORTFOLD_VOLUME", "1"))
        self.assertTrue(1 <= blocks <= 500)
        member = Membership.objects.get(workspace=self.workspace, user=self.owner)
        clients = Customer.objects.bulk_create(
            [
                Customer(workspace=self.workspace, number=f"C{n:04d}", name=f"Company {n}")
                for n in range(25)
            ]
        )
        for step in range(blocks):
            sample = build(self.workspace, member, clients, step)
        n = self.total = SIZE * blocks
        if self.printing and connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                models = (
                    Customer,
                    Consol,
                    Shipment,
                    Milestone,
                    Document,
                    Task,
                    Charge,
                    Remittance,
                    Payment,
                    AccountEntry,
                )
                tables = ", ".join(connection.ops.quote_name(m._meta.db_table) for m in models)
                cursor.execute(f"ANALYZE {tables}")
        repeat = int(os.getenv("PORTFOLD_VOLUME_RUNS", "1"))
        self.assertTrue(1 <= repeat <= 10)
        for _ in range(repeat):
            self.inspect(sample, n)

    def inspect(self, sample, n):
        r = self.measure
        outstanding = Decimal("101.37") * n
        margin = Decimal("39.23") * n
        jobs = r("shipments", "shipments")
        self.assertEqual(jobs["count"], n)
        hits = r("search", "search", dict(q=sample.hbl))
        self.assertIn(f"/shipments/{sample.pk}", {row["path"] for row in hits})
        item = r("job", "shipments/" + str(sample.pk))
        self.assertEqual(item["number"], sample.number)
        self.assertEqual(r("charges", "charges")["count"], n * 2)
        self.assertEqual(r("paging", "charges", dict(page=2))["count"], n * 2)
        overview = r("overview", "overview")
        self.assertEqual(overview["active"], n)
        self.assertEqual(overview["tasks"], n // 5)
        self.assertEqual(Decimal(overview["totals"]["USD"]["margin"]), margin)
        self.assertEqual(Decimal(overview["totals"]["USD"]["unpaid_ar"]), outstanding)
        agenda = r("agenda", "decisions", dict(group="docs"))
        self.assertEqual(agenda["count"], n // 4)
        aging = r("aging", "aging", dict(direction="AR"))
        self.assertEqual(Decimal(aging["totals"]["USD"]["balance"]), outstanding)
        account = r(
            "account", "aging", dict(direction="AR", currency="USD", party=sample.customer_name)
        )
        self.assertEqual(account["matched"]["count"], n // 25)
        self.assertEqual(Decimal(account["matched"]["balance"]), outstanding / 25)
        self.assertEqual(len(account["lines"]), min(n // 25, 50))
        accounts = r("statement", "statements/period", dict(direction="AR", currency="USD"))
        self.assertEqual(sum(Decimal(x["closing"]) for x in accounts["results"]), outstanding)
        register = r("journal", "periods/current")["summary"]
        self.assertEqual(register["count"], n * 5 // 2)
        self.assertEqual(Decimal(register["books"][0]["debit"]), Decimal("223.51") * n)
        traffic = r("volume", "performance", dict(metric="kg", group="mode"))["current"]
        self.assertEqual(traffic["count"], n)
        self.assertEqual(Decimal(traffic["measures"]["kg"]["value"]), Decimal("14.12") * n)
        self.assertEqual(Decimal(traffic["measures"]["pieces"]["value"]), 3 * n)
        profit = r("profit", "performance", dict(report="profit", currency="USD"))["current"]
        self.assertEqual(Decimal(profit["measures"]["profit"]["value"]), margin)
        fees = r("costs", "performance", dict(report="costs", currency="USD"))["current"]
        self.assertEqual(Decimal(fees["measures"]["unpaid_AR"]["value"]), outstanding)
        cycle = r(
            "billflow",
            "performance",
            dict(report="billflow", by="depart", currency="USD", metric="gross"),
        )["current"]
        self.assertEqual(cycle["count"], n)
        self.assertEqual(Decimal(cycle["measures"]["gross"]["value"]), Decimal("121.37") * n)
        self.assertIsNone(cycle["measures"]["wait_days"]["value"])
        self.assertIsNone(cycle["measures"]["billed_pct"]["value"])
        answer = r("ask", "assist", dict(question="本月票量按运输方式"), "post")
        self.assertEqual(answer["proof"]["report"]["total"], n)
