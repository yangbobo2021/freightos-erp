# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.handover.authority import OPTIONS
from ops.models import Customer
from ops.movement import Mode

from .base import BusinessCase


class PartnerCase(BusinessCase):
    def setUp(self):
        super().setUp()
        self.workspace.code = "NORTH"
        self.workspace.save(update_fields=["code"])
        self.remote.code = "SOUTH"
        self.remote.country = "US"
        self.remote.time_zone = "America/Los_Angeles"
        self.remote.save(update_fields=["code", "country", "time_zone"])
        self.recipient = Customer.objects.create(
            workspace=self.workspace,
            name="Receiving agency",
            number="CU1",
            country="US",
            relations=["agent"],
            notes="credit 60 days",
        )
        self.sender = Customer.objects.create(
            workspace=self.remote,
            name="Origin agency",
            number="CA1",
            country="CN",
            relations=["agent"],
            notes="collections due",
        )
        self.invite = {
            "modes": Mode.values,
            "fields": list(OPTIONS),
            "kind": "agent",
            "target": "SOUTH",
            "country": "US",
            "agent": self.recipient.pk,
            "until": (timezone.localdate() + timedelta(days=90)).isoformat(),
        }
        self.proof = {"evidence": "Signed counterpart 118"}
        self.accept = {
            "modes": ["ocean", "air"],
            "fields": ["master", "progress"],
            "agent": self.sender.pk,
            "evidence": "Agency agreement RG127",
        }

    def start_link(self):
        self.invitation = self.create("office-links", self.invite)
        self.accept["code"] = self.invitation["code"]
        self.endpoint = f"office-links/{self.invitation['id']}"
        self.use(self.owner, self.remote)

    def activate(self, **kwargs):
        self.start_link()
        self.joined = self.call(
            "post",
            "office-links/join",
            {
                **self.accept,
                "modes": self.invite["modes"],
                "fields": self.invite["fields"],
                **kwargs,
            },
            version=1,
        )
        self.use(self.owner, self.workspace)
        self.link = self.call("post", self.endpoint + "/confirm", self.proof, version=2)
        return self.link
