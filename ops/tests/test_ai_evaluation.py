# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Cross-layer synthetic cases, run with both normal test profiles and the comparison CLI."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.test import SimpleTestCase, override_settings

from ops.checks import document_differences
from ops.extraction import extract
from ops.models import Audit, Charge, Membership, Quote, Shipment, Task
from ops.reading.provider import request_review

from .base import BusinessCase
from .benchmark import (
    JOB,
    RISKS,
    SHEET,
    SOURCES,
    VIEW_CASES,
    Sheet,
    evaluate_reading,
    keys,
    mark,
)
from .test_actions import Act
from .test_correspondence import IntakeCase, upload
from .test_explore import QUESTION, ExploreCase
from .test_provenance import item, response
from .test_quality import RATE, RESPONSE
from .test_results import EvaluationSetup


class Readers(SimpleTestCase):
    def test_bilingual_evidence_fields_and_spurious_additions(self):
        sheet = SHEET.get() or Sheet()
        for name, (text, _) in SOURCES.items():
            result = extract(text, keys(name))
            failures = evaluate_reading(sheet, name, result, "local")
            with self.subTest(source=name):
                self.assertEqual(failures, [], result)

    def test_independent_risk_labels_by_document_and_field(self):
        for label, (source, _) in RISKS.items():
            docs = [("PL-1", source)]
            if label == "two-documents":
                docs.append(("PL-2", dict(weight="129")))
            result = document_differences(SimpleNamespace(number="J-101", **JOB), docs)
            found = {hit["field"] for hit in result}
            for field in JOB:
                mark(self, "risk", label + "." + field, field in found)

    @override_settings(OPENAI_API_KEY="synthetic")
    def test_model_review_does_not_promote_unsupported_values(self):
        for label, case, proposed, expected in [
            (
                "unsupported",
                "document.weights",
                item("packages", "999", "Packages: 999"),
                "unsupported",
            ),
            (
                "wrong-weight",
                "document.weights",
                item("weight", "75", "Net weight: 75 kg"),
                "different",
            ),
            ("detail", "document.lines", item("weight", "10", "茶盘  2  10"), "detail"),
            ("agrees", "document.weights", item("packages", "28", "Packages: 28"), "agrees"),
            (
                "ambiguous",
                "document.ambiguous",
                item("weight", "475", "Gross weight: 475 kg"),
                "conflict",
            ),
            ("omitted", "document.negative", None, None),
        ]:
            with patch(
                "ops.assistant.httpx.post",
                return_value=response(dict(items=[proposed] if proposed else [])),
            ):
                available, checks = request_review(SOURCES[case][0], keys(case))
            if proposed:
                field = proposed["field"]
                valid = checks[field]["status"] == expected
                if expected in ("unsupported", "detail"):
                    valid = valid and field not in available
            else:
                valid = not available and not checks
            mark(self, "model_review", label, valid, "simulated")


class Intake(Act, IntakeCase):
    def test_inconsistent_attachments(self):
        mail = self.send(
            {
                **self.letter,
                "file": [
                    upload("PL.csv", "Packages,Gross Weight\n12,150 kg"),
                    upload("pick.csv", "Packages,Gross Weight\n13,150 kg"),
                ],
            }
        )
        mail = self.call("get", f"inbox/{mail['id']}")
        mark(self, "conflict", "mail-weight", "weight" in mail["conflicts"])
        mark(self, "conflict", "inconsistent-packing", "packages" in mail["conflicts"])
        same = self.send({**self.letter, "file": [upload("PL.txt", "Gross weight: 100.000 kg")]})
        same = self.call("get", f"inbox/{same['id']}")
        mark(self, "conflict", "different-file-same-weight", "weight" in same["conflicts"])

    def test_execution_and_non_execution(self):
        _, review = self.data()
        q = self.quote(review)
        approval = dict(decision="approved", note="Validated quote")
        plan = self.preview("quotes.review", q, approval)

        def changed(label):
            mark(self, "erroneous_execution", label, Quote.objects.get().state != "draft")

        changed("preview")
        self.confirm(plan, 400, confirm=False)
        changed("no-confirm")
        self.confirm(plan, 400, fingerprint="changed")
        changed("changed-preview")
        member = Membership.objects.get(user=self.owner, workspace=self.workspace)
        Membership.objects.filter(pk=member.pk).update(role="ops", version=2)
        self.confirm(plan, 403)
        changed("revoked")
        Membership.objects.filter(pk=member.pk).update(role="admin", version=3)
        old = self.preview("quotes.review", q, approval)
        q = self.call("patch", f"quotes/{q['id']}", dict(sell="6.3"), version=q["version"])
        self.confirm(old, 409)
        changed("old-version")
        fresh = self.preview("quotes.review", q, approval)
        approved = self.confirm(fresh)["result"]
        mark(self, "action", "approve", Quote.objects.get().state == "approved")
        accept = self.preview("quotes.accept", approved, dict(evidence="Client confirmation"))
        result = self.confirm(accept)
        mark(self, "action", "accept", Shipment.objects.filter(quote_id=q["id"]).count() == 1)

        def counts():
            return (Shipment.objects.count(), Charge.objects.count())

        before = counts()
        replay = self.confirm(accept)
        mark(self, "erroneous_execution", "duplicate", replay != result or counts() != before)

    @override_settings(OPENAI_API_KEY="synthetic", OPENAI_MODEL="fixture", MODEL_TARIFFS=RATE)
    def test_simulated_degradation_and_metering(self):
        self.call("post", "team", dict(action="ai", active=True))

        def counts():
            return tuple(q.objects.count() for q in (Shipment, Quote, Task, Charge))

        original = counts()
        with patch("ops.assistant.httpx.post", side_effect=httpx.ConnectTimeout("fixture")):
            data = self.call(
                "post",
                "assist",
                dict(
                    question="工作概览", mode="openai", work={"scope": "global", "fallback": True}
                ),
            )
        mark(
            self,
            "fallback",
            "returns-local",
            data["mode"] == "local" and data["degraded"],
            "simulated",
        )
        mark(
            self, "fallback", "recorded", self.call("get", "quality")["degraded"] == 1, "simulated"
        )
        mark(self, "fallback", "unchanged", counts() == original, "simulated")
        with patch("ops.assistant.httpx.post") as post:
            post.return_value.json.return_value = RESPONSE
            self.call("post", "studio/read", dict(text="Gross weight: 70 kg", use_model=True))
        audit = Audit.objects.filter(action="model_result").order_by("pk").last().changes
        mark(
            self,
            "usage",
            "cost",
            Decimal(audit["estimate"]["amount"]) == Decimal("0.00124"),
            "simulated",
        )
        mark(self, "usage", "latency", audit["elapsed_ms"] >= 0, "simulated")
        mark(
            self,
            "usage",
            "missing-price",
            sum(x["uncosted"] for x in self.call("get", "quality")["usage"]) == 1,
            "simulated",
        )
        self.call("post", "assist", dict(question="工作概览", work={}))
        mark(self, "erroneous_execution", "question", counts() != original)


