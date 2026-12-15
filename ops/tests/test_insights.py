# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

import httpx
from django.test import override_settings

from ops.models import Audit, Shipment
from ops.training import populate

from .base import BusinessCase


class InsightsTests(BusinessCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.workspace.training = True
        cls.workspace.save()
        populate(cls.workspace, cls.owner)

    def test_decisions_search_metrics_and_local_assistant(self):
        data = self.call("get", "overview")
        self.assertEqual(data["active"], 34)
        self.assertGreater(data["sea"], 0)
        self.assertGreater(data["attention"], 5)
        self.assertEqual(data["mail"], 3)
        issues = self.call("get", "decisions")
        mismatch = next(x for x in issues["results"] if x["kind"] == "mismatch")
        self.assertEqual([i["field"] for i in mismatch["issues"]], ["packages"])
        job_id = mismatch["id"]
        body = self.call("post", "assist", {"shipment": job_id, "question": "单证核对"})
        self.assertIn("1300", body["answer"])
        self.assertIn("1228", body["answer"])
        self.assertEqual(body["mode"], "local")
        jobs = self.call("get", "shipments", {"q": mismatch["number"]})
        self.assertEqual(jobs["count"], 1)
        self.assertIn("margin", self.call("get", "analytics")["all"]["USD"])
        search = self.call("get", "search", {"q": mismatch["number"]})
        self.assertEqual(search[0]["id"], job_id)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "overview")["active"], 0)
        self.call("post", "assist", {"shipment": job_id, "question": "状态"}, 404)
        self.assertEqual(self.call("get", "search", {"q": mismatch["number"]}), [])

    @override_settings(OPENAI_API_KEY="unused-in-contract-tests")
    def test_external_model_requires_opt_in_and_preserves_business_data(self):
        job = Shipment.objects.first()
        payload = {"mode": "openai", "shipment": job.pk, "question": "summarize"}
        self.call("post", "assist", payload, 403)
        self.call("post", "team", {"action": "ai", "active": True})
        with patch("ops.assistant.httpx.post") as post:
            request = httpx.Request("POST", "https://api.openai.com/v1/responses")
            post.return_value = httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "Draft response"}],
                        }
                    ],
                },
                request=request,
            )
            result = self.call("post", "assist", payload)
            self.assertEqual(result["answer"], "Draft response")
            self.assertFalse(post.call_args.kwargs["json"]["store"])
            self.assertTrue(Audit.objects.filter(action="model_answer").exists())
            post.return_value = httpx.Response(200, json={"status": "incomplete"}, request=request)
            self.call("post", "assist", payload, 502)
            post.return_value = httpx.Response(503, request=request)
            self.call("post", "assist", payload, 502)
        self.assertEqual(Shipment.objects.get(pk=job.pk).version, job.version)
        self.use(self.member("viewer"), self.workspace)
        self.call("post", "assist", payload, 403)

    def test_actionable_suggestions_have_live_evidence_and_no_implicit_writes(self):
        from ops.models import Task

        issue = next(x for x in self.call("get", "decisions")["results"] if x["kind"] == "mismatch")
        job = issue["id"]
        prompt = {"shipment": job, "question": "跟进什么？"}
        n = Task.objects.count()
        response = self.call("post", "assist", prompt)
        action = next(a for a in response["followups"] if a["code"] == "conflict")
        self.assertIn("1228", action["notes"])
        self.assertEqual(Task.objects.count(), n)
        query = {"shipment": job, "followup": action["key"], "purpose": "followup"}
        draft = self.call("post", "assist", query)
        self.assertEqual(draft["fields"]["title"], action["title"][0])
        self.assertEqual(Task.objects.count(), n)
        data = {
            **query,
            "title": "联系供应商核对数量",
            "notes": draft["fields"]["notes"],
            "due_on": action["due_on"],
        }
        created = self.create("tasks", data)
        self.assertEqual(created["source"], "issue-conflict")
        self.call("post", "tasks", data, 409)
        self.assertEqual(Task.objects.count(), n + 1)
        self.assertEqual(self.call("get", f"tasks/{created['id']}")["title"], data["title"])
        record = self.call("get", f"shipments/{job}")
        self.assertEqual(
            next(a for a in record["followups"] if a["code"] == "conflict")["task"], created["id"]
        )
        self.call("post", f"tasks/{created['id']}/complete", {"resolution": "contacted"}, 200, 1)
        self.call("patch", f"shipments/{job}", {"notes": "updated"}, 200, record["version"])
        self.call("post", "tasks", data, 409)

    @override_settings(OPENAI_API_KEY="unused-in-contract-test")
    def test_assisted_draft_receives_only_the_selected_suggestion(self):
        from ops.models import Task

        problem = next(
            x for x in self.call("get", "decisions")["results"] if x["kind"] == "mismatch"
        )
        job = problem["id"]
        suggestion = self.call("get", f"shipments/{job}")["followups"][0]
        payload = {
            "purpose": "followup",
            "mode": "openai",
            "shipment": job,
            "followup": suggestion["key"],
        }
        self.call("post", "assist", payload, 403)
        self.call("post", "team", {"action": "ai", "active": True})
        count = Task.objects.count()
        with patch(
            "ops.assistant.model_response",
            return_value={"title": "核对装箱单", "notes": "请与发货人复核"},
        ) as model:
            result = self.call("post", "assist", payload)
        self.assertEqual(result["fields"]["title"], "核对装箱单")
        request = Audit.objects.get(action="model_request")
        self.assertEqual(
            (request.changes["source_id"], request.changes["purpose"], request.changes["scope"]),
            (job, "followup", "task"),
        )
        self.assertNotIn(suggestion["notes"], str(request.changes))
        self.assertEqual(
            Audit.objects.get(action="model_result", target=request.pk).changes["status"],
            "returned",
        )
        self.assertEqual(
            model.call_args.args[1], {"title": suggestion["title"][0], "notes": suggestion["notes"]}
        )
        self.assertEqual(Task.objects.count(), count)
        self.use(self.member("viewer"), self.workspace)
        self.call("post", "assist", payload, 403)

    def test_select_by_price_and_time_across_currencies(self):
        from datetime import timedelta

        from django.utils import timezone

        from ops.models import Quote, Rate

        source = Rate.objects.get(
            carrier="LUMEN", origin="CNSHA", destination="DEHAM", equipment="40HQ"
        )

        def alternative(currency, carrier, buy, days, active=True, expired=False):
            return self.create(
                "rates",
                {
                    "currency": currency,
                    "carrier": carrier,
                    "buy": buy,
                    "sell": "2590.10",
                    "equipment": "40HQ",
                    "origin": "CNSHA",
                    "destination": "DEHAM",
                    "transit_days": days,
                    "active": active,
                    "valid_from": str(timezone.localdate() - timedelta(days=8)),
                    "valid_until": str(timezone.localdate() + timedelta(days=-1 if expired else 2)),
                },
            )

        alt = alternative("EUR", "New Line", "1400.88", 31)
        alternative("USD", "Closed Line", "1.00", 1, active=False)
        alternative("USD", "Expired Line", "2.00", 1, expired=True)
        query = {"question": "上海到汉堡 2 个 40HQ，哪家最便宜，哪家最快？"}
        before = Quote.objects.count()
        result = self.call("post", "assist", query)
        self.assertEqual(Quote.objects.count(), before)
        self.assertEqual(len(result["offers"]), 3, result)
        self.assertEqual({x["id"] for x in result["sources"]}, {x["id"] for x in result["offers"]})
        by_id = {r["id"]: r for r in result["offers"]}
        self.assertEqual(by_id[alt["id"]]["buy_total"], "2801.76")
        self.assertTrue(by_id[alt["id"]]["fastest"] and by_id[alt["id"]]["cheapest"])
        self.assertEqual(by_id[source.id]["buy_total"], "4180.00")
        self.assertTrue(by_id[source.id]["cheapest"])
        self.assertEqual(by_id[source.id]["days_saved"], 3)
        self.assertEqual(self.call("post", "assist", {"question": "运价 40HQ"})["offers"], [])
        single = self.call(
            "post",
            "assist",
            {"question": "Compare rates Shanghai to Hamburg EUR 40HC", "lang": "en"},
        )
        self.assertFalse(single["offers"][0]["known_quantity"])
        self.assertEqual(len(single["offers"]), 1)
        self.call("patch", f"rates/{source.pk}", {"sell": "2600.00"}, version=1)
        quote = {
            k: by_id[source.id][k]
            for k in (
                "origin",
                "destination",
                "carrier",
                "quantity",
                "equipment",
                "currency",
                "buy",
                "sell",
                "valid_until",
            )
        }
        quote.update(rate=source.id, rate_version=1, customer=Shipment.objects.first().customer_id)
        self.call("post", "quotes", quote, 400)
        self.use(self.owner, self.remote)
        self.assertFalse(self.call("post", "assist", query)["offers"])

    @override_settings(OPENAI_API_KEY="unused-in-contract-tests")
    def test_explicit_job_overrides_context_and_limits_email_facts(self):
        first, second = list(Shipment.objects.filter(consol__isnull=False).order_by("id")[:2])
        self.call("post", "team", {"action": "ai", "active": True})
        payload = {
            "question": "请给" + second.number + "写邮件，通知客户进度",
            "shipment": first.pk,
            "mode": "openai",
        }
        with patch("ops.assistant.model_response", return_value="Draft") as invoke:
            response = self.call("post", "assist", payload)
        self.assertEqual(response["sources"][0]["id"], second.pk)
        event = Audit.objects.get(action="model_request")
        self.assertEqual(
            (event.changes["source_id"], event.changes["purpose"], event.changes["scope"]),
            (second.pk, "answer", "notice"),
        )
        self.assertNotIn(second.number, str(event.changes))
        sent = invoke.call_args.args[1]["records"]
        self.assertEqual(
            set(sent), {"number", "origin", "destination", "stage", "sailing", "milestones"}
        )
        self.assertEqual(set(sent["sailing"]), {"vessel", "voyage", "etd", "eta"})
        for event in sent["milestones"]:
            self.assertEqual(set(event), {"stage", "occurred_on"})
        self.call("post", "assist", {"question": first.number + "和" + second.number}, 400)
        self.use(self.owner, self.remote)
        self.call("post", "assist", {"question": "询问" + second.number + "的进度"}, 404)

    def test_operations_and_viewer_do_not_receive_structured_commercial_data(self):
        import re

        from ops.models import Charge, Quote

        jobs = list(Shipment.objects.filter(workspace=self.workspace).order_by("pk")[:2])
        quotes = list(Quote.objects.filter(workspace=self.workspace).order_by("pk")[:2])
        self.assertEqual((len(jobs), len(quotes)), (2, 2))
        charges = list(Charge.objects.filter(shipment__in=jobs).order_by("pk"))
        self.assertCountEqual(
            [(c.shipment_id, c.direction) for c in charges],
            [(j.pk, d) for j in jobs for d in ("AR", "AP")],
        )
        amounts = {}
        for j in jobs:
            values = {c.direction: c.amount for c in charges if c.shipment_id == j.pk}
            amounts[j.pk] = (values["AR"], values["AP"], values["AR"] - values["AP"])
        self.assertNotEqual(amounts[jobs[0].pk], amounts[jobs[1].pk])

        def no_money(obj):
            if isinstance(obj, dict):
                for k, value in obj.items():
                    if k.lower() in (
                        "ar",
                        "ap",
                        "profit",
                        "margin",
                        "charges",
                        "revenue",
                        "cost",
                        "buy",
                        "sell",
                        "price",
                        "amount",
                        "totals",
                        "rates",
                    ):
                        self.assertIn(value, ({}, [], None, ""), k)
                    no_money(value)
            elif isinstance(obj, list):
                for v in obj:
                    no_money(v)

        actor = self.owner
        for role in ("sales", "finance"):
            self.use(self.member(role), self.workspace)
            self.assertTrue(self.call("get", "overview")["totals"])
            self.assertGreaterEqual(self.call("get", "charges")["count"], 4)
            for j in jobs:
                totals = self.call("get", f"shipments/{j.pk}")["totals"]["USD"]
                self.assertEqual(
                    tuple(totals[k] for k in ("ar", "ap", "margin")),
                    tuple(f"{x:.2f}" for x in amounts[j.pk]),
                )
            for c in charges:
                self.assertEqual(self.call("get", f"charges/{c.pk}")["amount"], f"{c.amount:.2f}")
            for q in quotes:
                self.assertEqual(self.call("get", f"quotes/{q.pk}")["number"], q.number)
        for role in ("ops", "viewer"):
            self.use(self.member(role), self.workspace)
            for endpoint in ("rates", "quotes", "charges", "aging", "remittances", "analytics"):
                self.call("get", endpoint, status=403)
            for charge in charges:
                self.call("get", f"charges/{charge.pk}", status=403)
                self.call("get", "audit", {"resource": "charge", "target": charge.pk}, 403)
                self.assertFalse(self.call("get", "search", {"q": charge.number}))
            for quote in quotes:
                self.call("get", f"quotes/{quote.pk}", status=403)
                self.call("get", "audit", {"resource": "quote", "target": quote.pk}, 403)
                self.assertFalse(
                    [
                        r
                        for r in self.call("get", "search", {"q": quote.number})
                        if r["kind"] == "quotes"
                    ]
                )
            result = self.call("get", "overview")
            self.assertEqual(result["totals"], {})
            self.assertEqual(result["previous"], {})
            for job in jobs:
                shipment = self.call("get", f"shipments/{job.pk}")
                self.assertEqual(shipment["totals"], {})
                self.assertFalse([f for f in shipment["followups"] if f["tab"] == "charges"])
                reply = self.call("post", "assist", {"shipment": job.pk, "question": "本票状况"})
                self.assertEqual(reply["sources"][0]["id"], job.pk)
                self.assertNotRegex(reply["answer"], "毛利|应付|应收|差额|成本")
                no_money(reply)
                for x in amounts[job.pk]:
                    token = re.escape(f"{x:.2f}".removesuffix(".00"))
                    self.assertNotRegex(
                        str(reply).replace(",", ""), rf"(?<![\d.]){token}(?:\.0+)?(?![\d.])"
                    )
            self.call("post", "assist", {"question": "本月毛利"}, 403)
            self.call("post", "assist", {"question": "上海到汉堡2x40HQ运价"}, 403)
            queue = self.call("get", "decisions")
            self.assertFalse(any(d["kind"] in ("approval", "overdue") for d in queue["results"]))
        self.use(actor, self.workspace)
        self.call("get", "analytics", {"start": "9999-12-31", "end": "9999-12-31"}, 400)
