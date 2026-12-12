# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from rest_framework.exceptions import ValidationError

from ops.exchange import service, sources
from ops.exchange.models import RateSheet
from ops.models import Role

from .customs import CustomsCase


class RatesTests(CustomsCase):
    def setUp(self):
        super().setUp()
        self.data = dict(
            series="HM-TEST",
            edition="R1",
            kind="customs",
            jurisdiction="GB",
            base="GBP",
            source="Test rates",
            start=self.date,
            end=self.expiry,
            evidence="Verified units",
            rows=[
                dict(currency="USD", rate="1.20"),
                dict(currency="KWD", rate="0.50"),
                dict(currency="JPY", rate="200.01"),
            ],
        )
        self.slug = "exchange-rates"

    def test_cross_rate_direction_precision_and_distribution(self):
        s = self.add(self.slug, self.data)
        self.act(s, "review", self.ok, 400)
        self.review(s)
        rate = RateSheet.objects.get()

        def convert(src, target, amount, day=None, purpose="customs", jurisdiction="GB"):
            return service.convert(
                rate, amount, src, target, day or self.today, purpose, jurisdiction
            )

        self.assertEqual(convert("USD", "GBP", "600.01"), Decimal("500.01"))
        self.assertEqual(convert("GBP", "KWD", "10.01"), Decimal("5.005"))
        self.assertEqual(convert("JPY", "USD", "20001"), 120)
        self.assertEqual(convert("GBP", "JPY", "50"), 10001)
        self.assertEqual(convert("JPY", "KWD", "20001"), Decimal("50"))
        self.assertEqual(convert("USD", "JPY", "-120"), -20001)
        for params in (
            {"purpose": "accounting"},
            {"day": self.today - timedelta(days=1)},
            {"jurisdiction": "US"},
        ):
            with self.assertRaises(ValidationError):
                convert("USD", "GBP", 1, **params)
        with self.assertRaises(ValidationError):
            convert("JPY", "EUR", "1")
        with self.assertRaises(ValidationError):
            convert("JPY", "GBP", "1.1")
        parts = service.split(rate, ["0.01"] * 4, "USD", "GBP", self.today, "customs", "GB")
        self.assertEqual(sum(parts), Decimal("0.03"))
        self.assertEqual(parts[-1], 0)
        self.assertIn(
            "120.00",
            str(
                self.act(
                    s, "convert", dict(at=self.date, source="JPY", target="USD", amount="20001")
                )
            ),
        )
        self.act(s, "retire", dict(evidence="Notification"))
        with self.assertRaises(ValidationError):
            service.convert(RateSheet.objects.get(), 1, "USD", "GBP", self.today, "customs", "GB")

    def test_overlapping_series_replacement_and_inversion(self):
        first = self.add(self.slug, self.data)
        self.review(first)
        old = service.source(RateSheet.objects.get())
        next_sheet = self.add(
            self.slug, dict(self.data, edition="R2", rows=[dict(currency="KWD", rate=2)])
        )
        self.assertEqual(self.extra(next_sheet)["alerts"], 1)
        self.assertIn("Possible inversion", str(self.view(next_sheet)))
        self.review(next_sheet, 400)
        self.use(self.supervisor, self.workspace)
        self.act(next_sheet, "review", dict(self.ok, outliers=True), 400)
        self.act(next_sheet, "review", dict(self.ok, outliers=True, replace=True))
        self.assertEqual(self.extra(first)["state"], "superseded")
        self.assertEqual(old["rates"]["KWD"], "0.5")
        self.use(self.owner, self.workspace)
        mixed = self.add(
            self.slug,
            dict(
                self.data, edition="X", start=self.expiry, end=str(self.today + timedelta(days=90))
            ),
        )
        self.use(self.supervisor, self.workspace)
        self.act(mixed, "review", dict(self.ok, replace=True, outliers=True), 400)

    def test_import_formats_territory_and_permissions(self):
        self.use(self.broker, self.workspace)
        self.add(self.slug, dict(self.data, kind="accounting"), 403)
        self.add(self.slug, dict(self.data, jurisdiction=""), 400)
        self.add(self.slug, dict(self.data, rows=[dict(currency="USD", rate="0")]), 400)
        raw = "Country/territory,Currency,Currency code,Currency units per £1,Start date,End date\nAlpha,Dollar,USD,1.27,01/01/2026,31/01/2026\nBeta,Dollar,USD,1.27,01/01/2026,31/01/2026\nGamma,Yen,JPY,179.20,01/01/2026,31/01/2026\n"
        for bad in (
            "",
            raw.replace("1.27", "1.2", 1),
            raw.replace("31/01", "29/01", 1),
            raw.replace("USD", "123"),
            raw.replace("USD", "GBP"),
        ):
            self.add(self.slug, dict(original=bad, edition="BAD", evidence="Source"), 400, "hmrc")
        f = self.add(
            self.slug, dict(original=raw, edition="Training", evidence="Source"), 201, "hmrc"
        )
        self.assertEqual(self.extra(f)["rates"], {"GBP": "1", "USD": "1.27", "JPY": "179.2"})
        account = dict(
            self.data,
            series="Books",
            kind="accounting",
            original="currency,rate\nUSD,1.123456789012\n",
        )
        account.pop("rows")
        self.use(self.owner, self.workspace)
        sheet = self.add(self.slug, account, 201, "csv")
        self.use(self.broker, self.workspace)
        self.call("get", sheet["link"][1:], status=404)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.assertEqual(self.extra(sheet)["rates"]["USD"], "1.123456789012")

    def test_ecb_readonly_authority_date_and_bound_preview(self):
        xml = '<Envelope xmlns="sample"><Cube><Cube time="2026-01-15"><Cube currency="USD" rate="1.2500"/></Cube></Cube></Envelope>'
        with self.assertRaises(ValidationError):
            sources.ecb(xml.replace("currency", "code"))
        with patch("ops.exchange.sources.fetch", return_value=sources.ecb(xml)):
            preview = self.add(self.slug, {}, 200, "daily")["preview"]["options"][0]
        self.assertFalse(RateSheet.objects.exists())
        self.assertIn("2026-01-15", str(preview))
        token = preview["values"]["snapshot"]
        d = dict(snapshot=token, evidence="Source checked")
        self.add(self.slug, dict(d, snapshot="bad"), 400, "store")
        self.use(self.broker, self.workspace)
        self.add(self.slug, d, 400, "store")
        self.use(self.owner, self.workspace)
        s = self.add(self.slug, d, 201, "store")
        self.review(s)
        rate = RateSheet.objects.get()
        self.assertEqual(rate.kind, "reference")
        self.assertEqual(rate.start, rate.end)
        with self.assertRaises(ValidationError):
            service.convert(rate, 1, "EUR", "USD", rate.start, "accounting")
