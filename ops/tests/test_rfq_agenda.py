# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from ops.models import Membership

from .test_correspondence import IntakeCase
from .test_pipeline import lead
from .test_rfq import DeskTools


class EnquiryReminders(DeskTools, IntakeCase):
    def setUp(self):
        super().setUp()
        self.operations = self.member("ops")
        self.service = self.member("service")
        self.pricing = self.member("pricing")
        self.zone = ZoneInfo("Asia/Shanghai")
        self.workspace.time_zone = self.zone.key
        self.workspace.save(update_fields=["time_zone"])
        self.boundary = datetime.combine(self.today, time(23), self.zone).astimezone(UTC)

    def amended(self, received, *, sale_first):
        with patch("django.utils.timezone.now", return_value=received):
            self.use(self.owner, self.workspace)
            path, item = self.data()
            deal = self.create(
                "pipeline",
                lead(self.client_org, enquiry=item["id"], enquiry_version=item["version"]),
            )
            quote = self.quote(item)
            self.call(
                "post",
                path + "/reply",
                dict(evidence="Mail L-234", body="Customer amended the weight", subject="Change"),
                200,
                3,
            )
            expected = received + timedelta(hours=1)
            window = "future" if sale_first else "today"
            for user in (self.operations, self.service):
                with self.subTest(role=user.username):
                    self.use(user, self.workspace)
                    rows = self.agenda("")
                    self.assertEqual([r["kind"] for r in rows], ["mail"])
                    self.assertEqual(rows[0]["path"], f"/rfqs/{item['id']}")
                    self.assertEqual(rows[0]["window"], window)
                    self.assertEqual(datetime.fromisoformat(rows[0]["at"]), expected)
                    current = self.desk(item)
                    self.assertEqual((current["stage"], current["clock"]), ("supplement", "reply"))
                    self.assertEqual(datetime.fromisoformat(current["due"]), expected)
                    self.assertEqual(self.enquiries(scope="due")["count"], int(not sale_first))
                    self.assertEqual(self.agenda("", window=window), rows)
                    self.assertNotIn(quote["number"], str([rows, current]))
                    self.assertNotIn(deal["number"], str([rows, current]))
            for user in (self.owner, self.pricing):
                with self.subTest(role=user.username):
                    self.use(user, self.workspace)
                    rows = self.agenda("")
                    expected_kinds = ["reprice", "opportunity"] + ([] if sale_first else ["mail"])
                    self.assertCountEqual([r["kind"] for r in rows], expected_kinds)
                    self.assertEqual(self.desk(item)["clock"], "sale" if sale_first else "reply")
                    self.assertEqual(self.enquiries(scope="due")["count"], 1)

    def test_first_response_before_the_sales_deadline(self):
        self.amended(self.boundary - timedelta(seconds=1), sale_first=False)

    def test_amendment_at_the_last_hour_stays_visible_across_the_local_date(self):
        self.amended(self.boundary, sale_first=True)

    def test_issued_offer_only_replaces_the_reminder_for_roles_who_can_follow_it(self):
        with patch("django.utils.timezone.now", return_value=self.boundary):
            self.use(self.owner, self.workspace)
            _, item = self.data()
            owner = Membership.objects.get(user=self.owner, workspace=self.workspace)
            self.command(self.desk(item), "assign", dict(owner=owner.pk, evidence="On duty"))
            q = self.quote(self.call("get", f"inbox/{item['id']}"))
            approved = self.call(
                "post", f"quotes/{q['id']}/review", dict(decision="approved"), version=q["version"]
            )
            self.call(
                "post",
                f"quotes/{q['id']}/issue",
                dict(
                    recipient="Buyer",
                    channel="call",
                    evidence="Private call log",
                    event_on=str(self.today),
                    follow_on=str(self.today),
                    digest=approved["exchange"]["digest"],
                ),
                version=approved["version"],
            )
            for user in (self.owner, self.pricing):
                self.use(user, self.workspace)
                self.assertEqual([r["kind"] for r in self.agenda("")], ["quote_follow"])
                self.assertEqual(self.desk(item)["clock"], "feedback")
            for user in (self.operations, self.service):
                with self.subTest(role=user.username):
                    self.use(user, self.workspace)
                    rows = self.agenda("")
                    self.assertEqual([r["kind"] for r in rows], ["mail"])
                    self.assertEqual(rows[0]["path"], f"/rfqs/{item['id']}")
                    self.assertIsNone(rows[0]["due"])
                    self.assertFalse(self.agenda("", window="due"))
                    current = self.desk(item)
                    self.assertEqual((current["stage"], current["clock"]), ("feedback", None))
                    self.assertNotIn("Private call log", str([current, rows]))
                    self.assertNotIn(q["number"], str([current, rows]))
