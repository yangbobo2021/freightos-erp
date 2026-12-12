# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from ops.models import Audit, Membership, Workspace

from .base import BusinessCase


@override_settings(ALLOW_SETUP=True)
class Registration(TestCase):
    def test_first_run_and_csrf(self):
        client = APIClient(enforce_csrf_checks=True)
        session = "/api/session/"
        data = {
            "action": "setup",
            "name": "Ke",
            "username": "ke-admin",
            "company": "Atlantic",
            "password": "winds-and-tides75",
        }
        self.assertEqual(client.post(session, data).status_code, 403)
        token = client.get(session).json()["csrf"]
        response = client.post(session, data, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["workspaces"][0]["role"], "admin")
        self.assertEqual(
            client.post(session, data, HTTP_X_CSRFTOKEN=response.json()["csrf"]).status_code, 403
        )
        self.assertEqual(Workspace.objects.count(), 1)
        self.assertEqual(
            client.post(
                "/api/team/", {"action": "invite", "role": "ops"}, HTTP_X_WORKSPACE="1"
            ).status_code,
            403,
        )

    def test_failed_setup_rolls_back(self):
        client = APIClient()
        self.assertEqual(
            client.post(
                "/api/session/",
                {
                    "action": "setup",
                    "username": "hello",
                    "name": "K",
                    "company": "A",
                    "password": "123",
                },
            ).status_code,
            400,
        )
        self.assertFalse(Workspace.objects.exists())


class MembershipTests(BusinessCase):
    def test_membership_invite_and_removal(self):
        invite = self.create("team", {"action": "invite", "role": "ops"})
        second = APIClient()
        data = {
            "action": "join",
            "token": invite["token"],
            "name": "James",
            "username": "james",
            "password": "clock-bridge-8",
        }
        response = second.post("/api/session/", data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["workspaces"]), 1)
        self.assertEqual(second.post("/api/session/", data).status_code, 400)
        member = Membership.objects.get(workspace=self.workspace, role="ops")
        second.credentials(HTTP_X_WORKSPACE=str(self.remote.id))
        self.assertEqual(second.get("/api/team/").status_code, 403)
        second.credentials(HTTP_X_WORKSPACE=str(self.workspace.id))
        self.assertEqual(second.get("/api/team/").status_code, 200)
        self.assertEqual(
            second.post("/api/team/", {"action": "invite", "role": "admin"}).status_code, 403
        )
        self.call(
            "post", "team", {"action": "member", "id": member.pk, "role": "ops", "active": False}
        )
        self.assertEqual(second.get("/api/team/").status_code, 403)
        self.assertEqual(Audit.objects.filter(workspace=self.workspace, action="join").count(), 1)
        self.assertNotIn(invite["token"], str(list(Audit.objects.values())))

    def test_admin_cannot_disable_self(self):
        self.call(
            "post",
            "team",
            {
                "action": "member",
                "id": self.workspace.membership_set.get().id,
                "role": "viewer",
                "active": False,
            },
            status=400,
        )
        self.assertTrue(self.workspace.membership_set.get().active)

    def test_login_limits_reset_after_cooldown(self):
        from datetime import timedelta

        from django.utils import timezone

        from ops.models import LoginAttempt

        client = APIClient()
        data = {"action": "login", "username": self.owner.username, "password": "wrong"}
        for _ in range(8):
            self.assertEqual(client.post("/api/session/", data).status_code, 400)
        data["password"] = "Globe-Test-case77"
        self.assertEqual(client.post("/api/session/", data).status_code, 429)
        LoginAttempt.objects.update(updated_at=timezone.now() - timedelta(minutes=11))
        response = client.post("/api/session/", data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["id"], self.owner.pk)