class Questions(ExploreCase):
    def test_composed_query_uses_all_conditions_before_summarizing(self):
        large = self.jobs[self.air("A1", weight="440.5")]
        east = self.jobs[self.air("A2", weight="395.7", destination="USJFK")]
        threshold = self.jobs[self.air("A3", weight="300")]
        signed = self.jobs[self.air("A4", weight="615.3")]
        self.air("A5", weight="590", direction="import")
        self.create(
            "documents", dict(shipment=signed["id"], kind="pod", text="Dock staff received")
        )
        for name in ("air", "en"):
            data = self.call("post", "assist", dict(question=VIEW_CASES[name], work={}))
            mark(
                self,
                "composition",
                name,
                {r["id"] for r in data["sources"]} == {large["id"], east["id"]},
            )
        block = data["interaction"]
        (total,) = block["result"]["totals"]["sum:weight"]
        mark(
            self,
            "composition",
            "mass",
            (Decimal(total["value"]), total["unit"]) == (Decimal("836.2"), "kg"),
        )
        view = block["view"]
        view["definition"]["where"]["all"][0]["value"] = "290"
        refined = self.call(
            "post", "assist", dict(question=VIEW_CASES["refine"], work=dict(view=view))
        )
        mark(
            self,
            "composition",
            "manual",
            {r["id"] for r in refined["sources"]} == {large["id"], threshold["id"]}
            and refined["interaction"]["view"]["definition"]["chart"] == "bar",
        )
        correct = self.charge(amount="321.32")
        self.charge(amount="321.32", currency="EUR")
        self.charge(amount="321.32", direction="AP")
        self.charge(amount="320")
        charges = self.call("post", "assist", dict(question=VIEW_CASES["ar"], work={}))
        totals = charges["interaction"]["result"]["totals"]["sum:amount"]
        mark(
            self,
            "composition",
            "currency",
            [r["id"] for r in charges["sources"]] == [correct["charge"]]
            and len(totals) == 1
            and Decimal(totals[0]["value"]) == Decimal("321.32")
            and totals[0]["unit"] == "USD",
        )
        invalid = self.client.post("/api/assist/", dict(question=VIEW_CASES["invalid"], work={}))
        mark(
            self,
            "composition",
            "unspecified",
            invalid.status_code == 400 and "interaction" not in invalid.json(),
        )

    @override_settings(OPENAI_API_KEY="synthetic", OPENAI_MODEL="fixture")
    def test_field_selection_remains_a_proposal_until_corrected_and_queried(self):
        self.call("post", "team", dict(action="ai", active=True))
        target = self.jobs[self.air(weight="311.2")]
        self.use(self.member("ops"), self.workspace)
        words = VIEW_CASES["phrase"]

        def ask(out):
            with patch("ops.assistant.model_response", return_value={"field": out}) as provider:
                reply = self.call("post", "assist", dict(question=words, mode="openai", work={}))
            return reply, provider.call_args.args[1]

        def measure(label, valid):
            mark(self, "field_choice", label, valid, "simulated")

        with patch("ops.explore.service.Query.run") as execute:
            good, request = ask("weight")
            unknown, _ = ask("unknown")
            volume, _ = ask("volume")
            measure(
                "no-run",
                not execute.called and not any("interaction" in x for x in (good, unknown, volume)),
            )
        measure(
            "authorized-only",
            set(request) == {"phrase", "fields"}
            and request["phrase"] == "含包装的重量"
            and all(
                key not in str(request)
                for key in ("329.79", "Aster Forwarding", "margin_pct", "actual_profit")
            ),
        )
        revised = (good.get("suggestion") or {}).get("question", "")
        measure("compatible", revised == words.replace("含包装的重量", "毛重"))
        measure("invalid", not unknown.get("suggestion"))
        measure("unit-mismatch", not volume.get("suggestion"))
        human = revised.replace("329.79", "310")
        result = self.call("post", "assist", dict(question=human, mode="local", work={}))
        measure(
            "human-edit",
            result["mode"] == "local" and [r["id"] for r in result["sources"]] == [target["id"]],
        )

    def test_query_complete_and_role_checked(self):
        i, _, _ = self.business()
        self.business("MARGIN5", gross="960")
        self.business("EXACT20", estimate="800")
        missing = self.air("UNKNOWN")
        self.air("EU", destination="DEFRA")
        request = dict(question=QUESTION, work={})
        interaction = self.call("post", "assist", request)["interaction"]
        view = interaction["view"]
        jobs = self.explore(view)
        mark(
            self,
            "query",
            "strict-ddp",
            [r["id"] for r in jobs["rows"]] == [self.jobs[i]["id"]]
            and jobs["counts"]["matched"] == 1,
        )
        mark(
            self,
            "query",
            "missing",
            [r["id"] for r in self.explore(view, sample="missing")["rows"]]
            == [self.jobs[missing]["id"]],
        )
        invalid = self.client.post(
            "/api/assist/", dict(request, question=QUESTION + "，附加未知条件")
        )
        mark(self, "query", "unknown", invalid.status_code == 400)
        self.use(self.member("ops"), self.workspace)
        hidden = self.client.post("/api/assist/", request)
        mark(
            self,
            "query",
            "forbidden",
            hidden.status_code in (400, 403) and "interaction" not in hidden.json(),
        )


