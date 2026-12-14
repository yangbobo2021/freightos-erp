# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A freight office settles its own books, regardless of work at the other end."""

from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.utils import timezone

from ops.models import Membership

from .boundary import watch_operations


class PairedOffices:
    def setUp(self):
        # Air fixtures open the export jobs before the first test method call.
        self.queries = watch_operations(self)
        super().setUp()

    def desk(self, ws, role):
        name = f"{ws.code.lower()}_{role}"
        user, new = User.objects.get_or_create(username=name)
        if new:
            Membership.objects.create(workspace=ws, user=user, role=role)
        self.use(user, ws)
        self.active_office = ws

    def local_day(self, offset):
        at = self.base + timedelta(hours=offset)
        return str(timezone.localdate(at, ZoneInfo(self.active_office.time_zone)))

    def event(self, job, stage, offset, status=200):
        path = f"shipments/{job}"
        return self.call(
            "post",
            path + "/advance",
            dict(
                stage=stage, occurred_on=self.local_day(offset), evidence=f"{stage} receipt {job}"
            ),
            status,
            self.call("get", path)["version"],
        )

    def account(self, jobs, *, currency, sale, cost, payables=None):
        ws = self.active_office
        self.desk(ws, "finance")
        day = self.local_day(0)
        customer = self.call("get", f"shipments/{jobs[0]}")["customer_name"]
        for direction, value, party in [("AR", sale, customer), ("AP", cost, "Ramp Services")]:
            lines = []
            for job in jobs:
                if direction == "AP" and payables is not None:
                    row = self.call("get", f"charges/{payables[job]}")
                    self.assertEqual(
                        (row["shipment"], row["currency"], Decimal(row["amount"])),
                        (job, currency, Decimal(value)),
                    )
                else:
                    row = self.create(
                        "charges",
                        dict(
                            shipment=job,
                            party=party,
                            item="Terminal service",
                            amount=value,
                            direction=direction,
                            currency=currency,
                        ),
                    )
                lines.append(dict(charge=row["id"], version=row["version"], amount=value))
            ref = ws.code + "-" + direction
            draft = self.create(
                "bills",
                dict(
                    lines=lines,
                    reference=ref,
                    issue_on=day,
                    due_on=day,
                    submit=True,
                    evidence=ref + " handover",
                ),
            )
            path = f"bills/{draft['id']}"
            self.call("post", path + "/approve", {}, 403, draft["version"])
            self.desk(ws, "accountant")
            posted = self.call("post", path + "/approve", {}, 200, draft["version"])
            self.assertEqual(posted["jobs"], len(jobs))
            self.assertEqual(Decimal(posted["balance"]), Decimal(value) * len(jobs))
            self.desk(ws, "manager")
            for job in jobs:
                ready = self.call("get", f"shipments/{job}/closeout")
                self.assertIn("charges", [x["key"] for x in ready["issues"]])
                self.assertNotIn("tasks", [x["key"] for x in ready["issues"]])
                self.event(job, "closed", 0, 400)
                question = self.call("post", "assist", dict(question="查这票的收付", shipment=job))
                self.assertIn(posted["number"], str(question["proof"]["rows"]))
                self.assertIn(currency, question["answer"])
            self.desk(ws, "finance")
            for line in lines:
                url = f"charges/{line['charge']}"
                latest = self.call("get", url)
                self.call(
                    "post",
                    url + "/pay",
                    dict(
                        reference=f"Bank {ref}-{line['charge']}",
                        amount=value,
                        paid_on=day,
                    ),
                    200,
                    latest["version"],
                )
            self.assertEqual(Decimal(self.call("get", path)["balance"]), 0)

        self.desk(ws, "manager")
        for job in jobs:
            check = self.call("get", f"shipments/{job}/closeout")
            self.assertTrue(check["ready"], check["issues"])
            self.assertEqual(self.event(job, "closed", 0)["stage"], "closed")
        report = self.call("get", "performance", dict(report="profit", currency=currency))
        numbers = report["current"]["measures"]
        self.assertEqual(Decimal(numbers["revenue"]["value"]), Decimal(sale) * len(jobs))
        self.assertEqual(Decimal(numbers["cost"]["value"]), Decimal(cost) * len(jobs))
        self.assertEqual(
            Decimal(numbers["profit"]["value"]), (Decimal(sale) - Decimal(cost)) * len(jobs)
        )
