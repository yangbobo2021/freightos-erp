# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.handover.models import OfficeLink
from ops.models import Audit, Customer

from .partner import PartnerCase


class LinkTests(PartnerCase):
    def test_typed_invitation_checks_agent_role_and_destination(self):
        customer = Customer.objects.create(workspace=self.workspace, name="Buyer", number="CU2")
        self.assertEqual(
            [x["id"] for x in self.call("get", "directory/lookup", {"key": "agent"})],
            [self.recipient.pk],
        )
        for change in (
            dict(country="CN"),
            dict(modes=[]),
            dict(target="NORTH"),
            dict(fields=["payment"]),
            dict(until="2020-01-01"),
            dict(agent=customer.pk),
        ):
            self.call("post", "office-links", self.invite | change, 400)
        self.call("post", "office-links", self.invite | {"agent": self.sender.pk}, 404)
        self.use(self.member("ops"), self.workspace)
        self.call("post", "office-links", self.invite, 403)
        self.use(self.owner, self.workspace)
        self.invite["kind"] = "group"
        self.start_link()
        self.call("post", "office-links/check", self.accept, 404)
        self.remote.parent = self.workspace
        self.remote.save()
        self.call("post", "office-links/check", self.accept)
        for key, value in (("training", True), ("country", "CN"), ("code", "MIDDLE")):
            old = getattr(self.remote, key)
            setattr(self.remote, key, value)
            self.remote.save()
            self.call("post", "office-links/check", self.accept, 404)
            setattr(self.remote, key, old)
        self.remote.save()
        OfficeLink.objects.update(claim_by=timezone.now() - timedelta(seconds=1))
        self.call("post", "office-links/join", self.accept, 404, 1)

    def test_only_issuer_can_approve_reduced_scope_without_local_metadata(self):
        self.invite["fields"] = ["master", "progress", "parties"]
        self.start_link()
        self.assertEqual(self.call("get", "office-links")["count"], 0)
        preview = self.call("post", "office-links/check", self.accept)
        self.assertEqual(preview["peer"]["name"], "North")
        self.assertNotIn("agent", preview)
        self.assertNotIn("id", preview["peer"])
        self.call("post", "office-links/join", self.accept | {"fields": ["documents"]}, 400, 1)
        joined = self.call("post", "office-links/join", self.accept, version=1)
        self.assertEqual(joined["state"], "review")
        self.assertEqual(joined["agent"]["number"], "CA1")
        self.assertNotIn("Receiving agency", str(joined))
        self.call("post", "office-links/join", self.accept, 404, 1)
        self.call("post", self.endpoint + "/confirm", self.proof, 409, 2)
        self.use(self.owner, self.workspace)
        self.call("post", self.endpoint + "/confirm", self.proof, 409, 1)
        active = self.call("post", self.endpoint + "/confirm", self.proof, version=2)
        self.assertEqual(active["state"], "active")
        self.assertEqual(
            active["scope"], {"modes": ["ocean", "air"], "fields": ["master", "progress"]}
        )
        self.assertEqual(active["agent"]["number"], "CU1")
        self.assertNotIn("Agency agreement", str(active))
        self.assertNotIn("Origin agency", str(active))
        self.assertNotIn("collections due", str(active))
        self.assertEqual(
            self.call("get", "office-links", {"direction": "out", "q": "South"})["count"], 1
        )
        self.assertEqual(self.call("get", "office-links", {"q": "Origin agency"})["count"], 0)
        self.use(self.member("finance"), self.workspace)
        self.call("get", "office-links", status=403)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.call("get", "office-links")["results"][0]["code"], "")
        self.call("post", self.endpoint + "/close", self.proof, 403, 3)

    def test_expiry_revalidation_and_revocation_leave_bilateral_records(self):
        self.activate()

        def current():
            return self.call("get", "office-links")["results"][0]["state"]

        self.remote.name = "New identity"
        self.remote.save()
        self.assertEqual(current(), "changed")
        self.remote.name = "South"
        self.remote.save()
        self.sender.active = False
        self.sender.save()
        self.assertEqual(current(), "changed")
        self.sender.active = True
        self.sender.save()
        self.assertEqual(current(), "active")
        OfficeLink.objects.update(until="2021-01-01")
        self.assertEqual(current(), "expired")
        self.use(self.owner, self.remote)
        self.call("post", self.endpoint + "/close", self.proof, version=3)
        self.assertEqual(current(), "closed")
        self.use(self.owner, self.workspace)
        self.assertEqual(current(), "closed")
        self.assertEqual(
            list(
                Audit.objects.filter(workspace=self.remote, resource="officelink")
                .order_by("id")
                .values_list("action", flat=True)
            ),
            ["link_joined", "link_closed"],
        )
        self.assertEqual(
            list(
                Audit.objects.filter(workspace=self.workspace, resource="officelink")
                .order_by("id")
                .values_list("action", flat=True)
            ),
            ["link_opened", "link_confirmed"],
        )
