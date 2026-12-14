# SPDX-FileCopyrightText: 2026 yangbobo2021
"""From the exact operating selection back to the task and the original shipment."""

from unittest.mock import patch
from uuid import uuid4

from rest_framework.exceptions import ValidationError

from ops.decisions import actions
from ops.models import Audit, Brief, Charge, Consol, Membership, Receipt, Role, Task

from .boundary import watch_operations
from .sea import SeaCase


class FollowupCase(SeaCase):
    path = "performance/followups"

    def setUp(self):
        super().setUp()
        self.user = self.member(Role.OPS)
        self.assigned = Membership.objects.get(user=self.user, workspace=self.workspace)
        self.master = self.service["id"]
        Consol.objects.filter(pk=self.master).update(
            etd=self.date(-8), eta=self.date(-3), cutoff=self.date(-10)
        )

    def transport(self, stage="departed", **kw):
        j = self.job(
            **{
                **dict(
                    consol=self.master,
                    ready_on=self.date(-12),
                    booking="B" + self.serial(),
                    owner=self.assigned.pk,
                ),
                **kw,
            }
        )
        for name, on in (
            ("booked", -12),
            ("loaded", -11),
            ("cleared", -10),
            ("departed", -8),
            ("arrived", -2),
            ("delivered", -1),
        ):
            self.advance(j, name, occurred_on=self.date(on))
            if name == stage:
                break
        return j

    def inputs(self, lang="zh", **kw):
        r = self.call(
            "get",
            "performance",
            {"report": "service", "metric": "missing_arr", "include": "positive", **kw},
        )
        return dict(scope={**r["scope"], **r["selection"]}, digest=r["digest"], lang=lang)

    def inspect(self, params, code=200):
        return self.call("post", self.path, params, code)

    def selected(self, params, plan, indices=None, **kw):
        if indices is None:
            indices = range(len(plan["rows"]))
        return dict(
            params,
            ticket=plan["ticket"],
            items=[
                dict(shipment=plan["rows"][i]["shipment"], choice=plan["rows"][i]["action"]["key"])
                for i in indices
            ],
            checked=True,
            reason="Checked latest carrier correspondence",
            **kw,
        )

    def accept(self, data, status=201, key=None):
        return self.call(
            "post", self.path + "/confirm", data, status, HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )


