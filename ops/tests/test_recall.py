# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Audit, Enquiry

from .base import BusinessCase


class RecallTests(BusinessCase):
    sender = "dispatch@example.org"

    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "Plant One", "email": self.sender})
        self.template = {
            "origin": "CNSHA",
            "destination": "NLRTM",
            "goods": "LED lamps",
            "equipment": "40HQ",
            "incoterm": "FOB",
            "shipper": "Plant One",
            "quantity": "3",
            "volume": "77",
            "packages": "413",
            "ready_on": "2027-01-05",
            "hbl": "HBL123",
        }
        self.reviewed = self.seed(2)

    def incoming(self, number, **values):
        spec = {
            "subject": f"青枫灯具周度出口委托 第{number}批",
            "body": f"本周请按常规安排订舱，使用原来指定的收货方资料，发货批次 {number}，请确认最新船期。",
            "sender": self.sender,
            **values,
        }
        return self.create("inbox", spec)

    def inspect(self, row):
        return self.call("get", f"inbox/{row['id']}")

    def review(self, row, payload, expected=200):
        return self.call("post", f"inbox/{row['id']}/review", payload, expected, row["version"])

    def seed(self, n):
        original = self.incoming(n)
        return self.review(original, {"customer": self.customer["id"], "fields": self.template})

    def test_learn_only_from_independent_matches_and_audit_edits(self):
        next_mail = self.incoming(4)
        self.assertIsNone(self.inspect(next_mail)["recall"])
        other = self.seed(3)
        result = self.inspect(next_mail)
        memory = result["recall"]
        keys = memory["suggestions"]
        self.assertEqual(
            set(keys), {"origin", "destination", "equipment", "incoterm", "goods", "shipper"}
        )
        self.assertEqual(
            {item["number"] for item in keys["goods"]["examples"]},
            {other["number"], self.reviewed["number"]},
        )
        self.assertEqual(result["fields"], next_mail["fields"])
        self.assertIsNone(result["reviewed_at"])
        payload = {
            "fields": {"goods": "Desk lamp", "shipper": "Plant One"},
            "customer": self.customer["id"],
            "recall": {"signature": memory["signature"], "keys": ["shipper", "goods"]},
        }
        self.review(next_mail, payload)
        event = Audit.objects.get(action="review", resource="enquiry", target=next_mail["id"])
        self.assertEqual(event.changes["recall"]["accepted"], ["shipper"])
        self.assertEqual(event.changes["recall"]["adjusted"], ["goods"])
        more = self.inspect(self.incoming(5))["recall"]["suggestions"]
        self.assertNotIn("goods", more)
        self.assertEqual(len(more["shipper"]["examples"]), 2)
        self.assertIsNone(self.inspect(next_mail)["recall"])

    def test_source_scope_or_explicit_values_block_guesses(self):
        self.seed(3)
        self.assertIsNone(self.inspect(self.incoming(4, sender="other@example.org"))["recall"])
        self.assertIsNone(
            self.inspect(
                self.incoming(
                    5,
                    subject="付款账期",
                    body="Please check outstanding invoices before remittance.",
                )
            )["recall"]
        )
        self.assertIsNone(
            self.inspect(
                self.incoming(
                    6,
                    body="请按常规安排订舱，使用原来指定的收货方资料，发货批次6，请确认最新船期。\nPOD: Hamburg",
                )
            )["recall"]
        )
        explicit = self.incoming(
            7, body="本周请按常规安排订舱，使用原来指定的收货方资料，请确认最新船期。\nGoods: Chair"
        )
        self.assertNotIn("goods", self.inspect(explicit)["recall"]["suggestions"])
        self.create("customers", {"name": "Plant Two", "email": self.sender})
        self.assertIsNone(self.inspect(explicit)["recall"])
        self.use(self.owner, self.remote)
        self.create("customers", {"name": "Plant One", "email": self.sender})
        self.assertIsNone(self.inspect(self.incoming(9))["recall"])

    def test_recheck_evidence_before_accepting_a_suggestion(self):
        history = self.seed(3)
        latest = self.incoming(4)
        signature = self.inspect(latest)["recall"]["signature"]
        payload = {
            "customer": self.customer["id"],
            "fields": {"goods": "LED lamps"},
            "recall": {"signature": signature, "keys": ["goods"]},
        }
        self.review(latest, dict(payload, customer=None), 400)
        self.call(
            "post",
            f"inbox/{history['id']}/archive",
            {"reason": "Withdrawn"},
            version=history["version"],
        )
        self.review(latest, payload, 409)
        self.assertIsNone(Enquiry.objects.get(pk=latest["id"]).reviewed_by_id)
