# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile mixed commercial goods with the freight file, without treating value as income."""

from decimal import Decimal

from ops.models import CargoLine, Charge

from .test_billing import BillCase


class GoodsProfiles(BillCase):
    def file(self, mode, direction, origin, destination, equipment, **facts):
        lane = dict(mode=mode, direction=direction, origin=origin, destination=destination)
        self.master = self.create(
            "consols",
            dict(
                lane,
                carrier="Willow",
                vessel="Cargo",
                voyage="CW6",
                mbl="M-" + mode,
                etd=str(self.today),
                eta=str(self.today),
            ),
        )
        self.jobs[0] = self.create(
            "shipments",
            dict(
                lane,
                customer=self.customer["id"],
                consol=self.master["id"],
                booking="Opened",
                direct=True,
                equipment=equipment,
                **facts,
            ),
        )
        self.job = self.jobs[0]["id"]
        self.path = f"shipments/{self.job}"
        return self.jobs[0]

    def details(self):
        return self.call("get", self.path)

    def advance(self, stage, code=200):
        return self.call(
            "post",
            self.path + "/advance",
            dict(stage=stage, evidence="Receipt " + stage, occurred_on=str(self.today)),
            code,
            self.details()["version"],
        )

    def test_mixed_origins_temperatures_and_declared_values_are_not_freight_revenue(self):
        self.file(
            "air",
            "import",
            "JPNRT",
            "CNPVG",
            "PALLET",
            category="cold",
            quantity=2,
            goods="Assorted fruit",
            packages=6,
            weight="91.253",
            volume="1.510",
        )
        self.advance("booked")
        rows = [
            dict(
                goods="Pears",
                country="JP",
                category="cold",
                package_type="CTN",
                packages=2,
                net="24",
                weight="25.125",
                length_cm="100",
                width_cm="50",
                height_cm="40",
                currency="JPY",
                value="51300",
                temp_min="2",
                temp_max="6",
                planned_unit=1,
                lot="JP001",
                clearance_ref="A-11",
            ),
            dict(
                goods="Plums",
                country="CL",
                category="cold",
                package_type="CASE",
                packages=3,
                net="40.7",
                weight="42.125",
                volume="0.810",
                currency="USD",
                value="317.13",
                temp_min="3.5",
                temp_max="8.25",
                planned_unit=1,
                lot="CL009",
                clearance_ref="A-12",
            ),
            dict(
                goods="Dates",
                country="KW",
                category="food",
                package_type="BOX",
                packages=1,
                net="21",
                weight="24.003",
                volume="0.300",
                currency="KWD",
                value="19.005",
                planned_unit=2,
                lot="KW002",
            ),
        ]
        for bad in [
            dict(temp_max="1"),
            dict(temp_min=None),
            dict(currency="JPY", value="11.001"),
            dict(clearance_ref=""),
            dict(planned_unit=3),
            dict(country="ZZ"),
            dict(net="26"),
        ]:
            self.call("post", "cargo", {**rows[0], "shipment": self.job, **bad}, 400)
        self.assertFalse(CargoLine.objects.exists())
        for i, row in enumerate(rows):
            self.advance("departed", 400)
            self.create("cargo", dict(row, shipment=self.job, marks=f"P-{i + 1}", serial=f"000{i}"))
        retired = self.create("cargo", dict(rows[2], shipment=self.job, lot="KW004"))
        self.advance("departed", 400)
        self.call(
            "post",
            f"cargo/{retired['id']}/void",
            {"reason": "Counted twice"},
            version=retired["version"],
        )
        now = self.details()
        self.assertEqual(
            now["cargo_summary"], dict(lines=3, packages=6, weight="91.253", volume="1.510")
        )
        items = {c["lot"]: c for c in now["cargo_lines"]}
        self.assertEqual(set(items), {"JP001", "CL009", "KW002", "KW004"})
        self.assertEqual(items["KW004"]["void_reason"], "Counted twice")
        for i, row in enumerate(rows):
            saved = items[row["lot"]]
            self.assertEqual(
                (saved["marks"], saved["serial"], saved["void_reason"]),
                (f"P-{i + 1}", f"000{i}", ""),
            )
            self.assertEqual(saved["volume"], ["0.400", "0.810", "0.300"][i])
            for key, value in row.items():
                if key in (
                    "net",
                    "weight",
                    "length_cm",
                    "width_cm",
                    "height_cm",
                    "volume",
                    "temp_min",
                    "temp_max",
                    "value",
                ):
                    self.assertEqual(Decimal(saved[key]), Decimal(value))
                else:
                    self.assertEqual(saved[key], value)
        self.assertEqual(now["totals"], {})
        self.assertFalse(Charge.objects.exists())
        self.advance("departed")
        for lot in ("JP001", "CL009", "KW002"):
            c = items[lot]
            self.call("patch", f"cargo/{c['id']}", dict(goods="Replacement"), 400, c["version"])
        fee = self.charge(0, item="Air freight", amount="183.42", currency="USD")
        draft = self.create("bills", self.draft(fee, submit=True))
        self.use(self.peer, self.workspace)
        approved = self.act(draft, "approve")
        self.assertEqual(
            (approved["currency"], approved["amount"], approved["balance"], approved["jobs"]),
            ("USD", "183.42", "183.42", 1),
        )
        issue = self.call("get", f"bills/{approved['id']}")
        self.assertEqual(len(issue["lines"]), 1)
        line = issue["lines"][0]
        self.assertEqual(
            (
                line["charge"],
                line["shipment"]["id"],
                line["shipment"]["master"],
                line["item"],
                line["amount"],
                line["balance"],
            ),
            (fee["charge"], self.job, "M-AIR", "Air freight", "183.42", "183.42"),
        )
        reported = self.details()["totals"]
        aged = self.call("get", "aging")["totals"]
        self.assertEqual({k: x["ar"] for k, x in reported.items()}, {"USD": "183.42"})
        self.assertEqual({k: x["balance"] for k, x in aged.items()}, {"USD": "183.42"})
        self.assertEqual(Charge.objects.get().shipment_id, self.job)

    def test_project_cargo_keeps_decimal_dimensions_and_supplementary_review_after_corrections(
        self,
    ):
        self.file(
            "ocean",
            "export",
            "CNSHA",
            "NLRTM",
            "BREAK",
            category="project",
            quantity=1,
            goods="Fabrication",
            packages=3,
            weight="8720.006",
            volume="147.456",
        )
        self.advance("booked")
        girder = dict(
            shipment=self.job,
            goods="Large frame",
            category="project",
            country="CN",
            package_type="FRAME",
            packages=1,
            length_cm="1600",
            width_cm="360",
            height_cm="250",
            weight="8610.002",
            net="8400",
            serial="L-1",
        )
        self.call("post", "cargo", girder, 400)
        extra = self.create(
            "cargo",
            dict(
                shipment=self.job,
                goods="Mounts",
                category="general",
                country="DE",
                package_type="PALLET",
                packages=2,
                length_cm="120",
                width_cm="120",
                height_cm="120",
                weight="110.004",
                marks="P1-P2",
            ),
        )
        self.advance("loaded", 400)
        member = self.create("cargo", dict(girder, clearance_ref="Plan 1", width_cm="355"))

        def dimensions(row):
            return tuple(Decimal(row[name]) for name in ("length_cm", "width_cm", "height_cm"))

        def verify_saved(width, ref):
            detail = self.details()
            lines = {row["id"]: row for row in detail["cargo_lines"]}
            volume = "145.456" if width == 355 else "147.456"
            self.assertEqual(
                detail["cargo_summary"], dict(lines=2, packages=3, weight="8720.006", volume=volume)
            )
            self.assertEqual(dimensions(lines[member["id"]]), (1600, width, 250))
            self.assertEqual(lines[member["id"]]["clearance_ref"], ref)
            self.assertEqual(dimensions(lines[extra["id"]]), (120, 120, 120))

        self.assertEqual(dimensions(member), (1600, 355, 250))
        self.assertEqual(dimensions(extra), (120, 120, 120))
        verify_saved(355, "Plan 1")
        self.assertEqual((member["volume"], extra["volume"]), ("142.000", "3.456"))
        self.advance("loaded", 400)
        path = f"cargo/{member['id']}"
        self.call("patch", path, dict(width_cm=360, clearance_ref=""), 400, 1)
        verify_saved(355, "Plan 1")
        revised = self.call("patch", path, dict(width_cm=360, clearance_ref="Plan 2"), version=1)
        self.assertEqual(dimensions(revised), (1600, 360, 250))
        self.assertEqual(
            (revised["volume"], revised["clearance_ref"], revised["version"]),
            ("144.000", "Plan 2", 2),
        )
        self.call("patch", path, dict(width_cm=355, clearance_ref="Plan 1"), 409, 1)
        verify_saved(360, "Plan 2")
        loaded = self.advance("loaded")
        self.assertEqual(loaded["stage"], "loaded")
        self.call("post", path + "/void", dict(reason="Late substitution"), 400, 2)
        verify_saved(360, "Plan 2")
        self.assertEqual(
            list(
                CargoLine.objects.order_by("pk").values_list(
                    "country", "category", "goods", "clearance_ref", "void_reason"
                )
            ),
            [("DE", "general", "Mounts", "", ""), ("CN", "project", "Large frame", "Plan 2", "")],
        )

    def test_available_geographies_and_currency_scales_roundtrip_independently(self):
        catalog = self.call("get", "geography")
        places = catalog["countries"]
        money = catalog["currencies"]
        self.assertTrue(set("CN IN CA JP NL CL KW BR AU ZA US DE".split()) <= places.keys())
        self.assertTrue(set("USD EUR JPY CAD CNY INR CLP KWD AUD ZAR".split()) <= money.keys())
        for key, places_expected in {"JPY": 0, "USD": 2, "CNY": 2, "KWD": 3}.items():
            self.assertEqual(money[key]["precision"], places_expected)
        self.assertTrue(all(x["en"] and x["zh"] for x in [*places.values(), *money.values()]))
        depots = [
            dict(
                country="BR",
                code="BRQZQ",
                en="Bonded desk",
                zh="南库",
                kind="depot",
                lat="-23.55",
                lon="-46.63",
                time_zone="America/Sao_Paulo",
            ),
            dict(
                country="BR",
                code="BRQZW",
                en="Delivery lobby",
                zh="西库",
                kind="depot",
                lat="-22.91",
                lon="-43.18",
                time_zone="America/Sao_Paulo",
            ),
        ]
        for row in depots:
            self.create("locations", row)
        locations = self.call("get", "ports")
        for row in depots:
            self.assertEqual(
                locations[row["code"]],
                {
                    k: (float(v) if k in ["lat", "lon"] else v)
                    for k, v in row.items()
                    if k != "code"
                },
            )
        job = self.file(
            "road",
            "domestic",
            "BRQZQ",
            "BRQZW",
            "LTL",
            quantity=1,
            goods="Samples",
            packages=len(places),
            weight=str(len(places)),
            volume="0",
        )
        self.assertEqual((job["origin"], job["destination"]), ("BRQZQ", "BRQZW"))
        for field, value in (
            ("destination", "ARBUE"),
            ("destination", "ZZNRT"),
            ("equipment", "ULD"),
        ):
            refused = self.call("patch", self.path, {field: value}, 400, job["version"])
            self.assertIn(field, refused)
        self.advance("booked")
        wanted = {}
        codes = sorted(money)
        for i, country in enumerate(sorted(places)):
            currency = codes[i % len(codes)]
            amount = Decimal(i + 1).scaleb(-money[currency]["precision"])
            row = self.create(
                "cargo",
                dict(
                    country=country.lower(),
                    currency=currency,
                    value=str(amount),
                    goods="Sample",
                    lot=f"LOT-{i}",
                    weight="1",
                    volume="0",
                    packages=1,
                    package_type="CTN",
                    shipment=self.job,
                ),
            )
            self.assertEqual(
                (row["country"], row["currency"], Decimal(row["value"])),
                (country, currency, amount),
            )
            wanted[f"LOT-{i}"] = (country, currency, amount)
        self.assertEqual({row[1] for row in wanted.values()}, money.keys())
        self.advance("loaded")
        saved = self.details()
        self.assertEqual(
            saved["cargo_summary"],
            dict(
                lines=len(places), packages=len(places), weight=f"{len(places)}.000", volume="0.000"
            ),
        )
        self.assertEqual(
            {
                r["lot"]: (r["country"], r["currency"], Decimal(r["value"]))
                for r in saved["cargo_lines"]
            },
            wanted,
        )
        self.assertEqual(saved["stage"], "loaded")
        self.use(self.owner, self.remote)
        elsewhere = self.call("get", "ports")
        for row in depots:
            self.assertNotIn(row["code"], elsewhere)
        self.call("get", self.path, status=404)

    def test_nineteen_classifications_keep_their_own_review_and_reference_codes(self):
        special = {"cold", "medical", "hazardous", "valuable", "project", "live", "special"}
        kinds = sorted(
            special
            | set(
                "general fresh fragile liquid bulk vehicle food electronics fashion bonded mail household".split()
            )
        )
        expected = {}
        self.assertEqual(len(kinds), 19)
        for index, kind in enumerate(kinds):
            row = self.create(
                "shipments",
                dict(
                    customer=self.customer["id"],
                    mode="air" if index % 2 else "ocean",
                    origin="JPNRT" if index % 2 else "CNSHA",
                    destination="CNPVG" if index % 2 else "USLAX",
                    direction="import" if index % 2 else "export",
                    equipment="LOOSE" if index % 2 else "LCL",
                    category=kind,
                    goods=f"Lot {index}",
                    quantity=1,
                    packages=1,
                    weight="2",
                    volume="0.1",
                ),
            )
            data = dict(
                shipment=row["id"],
                goods=row["goods"],
                packages=1,
                weight=2,
                volume="0.1",
                category=kind,
                country="JP" if index % 2 else "CN",
                package_type="CTN",
                sku=f"SKU-{index:02d}",
            )
            if kind == "cold":
                data.update(temp_min="0", temp_max="5")
            if kind in special:
                rejection = self.call("post", "cargo", data, 400)
                self.assertIn("clearance_ref", rejection)
                data["clearance_ref"] = f"Internal reference {index}"
            line = self.create("cargo", data)
            expected[row["id"]] = (kind, data["sku"], data.get("clearance_ref", ""))
            self.assertEqual(
                (line["category"], line["sku"], line["clearance_ref"]), expected[row["id"]]
            )
        self.assertEqual(
            {r.shipment_id: (r.category, r.sku, r.clearance_ref) for r in CargoLine.objects.all()},
            expected,
        )
        report = self.call(
            "get",
            "performance",
            dict(report="volume", group="category", metric="jobs", limit=100, group_limit=50),
        )
        self.assertEqual(report["current"]["count"], 21)
        self.assertEqual(
            {r["key"]: r["current"]["value"] for r in report["groups"]},
            {k: ("3" if k == "general" else "1") for k in kinds},
        )
