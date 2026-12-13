# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.core.files.uploadedfile import SimpleUploadedFile

from .portal import PortalCase
from .test_clientbills import BillingClient


class ClientSummary(PortalCase):
    def test_selected_only_tasks_dates_and_file_handling(self):
        one = self.job(reference="Ready", notes="Hidden freight cost")
        two = self.job(reference="Not disclosed")
        self.confirmed(one, two)
        access = self.enter(permissions=["track", "documents"], scope="selected", jobs=[one["id"]])
        paper = self.add(
            "client-papers",
            dict(
                shipment=one["id"],
                access=access["id"],
                kind="packing",
                due=self.date(0),
                message="Please confirm list",
            ),
        )
        home = self.retrieve("home")
        self.assertNotIn("balances", home)
        self.assertNotIn("Not disclosed", str(home))
        self.assertNotIn("Hidden freight cost", str(home))
        self.assertEqual(home["progress"]["live"], 1)
        self.assertEqual(home["progress"]["shipments"], self.retrieve("jobs")["results"])
        todo = home["queue"][0]
        self.assertEqual(
            (todo["count"], todo["items"][0]["id"], todo["urgent"]), (1, paper["id"], True)
        )
        self.post(
            "papers/" + str(paper["id"]),
            dict(file=SimpleUploadedFile("list.txt", b"Crates: 500")),
            200,
            format="multipart",
            version=paper["version"],
        )
        self.assertFalse(self.retrieve("home")["queue"])

    def test_unified_scope_and_live_removal(self):
        a = self.enter(
            permissions=[
                "billing",
                "remit",
                "track",
                "documents",
                "packing",
                "quotes",
                "booking",
                "service",
                "extras",
            ]
        )
        self.assertEqual(self.retrieve("home")["reviewing"], 0)
        self.access = self.grant(
            a, "change", permissions=["quotes"], scope="account", until=self.expiry()
        )
        self.assertEqual(set(self.retrieve("home")), {"today", "queue"})
        self.retrieve("home", 409, access=a)


class Balances(BillingClient):
    def test_high_value_released_lines_keep_fraction_after_partial_receipt(self):
        lines = [self.charge(currency="KWD", amount="99000000000.001") for _ in range(11)]
        bill = self.approved(lines)
        self.deliver(bill)
        other = self.approved([self.charge(currency="KWD", amount="0.005")])
        self.assertNotEqual(bill["id"], other["id"])
        shown = self.retrieve("home")["balances"]
        self.assertEqual(shown, [dict(currency="KWD", balance="1089000000000.011")])
        self.create("remittances", self.bank(bill["lines"][:1], amount="0.002"))
        shown = self.retrieve("home")["balances"]
        self.assertEqual(shown, [dict(currency="KWD", balance="1089000000000.009")])

    def test_original_currency_payment_and_same_customer_contact_isolation(self):
        first = self.approved()
        path = self.deliver(first)
        self.deliver(self.approved([self.charge(currency="KWD", amount="123.456")]))
        self.approved([self.charge(amount="789.32")])
        self.create("remittances", self.bank(first["lines"]))
        home = self.retrieve("home")
        self.assertNotIn("progress", home)
        self.assertNotIn("reviewing", home)
        self.assertEqual(
            home["balances"],
            [dict(currency="KWD", balance="123.456"), dict(currency="USD", balance="135.78")],
        )
        self.assertEqual(home["queue"][0]["count"], 2)
        self.respond(self.retrieve(path))
        self.assertEqual(self.retrieve("home")["queue"][0]["count"], 1)
        self.act(
            self.bill(first),
            "portal",
            action="hide",
            delivery=int(path.split("/")[1]),
            delivery_version=2,
            reason="Contact changed",
        )
        self.assertEqual(len(self.retrieve("home")["balances"]), 1)
        self.enter(self.customer, permissions=["billing"], username="others@example.org")
        self.assertFalse(self.retrieve("home")["queue"])
        self.assertFalse(self.retrieve("home")["balances"])
