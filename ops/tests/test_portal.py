# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from ops.models import Audit, Membership, Role
from ops.portal.models import ClientInvite, ClientShipment

from .portal import PortalCase


class ClientGrants(PortalCase):
    def test_named_user_must_claim_and_be_activated_without_internal_membership(self):
        a = self.invite()
        self.assertNotIn(a["token"], str(self.current_access(a)))
        self.assertNotIn(a["token"], str(list(Audit.objects.values("changes"))))
        self.claim(a, 400, username="other@example.org")
        self.assertFalse(User.objects.filter(username="other@example.org").exists())
        self.visitor, pending = self.claim(a)
        self.assertEqual(pending["workspaces"], [])
        self.assertEqual(pending["portals"][0]["permissions"], [])
        self.assertFalse(Membership.objects.filter(user__username=a["username"]).exists())
        self.assertFalse(ClientInvite.objects.exists())
        self.claim(a, 400)
        self.retrieve(access=a, code=403)
        self.grant(a, "activate", 409, version=a["version"])
        self.access = self.grant(a, "activate")
        self.assertEqual(self.retrieve()["customer"], self.owner_org["name"])
        self.assertEqual(
            [x["action"] for x in self.access["history"]], ["activate", "claim", "invite"]
        )
        for endpoint in (
            "shipments",
            "customers",
            "decisions",
            "bills",
            "search",
            "studio",
            "team",
            "client-access",
        ):
            r = self.visitor.get(f"/api/{endpoint}/", HTTP_X_WORKSPACE=str(self.workspace.pk))
            self.assertEqual(r.status_code, 403, (endpoint, getattr(r, "data", r.status_code)))
        self.retrieve(guest=self.client, code=403)
        self.grant(a, "revoke")
        self.retrieve(code=403)
        self.assertEqual(self.visitor.get("/api/session/").json()["portals"], [])

    def test_limited_contacts_cannot_receive_other_customers_or_finance(self):
        j = self.job()
        other = self.job(customer=self.other["id"])
        args = dict(scope="selected", jobs=[j["id"]], permissions=["track", "documents"])
        self.invite(code=400, **dict(args, permissions=["track", "billing"]))
        self.invite(code=400, **dict(args, jobs=[other["id"]]))
        self.invite(code=400, **dict(args, jobs=[j["id"], j["id"]]))
        a = self.enter(**args)
        self.assertEqual(a["jobs"][0]["number"], j["number"])
        a2 = self.grant(a, "change", scope="account", permissions=["billing"], until=self.date(7))
        self.retrieve(code=409)
        self.assertEqual(self.retrieve(access=a2)["permissions"], ["billing"])
        self.assertFalse(ClientShipment.objects.filter(ended_at=None).exists())
        self.assertEqual(self.current_access(a)["history"][-1]["scope"]["shipments"], [j["id"]])

    def test_expiration_rotation_and_suspension(self):
        self.invite(code=400, username=self.owner.username)
        self.invite(code=400, until=self.date(-1))
        a = self.invite()
        ClientInvite.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.claim(a, 400)
        b = self.grant(a, "resend")
        self.claim(a, 400)
        self.visitor, _ = self.claim(b)
        self.access = self.grant(b, "activate")
        self.retrieve()
        self.call(
            "patch",
            f"customers/{self.owner_org['id']}",
            dict(active=False),
            200,
            self.owner_org["version"],
        )
        self.retrieve(code=403)
        self.assertEqual(self.current_access(a)["state"], "revoked")
        self.claim(b, 400)

    def test_account_switching_and_unauthorized_grant_management(self):
        self.login(self.member(Role.SERVICE))
        self.invite(code=403)
        self.login()
        a = self.enter(permissions=["billing"])
        b = self.invite(self.other, permissions=["quotes"])
        self.claim(b, visitor=self.visitor)
        b = self.grant(b, "activate")
        self.assertEqual(len(self.visitor.get("/api/session/").json()["portals"]), 2)
        self.assertEqual(self.retrieve(access=a)["permissions"], ["billing"])
        self.assertEqual(self.retrieve(access=b)["permissions"], ["quotes"])
        self.login(self.member(Role.SALES))
        self.call("get", f"client-access/{a['id']}", status=403)
        self.login()
        self.use(self.owner, self.remote)
        self.call("get", f"client-access/{b['id']}", status=404)
        self.use(self.owner, self.workspace)
        self.grant(a, "revoke")
        self.retrieve(access=b)
        self.retrieve(code=403)

    def test_redeem_requires_csrf_and_recovery_invalidates_unclaimed_codes(self):
        a = self.invite()
        self.claim(a, 403, visitor=APIClient(enforce_csrf_checks=True))
        ClientInvite.objects.all().delete()
        self.assertEqual(self.current_access(a)["status"], "expired")
        self.claim(a, 400)
        self.claim(self.grant(a, "resend"))
