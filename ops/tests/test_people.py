# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ops.models import Membership, Role

from .base import BusinessCase


class Personnel(BusinessCase):
    def test_member_can_check_assignments_without_access_to_operational_data(self):
        staff = self.member(Role.OPS)
        old = self.member(Role.OPS, "previous")
        person = self.member(Role.HR)
        Membership.objects.filter(user=old).update(active=False)
        staff_id = Membership.objects.get(user=staff).pk
        self.create("customers", dict(name="Confidential consignee"))
        self.call(
            "post",
            "teams",
            dict(
                name="Air desk",
                minutes=960,
                urgent=30,
                seats=[dict(member=staff_id, capacity=5, away_until=str(timezone.localdate()))],
            ),
        )
        task = self.create(
            "tasks", dict(title="Restricted account", due_on=str(timezone.localdate()))
        )
        self.use(person, self.workspace)
        view = self.call("get", "team")
        self.assertEqual({p["user"] for p in view}, {self.owner.pk, staff.pk, person.pk})
        posted = next(x for x in view if x["id"] == staff_id)
        self.assertEqual(
            posted["seats"], [dict(team="Air desk", away_until=str(timezone.localdate()))]
        )
        self.assertNotIn(task["title"], str(view))
        self.assertNotIn("capacity", str(view))
        for path in (
            "work",
            "teams",
            "overview",
            "studio",
            "shipments",
            "inbox",
            "documents",
            "charges",
            "tasks",
            "customers",
            "performance",
            "offices",
            "invitations",
            "work/air-files",
            "search",
        ):
            with self.subTest(path=path):
                self.call("get", path, status=403)
        self.call("post", "team", dict(action="invite", role=Role.HR), 403)
        self.call(
            "post", "team", dict(action="member", id=staff_id, role=Role.HR, active=True), 403
        )
        self.call("post", "assist", dict(question="本月票量"), 403)
        Membership.objects.create(workspace=self.remote, user=person, role=Role.SERVICE)
        self.use(person, self.remote)
        self.assertEqual(self.call("get", "shipments")["count"], 0)
        self.assertNotIn("Air desk", str(self.call("get", "team")))
        self.use(person, self.workspace)
        self.call("get", "shipments", status=403)
        self.use(self.owner, self.workspace)
        self.call("post", "team", dict(action="member", id=staff_id, role=Role.VIEWER, active=True))
        self.use(person, self.workspace)
        updated = self.call("get", "team")
        self.assertEqual(next(x for x in updated if x["id"] == staff_id)["seats"], [])
