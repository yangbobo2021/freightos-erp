# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep current forwarding obligations visible when an employee leaves or changes roles."""

from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.air.models import AirBooking
from ops.billing.models import FreightBill
from ops.models import Audit, Membership, Role, Rule, Shipment, Task
from ops.sales.models import Opportunity, QuoteRelease
from ops.teamwork.models import DutyTransfer

from .air import AirCase
from .base import BusinessCase
from .test_billing import BillCase
from .test_offers import QuoteTools
from .test_pipeline import lead


class Coverage:
    def mid(self, user):
        return Membership.objects.get(workspace=self.workspace, user=user).pk

    def duty(self, member, **filters):
        return self.call("get", f"duties/{member}", filters)["results"]

    def list(self):
        return {r["id"]: r for r in self.call("get", "duties")["people"]}

    def change(self, mid, role, active=True, status=200, version=1):
        return self.call(
            "post", "team", dict(action="member", id=mid, role=role, active=active), status, version
        )

    def items(self, rows):
        return [dict(id=r["id"], kind=r["kind"], version=r["version"]) for r in rows]

    def preview(self, mid, rows, target=None, status=200):
        data = dict(previous=mid, items=self.items(rows))
        if target:
            data["recipient"] = target
        return self.call("post", "duty-transfers/preview", data, status)

    def complete(self, plan, status=201, **kw):
        data = dict(
            previous=plan["previous"]["id"],
            recipient=plan["recipient"]["id"],
            items=self.items(plan["items"]),
            digest=plan["digest"],
            reason="Shift change CN-27",
        )
        return self.call("post", "duty-transfers", data, status, **kw)


