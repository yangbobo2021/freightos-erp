# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Public endpoints and deployment commands honor the same persistent pause."""

import json
from datetime import timedelta
from io import StringIO

from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.test import APIClient

from ops.models import Attachment, Customer, InstanceEvent, Invitation

from .test_recovery import ArchiveCase


class Departure(ArchiveCase):
    def status(self):
        result = StringIO()
        call_command("departure", "status", stdout=result)
        return json.loads(result.getvalue())

    def apply(self, verb, plan, evidence="Maintenance 415"):
        result = StringIO()
        call_command(
            "departure", verb, "--confirm", plan["confirm"], "--evidence", evidence, stdout=result
        )
        return json.loads(result.getvalue())

    def test_paused_instance_blocks_writes_logins_and_customer_reads_without_deleting_records(self):
        before = self.status()
        invitation = Invitation.objects.create(
            workspace=self.workspace,
            role="ops",
            digest="d" * 64,
            expires_at=timezone.now() + timedelta(days=1),
        )
        with self.assertRaisesMessage(CommandError, "latest"):
            self.apply("pause", before)
        http = APIClient()
        http.force_login(self.owner)
        current = self.status()
        self.assertEqual(current["state"], "active")
        self.assertEqual(current["temporary"]["employee_invites"], 1)
        self.assertGreater(current["temporary"]["sessions"], 0)
        with self.assertRaisesMessage(CommandError, "authorization"):
            self.apply("pause", current, "  ")
        paused = self.apply("pause", current)
        self.assertEqual(paused["state"], "paused")
        self.assertEqual(self.status()["ticket"], paused["ticket"])
        with self.assertRaisesMessage(CommandError, "paused"):
            call_command("departure", "ready")
        history = StringIO()
        call_command("departure", "history", "--event", str(paused["event"]), stdout=history)
        self.assertEqual(json.loads(history.getvalue())["basis"]["scope"], current)
        blocked = http.get("/api/session/", HTTP_ACCEPT_LANGUAGE="en-US")
        self.assertIn("paused", blocked.json()["detail"])
        invitation.refresh_from_db()
        self.assertLessEqual(invitation.expires_at, timezone.now())
        self.assertFalse(Session.objects.exists())
        for address in (
            "/",
            "/api/session/",
            "/api/health/",
            "/api/portal/",
            "/api/shipments/",
            "/api/customers/",
        ):
            response = http.get(address)
            self.assertEqual(response.status_code, 503)
            self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(
            http.post("/api/session/", {"action": "setup"}, format="json").status_code, 503
        )
        denied = http.post(
            "/api/customers/",
            {"name": "Late client"},
            format="json",
            HTTP_X_WORKSPACE=str(self.workspace.pk),
        )
        self.assertEqual(denied.status_code, 503)
        self.assertFalse(Customer.objects.exists())
        self.assertEqual(bytes(Attachment.objects.get().data), self.file)
        with self.assertRaisesMessage(CommandError, "paused"):
            call_command(
                "product_scope",
                "--workspace",
                str(self.workspace.pk),
                "--set",
                "--revision",
                "1",
                "--evidence",
                "Late",
            )
        with self.assertRaisesMessage(CommandError, "latest"):
            self.apply("resume", current)
        self.assertEqual(self.apply("resume", self.status())["state"], "active")
        self.assertIsNone(http.get("/api/session/").json()["user"])
        self.assertEqual(InstanceEvent.objects.count(), 2)
        call_command("departure", "ready")
        self.assertEqual(bytes(Attachment.objects.get().data), self.file)

    def test_only_handbacks_from_this_pause_qualify_and_missing_receipt_fails(self):
        from ops.models import Membership

        admin = Membership.objects.get(workspace=self.workspace, user=self.owner)

        def make(label):
            call_command(
                "handback",
                workspace=self.workspace.pk,
                name=self.workspace.name,
                admin=admin.pk,
                evidence="Case 435",
                output=self.root / (label + ".zip"),
                stdout=StringIO(),
            )

        make("old")
        self.apply("pause", self.status())
        paused = self.status()
        self.assertIsNone(paused["workspaces"][0]["handback"])
        make("new")
        plan = self.status()
        self.assertNotEqual(plan["confirm"], paused["confirm"])
        self.assertEqual(plan["workspaces"][0]["handback"]["files"], 4)
        receipts = self.root / "receipts.json"
        receipts.write_text("[]")
        with self.assertRaisesMessage(CommandError, "one receipt"):
            call_command(
                "departure",
                "seal",
                "--evidence",
                "Final",
                "--confirm",
                plan["confirm"],
                "--receipts",
                str(receipts),
                "--repository",
                str(self.root),
                "--archive",
                "unused",
                "--sha256",
                "0" * 64,
            )
        self.assertEqual(self.status()["state"], "paused")
        self.apply("resume", plan)
        self.apply("pause", self.status())
        self.assertIsNone(self.status()["workspaces"][0]["handback"])
