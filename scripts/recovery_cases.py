# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Leave one correction awaiting staff receipt per office, then resume on the recovered copy."""

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from ops.care.models import ServiceCase
from ops.models import Membership, Shipment, Task
from ops.portal.models import ClientAccess, ClientShipment
from ops.tests.boards import BoardCase
from ops.tests.portal import ClientTools


class Handoff(ClientTools, BoardCase):
    def office(self, workspace, owner):
        from scripts.recovery_work import private_instance

        private_instance()
        self.workspace = workspace
        self.owner = owner
        self.client = APIClient()
        self.use(owner, workspace)
        self.admin = Membership.objects.get(workspace=workspace, user=owner)
        self.job = Shipment.objects.filter(workspace=workspace, stage="delivered").earliest("pk")

    def contact(self, grant):
        self.visitor = APIClient()
        self.visitor.force_login(grant.user)
        self.access = dict(id=grant.pk, version=grant.version)

    def leave_open(self):
        today = timezone.localdate()
        person = User.objects.create_user(f"external-{self.job.mode}@example.invalid")
        grant = ClientAccess.objects.create(
            workspace=self.workspace,
            customer_id=self.job.customer_id,
            user=person,
            number="CA-DRILL",
            username=person.username,
            contact="Example contact",
            scope="selected",
            state="active",
            until=today + timedelta(days=60),
            creator=self.admin,
            permissions=["track", "service", "documents"],
            verified_by=self.admin,
            verified_at=timezone.now(),
        )
        ClientShipment.objects.create(
            workspace=self.workspace, access=grant, shipment=self.job, granted_by=self.admin
        )
        self.contact(grant)
        ticket = self.post(
            "services",
            dict(
                reference="After delivery",
                shipment=self.job.pk,
                kind="information",
                subject="Receipt copy",
                request="Review the POD supplement",
                due_on=str(today + timedelta(days=3)),
            ),
            version=self.job.version,
        )
        paper = self.act(
            dict(link=f"/work/service-cases/{ticket['id']}"),
            "request-file",
            dict(
                kind="other",
                message="Please provide the updated schedule",
                due=str(today + timedelta(days=2)),
            ),
        )
        path = f"papers/{paper['id']}"
        for n in (1, 2):
            data = original(self.workspace.name, n)
            self.post(
                path,
                dict(file=SimpleUploadedFile(f"schedule-{n}.txt", data)),
                200,
                format="multipart",
                version=self.retrieve(path)["version"],
            )
            if n == 1:
                self.act(paper, "receive", dict(decision="return", message="Please update page 2"))
        self.assertEqual(self.retrieve(path)["state"], "received")

    def resume(self):
        case = ServiceCase.objects.get(workspace=self.workspace, shipment=self.job)
        p = case.papers.get()
        self.assertEqual(case.state, "receipt")
        self.assertEqual(case.portal_id, p.access_id)
        self.contact(case.portal)
        path = f"papers/{p.pk}"
        self.assertEqual(self.retrieve(path)["case"]["id"], case.pk)
        other = ServiceCase.objects.exclude(workspace=self.workspace).get()
        self.retrieve(f"papers/{other.papers.get().pk}", 404)
        self.retrieve(f"services/{other.pk}", 404)
        for n in (1, 2):
            self.assertEqual(self.retrieve(path + f"/files/{n}"), original(self.workspace.name, n))
        self.assertEqual([v["decision"] for v in self.retrieve(path)["issues"]], ["", "return"])
        task = Task.objects.get(workspace=self.workspace, source="client-papers", completed_at=None)
        self.assertEqual((task.owner_id, task.shipment_id), (self.admin.pk, self.job.pk))
        self.assertEqual(task.work_link, f"/work/client-papers/{p.pk}")
        stats = self.call("get", "performance", dict(report="cases", f_job=str(self.job.pk)))
        self.assertEqual(
            [
                stats["current"]["measures"][key]["value"]
                for key in ("active", "corrective", "check", "duties")
            ],
            ["1", "1", "1", "5"],
        )
        paper = dict(link=task.work_link)
        verdict = dict(decision="accept", message="Confirmed after restoration")
        self.act(paper, "receive", verdict)
        self.act(paper, "receive", verdict, 400)
        self.assertEqual(p.issues.filter(document__isnull=False).count(), 1)
        doc = p.issues.get(revision=2).document
        self.assertEqual(bytes(doc.data), original(self.workspace.name, 2))
        self.call(
            "post",
            f"documents/{doc.pk}/review",
            dict(fields={}, note="Verified after transfer"),
            version=doc.version,
        )
        doc.refresh_from_db()
        ticket = dict(link=f"/work/service-cases/{case.pk}")
        self.act(
            ticket,
            "file-check",
            dict(edition=f"{doc.number} V{doc.version}", evidence="Office-only check"),
        )
        visible = self.retrieve(f"services/{case.pk}")
        self.assertEqual(visible["state"], "new")
        self.assertNotIn("Office-only check", str(visible))
        self.assertEqual(
            Task.objects.filter(
                workspace=self.workspace,
                source__in=("case-work", "client-papers"),
                completed_at=None,
            )
            .get()
            .work_link,
            ticket["link"],
        )


def original(name, revision):
    return f"Supplement for {name}, version {revision}. 复核交接。".encode()


def handback(z, name):
    def rows(model):
        return [json.loads(v) for v in z.read(f"records/{model}.jsonl").splitlines()]

    (case,) = rows("servicecase")
    (paper,) = rows("paperrequest")
    assert case["state"] == "receipt" and paper["state"] == "received"
    assert case["id"] == paper["case_id"] and case["shipment_id"] == paper["shipment_id"]
    pending = [
        v
        for v in rows("task")
        if v["source"] in ("case-work", "client-papers") and not v["completed_at"]
    ]
    assert [v["work_link"] for v in pending] == [f"/work/client-papers/{paper['id']}"]
    issues = sorted(rows("paperissue"), key=lambda v: v["revision"])
    assert [i["revision"] for i in issues] == [1, 2]
    for i in issues:
        assert i["request_id"] == paper["id"]
        assert z.read(i["data"]["path"]) == original(name, i["revision"])
