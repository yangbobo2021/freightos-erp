# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise live office writes, journal rollback, handovers and the actual duty queue."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.db import transaction
from django.utils import timezone

from ops.models import Membership
from ops.ownership.models import DutyRoster, DutySpan
from ops.ownership.sync import bootstrap
from ops.rfq.models import RfqFile

from .test_billing import BillCase
from .test_correspondence import IntakeCase
from .test_rfq import DeskTools


class ResponsibilityCase(DeskTools, IntakeCase):
    def setUp(self):
        super().setUp()
        self.admin = Membership.objects.get(workspace=self.workspace, user=self.owner)
        self.employee = self.member("sales")
        self.sales = Membership.objects.get(workspace=self.workspace, user=self.employee)
        self.lead = self.member("manager")
        self.manager = Membership.objects.get(workspace=self.workspace, user=self.lead)
        self.clock = timezone.now().replace(microsecond=0)

    def intervals(self, object_, key="enquiry"):
        return DutySpan.objects.filter(
            workspace=self.workspace, resource=key, target=object_["id"]
        ).order_by("id")

    def current(self, object_, key="enquiry"):
        return self.intervals(object_, key).get(until=None)

    def at(self, minutes):
        return patch(
            "django.utils.timezone.now", return_value=self.clock + timedelta(minutes=minutes)
        )

    def task(self, title="Verify documents"):
        return self.create(
            "tasks", dict(title=title, due_on=str(timezone.localdate() + timedelta(days=2)))
        )

    def disable(self, p):
        return self.call(
            "post",
            "team",
            dict(action="member", id=p.pk, role=p.role, active=False),
            version=p.version,
        )


class Ledger(ResponsibilityCase):
    def test_independent_reconciliation_reports_gaps_without_creating_a_replacement(self):
        import json
        from io import StringIO

        from django.core.management import call_command
        from django.core.management.base import CommandError

        item = self.send(self.letter)
        out = StringIO()
        call_command("check_ownership", workspace=self.workspace.pk, stdout=out)
        self.assertTrue(json.loads(out.getvalue())["ok"])
        # A simulated out-of-band import missed the transaction journal.
        self.intervals(item).delete()
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("check_ownership", workspace=self.workspace.pk, stdout=out)
        self.assertEqual(json.loads(out.getvalue())["failures"]["missing_holder"], 1)
        self.assertFalse(self.intervals(item).exists())
        self.assertNotIn(item["number"], out.getvalue())
        bootstrap(self.workspace.pk, force=True)
        self.assertTrue(self.current(item).partial)
        call_command("check_ownership", workspace=self.workspace.pk, stdout=StringIO())

    def test_first_dispatch_review_and_claim_are_continuous_and_in_the_originating_transaction(
        self,
    ):
        with self.at(0):
            mail = self.send(self.letter)
        first = self.current(mail)
        self.assertEqual(
            (first.stage, first.owner_id, first.capacity), ("review", self.admin.pk, "dispatch")
        )
        self.assertEqual(first.dispatch_by, self.clock + timedelta(hours=1))
        self.assertTrue(first.operation)
        with self.at(7):
            self.call(
                "post",
                f"inbox/{mail['id']}/review",
                dict(customer=self.client_org["id"], fields=mail["fields"]),
                version=mail["version"],
            )
        second = self.current(mail)
        first.refresh_from_db()
        self.assertEqual(first.until, second.since)
        self.assertEqual(first.end_operation, second.operation)
        self.assertEqual((second.stage, second.capacity), ("source", "dispatch"))
        self.assertNotEqual(first.phase, second.phase)
        self.assertEqual(first.dispatch_by, second.dispatch_by)
        with self.at(19):
            self.command(
                self.desk(mail),
                "assign",
                dict(owner=self.admin.pk, evidence="Took over the enquiry"),
            )
        third = self.current(mail)
        second.refresh_from_db()
        self.assertEqual(second.until, third.since)
        self.assertEqual(third.phase, second.phase)
        self.assertEqual(third.expected, first.source_due)
        self.assertEqual(third.phase_at, second.since)
        self.assertEqual(third.owner_id, self.admin.pk)
        self.assertEqual(third.capacity, "handle")
        self.assertIsNone(third.dispatch_by)
        self.assertEqual(self.intervals(mail).count(), 3)
        with transaction.atomic():
            task = self.task()
            self.assertEqual(self.current(task, "task").owner_id, self.admin.pk)
            transaction.set_rollback(True)
        self.assertFalse(self.intervals(task, "task").exists())

    def test_disabling_routed_staff_covers_new_work_and_previously_assigned_work(self):
        self.call(
            "post",
            "rfqs/configure",
            dict(
                version=0,
                reply_minutes=60,
                price_minutes=120,
                warning_minutes=15,
                routes=[dict(mode="", direction="", owner=self.sales.pk)],
                reason="Sales on duty",
            ),
        )
        mail = self.send(self.letter)
        first = self.current(mail)
        self.assertEqual(first.owner_id, self.sales.pk)
        self.disable(self.sales)
        replacement = self.current(mail)
        new = self.send(dict(self.letter, subject="Later receipt"))
        for entry in (replacement, self.current(new)):
            self.assertEqual((entry.owner_id, entry.capacity), (self.admin.pk, "dispatch"))
        first.refresh_from_db()
        self.assertEqual(first.until, replacement.since)
        self.assertEqual(first.expected, replacement.expected)
        self.assertEqual(first.phase, replacement.phase)
        self.assertFalse(DutySpan.objects.filter(until=None, owner=self.sales).exists())

    def test_missing_history_starts_at_handover_without_rewriting_earlier_facts(self):
        _, mail = self.data()
        RfqFile.objects.filter(workspace=self.workspace, enquiry_id=mail["id"]).update(
            owner=None, rule={"legacy": True}, reply_due=None, initial_due=None, price_due=None
        )
        self.intervals(mail).delete()
        DutyRoster.objects.filter(workspace=self.workspace).delete()
        with self.at(300):
            self.assertTrue(bootstrap(self.workspace.pk))
        duty = self.current(mail)
        self.assertTrue(duty.partial)
        self.assertEqual(duty.since, self.clock + timedelta(minutes=300))
        self.assertEqual(duty.dispatch_by, self.clock + timedelta(minutes=360))
        self.assertIsNone(duty.source_due)
        self.assertEqual(duty.owner_id, self.admin.pk)
        self.assertFalse(bootstrap(self.workspace.pk))
        self.assertTrue(bootstrap(self.workspace.pk, force=True))
        self.assertEqual(self.intervals(mail).count(), 1)
        doc = RfqFile.objects.get(enquiry_id=mail["id"])
        self.assertEqual((doc.owner_id, doc.reply_due, doc.price_due), (None, None, None))
        self.assertFalse(DutySpan.objects.filter(workspace=self.remote).exists())