class ServiceTests(FollowupCase):
    def test_two_past_arrivals_and_one_already_received_only_assign_the_selected_house_once(self):
        touched, operators = watch_operations(self)
        a = self.transport()
        b = self.transport()
        c = self.transport("arrived")
        self.transport(customer=self.other["id"])
        params = self.inputs(group="customer", f_customer=str(self.owner_org["id"]), limit=1)
        version = Audit.objects.count()
        saved = Receipt.objects.count()
        report = self.inspect(params)
        self.assertEqual((report["selected"], report["count"], report["actionable"]), (2, 2, 2))
        self.assertEqual(report["flags"], {"missing_arr": 2})
        one, two = report["rows"]
        for item, job in zip((one, two), (a, b), strict=True):
            self.assertEqual(
                (item["shipment"], item["number"], item["house"]),
                (job["id"], job["number"], job["hbl"]),
            )
            self.assertEqual((item["reference"], item["age"]), (self.date(-3), 3))
            self.assertEqual(item["action"]["code"], "arrival")
            self.assertEqual(item["action"]["priority"], "high")
            self.assertEqual(item["action"]["due_on"], self.date())
            self.assertEqual(item["owner_id"], self.assigned.pk)
            self.assertIsNone(item["performance"]["risk"])
        self.assertNotIn(c["number"], str(report))
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())
        self.assertEqual(Audit.objects.count(), version)
        self.assertEqual(Receipt.objects.count(), saved)
        self.assertEqual(self.inspect(params), report)
        key = str(uuid4())
        request = self.selected(params, report, [1])
        created = self.accept(request, key=key)
        self.assertEqual(self.accept(request, key=key), created)
        self.accept(request, 409)
        (result,) = created["created"]
        plan = Brief.objects.get()
        task = Task.objects.get()
        self.assertEqual(
            (result["plan"], result["task"], result["shipment"]), (plan.pk, task.pk, b["id"])
        )
        self.assertEqual(
            (task.owner, task.shipment_id, task.source), (self.assigned, b["id"], "issue-arrival")
        )
        self.assertEqual(task.notes, two["action"]["notes"])
        self.assertFalse(plan.priced)
        self.assertEqual(
            (plan.task_id, plan.action, plan.state), (task.pk, two["action"]["key"], "done")
        )
        self.assertEqual(plan.inputs["followup_origin"]["scope"], params["scope"])
        self.assertEqual(plan.inputs["followup_origin"]["digest"], params["digest"])
        self.assertEqual(plan.rationale, request["reason"])
        self.assertEqual(Audit.objects.get(action="report_followup").target, plan.pk)
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.refresh(b)["stage"], "departed")
        after = self.inspect(self.inputs(group="customer", f_customer=str(self.owner_org["id"])))
        self.assertEqual(after["actionable"], 1)
        self.assertEqual(after["rows"][1]["state"], "assigned")
        self.assertIsNone(after["rows"][1]["action"])
        self.assertEqual(after["rows"][1]["task"]["id"], task.pk)
        self.assertTrue({"ops_shipment", "ops_task", "ops_brief"} <= touched)
        self.assertFalse(touched & operators, touched & operators)

    def test_upstream_gap_supersedes_arrival_and_open_dwell_uses_actual_receipt(self):
        a = self.transport("cleared")
        b = self.transport("arrived")
        params = self.inputs(metric="missing_arr")
        report = self.inspect(params)
        (first,) = report["rows"]
        self.assertEqual(first["shipment"], a["id"])
        self.assertEqual(first["flags"], ["missing_dep", "missing_arr"])
        self.assertEqual((first["reference"], first["age"]), (self.date(-8), 8))
        self.assertEqual(first["action"]["code"], "departure")
        self.assertIn(self.date(-8), first["action"]["notes"])
        started = self.accept(self.selected(params, report))
        self.assertEqual(
            Task.objects.get(pk=started["created"][0]["task"]).source, "issue-departure"
        )
        other = self.inspect(self.inputs(metric="missing_dep"))["rows"][0]
        self.assertEqual(other["state"], "assigned")
        waiting = self.inspect(self.inputs(metric="open_dwell", lang="en"))
        (w,) = waiting["rows"]
        self.assertEqual((w["shipment"], w["flags"], w["age"]), (b["id"], ["awaiting"], 2))
        self.assertEqual(w["action"]["code"], "pod")
        self.assertIn("delivery", w["action"]["title"][1])

    def test_no_mutation_on_invalid_selection_duplicate_unchecked_or_stale_evidence(self):
        a = self.transport()
        b = self.transport()
        params = self.inputs()
        proposed = self.inspect(params)
        data = self.selected(params, proposed)
        for bad in (
            dict(checked=False),
            dict(items=[]),
            dict(reason=" "),
            dict(items=data["items"] * 2),
        ):
            self.accept({**data, **bad}, 400)
        self.accept(dict(data, ticket="stale"), 409)
        self.accept(
            dict(data, items=[data["items"][0], dict(data["items"][1], shipment=b["id"] + 900)]),
            409,
        )
        self.accept(
            dict(
                data,
                items=[data["items"][0], dict(data["items"][1], choice=data["items"][0]["choice"])],
            ),
            409,
        )
        self.advance(b, "arrived", occurred_on=self.date(-1))
        self.accept(data, 409)
        self.inspect(params, 409)
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())
        current = self.inspect(self.inputs())
        self.assertEqual([r["shipment"] for r in current["rows"]], [a["id"]])

    def test_failed_second_write_rolls_back_first_proposal_task_receipt_and_numbers(self):
        self.transport()
        self.transport()
        params = self.inputs()
        data = self.selected(params, self.inspect(params))
        original = actions.make_task

        def late_failure(*args):
            if Task.objects.exists():
                raise ValidationError("Rejected second action")
            return original(*args)

        self.workspace.refresh_from_db()
        sequence = self.workspace.sequence
        audits = Audit.objects.count()
        key = str(uuid4())
        with patch.object(actions, "make_task", side_effect=late_failure) as write:
            self.accept(data, 400, key)
            self.assertEqual(write.call_count, 2)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.sequence, sequence)
        self.assertEqual(audits, Audit.objects.count())
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())
        self.assertEqual(len(self.accept(data, key=key)["created"]), 2)
        self.assertEqual(Brief.objects.count(), 2)
        self.assertEqual(Task.objects.count(), 2)

    def test_import_drill_includes_every_page_but_only_approves_the_current_selection(self):
        jobs = [
            self.job(
                mode="air",
                direction="import",
                equipment="LOOSE",
                origin="DEFRA",
                destination="CNPVG",
                weight=None,
                volume=None,
            )
            for _ in range(13)
        ]
        self.job(weight=None)
        self.job(
            mode="air", direction="import", equipment="LOOSE", origin="DEFRA", destination="CNPVG"
        )
        self.use(self.member(Role.SERVICE), self.workspace)
        params = self.inputs(
            "en",
            report="volume",
            metric="missing_kg",
            group="mode",
            segment="air",
            slice=self.date(),
            grain="day",
            limit=1,
        )
        first = self.inspect(params)
        page_two = dict(params, page=2)
        second = self.inspect(page_two)
        self.assertEqual((first["count"], first["pages"], first["actionable"]), (13, 2, 12))
        self.assertEqual((second["selected"], second["actionable"]), (13, 1))
        self.assertEqual(first["flags"], dict(missing_kg=13, missing_cbm=13))
        self.assertNotEqual(first["ticket"], second["ticket"])
        self.assertCountEqual(
            [row["shipment"] for row in first["rows"] + second["rows"]], [j["id"] for j in jobs]
        )
        self.inspect(dict(params, page=3), 400)
        pick = self.selected(page_two, second)
        self.accept(dict(pick, ticket=first["ticket"]), 409)
        self.accept(dict(pick, items=self.selected(params, first, [0])["items"]), 409)
        self.assertFalse(Task.objects.exists() or Brief.objects.exists())
        self.accept(pick)
        only = second["rows"][0]
        self.assertEqual(only["action"]["code"], "cargo")
        self.assertTrue(only["fallback"])
        task = Task.objects.get()
        self.assertEqual((task.owner.role, task.shipment_id), (Role.SERVICE, only["shipment"]))
        self.assertEqual(Brief.objects.get().inputs["followup_origin"]["page"], 2)

    def test_ticket_rejects_staff_and_version_drift_outside_the_measures(self):
        j = self.transport()
        params = self.inputs()
        before = self.inspect(params)
        decision = self.selected(params, before)
        for role in [Role.VIEWER, Role.AUDITOR, Role.FINANCE, Role.ACCOUNTANT]:
            self.use(self.member(role), self.workspace)
            self.inspect(params, 403)
            self.accept(decision, 403)
        self.use(self.user, self.workspace)
        self.inspect(params, 409)
        self.accept(decision, 409)
        own = self.inputs()
        self.assertNotEqual(own["digest"], params["digest"])
        self.inspect(own)
        self.use(self.owner, self.workspace)
        self.patch(j, notes="Updated handling instructions")
        self.accept(decision, 409)
        current = self.inputs()
        planned = self.inspect(current)
        self.assertNotEqual(before["ticket"], planned["ticket"])
        Membership.objects.filter(pk=self.assigned.pk).update(active=False)
        self.accept(self.selected(current, planned), 409)
        fallback = self.inspect(self.inputs())
        row = fallback["rows"][0]
        self.assertTrue(row["fallback"])
        self.assertEqual(row["owner"], self.owner.username)
        self.accept(self.selected(self.inputs(), fallback))
        self.assertEqual(Task.objects.get().owner.user, self.owner)

    def test_report_issue_follows_real_arrival_and_remains_open_after_a_phone_call(self):
        j = self.transport()
        p = self.inputs()
        result = self.accept(self.selected(p, self.inspect(p)))["created"][0]
        link = f"briefs/{result['plan']}/results"
        before = self.call("get", link)["evidence"]
        self.assertTrue(before["task"]["active"])
        self.assertIsNone(before["job"]["arrived"])
        self.call(
            "post",
            f"tasks/{result['task']}/complete",
            dict(resolution="Asked carrier for evidence"),
            200,
            1,
        )
        called = self.call("get", link)["evidence"]
        self.assertTrue(called["task"]["completed"])
        self.assertTrue(called["task"]["active"])
        new = self.inspect(self.inputs())
        self.assertEqual(new["count"], 1)
        self.assertEqual(new["rows"][0]["previous"]["id"], result["task"])
        self.assertEqual(new["rows"][0]["state"], "ready")
        self.advance(j, "arrived", occurred_on=self.date(-1))
        after = self.call("get", link)["evidence"]
        self.assertEqual(after["job"]["arrived"], self.date(-1))
        self.assertFalse(after["task"]["active"])
        self.assertEqual(self.inspect(self.inputs())["count"], 0)
        self.assertEqual(Brief.objects.count(), 1)
        self.assertEqual(Task.objects.count(), 1)

    def test_history_excludes_this_sailing_and_weights_distinct_departures(self):
        from ops.models import Milestone

        current = self.transport()
        self.transport("arrived")
        cases = []
        for i, deltas in enumerate([[0, 2], [0], [1], [-1], [2]]):
            age = 10 + i * 7
            past = self.sailing(
                etd=self.date(-age - 4),
                eta=self.date(-age),
                cutoff=self.date(-age - 5),
                voyage="R" + str(i),
            )
            for delay in deltas:
                j = self.job(consol=past["id"], ready_on=self.date(-age - 7))
                Milestone.objects.create(
                    workspace=self.workspace,
                    shipment_id=j["id"],
                    actor=self.assigned,
                    stage="arrived",
                    occurred_on=self.date(-age + delay),
                    evidence="Arrival tally",
                )
                cases.append(j["id"])
        params = self.inputs()
        plan = self.inspect(params)
        item = next(x for x in plan["rows"] if x["shipment"] == current["id"])
        stats = item["performance"]
        self.assertEqual(
            (stats["runs"], stats["n"], stats["late"], stats["weighted_late"], stats["risk"]),
            (5, 6, 3, 2.5, 50.0),
        )
        self.assertEqual([r["id"] for r in stats["examples"]], cases[1:5])
        self.assertEqual(stats["examples"][0]["days"], 2)
        Milestone.objects.filter(shipment_id=cases[1]).update(occurred_on=self.date(-10))
        self.accept(self.selected(params, plan), 409)
        self.assertFalse(Brief.objects.exists() or Task.objects.exists())

    def test_volume_only_and_withdrawn_task_do_not_claim_a_real_completion(self):
        job = self.job(volume=None)
        scope = dict(report="volume", metric="missing_cbm")
        params = self.inputs(**scope)
        initial = self.inspect(params)
        row = initial["rows"][0]
        self.assertEqual(row["flags"], ["missing_cbm"])
        self.assertEqual(row["action"]["code"], "cargo")
        self.assertIn("volume", row["action"]["notes"])
        self.assertIsNone(row["previous"])
        created = self.accept(self.selected(params, initial))["created"][0]
        plan = Brief.objects.get(pk=created["plan"])
        self.call(
            "post", f"briefs/{plan.pk}/withdraw", dict(reason="Incorrect desk"), 200, plan.version
        )
        fresh = self.inspect(self.inputs(**scope))["rows"][0]
        self.assertIsNone(fresh["previous"])
        self.assertIsNone(fresh["task"])
        self.assertEqual(fresh["state"], "ready")
        self.patch(job, volume="1.050")
        self.assertEqual(self.inspect(self.inputs(**scope))["count"], 0)

    def test_zero_weight_is_recorded_but_needs_confirmation_before_loading(self):
        j = self.job(weight="0", volume="0")
        self.assertEqual(
            self.inspect(self.inputs(report="volume", metric="missing_kg"))["count"], 0
        )
        self.assertEqual(
            self.inspect(self.inputs(report="volume", metric="missing_cbm"))["count"], 0
        )
        (cargo,) = [x for x in self.refresh(j)["followups"] if x["code"] == "cargo"]
        self.assertIn("weight = 0 kg", cargo["notes"])
        self.assertNotIn("volume", cargo["notes"])
        self.patch(j, weight="5")
        self.assertFalse(any(x["code"] == "cargo" for x in self.refresh(j)["followups"]))
