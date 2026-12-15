# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from ops.explore.models import BusinessConcept
from ops.facts.models import FactRevision
from ops.models import Audit, Task
from ops.teamwork.models import DeskSeat, DeskTeam

from .test_actions import Act
from .test_explore import ExploreCase, cond

TITLE = "低质量业务"


class Concepts(Act, ExploreCase):
    def setUp(self):
        super().setUp()
        self.thresholds = dict(
            kind="shipments",
            columns=["number", "customer.terms_days", "margin_pct", "actual_profit"],
            definition=dict(
                where=dict(
                    all=[
                        cond("margin_pct", "lt", "3"),
                        cond("customer.terms_days", "gt", 60),
                        cond("stage", "ne", "cancelled"),
                    ]
                ),
                metrics=["sum:actual_profit", "avg:margin_pct"],
            ),
        )
        self.customer = self.call(
            "patch",
            f"customers/{self.customer['id']}",
            dict(terms_days=61),
            version=self.customer["version"],
        )

    def example(self):
        i, _, _ = self.business("AT2999", gross="980.01")
        self.business("AT3", gross="980")
        self.business("OTHER", gross="975")
        return self.jobs[i]

    def proposal(self, view=None, row=None, **kw):
        view = view or self.thresholds
        params = dict(
            dict(
                title=TITLE,
                summary="毛利率低于 3% 且客户账期超过 60 天",
                digest=self.explore(view)["digest"],
                view=view,
            ),
            **kw,
        )
        return self.preview(
            "concepts.publish" if row else "concepts.create", row, params, channel="human"
        )

    def issue_term(self, **kw):
        plan = self.proposal(**kw)
        self.assertFalse(BusinessConcept.objects.exists())
        self.assertIn("parameters", plan["impact"][0]["changes"])
        self.assertEqual(self.confirm(plan), self.confirm(plan))
        return self.call("get", "concepts")["results"][0]

    def ask_named(self, text="查询低质量业务", status=200):
        return self.call("post", "assist", dict(question=text, work={}), status)

    def test_quoted_customer_reaches_the_report_even_with_a_matching_definition(self):
        self.example()
        self.issue_term(title=self.party)
        for name in (f"客户“{self.party}”", f"客户「{self.party}」"):
            result = self.ask_named(f"本月{name}的空运票量")
            self.assertNotIn("interaction", result)
            self.assertEqual(
                result["proof"]["report"]["scope"]["f_customer"], str(self.customer["id"])
            )
        self.assertIn("interaction", self.ask_named(f"查询“{self.party}”"))
        self.assertIn("interaction", self.ask_named(f"查看企业口径「{self.party}」"))

    def test_report_defaults_to_a_currency_in_the_matching_cohort(self):
        job = self.example()
        for i in range(8):
            self.charge(currency="EUR", item=f"Other country {i}")
        term = self.issue_term()
        token = f"{term['id']}.1"
        result = self.report("profit", by="created", concept=token)
        self.assertEqual(result["scope"]["currency"], "USD")
        self.assertEqual(result["current"]["count"], 1)
        self.assertIn(job["number"], str(result["results"]))
        explicit = self.report("profit", by="created", concept=token, currency="EUR")
        self.assertEqual(explicit["scope"]["currency"], "EUR")
        self.assertEqual(explicit["current"]["count"], 0)

    def test_strict_thresholds_followups_reports_and_export(self):
        job = self.example()
        term = self.issue_term()
        token = f"{term['id']}.1"
        data = self.ask_named()
        self.assertIn("低质量业务 · v1", data["answer"])
        self.assertEqual(data["sources"][0]["number"], job["number"])
        self.assertEqual(
            data["interaction"]["result"]["counts"],
            dict(population=5, matched=1, missing=2, excluded=2),
        )
        self.assertEqual(
            self.ask_named("今年的空运出口《低质量业务》")["interaction"]["result"]["counts"][
                "matched"
            ],
            1,
        )
        self.assertEqual(
            self.ask_named("列出海运《低质量业务》")["interaction"]["result"]["counts"]["matched"],
            0,
        )
        self.ask_named("查找《低质量业务》并且不支持的条件", 400)
        self.ask_named("查找《未注册口径》", 400)
        scoped = self.explore(term["view"])
        self.assertEqual(
            Decimal(scoped["totals"]["sum:actual_profit"][0]["value"]), Decimal("29.99")
        )
        self.assertEqual(scoped["rows"][0]["id"], job["id"])
        self.assertEqual(scoped["rows"][0]["values"]["customer.terms_days"], 61)
        for report in ("volume", "service", "profit"):
            args = dict(concept=token, by="created")
            result = self.report(report, **args)
            self.assertEqual(result["current"]["count"], 1)
            self.assertEqual(result["scope"]["concept"], token)
            self.assertEqual(result["concept"]["counts"]["matched"], 1)
            self.assertIn(job["number"], str(result["results"]))
        self.report("quotes", 400, concept=token)
        self.report("volume", 400, concept="1")
        self.report("volume", 409, concept=f"{term['id']}.2")
        query = {
            **result["scope"],
            **result["selection"],
            "export": "xlsx",
            "digest": result["digest"],
        }
        book = self.client.get("/api/performance/", query)
        self.assertEqual(book.status_code, 200)
        wb = load_workbook(BytesIO(b"".join(book.streaming_content)))
        self.assertIn(TITLE, str(list(wb.worksheets[0].values)))
        self.call(
            "patch",
            f"customers/{self.customer['id']}",
            dict(terms_days=60),
            version=self.customer["version"],
        )
        self.assertEqual(self.explore(term["view"])["counts"]["matched"], 0)
        self.assertEqual(self.client.get("/api/performance/", query).status_code, 409)

    def test_confirmation_uniqueness_access_and_preserved_earlier_version(self):
        plan = self.proposal()
        self.confirm(plan, 400, confirm=False)
        self.air()
        self.confirm(plan, 409)
        term = self.issue_term()
        self.assertEqual(self.call("get", "concepts", dict(kind="bills"))["results"], [])
        self.use(self.member("ops"), self.workspace)
        self.assertEqual(self.call("get", "concepts")["results"], [])
        self.preview("concepts.create", None, {}, 403)
        self.explore(term["view"], 404)
        self.explore(dict(term["view"], columns=["number"]), 404)
        self.use(self.owner, self.remote)
        self.explore(term["view"], 404)
        self.use(self.owner, self.workspace)
        revise = self.proposal(row=term, title="低毛利长账期")
        other = self.proposal(row=term, title="复核")
        self.preview("concepts.create", None, plan["arguments"], 409)
        self.preview(
            "concepts.create",
            None,
            {**plan["arguments"], "view": term["view"], "title": "复制"},
            400,
        )
        self.confirm(revise)
        self.confirm(other, 409)
        self.explore(term["view"], 409)
        history = self.call("get", f"evidence/concepts/{term['id']}", dict(at=1, compare=2))
        self.assertEqual(history["current"]["title"], "低毛利长账期")
        self.assertIn(TITLE, str(history["selected"]))
        self.assertEqual(len(history["versions"]), 2)
        self.assertEqual(FactRevision.objects.filter(resource="businessconcept").count(), 2)
        retire = self.preview("concepts.retire", dict(term, version=2), dict(reason="Replaced"))
        self.confirm(retire)
        self.assertFalse(self.call("get", "concepts")["results"])
        self.explore(term["view"], 404)

    def test_revoked_team_hides_views_snapshots_and_turns(self):
        self.call(
            "post",
            "teams",
            dict(
                name="Recovery",
                minutes=50,
                urgent=25,
                seats=[dict(member=self.staff.pk, capacity=3)],
            ),
        )
        team = DeskTeam.objects.get()
        term = self.issue_term(team=team.pk, roles=["accountant"])
        self.use(self.member("finance"), self.workspace)
        self.assertFalse(self.call("get", "concepts")["results"])
        self.use(self.peer, self.workspace)
        view = term["view"]
        data = self.ask_named()
        thread = "threads/" + data["work"]["uid"]
        report = self.report("volume", concept=f"{term['id']}.1")
        follow = self.call(
            "post",
            "assist",
            dict(question="按客户分组", context=report["question_context"], work={}),
        )
        self.assertIn(TITLE, follow["answer"])
        self.assertEqual(follow["proof"]["report"]["scope"]["concept"], report["scope"]["concept"])
        self.create("performance/views", dict(title="Relevant", params=report["scope"]))
        saved = self.create(
            "views/library",
            dict(
                action="create",
                title="Selected",
                view=view,
                digest=self.explore(view)["digest"],
                keep=True,
                confirm=True,
            ),
        )
        path = "views/library/" + saved["uid"]
        self.call("get", path, dict(snapshot=1))
        self.assertIn(TITLE, str(self.call("get", thread)["turns"]))
        DeskSeat.objects.filter(member=self.staff).update(active=False)
        self.assertFalse(self.call("get", "performance/views")["results"])
        self.assertFalse(self.call("get", "concepts")["results"])
        self.report("volume", 404, concept=report["scope"]["concept"])
        self.call("get", path, dict(snapshot=1), 404)
        self.explore(view, 404)
        restored = self.call("get", thread)
        replay = self.call("get", "threads/" + follow["work"]["uid"])
        self.assertTrue(replay["turns"][0]["restricted"])
        self.assertTrue(restored["view_restricted"])
        self.assertNotIn(TITLE, str(restored["turns"]))

    def test_derived_indicator_and_guarded_assignment(self):
        job = self.example()
        raw = self.thresholds
        raw["definition"]["calculations"] = [
            dict(
                key="calc_cost",
                title="成本率",
                op="ratio",
                left="actual_cost",
                right="actual_revenue",
            )
        ]
        raw["definition"]["metrics"].append("avg:calc_cost")
        raw["columns"].append("calc_cost")
        term = self.issue_term()
        view = term["view"]
        q = self.explore(view)
        self.assertEqual(q["totals"]["avg:calc_cost"][0]["value"], "97.001")
        params = dict(
            shipment=job["id"],
            title="Review contract",
            owner=self.staff.pk,
            due_on=self.date(1),
            concept=dict(view=view, digest=q["digest"]),
        )
        self.preview("tasks.create", None, dict(params, shipment=self.jobs[0]["id"]), 409)
        plan = self.preview("tasks.create", None, params, channel="workflow")
        self.assertFalse(Task.objects.exists())
        self.air("NEW")
        self.confirm(plan, 409)
        self.assertFalse(Task.objects.exists())
        params["concept"]["digest"] = self.explore(view)["digest"]
        plan = self.preview("tasks.create", None, params, channel="workflow")
        self.assertEqual(self.confirm(plan), self.confirm(plan))
        self.assertEqual(Task.objects.get().shipment_id, job["id"])
        self.assertEqual(
            Audit.objects.get(action="concept_review").changes["concept"]["version"], 1
        )
        self.preview("tasks.create", None, params, 409)