class Handover(ResponsibilityCase):
    def path(self, obj, key="enquiry"):
        return f"responsibilities/{key}/{obj['id']}"

    def read(self, obj, key="enquiry"):
        return self.call("get", self.path(obj, key))

    def act(self, obj, action, *, key="enquiry", read=None, status=200, request=None, **data):
        detail = read or self.read(obj, key)
        head = {"HTTP_IDEMPOTENCY_KEY": request} if request else {}
        return self.call(
            "post",
            self.path(obj, key),
            dict(action=action, reason="Verify shift", basis=detail["basis"], **data),
            status,
            detail["item"]["version"],
            **head,
        )

    def test_elapsed_validity_blocks_stale_acceptance_without_resetting_the_stage(self):
        from zoneinfo import ZoneInfo

        from ops.ownership.inspection import inspect_office

        _, mail = self.data()
        day = self.today + timedelta(days=1)
        self.price["valid_until"] = str(day)
        self.quote(mail)
        original = self.current(mail)
        self.assertEqual(original.stage, "approval")
        self.act(mail, "propose", recipient=self.sales.pk)
        self.use(self.employee, self.workspace)
        before = self.read(mail)
        self.assertIn("accept", before["actions"])
        midnight = datetime.combine(
            day + timedelta(days=1), datetime.min.time(), ZoneInfo(self.workspace.time_zone)
        )
        with patch("django.utils.timezone.now", return_value=midnight.astimezone(UTC)):
            self.use(self.employee, self.workspace)
            self.assertEqual(self.desk(mail)["stage"], "expired")
            latest = self.read(mail)
            self.assertTrue(latest["recheck_offer"])
            self.assertNotIn("accept", latest["actions"])
            self.assertIn("decline", latest["actions"])
            self.assertNotEqual(before["basis"], latest["basis"])
            self.assertEqual(latest["item"]["current_stage"], "expired")
            self.assertEqual(latest["item"]["stage"], "approval")
            self.assertEqual(latest["item"]["member"], original.owner_id)
            self.act(mail, "accept", read=before, status=409)
            self.act(mail, "accept", read=latest, status=409)
            report = inspect_office(self.workspace)
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["counts"]["offers_to_recheck"], 1)
            self.assertEqual(self.current(mail).pk, original.pk)
            self.use(self.owner, self.workspace)
            for path in ("responsibilities", "responsibilities/bottlenecks"):
                rows = self.call("get", path, dict(resource="enquiry"))["results"]
                entry = next(r for r in rows if r["stage"] == "approval")
                self.assertEqual(entry["current_stage"], "expired")
                self.assertFalse(any("current_stage" in r for r in rows if r.get("end")))
            self.act(mail, "withdraw")
            self.act(mail, "propose", recipient=self.sales.pk)
            self.use(self.employee, self.workspace)
            self.assertFalse(self.read(mail)["recheck_offer"])
            self.act(mail, "accept")
            accepted = self.current(mail)
            self.assertEqual(accepted.owner_id, self.sales.pk)
            self.assertEqual(
                (accepted.phase, accepted.phase_at, accepted.expected),
                (original.phase, original.phase_at, original.expected),
            )
            self.assertTrue(inspect_office(self.workspace)["ok"])

    def test_operator_reconciliation_rejects_out_of_band_offer_drift_without_discarding_it(self):
        from ops.ownership.inspection import inspect_office
        from ops.ownership.models import DutyOffer

        mail = self.send(self.letter)
        self.act(mail, "propose", recipient=self.sales.pk)
        self.assertTrue(inspect_office(self.workspace)["ok"])
        DutyOffer.objects.filter(workspace=self.workspace).update(basis="0" * 64)
        report = inspect_office(self.workspace)
        self.assertEqual(report["failures"], {"outdated_offer": 1})
        self.use(self.employee, self.workspace)
        current = self.read(mail)
        self.assertNotIn("accept", current["actions"])
        self.assertEqual(current["item"]["member"], self.admin.pk)
        self.assertEqual(current["offers"][0]["state"], "pending")

    def test_handover_continuity_late_acceptance_and_idempotency(self):
        from uuid import uuid4

        with self.at(0):
            mail = self.send(self.letter)
        with self.at(8):
            initial = self.read(mail)
            self.act(mail, "propose", recipient=self.sales.pk)
            self.act(mail, "propose", recipient=self.sales.pk, read=initial, status=409)
        with self.at(72):
            pending = self.read(mail)
            self.assertEqual(pending["item"]["member"], self.admin.pk)
            self.assertTrue(pending["item"]["pending"]["late"])
            self.assertEqual(pending["item"]["escalation"]["id"], self.manager.pk)
            self.assertIsNone(self.desk(mail)["owner"])
            self.use(self.employee, self.workspace)
            tasks = self.call("get", "responsibilities", dict(scope="incoming"))
            self.assertEqual(tasks["count"], 1)
            view = self.read(mail)
            key = str(uuid4())
            result = self.act(mail, "accept", read=view, request=key)
            self.assertEqual(result, self.act(mail, "accept", read=view, request=key))
            self.act(mail, "accept", read=view, status=409)
            self.assertEqual(self.desk(mail)["owner"], self.sales.pk)
            after = self.read(mail)
            self.assertEqual(after["item"]["member"], self.sales.pk)
            self.assertEqual(len(after["history"]), 2)
            self.assertEqual(after["offers"][0]["state"], "accepted")
            self.assertEqual(after["offers"][0]["seconds"], 64 * 60)
            self.assertEqual(after["history"][0]["end"], after["history"][1]["start"])
            self.assertEqual(after["history"][1]["expected"], initial["item"]["expected"])
            self.call("get", "responsibilities/bottlenecks", status=403)
        self.use(self.owner, self.workspace)
        with self.at(78):
            report = self.call("get", "responsibilities/bottlenecks", dict(q=mail["number"]))
            self.assertEqual(report["count"], 1)
            self.assertEqual(report["totals"]["changes"], 1)
            self.assertEqual(report["totals"]["seconds"], 78 * 60)
            self.assertEqual(report["totals"]["late_seconds"], 18 * 60)
            self.assertEqual(report["totals"]["dispatch_seconds"], 72 * 60)
            self.assertEqual(report["totals"]["handover_seconds"], 64 * 60)
            self.assertEqual(report["totals"]["late_requests"], 1)
            self.assertEqual(report["totals"]["handover_late_seconds"], 4 * 60)
            self.assertEqual(report["totals"]["measured"], 0)
            self.assertIsNone(report["totals"]["p90_seconds"])
            for status in ("dispatch_late", "handover_late"):
                narrowed = self.call(
                    "get", "responsibilities/bottlenecks", dict(q=mail["number"], status=status)
                )
                self.assertEqual(narrowed["count"], 1)
                self.assertEqual(narrowed["order"], status + "_seconds")
            self.assertEqual(report["totals"]["dispatch_late_seconds"], 12 * 60)
            self.assertEqual(report["totals"]["requests"], 1)
            self.assertEqual(report["totals"]["late"], 1)

    def test_deactivated_proposer_cannot_leave_an_unusable_offer_and_identity_is_unique(self):
        for person in (self.employee, self.lead):
            person.first_name = "余宁"
            person.save(update_fields=["first_name"])
        mail = self.send(self.letter)
        self.use(self.lead, self.workspace)
        panel = self.read(mail)
        names = [item["name"] for item in panel["candidates"]]
        self.assertIn(f"余宁 · #{self.sales.pk}", names)
        self.assertIn(f"余宁 · #{self.manager.pk}", names)
        self.act(mail, "propose", recipient=self.sales.pk)
        self.use(self.owner, self.workspace)
        self.disable(self.manager)
        after = self.read(mail)
        self.assertIsNone(after["item"]["pending"])
        self.assertEqual(after["offers"][0]["state"], "ineligible")
        self.assertEqual(after["item"]["member"], self.admin.pk)

    def test_decline_cancel_and_deactivate_do_not_transfer(self):
        mail = self.send(self.letter)
        self.act(mail, "propose", recipient=self.sales.pk)
        self.use(self.employee, self.workspace)
        self.act(mail, "decline")
        self.use(self.owner, self.workspace)
        self.act(mail, "propose", recipient=self.sales.pk)
        self.act(mail, "withdraw")
        self.act(mail, "propose", recipient=self.sales.pk)
        self.disable(self.sales)
        view = self.read(mail)
        self.assertEqual(
            [o["state"] for o in view["offers"]], ["declined", "withdrawn", "ineligible"]
        )
        self.assertEqual(view["item"]["member"], self.admin.pk)
        self.assertIsNone(view["item"]["pending"])
        self.assertIsNone(self.desk(mail)["owner"])
        self.assertEqual(self.intervals(mail).count(), 1)

    def test_roster_changes_take_over_without_extending_deadlines(self):
        mail = self.send(self.letter)
        before = self.read(mail)["item"]
        path = "responsibilities/roster"
        config = self.call("get", path)
        data = dict(
            primary=self.manager.pk,
            alternate=self.admin.pk,
            dispatch_minutes=180,
            follow_minutes=240,
            reason="On call",
        )
        self.call("post", path, dict(data, alternate=self.sales.pk), 400, config["version"])
        self.call("post", path, data, 200, config["version"])
        self.call("post", path, data, 409, config["version"])
        during = self.read(mail)["item"]
        self.assertEqual(during["member"], self.manager.pk)
        self.assertEqual(during["dispatch_by"], before["dispatch_by"])
        self.disable(self.manager)
        self.assertEqual(self.read(mail)["item"]["member"], self.admin.pk)
        self.assertEqual(self.call("get", path)["primary"], self.admin.pk)
        self.use(self.employee, self.workspace)
        self.call("get", path, status=403)
        self.call("get", self.path(mail), status=404)
        self.use(self.owner, self.remote)
        self.call("get", self.path(mail), status=404)
        self.call(
            "post",
            self.path(mail),
            dict(action="withdraw", reason="Hidden", basis="0" * 64),
            404,
            1,
        )

    def test_follow_up_time_and_real_work_are_measured_separately(self):
        with self.at(0):
            task = self.task()
            self.act(task, "take", key="task")
        with self.at(5):
            self.act(
                task, "wait", key="task", follow_at=(self.clock + timedelta(minutes=25)).isoformat()
            )
        with self.at(12):
            self.act(task, "propose", key="task", recipient=self.sales.pk)
        with self.at(15):
            self.use(self.employee, self.workspace)
            self.act(task, "accept", key="task")
            self.assertEqual(self.call("get", f"tasks/{task['id']}")["owner"], self.sales.pk)
        with self.at(32):
            hold = self.read(task, "task")
            self.assertTrue(hold["item"]["late"])
            self.assertEqual(hold["item"]["waiting"], "Verify shift")
            self.act(task, "resume", key="task")
        with self.at(39):
            self.use(self.owner, self.workspace)
            stats = self.call("get", "responsibilities/bottlenecks", dict(q="Verify documents"))
            self.assertEqual(stats["count"], 1)
            self.assertEqual(stats["totals"]["seconds"], 39 * 60)
            self.assertEqual(stats["totals"]["waiting_seconds"], 27 * 60)
            self.assertEqual(stats["totals"]["changes"], 1)
            self.assertEqual(stats["totals"]["late"], 0)
            self.call(
                "get", "responsibilities/bottlenecks", dict(unknown_filter="do not ignore"), 400
            )

    def test_authorization_and_source_changes_disallow_stale_offers(self):
        mail = self.send(self.letter)
        viewer = self.member("viewer")
        restricted = Membership.objects.get(workspace=self.workspace, user=viewer)
        self.act(mail, "propose", recipient=restricted.pk, status=400)
        self.act(mail, "propose", recipient=self.sales.pk)
        self.use(self.employee, self.workspace)
        view = self.read(mail)
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )
        self.assertEqual(self.read(mail)["offers"][0]["state"], "superseded")
        self.use(self.employee, self.workspace)
        self.act(mail, "accept", read=view, status=404)
        self.use(viewer, self.workspace)
        self.call("get", "responsibilities", status=403)
        self.call(
            "post", self.path(mail), dict(action="accept", reason="Denied", basis="a" * 64), 403, 1
        )


