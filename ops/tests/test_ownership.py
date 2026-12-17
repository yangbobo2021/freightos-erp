# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise live office writes, journal rollback, handovers and the actual duty queue."""

from datetime import timedelta
from unittest.mock import patch

from django.db import transaction
from django.utils import timezone

from ops.models import Membership
from ops.ownership.models import DutyRoster, DutySpan
from ops.ownership.sync import bootstrap
from ops.rfq.models import RfqFile

from .test_correspondence import IntakeCase
from .test_rfq import DeskTools


class ResponsibilityCase(DeskTools, IntakeCase):
    def setUp(self):
        super().setUp()
        self.admin = Membership.objects.get(workspace=self.workspace, user=self.owner)
        self.employee = self.member("sales")
        self.sales = Membership.objects.get(workspace=self.workspace, user=self.employee)
        self.lead = self.member("manager")
        self.manager = Membership.objects.get(workspace=self.workspace, user=self.lead)
        self.clock = timezone.now().replace(microsecond=0)

    def intervals(self, object_, key="enquiry"):
        return DutySpan.objects.filter(
            workspace=self.workspace, resource=key, target=object_["id"]
        ).order_by("id")

    def current(self, object_, key="enquiry"):
        return self.intervals(object_, key).get(until=None)

    def at(self, minutes):
        return patch(
            "django.utils.timezone.now", return_value=self.clock + timedelta(minutes=minutes)
        )

    def task(self, title="Verify documents"):
        return self.create(
            "tasks", dict(title=title, due_on=str(timezone.localdate() + timedelta(days=2)))
        )

    def disable(self, p):
        return self.call(
            "post",
            "team",
            dict(action="member", id=p.pk, role=p.role, active=False),
            version=p.version,
        )


class Ledger(ResponsibilityCase):
    def test_first_dispatch_review_and_claim_are_continuous_and_in_the_originating_transaction(
        self,
    ):
        with self.at(0):
            mail = self.send(self.letter)
        first = self.current(mail)
        self.assertEqual(
            (first.stage, first.owner_id, first.capacity), ("review", self.admin.pk, "dispatch")
        )
        self.assertEqual(first.dispatch_by, self.clock + timedelta(hours=1))
        self.assertTrue(first.operation)
        with self.at(7):
            self.call(
                "post",
                f"inbox/{mail['id']}/review",
                dict(customer=self.client_org["id"], fields=mail["fields"]),
                version=mail["version"],
            )
        second = self.current(mail)
        first.refresh_from_db()
        self.assertEqual(first.until, second.since)
        self.assertEqual(first.end_operation, second.operation)
        self.assertEqual((second.stage, second.capacity), ("source", "dispatch"))
        self.assertNotEqual(first.phase, second.phase)
        with self.at(19):
            self.command(
                self.desk(mail),
                "assign",
                dict(owner=self.admin.pk, evidence="Took over the enquiry"),
            )
        third = self.current(mail)
        second.refresh_from_db()
        self.assertEqual(second.until, third.since)
        self.assertEqual(third.phase, second.phase)
        self.assertEqual(third.expected, first.source_due)
        self.assertEqual(third.phase_at, second.since)
        self.assertEqual(third.owner_id, self.admin.pk)
        self.assertEqual(third.capacity, "handle")
        self.assertIsNone(third.dispatch_by)
        self.assertEqual(self.intervals(mail).count(), 3)
        with transaction.atomic():
            task = self.task()
            self.assertEqual(self.current(task, "task").owner_id, self.admin.pk)
            transaction.set_rollback(True)
        self.assertFalse(self.intervals(task, "task").exists())

    def test_disabling_routed_staff_covers_new_work_and_previously_assigned_work(self):
        self.call(
            "post",
            "rfqs/configure",
            dict(
                version=0,
                reply_minutes=60,
                price_minutes=120,
                warning_minutes=15,
                routes=[dict(mode="", direction="", owner=self.sales.pk)],
                reason="Sales on duty",
            ),
        )
        mail = self.send(self.letter)
        first = self.current(mail)
        self.assertEqual(first.owner_id, self.sales.pk)
        self.disable(self.sales)
        replacement = self.current(mail)
        new = self.send(dict(self.letter, subject="Later receipt"))
        for entry in (replacement, self.current(new)):
            self.assertEqual((entry.owner_id, entry.capacity), (self.admin.pk, "dispatch"))
        first.refresh_from_db()
        self.assertEqual(first.until, replacement.since)
        self.assertEqual(first.expected, replacement.expected)
        self.assertEqual(first.phase, replacement.phase)
        self.assertFalse(DutySpan.objects.filter(until=None, owner=self.sales).exists())

    def test_missing_history_starts_at_handover_without_rewriting_earlier_facts(self):
        _, mail = self.data()
        RfqFile.objects.filter(workspace=self.workspace, enquiry_id=mail["id"]).update(
            owner=None, rule={"legacy": True}, reply_due=None, initial_due=None, price_due=None
        )
        self.intervals(mail).delete()
        DutyRoster.objects.filter(workspace=self.workspace).delete()
        with self.at(300):
            self.assertTrue(bootstrap(self.workspace.pk))
        duty = self.current(mail)
        self.assertTrue(duty.partial)
        self.assertEqual(duty.since, self.clock + timedelta(minutes=300))
        self.assertEqual(duty.dispatch_by, self.clock + timedelta(minutes=360))
        self.assertIsNone(duty.source_due)
        self.assertEqual(duty.owner_id, self.admin.pk)
        self.assertFalse(bootstrap(self.workspace.pk))
        self.assertTrue(bootstrap(self.workspace.pk, force=True))
        self.assertEqual(self.intervals(mail).count(), 1)
        doc = RfqFile.objects.get(enquiry_id=mail["id"])
        self.assertEqual((doc.owner_id, doc.reply_due, doc.price_due), (None, None, None))
        self.assertFalse(DutySpan.objects.filter(workspace=self.remote).exists())
