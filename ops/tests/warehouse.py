# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Role
from ops.warehouse.models import StockPosition

from .bonded import product_data
from .customs import CustomsCase


def ago(minutes=2):
    return (timezone.now() - timedelta(minutes=minutes)).isoformat()


def house_data(code="WEST", **kw):
    return dict(
        dict(code=code, name="West DC", place="GBLHR", address="Hall 3", zone="Europe/London"), **kw
    )


def terms_data(site, customer, **kw):
    return dict(
        dict(
            warehouse=site["id"],
            owner=customer["id"],
            reference="AG-5",
            start=str(timezone.localdate() - timedelta(days=120)),
            terms="Storage and order assembly",
        ),
        **kw,
    )


def bin_data(site, code="A01", usage="reserve", **kw):
    return dict(
        dict(
            warehouse=site["id"],
            code=code,
            zone="A",
            usage=usage,
            weight="1000",
            volume="400",
            max_skus=15,
        ),
        **kw,
    )


class WarehouseCase(CustomsCase):
    extensions = ("stock", "supply", "customs")

    def setUp(self):
        super().setUp()
        self.keeper = self.member(Role.WAREHOUSE)
        self.site = self.add("warehouses", house_data())
        self.contract = self.terms()
        self.prod = self.product()
        self.rack = self.bin("A01")
        self.proof = {"evidence": "Checked in hall 3"}

    def terms(self, site=None, customer=None, **kw):
        return self.add(
            "storage-contracts", terms_data(site or self.site, customer or self.customer, **kw)
        )

    def product(self, sku="REF", customer=None, **kw):
        return self.add("products", product_data((customer or self.customer)["id"], sku=sku, **kw))

    def bin(self, code, usage="reserve", site=None, **kw):
        return self.add("bins", bin_data(site or self.site, code, usage, **kw))

    def opening_data(self, ref="OPEN", contract=None, **kw):
        return dict(
            dict(
                contract=(contract or self.contract)["id"], reference=ref, at=ago(60), **self.proof
            ),
            **kw,
        )

    def row(self, quantity=10, product=None, place=None, **kw):
        return dict(
            quantity=quantity,
            product=(product or self.prod)["id"],
            bin=(place or self.rack)["id"],
            **kw,
        )

    def expect(self, *rows, code=201, **kw):
        return self.add("stock-opening", dict(self.opening_data(**kw), items=list(rows)), code)

    def opening(self, *rows, **kw):
        draft = self.expect(*rows, **kw)
        self.review(draft)
        return draft

    def positions(self, **kw):
        return StockPosition.objects.filter(
            workspace=self.workspace, state="active", **kw
        ).order_by("pk")

    def position(self, **kw):
        rec = self.positions(**kw).get()
        return dict(link=f"/work/inventory/{rec.pk}", id=rec.pk)