class Elapsed(BillCase):
    def test_local_entry_date_parallel_tasks_and_repeated_clock_hour(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save()
        start = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)

        def read(**fields):
            self.use(self.owner, self.workspace)
            return self.call(
                "get",
                "responsibilities/bottlenecks",
                dict(shipment=self.jobs[0]["id"], resource="task", **fields),
            )

        with patch("django.utils.timezone.now", return_value=start):
            self.use(self.owner, self.workspace)
            first, second, _ = [
                self.create(
                    "tasks", dict(shipment=job["id"], title=f"Clearance {i}", due_on="2026-11-01")
                )
                for i, job in enumerate((self.jobs[0], self.jobs[0], self.jobs[1]))
            ]
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=1)):
            self.use(self.owner, self.workspace)
            self.call(
                "post",
                f"tasks/{first['id']}/complete",
                dict(resolution="Checked"),
                version=first["version"],
            )
        with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=90)):
            self.assertEqual(read(through="2026-10-31")["count"], 0)
            report = read(from_on="2026-11-01", through="2026-11-01")
            self.assertEqual((report["count"], len(report["groups"])), (2, 1))
            self.assertEqual(report["totals"]["seconds"], 150 * 60)
            self.assertEqual(report["totals"]["measured"], 1)
            self.assertEqual(report["groups"][0]["mean_seconds"], 3600)
            self.assertEqual(report["groups"][0]["p90_seconds"], 3600)
            self.assertEqual(read(status="complete")["count"], 1)
            self.assertEqual(report["totals"]["dispatch_late_seconds"], 30 * 60)
            self.assertEqual(report["totals"]["late"], 0)
            self.assertEqual(report["totals"]["open"], 1)
            (ended,) = read(status="ended")["results"]
            self.assertEqual((ended["target"], ended["seconds"]), (first["id"], 3600))
            (current,) = read(status="open")["results"]
            self.assertEqual((current["target"], current["seconds"]), (second["id"], 5400))
            self.assertEqual(read(q="Clearance 1")["count"], 1)

    def test_nearest_rank_is_not_a_page_average(self):
        from ops.ownership.reports import accepted_baseline

        self.assertEqual(accepted_baseline(list(range(100, 0, -1)))["p90_seconds"], 90)
        self.assertEqual(accepted_baseline([1, 2, 3, 4, 5, 6, 7, 8, 9, 10000])["p90_seconds"], 9)
        self.assertIsNone(accepted_baseline([])["mean_seconds"])

    def test_summary_counts_late_items_across_pages_before_ordering(self):
        job = self.jobs[0]
        start = timezone.now().replace(microsecond=0)
        now = start + timedelta(days=2)
        for index in range(32):
            self.create(
                "tasks",
                dict(shipment=job["id"], title=f"Proof {index:02d}", due_on=str(self.today)),
            )
        with patch("django.utils.timezone.now", return_value=now):
            self.use(self.owner, self.workspace)
            params = dict(q=job["number"], resource="task", status="late")
            path = "responsibilities/bottlenecks"
            first = self.call("get", path, params)
            next_ = self.call("get", path, dict(params, page=2))
            self.assertEqual((first["count"], len(next_["results"])), (32, 2))
            self.assertEqual(next_["totals"], first["totals"])
            self.assertEqual(first["totals"]["late"], 32)
            self.assertEqual(len({r["phase"] for r in first["results"] + next_["results"]}), 32)
            self.assertEqual(
                first["groups"][0]["late_seconds"],
                sum(row["late_seconds"] for row in first["results"] + next_["results"]),
            )

    def test_overlapping_dispatch_handover_and_carrier_wait_on_one_ocean_job(self):
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(self.workspace.time_zone)
        day = timezone.localdate(timezone=zone) + timedelta(days=1)
        start = datetime.combine(day, datetime.min.time(), tzinfo=zone) + timedelta(hours=18)
        ship = self.jobs[0]["id"]
        operator = self.member("ops")
        dispatcher = Membership.objects.get(workspace=self.workspace, user=self.owner)
        shift = Membership.objects.get(workspace=self.workspace, user=operator)

        def at(minutes):
            return patch(
                "django.utils.timezone.now",
                return_value=(start + timedelta(minutes=minutes)).astimezone(UTC),
            )

        def add(subject, *, owner=None, due=day):
            data = dict(shipment=ship, title=subject, due_on=str(due))
            if owner:
                data["owner"] = owner
            return self.create("tasks", data)

        with at(0):
            self.use(self.owner, self.workspace)
            task = add("Confirm reefer set point")
            path = f"responsibilities/task/{task['id']}"
            parallel = [
                add(name, owner=dispatcher.pk)
                for name in ("Broker mandate", "Packing list", "Terminal evidence")
            ]

        def record(action, reason, **extra):
            current = self.call("get", path)
            self.call(
                "post",
                path,
                dict(action=action, reason=reason, basis=current["basis"], **extra),
                version=current["item"]["version"],
            )

        with at(30):
            record("propose", "Reefer shift", recipient=shift.pk)
        for minute, item in zip((30, 60, 90), parallel, strict=True):
            with at(minute):
                self.call(
                    "post",
                    f"tasks/{item['id']}/complete",
                    dict(resolution="Verified"),
                    version=item["version"],
                )
        with at(149):
            old = self.call("get", path)["item"]
            self.assertTrue(old["pending"]["late"])
            self.assertEqual(old["member"], dispatcher.pk)
        with at(150):
            self.use(operator, self.workspace)
            record("accept", "I have the release order")
        with at(180):
            record("wait", "Waiting for carrier | Container 1")
        with at(660):
            self.use(operator, self.workspace)
            record("resume", "Carrier confirmed the temperature")
        with at(900):
            self.use(self.owner, self.workspace)
            add("Loading list", owner=dispatcher.pk, due=day + timedelta(days=1))
        with at(960):
            report = self.call(
                "get", "responsibilities/bottlenecks", dict(shipment=ship, resource="task")
            )
            detail = self.call("get", path)
        self.assertEqual(detail["item"]["member"], shift.pk)
        history = detail["history"]
        self.assertEqual([i["seconds"] for i in history], [9000, 1800, 28800, 18000])
        self.assertEqual(history[2]["waiting_label"], ["Waiting for carrier | Container 1"] * 2)
        self.assertEqual(len({s["phase"] for s in history}), 1)
        totals = report["totals"]
        for k, v in dict(
            count=5,
            open=2,
            ended=3,
            changes=1,
            measured=3,
            mean_seconds=3600,
            p90_seconds=5400,
            late=1,
        ).items():
            self.assertEqual(totals[k], v, k)
        first = report["results"][0]
        self.assertEqual(first["target"], task["id"])
        for k, m in dict(
            seconds=960,
            late_seconds=600,
            waiting_seconds=480,
            dispatch_seconds=150,
            dispatch_late_seconds=90,
            handover_seconds=120,
            handover_late_seconds=60,
        ).items():
            self.assertEqual(first[k], m * 60, k)
