# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Client service requests involving a required original across two roles."""

from datetime import timedelta
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile

from ops.care.models import CaseEvent, ServiceCase
from ops.models import Document, Task
from ops.ownership.sync import bootstrap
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

    def consult(self, question, previous=None, status=200, **kw):
        if previous:
            kw["context"] = previous["proof"]["context"]
        return self.call("post", "assist", dict(question=question, **kw), status)

    def test_service_question_follows_the_live_duty_to_a_replacement_and_back(self):
        self.ask()
        c = ServiceCase.objects.get()
        paper = PaperRequest.objects.get()
        task = self.open_count(self.paper)
        task.owner = self.worker
        task.save()
        # This fixture imports task state directly outside the business journal.
        bootstrap(task.workspace_id, force=True)
        answer = self.consult(self.job["number"] + " 客户工单还在等谁？")
        self.assertEqual(
            answer["proof"]["service"], {"active": 1, "customer": 1, "office": 0, "late": 0}
        )
        self.assertEqual(answer["proof"]["shipment"], self.job["id"])
        self.assertIn(c.number, answer["answer"])
        self.assertIn("装箱单", answer["answer"])
        self.assertIn(self.operator.username, str(answer["proof"]["rows"]))
        self.assertNotIn("Box totals by SKU", str(answer))
        self.assertIn("待客户", str(answer))
        focused = self.consult(c.number, answer)
        self.assertEqual(focused["proof"]["to"], self.ticket["link"])
        self.assertIn(self.paper["link"], str(focused["proof"]["rows"]))
        self.assertIn("/tasks/" + str(task.pk), str(focused))
        self.assertIn(self.when, str(focused))
        self.assertIn(str(paper.due), str(focused))
        self.upload(9)
        current = self.consult("现在呢？", focused)
        self.assertTrue(current["proof"]["changed"])
        self.assertEqual(current["proof"]["service"]["office"], 1)
        self.assertIn("待核收", current["answer"])
        self.assertNotIn("Packages", str(current))
        self.assertNotIn("test.txt", str(current))
        self.assertNotIn("/tasks/" + str(task.pk) + "'", str(current["proof"]["rows"]))
        self.assertFalse(self.consult("refresh", current, lang="en")["proof"]["changed"])
        self.act(self.paper, "receive", dict(decision="return", message="A sensitive message"))
        rework = self.consult(paper.number.lower(), lang="en")
        self.assertIn("Correction", str(rework))
        self.assertIn("Packing list", str(rework))
        self.assertNotIn("A sensitive message", str(rework))
        self.assertEqual(rework["proof"]["to"], self.paper["link"])
        self.upload(11)
        d = self.accepted()
        filed = self.consult("有变化吗", rework)
        self.assertIn("V2", str(filed))
        self.assertIn("/documents/" + str(d.pk), str(filed))
        self.assertIn("待复核", str(filed))
        self.assertEqual(filed["proof"]["attention"]["to"], f"/documents/{d.pk}")
        self.call(
            "post",
            f"documents/{d.pk}/review",
            dict(fields=d.fields, note="Private review"),
            version=d.version,
        )
        d.refresh_from_db()
        verified = self.consult("Who is handling this?", filed, lang="en")
        self.assertTrue(verified["proof"]["changed"])
        self.assertIn("Reviewed", str(verified))
        self.assertEqual(verified["proof"]["attention"]["to"], self.ticket["link"])
        self.assertNotIn("Private review", str(verified))
        self.act(self.ticket, "file-check", dict(self.proof, edition=f"{d.number} V{d.version}"))
        next_step = self.consult("再查一次", verified)
        self.assertIn("待受理", str(next_step))
        self.assertEqual(next_step["proof"]["service"]["office"], 1)
        self.assertNotIn("待核收", str(next_step))
        transit = self.consult("运输进度", next_step)
        self.assertTrue(transit["proof"]["tracking"])
        self.assertEqual(transit["proof"]["shipment"], self.job["id"])
        self.assertIn("/tasks/" + str(self.open_count(self.ticket).pk), str(next_step))

    def test_service_questions_respect_paper_rights_and_reject_mixed_scopes(self):
        self.ask()
        c = ServiceCase.objects.get()
        p = PaperRequest.objects.get()
        branch = self.consult(c.number)
        self.consult(c.number + " " + p.number, status=400)
        self.consult(c.number + " VB2600039", status=400)
        self.consult(c.number + " " + self.make()["number"], status=400)
        self.consult("SR990123456789", status=404)
        self.consult("CP990123456789", status=404)
        self.consult("本月所有工单 " + c.number, status=400)
        self.use(self.owner, self.remote)
        self.consult("再查一次", branch, 403)
        self.consult(c.number, status=404)
        self.consult(p.number, status=404)
        self.use(self.member("sales"), self.workspace)
        self.consult("再查一次", branch, 403)
        self.consult(p.number, status=403)
        limited = self.consult(c.number)
        self.assertIn(c.number, str(limited))
        for fact in (p.number, self.paper["link"], "装箱单", "Box totals"):
            self.assertNotIn(fact, str(limited))
        self.use(self.member("viewer"), self.workspace)
        self.consult(c.number, status=403)
        self.consult("客户工单", shipment=self.job["id"], status=403)
        self.use(self.member("auditor"), self.workspace)
        result = self.consult("请替我核收 " + p.number)
        self.assertIn("未办理", result["answer"])
        self.assertEqual(ServiceCase.objects.get().state, "file")
        self.assertEqual(PaperRequest.objects.get().state, "requested")

    def test_service_question_keeps_an_unlinked_file_once_and_rechecks_team_deadline(self):
        from django.utils import timezone

        self.ask()
        self.post(
            "papers",
            dict(
                shipment=self.job["id"],
                kind="invoice",
                file=SimpleUploadedFile("Original.txt", b"Secret invoice text"),
            ),
            201,
            version=self.job["version"],
            format="multipart",
        )
        pending = PaperRequest.objects.get(case=None)
        link = f"/work/client-papers/{pending.pk}"
        Task.objects.filter(work_link=link, completed_at=None).update(
            target_at=timezone.now() - timedelta(minutes=5)
        )
        result = self.consult(
            "Who is waiting on customer documents?", shipment=self.job["id"], lang="en"
        )
        data = result["proof"]
        self.assertEqual(data["service"], dict(active=2, customer=1, office=1, late=1))
        self.assertIn(pending.number, data["rows"][0]["label"])
        self.assertIn("Overdue", str(data["rows"][0]))
        self.assertNotIn("Secret invoice text", str(result))
        selected = self.consult(pending.number, result)
        self.assertEqual(selected["proof"]["to"], link)
        self.assertIn("商业发票", str(selected))
        self.assertEqual(selected["proof"]["service"]["active"], 1)
        self.act(dict(link=link), "receive", dict(decision="accept", message="Filed"))
        after = self.consult("刷新", selected)
        self.assertEqual(after["proof"]["service"]["active"], 0)
        self.assertTrue(after["proof"]["changed"])
        self.assertIn("已核收", str(after))
        remaining = self.consult("这票所有工单和补件", after)
        self.assertEqual(remaining["proof"]["service"]["active"], 1)
        self.assertNotIn(pending.number, str(remaining))

    def test_old_file_reference_distinguishes_archive_from_current_follow_up(self):
        self.ask()
        old = PaperRequest.objects.get()
        self.upload(7)
        doc = self.accepted()
        initial = self.consult(old.number)
        self.call(
            "post",
            f"documents/{doc.pk}/archive",
            dict(reason="Internal filing"),
            version=doc.version,
        )
        doc.refresh_from_db()
        still = self.consult("刷新", initial)
        self.assertIn("已归档", str(still))
        self.assertNotIn("Internal filing", str(still))
        self.assertEqual(still["proof"]["attention"]["to"], self.ticket["link"])
        self.act(
            self.ticket, "file-check", dict(self.proof, edition=f"{doc.number} V{doc.version}")
        )
        self.ask()
        fresh = PaperRequest.objects.latest("pk")
        inspected = self.consult("再查一次", still)
        self.assertTrue(inspected["proof"]["changed"])
        self.assertEqual(inspected["proof"]["attention"]["to"], f"/work/client-papers/{fresh.pk}")
        self.assertEqual(inspected["proof"]["to"], f"/work/client-papers/{old.pk}")
        self.assertIn("后续补件", str(inspected))
        self.assertIn(fresh.number, str(inspected))
        job = self.consult("这票所有工单和补件", inspected)
        self.assertEqual(job["proof"]["service"]["active"], 1)
        self.assertNotIn(old.number, str(job))
        self.assertNotIn(doc.number, str(job))

    def test_service_refresh_rechecks_the_operator_and_the_current_account_assignment(self):
        self.ask()
        selected = PaperRequest.objects.get()
        task = self.open_count(self.paper)
        task.owner = self.worker
        task.save()
        # This fixture imports task state directly outside the business journal.
        bootstrap(task.workspace_id, force=True)
        before = self.consult(selected.number)
        self.assertIn(self.worker.user.username, str(before))
        self.worker.active = False
        self.worker.save()
        after = self.consult("刷新", before)
        self.assertTrue(after["proof"]["changed"])
        self.assertIn("分派负责人", str(after))
        self.assertIn(self.owner.username, str(after))
        self.assertNotIn(self.worker.user.username, str(after))
        self.worker.active = True
        self.worker.save()
        self.use(self.operator, self.workspace)
        own = self.consult(selected.number)
        self.worker.role = "sales"
        self.worker.save()
        self.consult("再查一次", own, 403)
        self.consult(selected.number, status=403)

    def test_only_a_specific_shipment_or_file_can_select_service_from_the_report(self):
        self.ask()
        job = self.job
        report = self.consult("当前未结工单按客户")
        self.assertEqual(report["proof"]["report"]["scope"]["report"], "cases")
        reference = ServiceCase.objects.get().number
        scoped = self.consult(reference, report)
        self.assertEqual(scoped["proof"]["shipment"], job["id"])
        self.assertNotIn("report", scoped["proof"])
        check = self.consult("这票所有工单和补件", scoped)
        self.assertIn(reference, str(check["proof"]["rows"]))
        unexpected = self.consult("All open cases on this shipment", check, lang="en")
        self.assertFalse(unexpected["proof"]["changed"])
        self.assertEqual(unexpected["proof"]["service"]["active"], 1)
        self.consult(job["number"] + " 工单按负责人", status=400)
        self.consult("this month " + reference, status=400)
        billing = self.consult("这票所有收付", check)
        self.assertNotIn("service", billing["proof"])
        self.assertIn("没有直接分摊的有效费用", billing["answer"])
        self.assertIn(job["number"], billing["answer"])

    def recheck(self, plan):
        return self.call("get", f"briefs/{plan['id']}/changes")

    def test_plan_rechecks_service_responsibility_and_latest_original_before_confirming(self):
        from .test_impact import Impact

        plan = self.create("briefs", dict(shipment=self.job["id"]))
        ticket = ServiceCase.objects.get()
        self.assertEqual(self.recheck(plan)["status"], "current")
        self.ask()
        pending = PaperRequest.objects.get()
        change = self.recheck(plan)
        self.assertEqual(change["status"], "expired")
        self.assertTrue(
            any(r["kind"] == "service" and r["ref"] == ticket.number for r in change["rows"])
        )
        self.assertIn("service", {v["purpose"] for v in change["impacts"]})
        self.assertEqual([t["to"] for t in change["duties"]], [self.paper["link"]])
        self.assertNotIn("Box totals", str(change))
        self.assertTrue(change["token"])
        self.upload(11)
        Impact.follow(self, plan, change, 409)
        receipt = self.recheck(plan)
        row = next(r for r in receipt["rows"] if r["kind"] == "submission")
        self.assertIn("装箱单", row["after"][0])
        self.assertIn("V1", row["after"][0])
        self.assertTrue(row["alert"])
        self.assertEqual(row["ref"], pending.number)
        self.assertIn("documents", {v["purpose"] for v in receipt["impacts"]})
        self.assertEqual(row["to"], self.paper["link"])
        refreshed = Impact.follow(self, plan, receipt)
        self.assertNotIn("_watch", refreshed["brief"])
        self.assertEqual(self.recheck(refreshed)["status"], "current")
        duty = self.open_count(self.paper)
        # The selected owner changes outside the shipment record.
        duty.owner = self.worker
        duty.version += 1
        duty.save()
        reassigned = self.recheck(refreshed)
        self.assertEqual(reassigned["status"], "expired")
        self.assertIn(self.worker.user.username, str(reassigned["rows"]))
        self.act(self.paper, "receive", dict(decision="return", message="Internal test return"))
        self.upload(12)
        submitted = self.recheck(refreshed)
        current = next(r for r in submitted["rows"] if r["kind"] == "submission")
        self.assertIn("V2", current["after"][0])
        self.assertIn("V1", current["before"][0])
        self.assertNotIn("Internal test return", str(submitted))
        self.assertTrue(refreshed["brief"]["actions"])
        self.call(
            "post",
            f"briefs/{refreshed['id']}/execute",
            dict(choice=refreshed["brief"]["actions"][0]["key"]),
            409,
            refreshed["version"],
        )
        fresh = Impact.follow(self, refreshed, submitted)
        d = self.accepted()
        self.open_count(self.ticket)
        final = self.recheck(fresh)
        self.assertEqual([v["to"] for v in final["duties"]], [self.ticket["link"]])
        handoff = next(r for r in final["rows"] if r["kind"] == "submission")
        self.assertIn(d.number, str(handoff))
        self.assertIn("Pending review", str(handoff))
        self.assertNotIn("Packages", str(handoff))
        self.assertNotIn("test.txt", str(handoff))
        review = Impact.follow(self, fresh, final)
        self.assertFalse(any(v["code"] == "verify" for v in review["brief"]["actions"]))
        another = self.create(
            "documents", dict(shipment=self.job["id"], kind="other", text="Independent review")
        )
        job = self.call("get", f"shipments/{self.job['id']}")
        verify = next(v for v in job["followups"] if v["code"] == "verify")
        self.assertIn(another["number"], verify["notes"])
        self.assertNotIn(d.number, verify["notes"])
        self.open_count(self.ticket)

    def test_live_plan_limits_file_differences_per_role_and_uses_the_original_task(self):
        self.ask()
        sales = self.member("pricing")
        self.use(sales, self.workspace)
        plan = self.create("briefs", dict(shipment=self.job["id"]))
        self.use(self.owner, self.workspace)
        self.upload(45)
        held = self.recheck(plan)
        self.assertIn(self.paper["link"], str(held))
        self.assertEqual(len(held["duties"]), 1)
        self.use(sales, self.workspace)
        private = self.recheck(plan)
        self.assertNotIn(self.paper["link"], str(private))
        self.assertNotIn("装箱单", str(private))
        self.assertNotIn("Box totals", str(private))
        self.assertNotIn(PaperRequest.objects.get().number, str(private))
        self.assertFalse(any(i["kind"] == "submission" for i in private["rows"]))
        self.assertIn(self.ticket["link"], str(private))
        self.assertEqual(private["duties"], [])
        self.open_count(self.paper)
