# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ops.models import Audit, Membership, Task
from ops.teamwork.models import TaskAllocation

from .containers import BoxCase


class TeamTests(BoxCase):
    def setUp(self):
        super().setUp()
        self.worker = self.member("ops")
        self.backup = self.member("service")
        self.admin, self.mid, self.sid = (
            self.mid_for(u) for u in (self.owner, self.worker, self.backup)
        )
        self.spec = dict(
            name="Operations", minutes=960, urgent=75, seats=[dict(member=self.mid, capacity=2)]
        )
        self.ws = self.workspace

    def mid_for(self, u):
        return Membership.objects.get(user=u, workspace=self.workspace).pk

    def setup_team(self, **fields):
        self.team = self.call("post", "teams", dict(self.spec, **fields))
        self.route = f"teams/{self.team['id']}/"
        return self.team

    def task(self, **kw):
        return self.create("tasks", dict({"title": "Check notice", "due_on": self.date(2)}, **kw))

    def item(self, t, **kw):
        return dict(task=t["id"], version=t["version"], **kw)

    def dispatch(self, items, save=False, status=200, reason="", **kw):
        key = "assign" if save else "preview"
        return self.call(
            "post",
            self.route + key,
            dict(items=items, reason=reason, **kw),
            status,
            self.team["version"],
        )

    def apply(self, items, reason=""):
        preview = self.dispatch(items)
        return self.dispatch(items, True, digest=preview["digest"], reason=reason)

    def test_capacity_does_not_double_book_and_explicit_override_recalculates(self):
        self.setup_team(seats=[dict(member=i, capacity=1) for i in (self.mid, self.sid)])
        a = self.task()
        b = self.task(priority="high")
        c = self.task()
        rows = [self.item(a), self.item(b), self.item(c)]
        count = Audit.objects.count()
        base = self.dispatch(rows)
        self.assertEqual([r["member"] for r in base["results"]], [self.mid, self.sid, None])
        self.assertEqual(base["results"][0]["case"]["id"], b["id"])
        self.assertEqual(Audit.objects.count(), count)
        self.assertFalse(TaskAllocation.objects.exists())
        rows[1]["member"] = self.sid
        preview = self.dispatch(rows)
        self.assertEqual([r["member"] for r in preview["results"]], [self.sid, self.mid, None])
        self.dispatch(rows, True, 400, digest=preview["digest"])
        self.dispatch(rows, True, 409, digest=base["digest"], reason="Customer")
        self.assertFalse(TaskAllocation.objects.exists())
        result = self.apply(rows, "Customer")
        self.assertEqual(result["count"], 2)
        self.assertEqual(TaskAllocation.objects.get(task_id=b["id"]).method, "override")
        self.assertFalse(Task.objects.get(pk=c["id"]).owner_id)
        stamp = parse_datetime(result["results"][0]["case"]["target"])
        self.assertEqual(stamp, parse_datetime(b["created_at"]) + timedelta(minutes=75))

    def test_scope_gate_and_automatic_rule_with_fallback(self):
        config = self.setup_team(
            directions=["export"],
            modes=["ocean"],
            categories=["cold"],
            types=["event"],
            seats=[dict(member=self.mid, capacity=1)],
        )
        rule = dict(team=config["id"], stage="draft", title="Cold chain", offset_days=2)
        self.call("post", "rules", dict(rule, owner=self.mid), 400)
        self.call("post", "rules", dict(rule, team=None, auto_assign=True), 400)
        saved = self.create("rules", rule)
        self.job()
        self.job(category="cold", direction="import")
        self.assertFalse(Task.objects.exists())
        job = self.job(category="cold")
        held = Task.objects.get(shipment=job["id"])
        self.assertIsNone(held.owner)
        self.assertEqual(held.team_id, config["id"])
        self.assertEqual(held.target_at, held.created_at + timedelta(minutes=960))
        self.call("patch", f"rules/{saved['id']}", dict(auto_assign=True), version=1)
        assigned = self.job(category="cold")
        self.assertEqual(TaskAllocation.objects.get().method, "rule")
        self.assertEqual(Task.objects.get(shipment=assigned["id"]).owner_id, self.mid)
        self.job(category="cold")
        self.assertEqual(self.call("get", self.route + "queue")["count"], 2)
        self.assertEqual(self.call("get", self.route + "queue", dict(scope="team"))["count"], 3)
        self.call("post", "teams", dict(config, active=False), version=1)
        self.job(category="cold")
        self.assertEqual(self.call("get", self.route + "queue")["count"], 3)
        self.assertEqual(TaskAllocation.objects.count(), 1)

    def test_team_ownership_cross_workspace_revocation_and_commit_conflict(self):
        for bad in [
            dict(minutes=1),
            dict(seats=[]),
            dict(modes=["plane"]),
            dict(seats=self.spec["seats"] * 2),
        ]:
            self.call("post", "teams", dict(self.spec, **bad), 400)
        self.setup_team()
        items = [self.item(self.task())]
        preview = self.dispatch(items)
        self.task(owner=self.mid)
        self.dispatch(items, True, 409, digest=preview["digest"])
        self.assertFalse(TaskAllocation.objects.exists())
        self.use(self.worker, self.ws)
        self.call("get", "teams", status=403)
        self.dispatch(items, status=403)
        self.dispatch(items, True, 403, digest=preview["digest"])
        self.call("get", self.route + "performance", status=403)
        self.use(self.owner, self.remote)
        self.call("post", "teams", self.spec, 400)
        self.call("get", self.route + "queue", status=404)
        self.author()
        moved = dict(self.team, seats=[dict(member=self.mid, capacity=1, away_until=self.date())])
        active = self.call("post", "teams", moved, version=1)
        self.call("post", "teams", moved, 409, 1)
        self.dispatch(items, status=409)
        self.team = active
        row = self.dispatch(items)["results"][0]
        self.assertEqual(row["candidates"][0]["reason"], "away")
        Membership.objects.filter(pk=self.mid).update(active=False)
        self.assertEqual(self.dispatch(items)["results"][0]["candidates"][0]["reason"], "inactive")
        self.assertEqual(self.call("get", "teams")["teams"][0]["seats"][0]["reason"], "inactive")

    def test_reassignment_old_deadline_acknowledgement_and_history(self):
        original = self.setup_team(minutes=90)
        t = self.task(team=original["id"], target_at=self.when(24))
        self.assertIsNone(t["team"])
        key = f"tasks/{t['id']}"
        self.apply([self.item(t)])
        before = self.call("get", key)
        duty = f"responsibilities/task/{t['id']}"
        original = self.call("get", duty)["item"]
        self.assertEqual(
            (original["member"], original["capacity"], original["pending"]["recipient"]),
            (self.admin, "dispatch", self.mid),
        )
        self.assertEqual(original["pending"]["channel"], "team")
        self.call("patch", key, dict(owner=self.sid), 400, before["version"])
        self.call("post", key + "/accept", {}, 403, before["version"])
        self.use(self.worker, self.ws)
        incoming = self.call("get", "responsibilities", dict(scope="incoming"))
        self.assertEqual([r["path"] for r in incoming["results"]], ["/" + key])
        picked = self.call("post", key + "/accept", {}, version=before["version"])
        current = self.call("get", duty)
        self.assertEqual(current["item"]["member"], self.mid)
        self.assertIsNone(current["item"]["pending"])
        self.assertEqual(current["offers"][0]["state"], "accepted")
        self.assertTrue(picked["accepted_at"])
        self.author()
        first = self.route
        self.setup_team(name="Reassignment", seats=[dict(member=self.sid, capacity=1)])
        modified = [self.item(picked)]
        self.assertTrue(self.dispatch(modified)["manual"])
        self.apply(modified, "Shift change")
        now = self.call("get", key)
        self.assertEqual(now["owner"], self.sid)
        self.assertIsNone(now["accepted_at"])
        self.assertEqual(now["target_at"], before["target_at"])
        pending = self.call("get", duty)["item"]
        self.assertEqual(pending["member"], self.mid)
        self.assertEqual(pending["pending"]["recipient"], self.sid)
        self.use(self.worker, self.ws)
        self.call("post", key + "/accept", {}, 403, now["version"])
        self.call("post", key + "/complete", dict(resolution="done"), 403, now["version"])
        self.use(self.backup, self.ws)
        updated = self.call("post", key + "/accept", {}, version=now["version"])
        self.assertEqual(self.call("get", duty)["item"]["member"], self.sid)
        self.call("post", key + "/accept", {}, 400, updated["version"])
        self.call("post", key + "/complete", dict(resolution="done"), version=updated["version"])
        self.author()
        done = self.call("get", duty)
        self.assertTrue(done["ended"])
        self.assertEqual([r["state"] for r in done["offers"]], ["accepted", "accepted"])
        self.assertEqual(len({r["phase"] for r in done["history"]}), 1)
        old = self.call("get", first + "performance")["totals"]
        self.assertEqual((old["moved"], old["done"], old["handled"]), (1, 0, 0))
        result = self.call("get", self.route + "performance", dict(member=self.sid, filter="done"))
        self.assertEqual(result["count"], 1)
        stats = result["totals"]
        self.assertEqual((stats["accepted"], stats["within"], stats["handled"]), (1, 1, 1))
        self.assertEqual(result["results"][0]["previous"], self.mid)
        audit = self.call("get", f"allocations/{result['results'][0]['id']}")
        self.assertEqual(audit["reason"], "Shift change")
        self.assertEqual(audit["basis"]["case"]["owner"], self.mid)

    def test_history_threshold_with_actual_elapsed_and_cancelled_and_late(self):
        self.setup_team(urgent=10, minutes=30)
        j = self.job()
        for i in range(5):
            t = self.task(shipment=j["id"])
            preview = self.dispatch([self.item(t)])["results"][0]["candidates"][0]
            self.assertEqual(preview["samples"], min(i, 3))
            if i < 3:
                self.assertIsNone(preview["minutes"])
            else:
                self.assertEqual(preview["minutes"], 17.0)
                self.assertEqual(preview["customer_cases"], 3)
            self.apply([self.item(t)])
            base = timezone.now() - timedelta(hours=1)
            Task.objects.filter(pk=t["id"]).update(
                created_at=base, target_at=base + timedelta(minutes=30)
            )
            TaskAllocation.objects.filter(task_id=t["id"]).update(
                created_at=base, target_at=base + timedelta(minutes=30)
            )
            self.use(self.worker, self.ws)
            key = f"tasks/{t['id']}"
            picked = self.call("post", key + "/accept", {}, version=2)
            if i < 4:
                self.call(
                    "post",
                    key + "/complete",
                    dict(resolution="Confirmed"),
                    version=picked["version"],
                )
                TaskAllocation.objects.filter(task_id=t["id"]).update(
                    accepted_at=base + timedelta(minutes=4)
                )
                Task.objects.filter(pk=t["id"]).update(
                    completed_at=base + timedelta(minutes=[12, 17, 40, 51][i])
                )
            if i == 3:
                Audit.objects.filter(
                    workspace=self.ws, resource="task", target=t["id"], action="complete"
                ).update(action="cancel")
            self.author()
        self.assertTrue(preview["at_risk"] is False)
        report = self.call("get", self.route + "performance")
        stats = report["totals"]
        self.assertEqual(
            (stats["done"], stats["within"], stats["cancelled"], stats["overdue"]), (3, 2, 1, 1)
        )
        self.assertEqual((stats["total"], stats["handling"]), (17.0, 13.0))
        self.assertEqual(
            self.call("get", self.route + "performance", dict(filter="late"))["count"], 2
        )
        self.assertEqual(
            self.call("get", "decisions", dict(window="late", q=t["number"]))["count"], 1
        )
        perf = self.call("get", "performance", dict(report="tasks", by="created", group="team"))
        totals = perf["current"]["measures"]
        self.assertEqual((totals["overdue"]["value"], totals["ontime"]["value"]), ("1", "66.67"))

    def test_managed_booking_requires_qualified_operator_and_source_confirmation(self):
        finance = self.mid_for(self.member("finance"))
        self.setup_team(seats=[dict(member=i, capacity=3) for i in (self.mid, finance)])
        booking = self.booking()
        self.attach(booking, self.job())
        self.request(booking)
        t = Task.objects.get(completed_at=None, work_link=booking["link"])
        item = dict(task=t.pk, version=t.version)
        preview = self.dispatch([item])["results"][0]
        self.assertEqual(preview["member"], self.mid)
        self.assertEqual(preview["candidates"][1]["reason"], "role")
        self.dispatch([dict(item, member=finance)], status=409)
        self.apply([item], "Customer's operator")
        self.use(self.worker, self.ws)
        picked = self.call("post", f"tasks/{t.pk}/accept", {}, version=2)
        self.call(
            "post",
            f"tasks/{t.pk}/complete",
            dict(resolution="Do not bypass"),
            400,
            picked["version"],
        )
        self.response(booking)
        self.author()
        self.assertEqual(self.call("get", self.route + "performance")["totals"]["handled"], 1)

    def test_lost_booking_role_is_a_handover_gap_but_paused_seat_is_not(self):
        self.setup_team()
        booking = self.booking()
        self.attach(booking, self.job())
        self.request(booking)
        t = Task.objects.get(completed_at=None, work_link=booking["link"])
        self.apply([dict(task=t.pk, version=t.version)], "Assign import desk")
        t.refresh_from_db()
        before = t.target_at
        q = f"duties/{self.mid}"
        self.call(
            "post",
            "teams",
            dict(
                self.spec,
                id=self.team["id"],
                seats=[
                    dict(member=self.mid, capacity=2, active=False),
                    dict(member=self.admin, capacity=2),
                ],
            ),
            version=1,
        )
        self.assertEqual(self.call("get", q, dict(missing=True))["count"], 0)
        self.call("post", "team", dict(action="member", id=self.mid, role="finance", active=True))
        entry = self.call("get", q, dict(group="queue", missing=True))["results"][0]
        self.assertEqual(entry["number"], t.number)
        self.assertTrue(entry["requires_change"])
        card = next(r for r in self.call("get", "duties")["people"] if r["id"] == self.mid)
        self.assertGreaterEqual(card["missing"], 1)
        self.assertEqual(
            self.call("get", "decisions", dict(scope="unowned", q=t.number))["count"], 1
        )
        t.refresh_from_db()
        self.assertEqual((t.owner_id, t.target_at), (self.mid, before))

    def test_review_excludes_author_even_for_manager(self):
        manager = self.mid_for(self.member("manager"))
        self.setup_team(
            seats=[dict(member=i, capacity=12) for i in (self.admin, self.mid, manager)]
        )
        job = self.job()
        booking = self.confirmed(job)
        unit = self.ready_unit(booking)
        self.advance(job, "loaded")
        self.advance(job, "cleared")
        self.move(unit, "board", -13)
        bill = self.draft(booking)
        self.act(bill, "send", self.proof(-14, flow="send"))
        t = Task.objects.get(completed_at=None, work_link=bill["link"])
        item = dict(task=t.pk, version=t.version)
        preview = self.dispatch([item])["results"][0]
        self.assertEqual(preview["member"], manager)
        self.assertEqual(
            {c["member"]: c["reason"] for c in preview["candidates"]},
            {manager: "", self.mid: "role", self.admin: "author"},
        )
        self.dispatch([dict(item, member=self.admin)], status=409)
        Task.objects.filter(pk=t.pk).update(owner_id=self.admin)
        gaps = self.call("get", f"duties/{self.admin}", dict(group="queue", missing=True))[
            "results"
        ]
        self.assertIn(t.number, [row["number"] for row in gaps if row.get("requires_change")])

    def test_idempotent_commit_preserves_evidence(self):
        self.setup_team()
        items = [self.item(self.task())]
        payload = dict(items=items, digest=self.dispatch(items)["digest"])
        key = str(uuid4())

        def submit():
            return self.call(
                "post", self.route + "assign", payload, version=1, HTTP_IDEMPOTENCY_KEY=key
            )

        self.assertEqual(submit(), submit())
        self.assertEqual(TaskAllocation.objects.count(), 1)
        self.dispatch(items, True, 409, digest=payload["digest"])
