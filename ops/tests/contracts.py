# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Role

from .boards import BoardCase


def calendar(code, country="CN", zone="Asia/Shanghai", weekdays="1234567"):
    return dict(
        code=code,
        name="Working calendar " + code,
        country=country,
        zone=zone,
        weekdays=weekdays,
        evidence="Local calendar",
    )


def agreement(first, last, start, end, **kwargs):
    return (
        dict(
            reference="Allocation 34",
            carrier="Vessel",
            equipment="LCL",
            origin="CNSHA",
            mode="ocean",
            direction="export",
            start=start,
            end=end,
            measure="unit",
            total=10,
            segments=[
                dict(
                    mode="ocean", service="Relay 1", calendar=first, destination="DEHAM", transit=7
                )
            ],
            delivery=last,
            evidence="Contract 003",
        )
        | kwargs
    )


def price(start, end, **kwargs):
    return (
        dict(
            valid_from=start,
            valid_until=end,
            basis="unit",
            currency="USD",
            buy=85,
            sell=99,
            evidence="Rate notice",
        )
        | kwargs
    )


class ContractCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.client_org = self.create("customers", {"name": "Kestrel"})
        self.other = self.create("customers", {"name": "Dunlin"})
        self.reviewer = self.member(Role.MANAGER)
        self.a = self.add("calendars", calendar("SHA"))
        self.b = self.add("calendars", calendar("HAM", "DE", "Europe/Berlin"))
        self.lane = dict(
            origin="CNSHA", destination="DEHAM", equipment="LCL", mode="ocean", direction="export"
        )

    def date(self, n=0):
        return str(self.day + timedelta(days=n))

    def pool(self, **kw):
        return self.add(
            "allotments", agreement(self.a["id"], self.b["id"], self.date(-4), self.date(80), **kw)
        )

    def quota(self, pool, customer=None, code=200, **kw):
        return self.act(
            pool,
            "allocate",
            dict(customer=customer and customer["id"], ceiling=10, evidence="Customer contract")
            | kw,
            code,
        )

    def tariff(self, q, **kw):
        self.act(q, "tariff", price(self.date(), self.date(60), **kw))
        self.use(self.reviewer, self.workspace)
        self.act(q, "review", dict(decision="approve", evidence="Checked"))
        self.use(self.owner, self.workspace)
        return self.call("get", "rates/" + str(self.extra(q)["rate"]))

    def shipment(self, n=1, customer=None, **kw):
        return self.create(
            "shipments",
            {
                **self.lane,
                "quantity": n,
                "customer": (customer or self.client_org)["id"],
                "weight": "100",
                "volume": "2",
                "goods": "Textiles",
                "packages": 2,
                "ready_on": self.date(),
                **kw,
            },
        )

    def reserve(self, q, j, code=200):
        return self.act(q, "reserve", dict(shipment=j["id"], evidence="Allocation evidence"), code)

    def offer(self, rate, code=201, **kw):
        values = {
            k: rate[k]
            for k in (
                "origin",
                "destination",
                "mode",
                "direction",
                "category",
                "equipment",
                "carrier",
                "currency",
                "basis",
                "buy",
                "sell",
                "valid_until",
                "increment",
                "divisor",
                "minimum_buy",
                "minimum_sell",
            )
        }
        return self.call(
            "post",
            "quotes",
            dict(
                values,
                **dict(
                    rate=rate["id"],
                    quantity=1,
                    customer=self.client_org["id"],
                    ready_on=self.date(),
                )
                | kw,
            ),
            code,
        )

    def advance(self, job, target, code=200):
        key = f"shipments/{job['id']}"
        return self.call(
            "post",
            key + "/advance",
            dict(evidence="Verified", occurred_on=self.date(), stage=target),
            code,
            self.call("get", key)["version"],
        )
