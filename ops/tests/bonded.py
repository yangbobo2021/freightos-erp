# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from .customs import CustomsCase


def site_data(code="WEST", limit="200", **kw):
    now = timezone.localdate()
    return dict(
        dict(
            code=code,
            reference=code + "-AUTH",
            kind="bond",
            country="GB",
            authority="Independent office",
            holder="Operator",
            address="Bay 12",
            valid_from=str(now - timedelta(days=3)),
            valid_until=str(now + timedelta(days=91)),
            currency="GBP",
            limit=limit,
            terms="Approved for specified cargo in fixture",
            evidence="Signed terms",
        ),
        **kw,
    )


def product_data(owner, **kw):
    return dict(
        dict(owner=owner, sku="REF", country="CN", name="Printed books", weight="1", volume="0.1"),
        **kw,
    )


def admission_data(site, cargo, product, **kw):
    return dict(
        dict(
            site=site,
            cargo=cargo,
            product=product,
            reference="A001",
            line=1,
            procedure="STO",
            status="SUSPEND",
            declared=10,
            quantity=10,
            duty="100.01",
            admitted=(timezone.now() - timedelta(minutes=5)).isoformat(),
            expiry=str(timezone.localdate() + timedelta(days=45)),
            evidence="Admission plus receiving record",
        ),
        **kw,
    )


def actual(**kw):
    return dict(dict(at=timezone.now().isoformat(), evidence="Signed receipt"), **kw)


class BondCase(CustomsCase):
    def setUp(self):
        super().setUp()
        self.site = self.add("bond-sites", site_data())
        self.review(self.site)
        self.prod = self.add("products", product_data(self.customer["id"]))
        self.j = self.job()
        self.line = self.cargo(self.j)
        self.adm = admission_data(self.site["id"], self.line["id"], self.prod["id"])

    def stocked(self, **kw):
        lot = self.add("bond-lots", dict(self.adm, **kw))
        self.review(lot)
        return lot

    def move(self, lot, ref="M1", quantity=3, kind="domestic", code=200, **kw):
        return self.act(
            lot,
            "move",
            dict(
                reference=ref,
                line=1,
                kind=kind,
                quantity=quantity,
                procedure="DSP",
                recipient="Receiver",
                evidence="Authority agreement",
                **kw,
            ),
            code,
        )
