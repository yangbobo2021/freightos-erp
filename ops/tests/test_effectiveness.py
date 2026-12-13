# SPDX-FileCopyrightText: 2026 yangbobo2021
from io import BytesIO

from openpyxl import load_workbook

from ops.models import Membership, Milestone, Shipment

from .base import BusinessCase
from .test_results import EvaluationSetup


class RecommendationReport(EvaluationSetup, BusinessCase):
    def data(self, **kw):
        return self.call("get", "performance", dict(report="advice", **kw))

    def post(self, p, op, **kw):
        return self.call(
            "post", f"briefs/{p['id']}/{op}", kw, 201 if op == "replan" else 200, p["version"]
        )

    def test_decision_denominators_and_different_outcomes_by_strategy(self):
        self.request_plan()
        p = self.request_plan()
        updated = self.post(
            p, "replan", **(p["inputs"] | dict(strategy="speed")), reason="Customer requires sooner"
        )
        self.post(updated, "decline", reason="Agency rate pending")
        self.execute(self.request_plan(), 1, reason="Allow more transit time")
        task = self.execute(self.create("briefs", dict(text="空运出口 PVG JFK")))
        self.call(
            "post", f"tasks/{task['task']}/complete", dict(resolution="Called shipper"), 200, 1
        )
        other = self.execute(self.create("briefs", dict(text="空运出口 CAN FRA")))
        self.post(other, "withdraw", reason="Client changed request")
        report = self.data(group="selection", metric="adoption")
        values = report["current"]["measures"]
        self.assertEqual(report["current"]["count"], 6)
        self.assertEqual(values["proposed"]["value"], "6")
        self.assertEqual(values["adoption"]["n"], 4)
        self.assertEqual(values["adoption"]["value"], "25.00")
        self.assertEqual(values["tasks"]["value"], "1")
        self.assertEqual(values["completion"]["value"], "100.00")
        self.assertEqual(values["applied"]["value"], "2")
        self.assertEqual(values["conversion"]["n"], 1)
        self.assertIsNone(values["on_time"]["value"])
        self.assertIsNone(values["met"]["value"])
        self.assertEqual(self.data(f_strategy="speed")["current"]["count"], 1)
        self.assertEqual(self.data(by="selected")["current"]["count"], 4)
        self.assertEqual(self.data(by="rated")["current"]["count"], 0)
        override = self.data(f_selection="override")["results"]
        self.assertEqual(len(override), 1)
        self.assertIn("Allow more transit time", str(override))

    def test_direct_conversion_and_late_arrival_are_distinct_from_subjective_feedback(self):
        p = self.execute(self.request_plan())
        p = self.post(p, "feedback", outcome="useful")
        job = self.win(self.quote(p))
        first = self.assess(p, self.view(p))
        self.assess(p, first, "partial", correction=True)
        self.assertEqual(self.data(by="rated")["current"]["count"], 1)
        result = self.data(f_mode="air", f_customer=self.c["id"])
        m = result["current"]["measures"]
        self.assertEqual(m["adoption"]["value"], "100.00")
        self.assertEqual(m["conversion"]["value"], "100.00")
        self.assertEqual(m["useful"]["value"], "100.00")
        self.assertEqual(m["settled"]["value"], "0.00")
        self.assertEqual(m["met"]["value"], "0.00")
        self.assertEqual(m["met"]["n"], 1)
        self.assertEqual(m["on_time"]["n"], 0)
        j = Shipment.objects.get(pk=job["id"])
        j.quote.timing = {**j.quote.timing, "requested": self.on(-2)}
        j.quote.save(update_fields=["timing"])
        Milestone.objects.create(
            workspace=self.workspace,
            shipment=j,
            stage="arrived",
            occurred_on=self.on(),
            actor=Membership.objects.get(workspace=self.workspace, user=self.owner),
            evidence="Arrival register",
        )
        live = self.data(group="assessment", segment="partial")
        self.assertEqual(live["selected"]["count"], 1)
        v = live["selected"]["measures"]
        self.assertEqual(v["late_days"]["value"], "2.00")
        self.assertEqual(v["on_time"]["value"], "0.00")
        self.assertEqual(v["open_balance"]["value"], "1")
        self.assertIn(f"/shipments/{j.pk}", str(live["results"]))
        self.assertEqual(live["results"][0]["href"], f"/studio/{p['id']}")
        j.stage = "cancelled"
        j.save(update_fields=["stage"])
        m = self.data()["current"]["measures"]
        self.assertEqual(m["cancelled"]["value"], "1")
        self.assertIsNone(m["on_time"]["value"])
        self.assertIsNone(m["settled"]["value"])
        self.assertEqual(m["won"]["value"], "1")

    def test_private_report_preserves_role_filter_and_workbook_evidence(self):
        p = self.execute(self.request_plan(), 1, reason="=Carrier approved")
        raw = self.data(f_selection="override", group="strategy")
        opt = dict(
            **raw["scope"], **raw["selection"], lang="en", export="xlsx", digest=raw["digest"]
        )
        output = self.client.get("/api/performance/", opt)
        self.assertEqual(output.status_code, 200)
        book = load_workbook(BytesIO(b"".join(output.streaming_content)))
        self.assertIn(
            "Alternative chosen", [x.value for row in book["Contributors"].rows for x in row]
        )
        self.assertIn(p["number"], [x.value for x in book["Contributors"]["A"]])
        self.assertTrue(all(c.data_type != "f" for row in book["Evidence"].rows for c in row))
        self.call(
            "post",
            "performance/views",
            dict(title="Private", window="month", params=dict(report="advice"), audience="sales"),
            400,
        )
        self.use(self.owner, self.remote)
        self.assertEqual(self.data()["current"]["count"], 0)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.data()["current"]["count"], 1)
        for role in ("sales", "finance", "pricing", "ops", "viewer"):
            self.use(self.member(role), self.workspace)
            self.assertNotIn(
                "advice",
                [v["key"] for v in self.call("get", "performance", dict(meta=1))["reports"]],
            )
            self.call("get", "performance", dict(report="advice"), 400)
            self.call("get", "performance", opt, 400)
