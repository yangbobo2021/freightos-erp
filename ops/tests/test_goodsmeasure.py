# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The same declared measures mean the same thing at each intake channel."""

from .base import BusinessCase


class CheckMeasures(BusinessCase):
    def setUp(self):
        super().setUp()
        c = self.create("customers", dict(name="Acacia"))
        self.job = self.create(
            "shipments",
            dict(
                customer=c["id"], origin="CNSHA", destination="SGSIN", equipment="LCL", quantity=1
            ),
        )
        self.item = dict(
            shipment=self.job["id"],
            country="NL",
            goods="Sample",
            package_type="CTN",
            weight="3",
            packages=2,
            length_cm="50",
            width_cm="40",
            height_cm="30",
        )

    def test_explicit_volume_must_agree_with_dimensions_on_create_edit_and_recalculation(self):
        self.call("post", "cargo", dict(self.item, volume="0.013"), 400)
        line = self.create("cargo", dict(self.item, volume="0.120"))
        path = "cargo/" + str(line["id"])
        self.call("patch", path, dict(packages=3, volume="0.120"), 400, 1)
        self.call("patch", path, dict(volume="0.119"), 400, 1)
        self.assertEqual(self.call("get", path)["volume"], "0.120")
        resized = self.call("patch", path, dict(packages=3), version=1)
        self.assertEqual(resized["volume"], "0.180")
        again = self.call("patch", path, dict(width_cm="40.01", volume="0.18"), version=2)
        self.assertEqual(again["volume"], "0.180")
        total = self.call(
            "patch",
            path,
            dict(length_cm=None, width_cm=None, height_cm=None, volume="0.149"),
            version=3,
        )
        self.assertEqual(total["volume"], "0.149")
        self.assertIsNone(total["width_cm"])
        job = self.call("get", f"shipments/{self.job['id']}")
        self.assertEqual(
            job["cargo_summary"], dict(lines=1, packages=3, weight="3.000", volume="0.149")
        )

    def test_celsius_range_has_the_same_lower_bound_as_the_web_form(self):
        data = dict(
            self.item, category="cold", clearance_ref="Reviewed", temp_min="-273.16", temp_max="5"
        )
        self.call("post", "cargo", data, 400)
        line = self.create("cargo", dict(data, temp_min="-273.15"))
        path = "cargo/" + str(line["id"])
        self.call("patch", path, dict(temp_min="-500"), 400, 1)
        self.call("patch", path, dict(temp_max="-273.16"), 400, 1)
        self.assertEqual(self.call("get", path)["temp_min"], "-273.15")

    def test_directory_products_cannot_reintroduce_an_out_of_range_temperature(self):
        item = dict(
            sku="M-1",
            country="CA",
            category="cold",
            goods="Sample",
            package_type="CTN",
            temp_min="-273.16",
            temp_max="1.00",
        )
        self.call("post", "products", item, 400)
        entry = self.create("products", dict(item, temp_min="-6.25"))
        path = "products/" + str(entry["id"])
        self.call("patch", path, dict(temp_min="-300.00"), 400, 1)
        saved = self.call("get", path)
        self.assertEqual(
            (saved["temp_min"], saved["temp_max"], saved["version"]), ("-6.25", "1.00", 1)
        )
