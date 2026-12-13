# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Synthetic entries only. These identifiers and amounts are for test data."""

from datetime import timedelta

from django.utils import timezone

from ops.models import Role
from ops.tariff.models import TariffItem
from ops.tariff.recommend import index

from .boards import BoardCase


class CustomsCase(BoardCase):
    extensions = ("customs", "supply")

    def setUp(self):
        super().setUp()
        index.cache_clear()
        self.supervisor = self.member(Role.MANAGER)
        self.broker = self.member(Role.CUSTOMS)
        self.customer = self.create("customers", {"name": "River College"})
        self.today = timezone.localdate()
        self.date = str(self.today)
        self.expiry = str(self.today + timedelta(days=30))
        self.ok = dict(decision="accept", evidence="Original checked with second party")
        self.source = dict(
            code="RIVER-GB",
            edition="S1",
            jurisdiction="GB",
            flow="import",
            valid_from=self.date,
            valid_until=self.expiry,
            source="Test publisher",
            evidence="Licensed fixture",
            data="code,description,hierarchy,unit,usable,note\n4901,Printed Books,,,0,\n4901991100,Printed reference books,Books,pcs,1,Appendix\n4901992200,Paper maps,Printed,kg,1,\n4000113300,软质橡胶制品,鞋材,kg,1,\n",
        )
        self.goods = dict(
            owner=self.customer["id"],
            sku="REF",
            name="Printed reference books",
            material="paper",
            purpose="library",
            features="hard cover",
            origin="CN",
            jurisdiction="GB",
            flow="import",
            valid_from=self.date,
        )
        self.support = dict(rationale="Binding and paper type", evidence="Product file")

    def review(self, item, code=200, result="accept", action="review"):
        self.use(self.supervisor, self.workspace)
        resp = self.act(item, action, dict(self.ok, decision=result), code)
        self.use(self.owner, self.workspace)
        return resp

    def tariff(self, **kw):
        b = self.add("tariff-books", {**self.source, **kw})
        self.review(b)
        return b

    def candidates(self, **changes):
        args = {**self.goods, **changes}
        return self.add("classifications", args, 200, "recommend")["preview"]["options"]

    def classify(self, **changes):
        values = self.candidates(**changes)[0]["values"]
        case = self.add("classifications", {**values, **self.support})
        self.review(case)
        return case

    def item(self, book, number="4901991100"):
        return TariffItem.objects.get(book_id=book["id"], code=number).pk

    def job(self, **fields):
        return self.create(
            "shipments",
            dict(
                dict(
                    customer=self.customer["id"],
                    origin="CNPVG",
                    destination="GBLHR",
                    direction="import",
                    mode="air",
                    booking="Booked",
                    equipment="LOOSE",
                    quantity=1,
                    goods="Books",
                    packages=1,
                    weight="10",
                    volume="1",
                    shipper="Exporter",
                    consignee="School",
                ),
                **fields,
            ),
        )

    def cargo(self, job, **changes):
        return self.create(
            "cargo",
            dict(
                dict(
                    shipment=job["id"],
                    goods=self.goods["name"],
                    sku="REF",
                    hs_code="490199",
                    country="CN",
                    packages=1,
                    package_type="BOX",
                    weight="10",
                    volume="1",
                    currency="GBP",
                    value="98.50",
                ),
                **changes,
            ),
        )

    def bind(self, case, cargo, copy=False, code=200):
        return self.act(
            case,
            "apply",
            dict(cargo=cargo["id"], copy=copy, evidence="Cross-checked specification"),
            code,
        )
