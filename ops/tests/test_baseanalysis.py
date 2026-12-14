# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check the numbers a forwarder can act on without an operator suite or reporting add-on."""

import re
from datetime import timedelta

from django.utils import timezone

from ops.models import Shipment

from .base import BusinessCase


class BaseAnalysis(BusinessCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.workspace.extensions, [])
        self.assertEqual(self.remote.extensions, [])
        self.operator = self.member("ops")
        self.manager = self.member("manager")
        self.use(self.owner, self.remote)
        self.account = self.create("customers", dict(name="Compared trades"))
        foreign = self.job("OTHER", "801.000")
        self.foreign_fee = self.fee(foreign, "AR", "3687.56")
        self.use(self.owner, self.workspace)
        self.account = self.create("customers", dict(name="Compared trades"))
        self.a = self.job("A", "12.125", pieces=3)
        self.c = self.job("C", "40.010", air=False, pieces=12)

    def job(self, ref, weight, air=True, pieces=10):
        return self.create(
            "shipments",
            dict(
                customer=self.account["id"],
                reference=ref,
                origin="DEHAM" if air else "CNSHA",
                destination="CNPVG" if air else "NLRTM",
                mode="air" if air else "ocean",
                direction="import" if air else "export",
                equipment="LOOSE" if air else "20GP",
                quantity=1,
                packages=pieces,
                weight=weight,
            ),
        )

    def fee(self, job, side, amount, unit="USD"):
        return self.create(
            "charges",
            dict(
                shipment=job["id"],
                party="Compared trades",
                direction=side,
                item="Transport",
                currency=unit,
                amount=amount,
            ),
        )

    def volume(self, **kw):
        return self.call(
            "get", "performance", dict(report="volume", metric="kg", group="mode", **kw)
        )

    def group_values(self, r):
        return sorted((x["key"], x["count"], x["current"]["value"]) for x in r["groups"])

    def details(self, r, key="kg"):
        return sorted(
            (x["href"], x["number"], x["dimensions"]["mode"]["key"], x["values"][key])
            for x in r["results"]
        )

    def expected(self, job, mode, value):
        return (f"/shipments/{job['id']}", job["number"], mode, value)

    def test_volume_corrects_the_right_air_house_and_keeps_ocean_separate(self):
        b = self.job("B", None, pieces=5)
        older = self.job("PRIOR", "32.004", pieces=7)
        Shipment.objects.filter(pk=older["id"]).update(
            created_at=timezone.now() - timedelta(days=9)
        )
        today = timezone.localdate()
        dates = dict(from_on=str(today - timedelta(days=6)), through=str(today))
        void = self.job("VOID", "90.375")
        self.call(
            "post",
            f"shipments/{void['id']}/advance",
            dict(
                stage="cancelled",
                occurred_on=str(timezone.localdate()),
                evidence="Cancelled by shipper",
            ),
            version=void["version"],
        )
        self.use(self.operator, self.workspace)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.extensions, [])
        initial = self.volume(**dates)
        self.assertEqual(initial["report"]["key"], "volume")
        self.assertEqual(initial["current"]["count"], 3)
        self.assertEqual(initial["current"]["measures"]["kg"], dict(n=2, value="52.135"))
        self.assertEqual(initial["current"]["measures"]["missing_kg"]["value"], "1")
        self.assertEqual(initial["current"]["measures"]["pieces"], dict(n=3, value="20"))
        self.assertCountEqual(
            [
                (g["key"], g["count"], g["current"], g["previous_count"], g["previous"])
                for g in initial["groups"]
            ],
            [
                ("air", 2, dict(n=1, value="12.125"), 1, dict(n=1, value="32.004")),
                ("ocean", 1, dict(n=1, value="40.010"), 0, dict(n=0, value=None)),
            ],
        )
        self.assertEqual(initial["previous"]["count"], 1)
        self.assertEqual(initial["previous"]["measures"]["pieces"], dict(n=1, value="7"))
        self.assertEqual(initial["previous"]["measures"]["kg"], dict(n=1, value="32.004"))
        self.assertEqual(
            self.details(initial),
            sorted(
                [
                    self.expected(self.a, "air", "12.125"),
                    self.expected(b, "air", None),
                    self.expected(self.c, "ocean", "40.010"),
                ]
            ),
        )

        def counts(response, missing):
            self.assertCountEqual(
                [
                    (row["number"], row["values"]["pieces"], row["values"]["missing_kg"])
                    for row in response["results"]
                ],
                [
                    (self.a["number"], "3", "0"),
                    (b["number"], "5", missing),
                    (self.c["number"], "12", "0"),
                ],
            )

        counts(initial, "1")

        def amend(weight, version):
            patched = self.call(
                "patch", f"shipments/{b['id']}", {"weight": weight}, version=version
            )
            for key in ("id", "number", "reference", "packages"):
                self.assertEqual(patched[key], b[key])
            self.assertEqual(patched["weight"], weight)
            return patched["version"]

        version = amend("7.875", b["version"])
        report = self.volume(**dates)
        counts(report, "0")
        self.assertEqual(report["current"]["measures"]["pieces"], dict(n=3, value="20"))
        self.assertEqual(report["current"]["measures"]["missing_kg"]["value"], "0")
        a1 = self.expected(self.a, "air", "12.125")
        b1 = self.expected(b, "air", "7.875")
        c1 = self.expected(self.c, "ocean", "40.010")
        self.assertEqual(report["current"]["count"], 3)
        self.assertEqual(report["current"]["measures"]["kg"], dict(n=3, value="60.010"))
        self.assertEqual(self.group_values(report), [("air", 2, "20.000"), ("ocean", 1, "40.010")])
        self.assertEqual(self.details(report), sorted([a1, b1, c1]))
        for mode, rows, total in (("air", [a1, b1], "20.000"), ("ocean", [c1], "40.010")):
            detail = self.volume(segment=mode, **dates)
            self.assertEqual(
                detail["selected"]["measures"]["pieces"]["value"], "8" if mode == "air" else "12"
            )
            selected = detail["selected"]
            self.assertEqual(
                (selected["count"], selected["measures"]["kg"]["value"]), (len(rows), total)
            )
            self.assertEqual(self.details(detail), sorted(rows))
        amend("9.375", version)
        after = self.volume(**dates)
        counts(after, "0")
        self.assertEqual(after["current"]["count"], 3)
        self.assertEqual(after["current"]["measures"]["pieces"], dict(n=3, value="20"))
        self.assertEqual(after["current"]["measures"]["missing_kg"]["value"], "0")
        self.assertEqual(after["current"]["measures"]["kg"], dict(n=3, value="61.510"))
        self.assertEqual(self.group_values(after), [("air", 2, "21.500"), ("ocean", 1, "40.010")])
        self.assertEqual(self.details(after), sorted([a1, self.expected(b, "air", "9.375"), c1]))

    def test_profit_excludes_another_office_and_currency_and_respects_the_operations_role(self):
        ar_air = self.fee(self.a, "AR", "129.40")
        ap_air = self.fee(self.a, "AP", "52.15")
        ar_sea = self.fee(self.c, "AR", "271.85")
        ap_sea = self.fee(self.c, "AP", "139.20")
        yen = self.fee(self.a, "AP", "4629", "JPY")
        self.use(self.manager, self.workspace)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.extensions, [])
        args = dict(report="profit", metric="profit", currency="USD", group="mode")
        report = self.call("get", "performance", args)
        self.assertEqual(report["scope"]["currency"], "USD")

        def amounts_shown(values, expected):
            for prefix in ("", "estimated_", "billed_"):
                self.assertEqual(
                    [values[prefix + k] for k in ("revenue", "cost", "profit")],
                    ["0.00"] * 3 if prefix == "billed_" else expected,
                )

        for block in ("current", "selected"):
            self.assertEqual(report[block]["count"], 2)
            totals = report[block]["measures"]
            amounts_shown(
                {k: m["value"] for k, m in totals.items()}, ["401.25", "191.35", "209.90"]
            )
        self.assertEqual(self.group_values(report), [("air", 1, "77.25"), ("ocean", 1, "132.65")])
        self.assertEqual(
            self.details(report, "profit"),
            sorted(
                [self.expected(self.a, "air", "77.25"), self.expected(self.c, "ocean", "132.65")]
            ),
        )
        for job, revenue, cost, net, ar, ap in (
            (self.a, "129.40", "52.15", "77.25", ar_air, ap_air),
            (self.c, "271.85", "139.20", "132.65", ar_sea, ap_sea),
        ):
            (row,) = [r for r in report["results"] if r["number"] == job["number"]]
            amounts_shown(row["values"], [revenue, cost, net])
            self.assertCountEqual(
                [
                    (link, value)
                    for _, value, link in row["details"]
                    if link.startswith("/charges/")
                ],
                [
                    (f"/charges/{ar['id']}", f"{ar['number']} · Transport · AR · USD {revenue}"),
                    (f"/charges/{ap['id']}", f"{ap['number']} · Transport · AP · USD {cost}"),
                ],
            )
        self.assert_no_money(report, ["4629", "3687.56"], [yen, self.foreign_fee], private=False)
        self.use(self.operator, self.workspace)
        menu = self.call("get", "performance", dict(meta=1))
        self.assertNotIn("profit", [entry["key"] for entry in menu["reports"]])
        denied = self.call("get", "performance", args, status=400)
        visible = self.volume()
        self.assertEqual(
            self.details(visible),
            sorted(
                [self.expected(self.a, "air", "12.125"), self.expected(self.c, "ocean", "40.010")]
            ),
        )
        amounts = [
            "129.40",
            "52.15",
            "271.85",
            "139.20",
            "401.25",
            "191.35",
            "209.90",
            "77.25",
            "132.65",
            "3687.56",
            "4629",
        ]
        self.assertIsNone(visible["finance"])
        self.assert_no_money(
            [denied, visible], amounts, [ar_air, ap_air, ar_sea, ap_sea, self.foreign_fee, yen]
        )

    def assert_no_money(self, data, amounts, fees, private=True):
        forbidden = {fee["number"] for fee in fees} | {f"/charges/{fee['id']}" for fee in fees}

        def inspect(obj):
            if isinstance(obj, dict):
                if private:
                    self.assertFalse(
                        set(obj)
                        & {
                            "profit",
                            "cost",
                            "revenue",
                            "quoted_sell",
                            "margin_pct",
                            "ar_tax",
                            "ap_tax",
                        }
                    )
                for value in obj.values():
                    inspect(value)
            elif isinstance(obj, list):
                for value in obj:
                    inspect(value)
            else:
                tokens = re.split(r"[\s·,;()|]+", str(obj))
                self.assertFalse(set(tokens) & (forbidden | set(amounts)), tokens)

        inspect(data)
