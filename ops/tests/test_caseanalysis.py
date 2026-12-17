# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from io import BytesIO

from django.utils import timezone
from openpyxl import load_workbook

from ops.care.models import CaseEvent, ServiceCase
from ops.models import Membership, Task

from .test_branches import Comparing, amounts
from .test_care import CaseDesk
from .test_questions import Ask


class CaseAnalysis(Ask, Comparing, CaseDesk):
    def report(self, **opts):
        return self.call("get", "performance", dict(report="cases", **opts))

    def test_deadline_change_does_not_rewrite_the_promised_date_or_hide_rework(self):
        late = self.open(kind="issue", subject="SENSITIVE service request")
        now = timezone.now()
        task = self.task(late)
        yesterday = self.day - timedelta(days=1)
        # Historical intake that has been extended to today's delivery.
        ServiceCase.objects.filter(pk=late["id"]).update(created_at=now - timedelta(hours=38))
        CaseEvent.objects.filter(case_id=late["id"]).update(created_at=now - timedelta(hours=38))
        Task.objects.filter(pk=task.pk).update(
            due_on=yesterday, created_at=now - timedelta(hours=38)
        )
        self.act(late, "ask", dict(evidence="What is missing?", due_on=self.when))
        self.act(late, "reply", dict(evidence="Manifest"))
        self.work(late)
        self.act(late, "finish", dict(decision="dispute", evidence="Wrong reference"))
        self.work(late)
        self.act(late, "finish", self.ack)
        early = self.open(kind="issue", reference="SR2")
        self.work(early)
        self.act(early, "finish", self.ack)
        lost = self.open(kind="question", reference="SR3")
        self.work(lost)
        self.act(lost, "finish", self.ack)
        Task.objects.filter(work_link=lost["link"]).order_by("pk").first().delete()
        void = self.open(kind="change", reference="SR4")
        self.act(void, "void", self.proof)
        opened = self.open(kind="question", reference="SR5")
        self.use(self.service, self.workspace)
        data = self.report(by="resolved", metric="punctual", group="kind")
        m = data["current"]["measures"]
        self.assertEqual(m["punctual"], dict(n=2, value="50.00", sum="1", denominator="2"))
        self.assertEqual(m["unknown"]["value"], "1")
        self.assertEqual(m["withdrawn"]["value"], "1")
        self.assertEqual(m["resolution"]["n"], 3)
        self.assertEqual(m["rework"]["value"], "1")
        self.assertEqual(m["jobs"]["value"], "1")
        self.assertEqual(m["total"]["value"], "4")
        self.assertIsNone(m["response"]["value"])
        self.assertNotIn("SENSITIVE", str(data))
        self.assertNotIn(opened["number"], str(data))
        self.assertIn(late["link"], str(data))
        r = self.ask("近30天工单按期办结率按负责人")
        self.assertEqual(r["proof"]["report"]["value"], "50.00")
        self.assertEqual(len(r["proof"]["records"]), 2)
        issues = self.ask("工单返工次数", r)
        self.assertEqual(issues["proof"]["report"]["value"], "1")
        self.assertEqual([row["to"] for row in issues["proof"]["records"]], [late["link"]])
        self.assertEqual(amounts(self.report(f_kind="issue"))["active"], "0")
        active = self.ask("Open service cases by customer", lang="en")
        self.assertEqual(active["proof"]["report"]["value"], "1")
        self.assertIn(opened["number"], str(active["proof"]["records"]))
        self.use(self.member("viewer"), self.workspace)
        self.call("get", "performance", dict(report="cases"), 400)
        self.assertNotIn(
            "cases", {r["key"] for r in self.call("get", "performance", dict(meta=1))["reports"]}
        )

    def test_new_team_deadline_and_reallocation_count_do_not_duplicate_a_case(self):
        ticket = self.open(kind="question")
        t = self.task(ticket)

        def route_to(name, member):
            team = self.call(
                "post",
                "teams",
                dict(name=name, minutes=960, urgent=75, seats=[dict(member=member, capacity=2)]),
            )
            path = f"teams/{team['id']}/"
            batch = dict(items=[dict(task=t.pk, version=t.version)], reason="Change of shift")
            preview = self.call("post", path + "preview", batch, version=team["version"])
            self.call(
                "post",
                path + "assign",
                dict(batch, digest=preview["digest"]),
                version=team["version"],
            )
            t.refresh_from_db()

        route_to("Case review", self.worker.pk)
        self.assertEqual(amounts(self.report())["handovers"], "0")
        sid = Membership.objects.get(user=self.service).pk
        route_to("Reassignment", sid)
        Task.objects.filter(pk=t.pk).update(target_at=timezone.now() - timedelta(minutes=2))
        dispatcher = Membership.objects.get(user=self.owner, workspace=self.workspace)
        pending = self.report()
        self.assertEqual(pending["groups"][0]["key"], str(dispatcher.pk))
        self.assertEqual(amounts(pending)["handovers"], "1")
        self.assertEqual(
            self.ask("My overdue service cases", lang="en")["proof"]["report"]["value"], "1"
        )
        self.use(self.service, self.workspace)
        self.assertEqual(self.ask("我的逾期工单")["proof"]["report"]["value"], "0")
        self.call("post", f"tasks/{t.pk}/accept", {}, version=t.version)
        self.use(self.owner, self.workspace)
        data = self.report()
        self.assertEqual(data["groups"][0]["key"], str(sid))
        m = amounts(data)
        self.assertEqual((m["active"], m["overdue"], m["handovers"], m["duties"]), ("1",) * 4)
        self.assertIn("/tasks/" + str(t.pk), str(data))
        self.assertEqual(m["office_wait"], "1")
        self.assertEqual(m["unassigned"], "0")
        for language, name, description in (
            ("zh", "客户服务工单 · 任务改派次数", "仅计团队内原负责人更换"),
            ("en", "Customer service cases · Team reassignments", "Team allocations"),
        ):
            response = self.ask(name, lang=language)
            self.assertEqual(response["proof"]["report"]["value"], "1")
            self.assertNotIn(description, response["answer"])
            self.assertIn(description, str(response["proof"]))
        result = self.ask("本月逾期工单按负责人")
        self.assertEqual(result["proof"]["report"]["value"], "1")
        self.assertIn(t.number, result["proof"]["records"][0]["note"])
        self.assertNotIn("Change of shift", str(result))
        mine = self.ask("My overdue service cases", lang="en")
        self.assertEqual(mine["proof"]["report"]["value"], "0")
        self.assertFalse(mine["proof"]["records"])
        self.use(self.service, self.workspace)
        mine = self.ask("我的逾期工单")
        self.assertEqual(mine["proof"]["report"]["scope"]["f_owner"], str(sid))
        self.assertEqual(mine["proof"]["report"]["value"], "1")
        self.use(self.owner, self.workspace)
        self.act(ticket, "ask", dict(evidence="Where?", due_on=self.when))
        after = self.report()
        self.assertEqual(amounts(after)["handovers"], "1")
        self.assertEqual(amounts(after)["customer_wait"], "1")
        self.assertEqual(amounts(after)["duties"], "2")
        self.assertEqual(amounts(after)["overdue"], "0")
        self.assertFalse(self.ask("Overdue service cases", lang="en")["proof"]["records"])

    def test_comparison_counts_cases_without_shipment_or_customer_overlap(self):
        branch = self.branch(zone="Asia/Shanghai")
        self.use(self.owner, branch)
        cust = self.create("customers", dict(name="Acacia Homes"))
        child = self.open(
            kind="question",
            shipment=None,
            customer=cust["id"],
            due_on=str(self.day + timedelta(days=2)),
        )
        self.act(child, "ask", dict(evidence="Where?", due_on=str(self.day + timedelta(days=2))))
        self.use(self.owner, self.workspace)
        self.open(kind="question")
        self.open(kind="issue", reference="B")
        self.assertEqual(amounts(self.report())["active"], "2")
        comp = self.compare(
            self.workspace,
            branch,
            report="cases",
            metric="active",
            from_on=str(self.day - timedelta(days=2)),
            through=str(self.day + timedelta(days=1)),
        )
        current = amounts(comp)
        self.assertEqual(
            (current["total"], current["active"], current["customer_wait"]), ("3", "3", "1")
        )
        self.assertEqual(current["jobs"], "1")
        self.assertIsNone(current["punctual"])
        self.assertIn("3", self.question("按分支看未结工单", comp)["answer"])

    def test_service_workbook_preserves_drilldown_and_avoids_private_notes(self):
        ticket = self.open(kind="question", request="PRIVATE-SUBJECT-EXAMPLE")
        self.open(kind="issue", reference="SR2")
        self.act(ticket, "ask", dict(evidence="PRIVATE-RESPONSE-EXAMPLE", due_on=self.when))
        duty = self.task(ticket)
        self.use(self.service, self.workspace)
        result = self.report(f_job=str(self.job["id"]), metric="customer_wait", include="positive")
        self.assertEqual(result["current"]["count"], 2)
        self.assertEqual(result["selected"]["count"], 1)
        args = dict(
            **result["scope"],
            **result["selection"],
            lang="en",
            digest=result["digest"],
            export="xlsx",
        )
        response = self.client.get("/api/performance/", args)
        self.assertEqual(response.status_code, 200)
        book = load_workbook(BytesIO(b"".join(response.streaming_content)), read_only=True)
        try:
            values = {name: list(book[name].values) for name in book.sheetnames}
            cases = [row for row in values["Contributors"] if row[0] == ticket["number"]]
            self.assertEqual(len(cases), 1)
            self.assertEqual(cases[0][3], ticket["link"])
            self.assertIn(f"/tasks/{duty.pk}", str(values["Evidence"]))
            self.assertNotIn("PRIVATE-", str(values))
        finally:
            book.close()
        self.act(ticket, "reply", self.proof)
        self.assertEqual(self.client.get("/api/performance/", args).status_code, 409)
