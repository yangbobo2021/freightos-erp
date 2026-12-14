# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Client service requests involving a required original across two roles."""

from datetime import timedelta
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile

from ops.care.models import CaseEvent, ServiceCase
from ops.models import Document, Task
from ops.portal.models import PaperRequest
from ops.teamwork.access import requirements

from .portal import ClientTools
from .test_care import CaseDesk


class CustomerOriginals(ClientTools, CaseDesk):
    def setUp(self):
        super().setUp()
        self.enter(
            self.client_org,
            permissions=["track", "service", "documents"],
            scope="selected",
            jobs=[self.job["id"]],
        )
        s = self.post("services", dict(self.data, kind="issue"), version=self.job["version"])
        self.service = f"services/{s['id']}"
        self.ticket = dict(link="/work/service-cases/" + str(s["id"]))
        self.request = dict(
            kind="packing", due=str(self.day + timedelta(days=2)), message="Box totals by SKU"
        )

    def ask(self):
        self.paper = self.act(self.ticket, "request-file", self.request)
        self.path = f"papers/{self.paper['id']}"

    def open_count(self, owner):
        pending = Task.objects.filter(source__in=("client-papers", "case-work"), completed_at=None)
        self.assertEqual(pending.count(), 1)
        task = pending.get()
        self.assertEqual(task.work_link, owner["link"])
        return task

    def upload(self, n):
        data = f"Packages: {n}\nWeight: 200".encode()

        def submit():
            return self.post(
                self.path,
                dict(file=SimpleUploadedFile("test.txt", data)),
                200,
                version=v,
                key=k,
                format="multipart",
            )

        v = self.retrieve(self.path)["version"]
        k = str(uuid4())
        self.assertEqual(submit(), submit())

    def accepted(self):
        self.act(self.paper, "receive", dict(decision="accept", message="Received original"))
        self.assertEqual(self.retrieve(self.service)["state"], "filing")
        self.assertEqual(requirements(self.open_count(self.ticket)).operation, "file-check")
        return Document.objects.get(archived_reason="")

    def restrict(self, scope):
        self.access = self.grant(
            self.access,
            "change",
            permissions=["track", scope],
            scope="selected",
            jobs=[self.job["id"]],
            until=self.expiry(),
        )

    def test_customer_replacement_uses_one_task_and_only_current_reviewed_original(self):
        self.ask()
        ticket = ServiceCase.objects.get()
        r = PaperRequest.objects.get()
        self.assertEqual(self.paper["slug"], "client-papers")
        self.assertEqual(ticket.state, "file")
        self.assertEqual(ticket.due_on, self.day)
        self.assertEqual(self.retrieve(self.path)["case"]["number"], ticket.number)
        self.assertEqual(self.retrieve(self.service)["papers"][0]["number"], r.number)
        self.assertIn(self.paper["link"], str(self.view(self.ticket)))
        self.assertIn(self.ticket["link"], str(self.view(self.paper)))
        self.assertEqual(
            [(x["area"], x["count"]) for x in self.retrieve("home")["queue"]], [("papers", 1)]
        )
        duty = self.open_count(self.paper)
        self.assertEqual(duty.due_on, self.day)
        self.assertTrue(duty.priority == "high")
        duty.owner = self.worker
        duty.save()
        self.act(self.ticket, "void", self.proof, 400)
        self.act(self.ticket, "start", self.deliver, 400)
        self.act(self.ticket, "request-file", self.request, 400)
        for action in ("reply", "withdraw", "message"):
            self.post(
                self.service,
                dict(action=action, note="Shipped"),
                200 if action == "message" else 400,
                version=self.retrieve(self.service)["version"],
            )
        self.assertEqual(self.retrieve(self.service)["state"], "file")
        self.upload(9)
        self.assertEqual(self.retrieve(self.service)["state"], "receipt")
        self.assertEqual(self.open_count(self.paper).owner, self.worker)
        self.assertFalse(self.retrieve("home")["queue"])
        self.act(self.paper, "receive", dict(decision="return", message="Missing two"))
        self.assertEqual(self.open_count(self.paper).owner, self.worker)
        self.assertEqual(self.retrieve(self.service)["state"], "file")
        self.upload(11)
        d = self.accepted()
        self.assertEqual(self.open_count(self.ticket).owner, self.worker)
        self.assertIn("/documents/" + str(d.pk), str(self.view(self.ticket)))
        original = self.call("get", f"documents/{d.pk}")
        self.assertEqual(original["handoff"]["case"]["to"], self.ticket["link"])
        self.assertTrue(original["handoff"]["case"]["resume"])
        self.assertEqual(original["handoff"]["revision"], 2)
        self.act(self.ticket, "file-check", dict(self.proof, edition=d.number + " V1"), 400)
        self.act(self.ticket, "start", self.deliver, 400)
        self.call(
            "post",
            f"documents/{d.pk}/review",
            dict(fields=d.fields, note="Counted"),
            version=d.version,
        )
        d.refresh_from_db()
        self.act(self.ticket, "file-check", self.proof, 400)
        self.act(self.ticket, "file-check", dict(self.proof, edition=d.number + " V1"), 400)
        self.act(
            self.ticket,
            "file-check",
            dict(evidence="INTERNAL-ONLY", edition=f"{d.number} V{d.version}"),
        )
        check = CaseEvent.objects.get(kind="file_check")
        self.assertEqual(check.attachment, d)
        self.assertFalse(self.call("get", f"documents/{d.pk}")["handoff"]["case"]["resume"])
        self.assertEqual(check.facts["checksum"], d.checksum)
        self.assertEqual(check.facts["revision"], 2)
        self.open_count(self.ticket)
        self.assertEqual(self.retrieve(self.service)["state"], "new")
        self.assertNotIn("INTERNAL-ONLY", str(self.retrieve(self.service)))
        self.assertNotIn("INTERNAL-ONLY", str(self.retrieve(self.path)))
        self.act(self.ticket, "start", self.deliver)
        self.assertEqual(self.retrieve(self.service)["state"], "working")

    def test_case_and_file_access_remain_separate_after_a_scope_change(self):
        self.ask()
        self.restrict("service")
        self.assertFalse(self.retrieve(self.service)["papers"])
        self.retrieve(self.path, 403)
        self.act(self.paper, "void", dict(evidence="No upload permission"))
        self.assertEqual(self.retrieve(self.service)["state"], "new")
        self.open_count(self.ticket)
        self.act(self.ticket, "request-file", self.request, 400)
        self.restrict("documents")
        self.assertIsNone(self.retrieve(self.path)["case"])
        self.retrieve(self.service, 403)
        self.act(self.ticket, "request-file", self.request, 400)
        self.assertEqual(PaperRequest.objects.count(), 1)

    def test_archive_preserves_prior_decision_and_contact_can_replace_the_file(self):
        self.ask()
        self.upload(7)
        d = self.accepted()
        self.call(
            "post", f"documents/{d.pk}/archive", dict(reason="Wrong reference"), version=d.version
        )
        d.refresh_from_db()
        self.act(self.ticket, "file-check", dict(self.proof, edition=f"{d.number} V{d.version}"))
        self.assertFalse(CaseEvent.objects.filter(kind="file_check").exists())
        self.assertEqual(CaseEvent.objects.get(kind="file_archived").attachment_id, d.pk)
        self.ask()
        self.assertEqual(len(self.retrieve(self.service)["papers"]), 2)
        self.upload(5)
        self.open_count(self.paper)
        self.act(self.paper, "void", dict(evidence="Contact will use another channel"))
        self.assertEqual(self.retrieve(self.service)["state"], "new")
        self.open_count(self.ticket)
        self.assertFalse(ServiceCase.objects.filter(resolved_at__isnull=False).exists())

    def test_expired_owner_releases_task_and_other_contact_cannot_read_either_entry(self):
        self.ask()
        duty = self.open_count(self.paper)
        duty.owner = self.worker
        duty.save()
        self.worker.active = False
        self.worker.save()
        self.upload(4)
        self.assertIsNone(self.open_count(self.paper).owner_id)
        self.enter(
            self.client_org,
            username="second@example.org",
            permissions=["track", "service", "documents"],
            scope="selected",
            jobs=[self.job["id"]],
        )
        self.retrieve(self.path, 404)
        self.retrieve(self.service, 404)
        self.assertEqual(self.retrieve("papers")["count"], 0)
        self.assertEqual(self.retrieve("services")["count"], 0)

    def test_first_public_reply_and_repeated_returns_belong_to_one_service_case(self):
        self.act(self.ticket, "note", dict(evidence="Need docs soon"))
        first = self.call("post", "assist", dict(question="近30天门户未首复工单"))
        self.assertEqual(first["proof"]["report"]["value"], "1")
        self.assertEqual(first["proof"]["records"][0]["to"], self.ticket["link"])
        self.ask_file_for_reply_time()
        for n in (7, 10):
            self.upload(n)
            self.act(self.paper, "receive", dict(decision="return", message="Check totals"))
        during = self.assistant_query("工单文件退补次数按客户")
        self.assertEqual(during["report"]["value"], "2")
        self.assertEqual(during["report"]["matched"], 1)
        self.assertEqual(len(during["records"]), 1)
        self.assertIn("include=positive", during["report"]["matching"])
        self.assertIn(self.open_count(self.paper).number, during["records"][0]["note"])
        self.assertEqual(self.assistant_query("等待客户交件的工单")["report"]["value"], "1")
        self.upload(11)
        self.accepted()
        data = self.call("get", "performance", dict(report="cases"))
        vals = data["current"]["measures"]
        self.assertEqual(vals["response"]["value"], "2.50")
        self.assertEqual(vals["total"]["value"], "1")
        self.assertEqual(vals["originals"]["value"], "0")
        self.assertEqual(vals["check"]["value"], "1")
        self.assertEqual(vals["corrective"]["value"], "2")
        self.assertEqual(vals["duties"]["value"], "8")
        self.assertEqual(vals["handovers"]["value"], "0")

    def assistant_query(self, question):
        return self.call("post", "assist", dict(question=question))["proof"]

    def ask_file_for_reply_time(self):
        self.ask()
        e = CaseEvent.objects.get(kind="paper_request")
        ServiceCase.objects.update(created_at=e.created_at - timedelta(hours=2, minutes=30))
        answer = self.assistant_query("门户首复时长按负责人")
        self.assertEqual(answer["report"]["value"], "2.50")
        self.assertEqual(self.assistant_query("未首复工单")["report"]["value"], "0")
