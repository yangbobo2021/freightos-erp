# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.models import CargoLine, Charge, Quote
from ops.money import distribute, formatted
from ops.pricing import breakdown

from .base import BusinessCase


class MoneyTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", dict(name="International"))
        self.day = timezone.localdate()
        self.route = dict(
            customer=self.customer["id"],
            origin="CNPVG",
            destination="JPNRT",
            equipment="LOOSE",
            quantity=1,
            mode="air",
        )

    def test_goods_value_respects_precision_without_altering_earlier_values(self):
        job = self.create("shipments", self.route)
        data = dict(
            shipment=job["id"],
            packages=1,
            package_type="CTN",
            country="JP",
            goods="Textiles",
            weight="10.22",
            volume="0.2",
        )
        for code, value in [("JPY", "40.1"), ("USD", "15.005"), ("USD", "-1")]:
            with self.subTest(code=code, value=value):
                response = self.call("post", "cargo", dict(data, currency=code, value=value), 400)
                self.assertIn("value", response)
        self.assertFalse(CargoLine.objects.exists())

        saved = {}

        def retained(original, response, currency, value, name):
            expected = (currency, value, name)
            self.assertEqual(response["id"], original)
            self.assertEqual((response["currency"], response["value"], response["goods"]), expected)
            saved[original] = expected
            self.assertCountEqual(
                CargoLine.objects.values_list("pk", "shipment_id", "currency", "value", "goods"),
                [
                    (pk, job["id"], code, None if amount is None else Decimal(amount), goods)
                    for pk, (code, amount, goods) in saved.items()
                ],
            )
            proof = self.call("get", f"shipments/{job['id']}")["cargo_lines"]
            self.assertCountEqual(
                [
                    (entry["id"], entry["currency"], entry["value"], entry["goods"])
                    for entry in proof
                ],
                [(pk, *values) for pk, values in saved.items()],
            )

        for code, amount, name in [
            ("KWD", "18.057", "Silk"),
            ("JPY", "0.000", "Cotton"),
            ("", None, "Linen"),
        ]:
            row = self.create("cargo", dict(data, currency=code, value=amount))
            self.assertNotIn(row["id"], saved)
            retained(row["id"], row, code, amount, "Textiles")
            updated = self.call(
                "patch", f"cargo/{row['id']}", dict(goods=name), version=row["version"]
            )
            retained(row["id"], updated, code, amount, name)
        current = self.create("cargo", dict(data, currency="KWD", value="15.005"))
        original = current["id"]
        self.assertNotIn(original, saved)
        url = f"cargo/{original}"
        self.call("patch", url, {"currency": "USD"}, 400, 1)
        retained(original, current, "KWD", "15.005", "Textiles")
        legacy = CargoLine.objects.get(pk=current["id"])
        legacy.currency = "JPY"
        legacy.save(update_fields=["currency"])
        retained(original, dict(current, currency="JPY"), "JPY", "15.005", "Textiles")
        edited = self.call("patch", url, dict(goods="Fabric"), 200, 1)
        retained(original, edited, "JPY", "15.005", "Fabric")
        again = self.call("patch", url, dict(goods="Weave", currency="JPY", value="15.005"), 200, 2)
        retained(original, again, "JPY", "15.005", "Weave")
        self.call("patch", url, dict(value="15.006"), 400, 3)
        self.call("patch", url, dict(currency=""), 400, 3)
        retained(original, again, "JPY", "15.005", "Weave")
        zero = self.call("patch", url, dict(value=0), 200, 3)
        retained(original, zero, "JPY", "0.000", "Weave")
        revised = self.call("patch", url, dict(currency="USD", value="19.09"), 200, 4)
        retained(original, revised, "USD", "19.090", "Weave")
        cleared = self.call("patch", url, dict(currency="", value=None), 200, 5)
        retained(original, cleared, "", None, "Weave")

    def test_currency_scale_quote_surcharges_weight_breaks_and_history(self):
        data = dict(
            self.route,
            carrier="Line",
            valid_until=str(self.day + timedelta(days=30)),
            basis="kg",
            weight=3,
            increment="0.5",
            buy="1.345",
            sell="2.500",
            currency="JPY",
            breaks=[dict(threshold=2, buy="1.345", sell="2.5")],
            surcharges=[
                dict(
                    item="Handling",
                    currency="KWD",
                    party="Local",
                    basis="job",
                    buy="1.555",
                    sell="2.001",
                ),
                dict(item="Extra", currency="USD", basis="freight", buy=0, sell="1.115"),
            ],
        )
        q = self.create("quotes", data)
        self.assertEqual(q["precisions"], dict(JPY=0, KWD=3, USD=2))
        self.assertEqual(q["totals"]["JPY"], dict(buy="4", sell="8", margin="4"))
        self.assertEqual(q["totals"]["KWD"], dict(buy="1.555", sell="2.001", margin="0.446"))
        self.assertEqual(q["totals"]["USD"]["sell"], "3.35")
        old = Quote.objects.get(pk=q["id"])
        old.precisions = {"*": 2}
        self.assertEqual(breakdown(old)[0]["sell"], "7.50")
        url = f"quotes/{q['id']}"
        self.call("post", url + "/review", dict(decision="approved"), version=1)
        j = self.create(url + "/accept", dict(evidence="Customer signed"), version=2)
        self.assertEqual(self.call("get", f"shipments/{j['id']}")["totals"]["KWD"]["ar"], "2.001")
        self.assertEqual(Charge.objects.get(currency="JPY", direction="AR").amount, 8)

    def test_three_place_billing_partial_payment_aging_and_reversal(self):
        job = self.create("shipments", self.route)
        d = dict(
            shipment=job["id"],
            currency="KWD",
            item="Storage",
            direction="AR",
            party="Store",
            amount="2.001",
        )
        self.call("post", "charges", dict(d, currency="USD"), 400)
        self.call("post", "charges", dict(d, currency="JPY", amount="1.1"), 400)
        ch = self.create("charges", d)
        path = f"charges/{ch['id']}"
        self.call("post", path + "/invoice", dict(invoice="K-1", due_on=str(self.day)), version=1)
        applied = self.call(
            "post",
            path + "/pay",
            dict(paid_on=str(self.day), reference="Paid", amount="0.001"),
            version=2,
        )
        self.assertEqual(applied["paid"], "0.001")
        self.assertEqual(applied["outstanding"], "2.000")
        statement = self.call("get", "aging", dict(party="Store", currency="KWD", direction="AR"))
        self.assertEqual(statement["totals"]["KWD"]["balance"], "2.000")
        self.assertEqual(statement["lines"][0]["paid"], "0.001")
        settlement = self.create(
            "remittances",
            dict(
                paid_on=str(self.day),
                reference="Receipt",
                amount="2",
                items=[dict(charge=ch["id"], amount="2", version=3)],
            ),
        )
        self.assertEqual(settlement["amount"], "2.000")
        self.assertEqual(settlement["effective"], "2.000")
        self.assertEqual(self.call("get", path)["state"], "paid")
        self.call(
            "post",
            path + "/reverse",
            dict(payment=applied["payments"][0]["id"], reason="Returned"),
            version=4,
        )
        self.assertEqual(self.call("get", path)["outstanding"], "0.001")

    def test_sum_of_original_currency_lines_keeps_last_thousandth(self):
        job = self.create("shipments", self.route)
        amount = Decimal("99000000000.001")
        Charge.objects.bulk_create(
            [
                Charge(
                    workspace=self.workspace,
                    number=f"AR-{i}",
                    direction="AR",
                    shipment_id=job["id"],
                    party="International",
                    item="Origin",
                    currency="KWD",
                    amount=amount,
                    state="invoiced",
                    invoice=f"INV-{i}",
                    due_on=self.day,
                )
                for i in range(103)
            ]
        )
        expected = str(amount * 103)
        self.assertEqual(self.call("get", "overview")["totals"]["KWD"]["unpaid_ar"], expected)
        totals = self.call("get", "analytics")
        self.assertEqual(totals["customers"][0]["ar"], expected)
        self.assertEqual(totals["totals"]["KWD"]["ar"], expected)
        costs = self.call("get", "performance", dict(report="costs", currency="KWD"))
        self.assertEqual(costs["current"]["measures"]["unpaid_AR"]["value"], expected)

    def test_amount_text_does_not_round_finer_balances_or_change_sign(self):
        samples = (
            "100",
            "0.000",
            "-0.00",
            "-0.00100",
            "-1.02",
            "12.3456",
            "0.010000",
            "0.000001",
            "9E4",
            "-0.000000000001",
            "1234567890123456.789",
        )
        for code, precision in (("JPY", 0), ("USD", 2), ("KWD", 3)):
            for raw in samples:
                original = Decimal(raw)
                display = formatted(original, code)
                self.assertEqual(Decimal(display), original)
                self.assertEqual(original.is_signed(), display.startswith("-"))
                places = max(precision, -original.normalize().as_tuple().exponent)
                self.assertEqual(display, format(original, f".{places}f"))

    def test_rounding_remainders_positive_negative_and_zero_basis(self):
        self.assertEqual(distribute(100, [1, 1, 1], "JPY"), [34, 33, 33])
        self.assertEqual(distribute("-0.001", [0, 3, 2], "KWD"), [0, Decimal("-0.001"), 0])
        self.assertEqual(distribute("0.03", [1, 3, 2], "USD"), [Decimal("0.01")] * 3)
        for code in ("USD", "KWD", "JPY"):
            for value in ("0", "13", "-27", "100000000000.0"):
                self.assertEqual(
                    sum(distribute(value, [4, 3, 0, Decimal("1.2"), 6], code)), Decimal(value)
                )
        for value, weights in [("0.5", [2, 1]), (13, [-1, 2]), (24, [0, 0])]:
            with self.assertRaises(ValidationError):
                distribute(value, weights, "JPY")
        self.assertEqual(formatted("10.01", "JPY"), "10.01")