class Shift(Coverage, BusinessCase):
    def setUp(self):
        super().setUp()
        self.earlier = self.member("ops", "former")
        self.first = self.mid(self.earlier)
        self.cover = self.mid(self.member("ops", "successor"))
        self.client_rep = self.mid(self.member("service"))
        self.viewer = self.mid(self.member("viewer"))
        self.customer = self.create("customers", dict(name="Inbound air"))
        self.job = dict(
            mode="air",
            equipment="LOOSE",
            category="general",
            direction="import",
            origin="PVG",
            destination="LAX",
            quantity=1,
            customer=self.customer["id"],
            owner=self.first,
        )
        self.rule = dict(title="Follow up", offset_days=1, stage="booked", owner=self.first)
        self.task = dict(
            title="Check assignment",
            due_on=str(timezone.localdate() - timedelta(days=1)),
            owner=self.first,
        )

    def test_inactive_owner_new_assignee_deadline_and_idempotent_receipt(self):
        job = self.create("shipments", self.job)
        t = self.create("tasks", dict(self.task, shipment=job["id"]))
        self.create("rules", self.rule)
        self.change(self.first, "ops", False)
        with self.assertRaises(KeyError):
            self.list()[Membership.objects.get(workspace=self.remote).pk]
        self.assertEqual(self.list()[self.first]["missing"], 3)

        def work(scope):
            return [
                r["number"] for r in self.call("get", "decisions", dict(scope=scope))["results"]
            ]

        self.assertIn(t["number"], work("unowned"))
        rows = self.duty(self.first, missing="1")
        self.assertEqual(len(rows), 3)
        self.assertEqual(self.duty(self.first, q=job["number"])[0]["number"], t["number"])
        self.assertTrue(rows[0]["late"])
        plan = self.preview(self.first, rows)
        self.assertEqual(plan["recommended"], self.cover)
        self.assertEqual(plan["recipient"]["after"], 3)
        self.assertNotIn(self.viewer, [s["id"] for s in plan["candidates"]])
        self.assertEqual(Task.objects.get(pk=t["id"]).owner_id, self.first)
        self.assertFalse(DutyTransfer.objects.exists())
        key = str(uuid4())
        header = self.complete(plan, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(header, self.complete(plan, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(self.list()[self.cover]["counts"]["direct"], 3)
        self.assertEqual(self.duty(self.first), [])
        self.assertNotIn(t["number"], work("unowned"))
        self.use(Membership.objects.get(pk=self.cover).user, self.workspace)
        self.assertIn(t["number"], work("mine"))
        self.use(self.owner, self.workspace)
        self.assertEqual(str(Task.objects.get(pk=t["id"]).due_on), self.task["due_on"])
        self.assertEqual(Shipment.objects.get().owner_id, self.cover)
        self.assertEqual(Rule.objects.get().owner_id, self.cover)
        self.assertFalse(Membership.objects.get(pk=self.first).active)
        self.assertEqual(Audit.objects.filter(action="duty_owner").count(), 3)
        copy = self.call("get", f"duty-transfers/{header['id']}")
        self.assertEqual(copy["items"], plan["items"])
        self.assertEqual(copy["reason"], "Shift change CN-27")
        history = self.call("get", "duty-transfers", dict(member=self.first))
        self.assertEqual([header], history["results"])
        self.use(self.owner, self.remote)
        self.call("get", f"duty-transfers/{header['id']}", status=404)
        self.call("get", f"duties/{self.first}", status=404)
        self.assertFalse(self.call("get", "duty-transfers")["count"])

    def test_page_total_uses_all_matching_items_and_keeps_earliest_due(self):
        job = self.create("shipments", self.job)
        Task.objects.bulk_create(
            [
                Task(
                    workspace=self.workspace,
                    shipment_id=job["id"],
                    number=f"MT{i:04d}",
                    title="Daily reminder",
                    owner_id=self.first,
                    due_on=timezone.localdate() - timedelta(days=i),
                )
                for i in range(32)
            ]
        )

        def page(number):
            return self.call(
                "get", f"duties/{self.first}", dict(group="direct", q="reminder", page=number)
            )

        self.assertEqual(page(1)["count"], 32)
        self.assertEqual(page(1)["counts"], {"task": 32})
        self.assertEqual(page(1)["results"][0]["number"], "MT0031")
        self.assertEqual([r["number"] for r in page(2)["results"]], ["MT0001", "MT0000"])
        self.assertEqual(len(self.duty(self.first, kind="job")), 1)
        self.call("get", f"duties/{self.first}", {"kind": "different"}, status=400)

    def test_old_version_or_increased_workload_blocks_entire_transfer(self):
        self.create("shipments", self.job)
        self.create("rules", self.rule)
        rows = self.duty(self.first)
        self.preview(self.first, rows, self.viewer, 409)
        self.preview(self.first, rows, Membership.objects.get(workspace=self.remote).pk, 409)
        self.preview(self.first, rows + rows, status=400)
        old = self.preview(self.first, rows)
        self.create("tasks", dict(self.task, owner=self.cover))
        self.complete(old, 409)
        next_plan = self.preview(self.first, rows)
        self.change(self.cover, "viewer")
        self.complete(next_plan, 409)
        self.change(self.cover, "ops", version=2)
        self.complete(next_plan, 409)
        latest = self.preview(self.first, rows, self.client_rep)
        rule = Rule.objects.get()
        self.call("patch", f"rules/{rule.pk}", dict(title="Adjusted"), version=rule.version)
        self.complete(latest, 409)
        self.assertFalse(DutyTransfer.objects.exists())
        self.assertEqual(Shipment.objects.get().owner_id, self.first)

    def test_unsupported_owner_rule_failure_and_two_supervisors(self):
        for path, data in [("tasks", self.task), ("shipments", self.job), ("rules", self.rule)]:
            self.call("post", path, dict(data, owner=self.viewer), 400)
        self.create("rules", dict(self.rule, stage="draft"))
        manager = self.member(Role.MANAGER)
        another = self.member(Role.ADMIN, "admin_two")
        self.change(self.first, "viewer")
        self.use(another, self.workspace)
        self.change(self.first, "ops", False, 409)
        self.assertEqual(Membership.objects.get(pk=self.first).role, "viewer")
        self.create("shipments", dict(self.job, owner=self.cover))
        self.assertIsNone(Task.objects.get().owner_id)
        self.use(manager, self.workspace)
        self.change(self.first, "ops", status=403)
        self.assertTrue(self.duty(self.first))
        self.use(self.earlier, self.workspace)
        for uri in ("duties", "duty-transfers", f"duties/{self.first}"):
            self.call("get", uri, status=403)
        self.call("post", "duty-transfers/preview", {}, 403)
        self.call("post", "duty-transfers", {}, 403)

    def test_managed_and_queued_items_return_to_original_authority(self):
        team = self.call(
            "post",
            "teams",
            dict(name="Night", minutes=240, urgent=30, seats=[dict(member=self.cover, capacity=8)]),
        )
        t = self.create("tasks", self.task)
        Task.objects.filter(pk=t["id"]).update(managed=True)
        u = self.create("tasks", self.task)
        Task.objects.filter(pk=u["id"]).update(team_id=team["id"])
        cases = self.duty(self.first, group="queue")
        self.assertEqual(len(cases), 2)
        self.preview(self.first, cases, status=400)
        self.assertEqual(self.duty(self.first, group="direct"), [])
        self.assertFalse(DutyTransfer.objects.exists())


class Review(Coverage, BillCase):
    def test_bills_preserve_maker_and_flag_loss_of_independent_reviewer(self):
        author = self.mid(self.owner)
        backup = self.mid(self.peer)
        bill = self.create("bills", self.draft(self.charge(), submit=True))
        self.create("bills", self.draft(self.charge(1)))
        self.assertEqual(self.list()[author]["counts"]["source"], 1)
        entry = self.duty(author, group="review")[0]
        self.assertEqual(entry["reviewers"], 1)
        path = f"responsibilities/freightbill/{bill['id']}"
        initial = self.call("get", path)
        self.assertEqual(
            (initial["item"]["capacity"], initial["item"]["member"]), ("review", backup)
        )
        self.assertNotIn(author, [p["id"] for p in initial["candidates"]])
        self.preview(author, [entry], backup, status=400)
        self.change(backup, "accountant", False)
        self.assertEqual(self.list()[author]["missing"], 1)
        self.assertTrue(self.duty(author, missing=True)[0]["missing"])
        waiting = self.call("get", path)
        self.assertEqual(
            (waiting["item"]["capacity"], waiting["item"]["reason"], waiting["item"]["member"]),
            ("dispatch", "review_gap", author),
        )
        self.assertNotIn("take", waiting["actions"])
        self.act(bill, "approve", 403)
        self.assertEqual(FreightBill.objects.get(pk=bill["id"]).preparer_id, author)
        self.member(Role.FINANCE)
        self.assertFalse(self.duty(author, missing=True))


class Sales(Coverage, QuoteTools, BusinessCase):
    def test_quote_and_pipeline_history_preserved_during_followup_reassignment(self):
        author = self.mid(self.owner)
        speaker = self.mid(self.member(Role.SALES))
        self.create("pipeline", lead(self.c))
        quote = self.issue(self.approved())
        old = QuoteRelease.objects.get()
        stage = Opportunity.objects.get()
        rows = self.duty(author)
        self.assertEqual({r["kind"] for r in rows}, {"sale", "offer"})
        change = self.complete(self.preview(author, rows, speaker))
        self.assertEqual(change["count"], 2)
        new = QuoteRelease.objects.get()
        case = Opportunity.objects.get()
        self.assertEqual([case.owner_id, new.owner_id], [speaker, speaker])
        self.assertEqual(
            (new.issued_by_id, new.digest, new.presentation),
            (old.issued_by_id, old.digest, old.presentation),
        )
        self.assertEqual(case.next_on, stage.next_on)
        self.assertEqual(case.next_step, stage.next_step)
        self.assertEqual(new.follow_on, old.follow_on)
        self.assertEqual(new.quote_id, quote["id"])


class Flights(Coverage, AirCase):
    def test_live_air_booking_keeps_hops_and_deadlines(self):
        self.setup_file()
        flight = self.flight()
        self.book([flight])
        booking = AirBooking.objects.get()
        steward = self.mid(self.member(Role.DISPATCH))
        origin = self.mid(self.owner)
        items = self.duty(origin, kind="air")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["due"])
        self.complete(self.preview(origin, items, steward))
        booking.refresh_from_db()
        self.assertEqual(booking.owner_id, steward)
        self.assertEqual(booking.state, "requested")
        self.assertEqual(booking.hops.filter(active=True).count(), 1)
