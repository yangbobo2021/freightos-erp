# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone
from rest_framework.test import APIClient

from ops.portal.models import ClientAccess

from .trade import TradeCase


class ClientTools:
    def expiry(self):
        return str(timezone.localdate() + timedelta(days=30))

    permission_set = ["track", "documents", "booking", "quotes", "service", "billing"]

    def invite(self, org=None, code=201, **kw):
        data = dict(
            action="invite",
            scope="account",
            customer=(org or self.owner_org)["id"],
            username="trader@example.org",
            contact="Sora",
            permissions=self.permission_set,
            until=self.expiry(),
            evidence="Confirmed at dispatch desk",
        )
        return self.call("post", "client-access", dict(data, **kw), code)

    def current_access(self, g):
        return self.call("get", f"client-access/{g['id']}")

    def grant(self, g, action, code=200, version=None, **kw):
        if version is None:
            version = self.current_access(g)["version"]
        return self.call(
            "post",
            f"client-access/{g['id']}",
            dict(action=action, evidence="Confirmed company and contact", **kw),
            code,
            version,
        )

    def claim(self, g, code=200, visitor=None, **kw):
        caller = visitor or APIClient()
        r = caller.post(
            "/api/session/",
            dict(
                dict(
                    action="client_join",
                    token=g["token"],
                    username=g["username"],
                    name="Sora",
                    password="Seattle-Test-Springs89!",
                ),
                **kw,
            ),
        )
        self.assertEqual(r.status_code, code, getattr(r, "data", r.status_code))
        return caller, r.json() if r.get("Content-Type", "").startswith("application/json") else {}

    def enter(self, org=None, **kw):
        invitation = self.invite(org, **kw)
        self.visitor, _ = self.claim(invitation)
        self.access = self.grant(invitation, "activate")
        return self.access

    def portal(
        self,
        method,
        resource="",
        data=None,
        code=200,
        *,
        guest=None,
        access=None,
        key=None,
        version=None,
        **extra,
    ):
        visitor = guest or self.visitor
        a = access or self.access
        headers = {
            "HTTP_X_CLIENT_ACCESS": str(a["id"]),
            "HTTP_X_CLIENT_VERSION": str(a["version"]),
            "HTTP_IDEMPOTENCY_KEY": key or str(uuid4()),
        }
        if version:
            headers["HTTP_IF_MATCH"] = str(version)
        part, sep, query = resource.partition("?")
        path = "/api/client/" + (part.strip("/") + "/" if part else "") + sep + query
        r = getattr(visitor, method)(path, data, **{**headers, **extra})
        self.assertEqual(r.status_code, code, getattr(r, "data", r.status_code))
        if getattr(r, "streaming", False):
            return b"".join(r.streaming_content)
        if "application/json" in r.get("Content-Type", ""):
            return r.json()
        return r.content

    def retrieve(self, resource="", code=200, **kw):
        return self.portal("get", resource, code=code, **kw)

    def post(self, resource, data, code=201, **kw):
        return self.portal("post", resource, data, code, **kw)

    @property
    def grant_model(self):
        return ClientAccess.objects.get(pk=self.access["id"])


class PortalCase(ClientTools, TradeCase):
    pass
