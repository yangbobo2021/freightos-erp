# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile two unequal transfers in both directions with the forwarding profile alone."""

from .test_billing import BillCase


class BaseBills(BillCase):
    def issue(self, side, amounts, unit, extra):
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.extensions, [])
        self.finance = self.member("finance")
        self.use(self.finance, self.workspace)
        self.side, self.unit = side, unit
        self.extra = self.charge(
            1, direction=side, item="Separate order", amount=extra, currency=unit
        )
        selected = [
            self.charge(i, direction=side, item="Handling", amount=value, currency=unit)
            for i, value in enumerate(amounts)
        ]
        self.fees = [fee["charge"] for fee in selected]
        self.numbers = {}
        for key, job, amount in zip(self.fees, self.jobs, amounts, strict=True):
            entry = self.call("get", f"charges/{key}")
            self.assertEqual(
                (
                    entry["id"],
                    entry["amount"],
                    entry["shipment"],
                    entry["shipment_number"],
                    entry["currency"],
                    entry["direction"],
                ),
                (key, amount, job["id"], job["number"], unit, side),
            )
            self.numbers[key] = entry["number"]
        self.assertEqual(len(set(self.numbers.values())), 2)
        self.assertTrue(all(self.numbers.values()))
        submitted = self.create(
            "bills",
            self.draft(
                *reversed(selected),
                submit=True,
                reference="EXT-" + side,
                evidence="Statement checked with dispatch",
            ),
        )
        self.assertEqual(
            (submitted["state"], submitted["preparer"]), ("review", self.finance.username)
        )
        self.use(self.peer, self.workspace)
        self.act(submitted, "approve")
        self.use(self.finance, self.workspace)
        self.bill_id = submitted["id"]
        self.url = f"bills/{submitted['id']}"
        return self.call("get", self.url)

    def sources(self, bill):
        self.assertEqual(
            (bill["items"], bill["jobs"], bill["reviewer"]), (2, 2, self.peer.username)
        )
        self.assertEqual(
            (bill["direction"], bill["currency"], bill["id"]), (self.side, self.unit, self.bill_id)
        )
        self.assertNotIn(self.extra["charge"], [row["charge"] for row in bill["lines"]])
        lookup = {}
        for row in bill["lines"]:
            fee = self.call("get", f"charges/{row['charge']}")
            key = row["charge"]
            self.assertEqual(
                (row["number"], fee["number"], fee["id"]),
                (self.numbers[key], self.numbers[key], key),
            )
            self.assertEqual(fee["origin"]["link"], "/" + self.url)
            self.assertEqual(
                (fee["number"], fee["direction"], fee["currency"], fee["amount"]),
                (row["number"], bill["direction"], bill["currency"], row["amount"]),
            )
            self.assertEqual(row["shipment"]["id"], fee["shipment"])
            self.assertEqual(
                row["shipment"]["number"],
                next(job["number"] for job in self.jobs if job["id"] == fee["shipment"]),
            )
            self.assertEqual(fee["shipment_number"], row["shipment"]["number"])
            self.assertEqual((fee["paid"], fee["outstanding"]), (row["paid"], row["balance"]))
            self.assertCountEqual(self.parts(fee), self.parts(row))
            lookup[fee["id"]] = (fee["shipment"], row["amount"])
        return [lookup[key] for key in self.fees]

    def allocate(self, prior, reference, total, pair):
        versions = {line["charge"]: line["version"] for line in prior["lines"]}
        items = [
            dict(charge=k, version=versions[k], amount=v)
            for k, v in zip(self.fees, pair, strict=True)
        ]
        saved = self.create(
            "remittances",
            dict(reference=reference, paid_on=str(self.today), amount=total, items=items),
        )
        bank = self.call("get", f"remittances/{saved['id']}")
        self.assertEqual(
            (bank["currency"], bank["direction"], bank["amount"], bank["reference"]),
            (self.unit, self.side, total, reference),
        )
        self.assertCountEqual(
            [(p["charge"], p["amount"]) for p in bank["allocations"]],
            list(zip(self.fees, pair, strict=True)),
        )
        return self.call("get", self.url), bank["id"]

    @staticmethod
    def parts(row):
        return sorted(
            (item["reference"], item["remittance"], item["amount"]) for item in row["payments"]
        )

    def allocations(self, bill):
        self.workspace.refresh_from_db()
        self.assertFalse(self.workspace.extensions)
        result = {}
        for row in bill["lines"]:
            result[row["charge"]] = (row["paid"], row["balance"], self.parts(row))
        self.assertEqual(len(bill["lines"]), 2)
        return [result[key] for key in self.fees]

    def test_receivable_allocations_reconcile_each_order_and_receipt(self):
        opened = self.issue("AR", ("129.40", "271.85"), "USD", "3.81")
        self.assertEqual(
            (
                opened["direction"],
                opened["currency"],
                opened["state"],
                opened["amount"],
                opened["balance"],
            ),
            ("AR", "USD", "issued", "401.25", "401.25"),
        )
        expected = [(self.jobs[0]["id"], "129.40"), (self.jobs[1]["id"], "271.85")]
        self.assertEqual(self.sources(opened), expected)
        self.assertEqual(self.allocations(opened), [("0.00", "129.40", []), ("0.00", "271.85", [])])
        part, one = self.allocate(opened, "IN-1", "151.25", ("49.40", "101.85"))
        self.assertEqual(self.sources(part), expected)
        self.assertEqual((part["balance"], part["paid"]), ("250.00", "151.25"))
        self.assertEqual(
            self.allocations(part),
            [
                ("49.40", "80.00", [("IN-1", one, "49.40")]),
                ("101.85", "170.00", [("IN-1", one, "101.85")]),
            ],
        )
        paid, two = self.allocate(part, "IN-2", "250.00", ("80.00", "170.00"))
        self.assertNotEqual(one, two)
        self.assertEqual((paid["balance"], paid["paid"]), ("0.00", "401.25"))
        self.assertEqual(self.sources(paid), expected)
        self.assertEqual(
            self.allocations(paid),
            [
                ("129.40", "0.00", [("IN-1", one, "49.40"), ("IN-2", two, "80.00")]),
                ("271.85", "0.00", [("IN-1", one, "101.85"), ("IN-2", two, "170.00")]),
            ],
        )

    def test_payable_allocations_reconcile_each_order_and_payment(self):
        opened = self.issue("AP", ("52.15", "139.20"), "USD", "3.81")
        self.assertEqual(
            (
                opened["direction"],
                opened["currency"],
                opened["state"],
                opened["amount"],
                opened["balance"],
            ),
            ("AP", "USD", "issued", "191.35", "191.35"),
        )
        expected = [(self.jobs[0]["id"], "52.15"), (self.jobs[1]["id"], "139.20")]
        self.assertEqual(self.sources(opened), expected)
        self.assertEqual(self.allocations(opened), [("0.00", "52.15", []), ("0.00", "139.20", [])])
        part, one = self.allocate(opened, "OUT-1", "91.35", ("12.15", "79.20"))
        self.assertEqual(self.sources(part), expected)
        self.assertEqual((part["balance"], part["paid"]), ("100.00", "91.35"))
        self.assertEqual(
            self.allocations(part),
            [
                ("12.15", "40.00", [("OUT-1", one, "12.15")]),
                ("79.20", "60.00", [("OUT-1", one, "79.20")]),
            ],
        )
        paid, two = self.allocate(part, "OUT-2", "100.00", ("40.00", "60.00"))
        self.assertNotEqual(one, two)
        self.assertEqual((paid["balance"], paid["paid"]), ("0.00", "191.35"))
        self.assertEqual(self.sources(paid), expected)
        self.assertEqual(
            self.allocations(paid),
            [
                ("52.15", "0.00", [("OUT-1", one, "12.15"), ("OUT-2", two, "40.00")]),
                ("139.20", "0.00", [("OUT-1", one, "79.20"), ("OUT-2", two, "60.00")]),
            ],
        )

    def test_yen_preserves_each_original_amount_and_both_allocations(self):
        opened = self.issue("AR", ("7431", "10649"), "JPY", "19")
        self.assertEqual(
            (
                opened["direction"],
                opened["currency"],
                opened["state"],
                opened["amount"],
                opened["balance"],
            ),
            ("AR", "JPY", "issued", "18080", "18080"),
        )
        expected = [(self.jobs[0]["id"], "7431"), (self.jobs[1]["id"], "10649")]
        self.assertEqual(self.sources(opened), expected)
        self.assertEqual(self.allocations(opened), [("0", "7431", []), ("0", "10649", [])])
        part, one = self.allocate(opened, "JPY-1", "4080", ("1431", "2649"))
        self.assertEqual(self.sources(part), expected)
        self.assertEqual((part["balance"], part["paid"]), ("14000", "4080"))
        self.assertEqual(
            self.allocations(part),
            [
                ("1431", "6000", [("JPY-1", one, "1431")]),
                ("2649", "8000", [("JPY-1", one, "2649")]),
            ],
        )
        paid, two = self.allocate(part, "JPY-2", "14000", ("6000", "8000"))
        self.assertNotEqual(one, two)
        self.assertEqual((paid["balance"], paid["paid"]), ("0", "18080"))
        self.assertEqual(self.sources(paid), expected)
        self.assertEqual(
            self.allocations(paid),
            [
                ("7431", "0", [("JPY-1", one, "1431"), ("JPY-2", two, "6000")]),
                ("10649", "0", [("JPY-1", one, "2649"), ("JPY-2", two, "8000")]),
            ],
        )

    def test_dinar_preserves_each_original_amount_and_both_allocations(self):
        opened = self.issue("AP", ("30.571", "51.206"), "KWD", "0.181")
        self.assertEqual(
            (
                opened["direction"],
                opened["currency"],
                opened["state"],
                opened["amount"],
                opened["balance"],
            ),
            ("AP", "KWD", "issued", "81.777", "81.777"),
        )
        expected = [(self.jobs[0]["id"], "30.571"), (self.jobs[1]["id"], "51.206")]
        self.assertEqual(self.sources(opened), expected)
        self.assertEqual(
            self.allocations(opened), [("0.000", "30.571", []), ("0.000", "51.206", [])]
        )
        part, one = self.allocate(opened, "KWD-1", "39.395", ("11.384", "28.011"))
        self.assertEqual(self.sources(part), expected)
        self.assertEqual((part["balance"], part["paid"]), ("42.382", "39.395"))
        self.assertEqual(
            self.allocations(part),
            [
                ("11.384", "19.187", [("KWD-1", one, "11.384")]),
                ("28.011", "23.195", [("KWD-1", one, "28.011")]),
            ],
        )
        paid, two = self.allocate(part, "KWD-2", "42.382", ("19.187", "23.195"))
        self.assertNotEqual(one, two)
        self.assertEqual((paid["balance"], paid["paid"]), ("0.000", "81.777"))
        self.assertEqual(self.sources(paid), expected)
        self.assertEqual(
            self.allocations(paid),
            [
                ("30.571", "0.000", [("KWD-1", one, "11.384"), ("KWD-2", two, "19.187")]),
                ("51.206", "0.000", [("KWD-1", one, "28.011"), ("KWD-2", two, "23.195")]),
            ],
        )