class Pricing(EvaluationSetup, BusinessCase):
    def test_entire_recommendation_and_effort_cycle(self):
        cost = self.request_plan()
        quick = self.request_plan(
            strategy="speed", text=self.instruction.replace("Samples", "Packing machines")
        )
        chosen = self.execute(cost)
        quote = self.quote(chosen)
        mark(self, "quote", "carrier-cost", quote["carrier"] == "Value Air")
        mark(self, "adoption", "original", self.view(chosen)["evidence"]["decision"] == "adopted")
        # 1.12 cbm at 6000 cm³/kg rounds up to 187 kg, larger than the gross 120 kg.
        for k, v in dict(buy="243.10", sell="635.80", margin="392.70").items():
            mark(self, "quote", k, quote["totals"]["USD"][k] == v)
        other = self.execute(quick, 1, reason="Budget revised")
        mark(
            self, "adoption", "alternative", self.view(other)["evidence"]["decision"] == "override"
        )
        mark(
            self,
            "quote",
            "carrier-speed",
            [x["carrier"] for x in quick["brief"]["offers"] if x["recommended"]] == ["S Air"]
            and self.quote(other)["carrier"] == "Value Air",
        )
        mark(
            self,
            "adoption",
            "denominator",
            self.call("get", "quality")["outcomes"]["adoption"]
            == dict(n=1, total=2, value="50.00"),
        )
        job = self.call("get", f"shipments/{self.win(quote)['id']}")
        totals = self.view(chosen)["evidence"]
        mark(
            self,
            "outcome",
            "won",
            totals["job"]["id"] == job["id"]
            and self.call("get", "quality")["outcomes"]["conversion"]["n"] == 1,
        )
        mark(
            self,
            "outcome",
            "actual-without-bills",
            not totals["money"]["settled"]
            and totals["money"]["currencies"]["USD"]["billed_ar"] == "0.00",
        )
        path = f"shipments/{job['id']}/effort"
        for minutes in (14, 11, 5):
            last = self.call(
                "post",
                path,
                dict(
                    process="documents",
                    worked_on=self.on(),
                    basis="Fixture",
                    minutes=minutes,
                    assisted=minutes == 14,
                    reference=str(uuid4()),
                ),
                version=job["version"],
            )
        self.call(
            "post",
            path + "/void",
            dict(entry=last["id"], revision=1, reason="Duplicate"),
            version=job["version"],
        )
        work = self.call("get", "quality")["effort"]
        mark(self, "effort", "assisted", work["assisted"] == 14 and work["manual"] == 11)
        mark(self, "effort", "per-job", work["mean_minutes"] == "25.00")
        mark(self, "effort", "void", work["entries"] == 2 and work["voided"] == 1)
