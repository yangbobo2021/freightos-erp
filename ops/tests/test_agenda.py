# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest.mock import patch

from django.utils import timezone

from ops.models import Audit, Brief, Consol, Customer, Document, Membership, Shipment, Task
from ops.training import populate

from .air import AirCase
from .base import BusinessCase
from .sea import SeaCase
from .test_credit_control import Control
from .test_profit import EarningsCase


class Agenda:
    def listing(self, **kw):
        return self.call("get", "decisions", kw)

    def actions(self, **kw):
        return self.listing(**kw)["results"]


class Evidence(Agenda, BusinessCase):
    def test_multiple_documents_have_one_signal_and_archiving_preserves_deadline(self):
        day = timezone.localdate()
        party = Customer.objects.create(workspace=self.workspace, number="C1", name="Customer")
        lane = dict(
            workspace=self.workspace,
            origin="CNSHA",
            destination="NLRTM",
            mode="ocean",
            direction="export",
        )
        master = Consol.objects.create(
            **lane,
            number="M1",
            cutoff=day,
            etd=day,
            eta=day + timedelta(days=30),
        )
        job = Shipment.objects.create(
            **lane,
            number="S1",
            customer=party,
            customer_name=party.name,
            stage="booked",
            equipment="20GP",
            packages=5,
            quantity=1,
            consol=master,
        )
        for i, amount in enumerate((5, 7, 9)):
            data = f"Cartons {amount}".encode()
            Document.objects.create(
                workspace=self.workspace,
                shipment=job,
                number=f"D{i}",
                kind="invoice",
                data=data,
                checksum=sha256(data).hexdigest(),
                fields={"packages": amount},
                archived_reason="Superseded" if i == 2 else "",
            )
        rows = self.actions()
        self.assertEqual([r["kind"] for r in rows], ["mismatch", "cutoff"])
        self.assertEqual(rows[0]["refs"], ["S1", "D0", "D1"])
        self.assertEqual(rows[1]["due"], str(day))
        job.documents.filter(number="D1").update(archived_reason="Duplicate")
        self.assertEqual(self.actions(group="docs")[0]["refs"], ["D0"])
        job.documents.update(archived_reason="Superseded")
        self.assertEqual([r["kind"] for r in self.actions()], ["cutoff"])

    def test_source_mismatch_becomes_one_owned_followup(self):
        self.workspace.training = True
        self.workspace.save(update_fields=["training"])
        populate(self.workspace, self.owner)
        home = self.call("get", "overview")
        all_items = self.listing()
        self.assertEqual(home["attention"], all_items["count"])
        self.assertEqual(home["urgent"], all_items["levels"].get("0", 0))
        self.assertEqual(
            [r["key"] for r in home["alerts"]], [r["key"] for r in all_items["results"][:6]]
        )
        issue = next(i for i in self.actions(group="docs") if i["kind"] == "mismatch")
        self.assertEqual(issue["priority"], 0)
        self.assertIn(issue["issues"][0]["values"][1]["source"], issue["refs"])
        self.assertEqual(issue["proposal"], dict(shipment=issue["id"]))
        self.assertNotIn("task", issue)
        before = (Task.objects.count(), Audit.objects.count())
        plan = self.create("briefs", issue["proposal"])
        self.assertEqual(Task.objects.count(), before[0])
        row = self.actions(q=issue["number"], group="docs")[0]
        self.assertNotIn("proposal", row)
        self.assertEqual(row["plan"]["number"], plan["number"])
        choice = next(r for r in plan["brief"]["actions"] if r["code"] == "conflict")
        self.call(
            "post",
            "briefs/" + str(plan["id"]) + "/execute",
            dict(choice=choice["key"], reason="Checked"),
            version=plan["version"],
        )
        task = Task.objects.get(shipment_id=issue["id"], source="issue-conflict")
        rows = self.actions(q=task.number)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["task"]["number"], task.number)
        self.assertEqual(self.actions(q=task.number, nature="task"), rows)
        self.assertFalse(self.actions(q=task.number, nature="signal"))
        self.assertEqual(rows[0]["path"], issue["path"])
        self.assertNotIn("proposal", rows[0])
        self.assertEqual(rows[0]["owner"], task.owner_id)
        count = Audit.objects.count()
        self.call("get", "decisions", {"q": task.number})
        self.assertEqual(Audit.objects.count(), count)
        self.use(self.owner, self.remote)
        self.assertEqual(self.listing()["count"], 0)

    def test_filter_counts_assignee_time_query_and_pagination(self):
        today = timezone.localdate()
        owner = Membership.objects.get(workspace=self.workspace, user=self.owner)
        Task.objects.bulk_create(
            [
                Task(
                    workspace=self.workspace,
                    title="Shipping Case " + str(i),
                    number=f"TUT{i:04d}",
                    due_on=today + timedelta(days=(i % 3) - 1),
                    owner=owner if i % 2 else None,
                )
                for i in range(42)
            ]
        )
        first = self.listing()
        self.assertEqual(first["count"], 42)
        self.assertEqual(first["scopes"], dict(all=42, mine=42, unowned=21))
        self.assertTrue(all(row["owner"] == owner.pk for row in first["results"]))
        self.assertEqual(
            {r["responsibility"]["capacity"] for r in first["results"]}, {"dispatch", "handle"}
        )
        self.assertEqual(first["windows"], dict(all=42, today=14, late=14, future=14))
        second = self.listing(page=2)
        self.assertEqual(len({s["key"] for s in first["results"] + second["results"]}), 42)
        self.assertEqual(self.listing(scope="mine", group="task", window="late")["count"], 14)
        current = self.listing(scope="mine", window="due", nature="task")
        self.assertEqual(current["count"], 28)
        self.assertEqual(current["types"], {"task": 28})
        self.assertEqual([r["window"] for r in current["results"]], ["late"] * 14 + ["today"] * 14)
        self.assertEqual(current["levels"], {"all": 28, "1": 28})
        self.assertEqual(self.listing(scope="mine", window="due", nature="signal")["count"], 0)
        self.assertEqual(self.listing(scope="unowned", q="case TUT", priority="1")["count"], 14)
        self.assertEqual(self.listing(scope="mine", q="TUT0001")["results"][0]["window"], "today")
        for params in ({"page": 0}, {"group": "secret"}, {"q": "q" * 121}, {"scope": "you"}):
            self.call("get", "decisions", params, 400)

    def test_inclusive_range_keeps_local_deadlines_and_all_facets_across_pages(self):
        self.workspace.time_zone = "Asia/Shanghai"
        self.workspace.save(update_fields=["time_zone"])
        owner = Membership.objects.get(workspace=self.workspace, user=self.owner)
        boundary = datetime(2026, 3, 3, 16, tzinfo=UTC)
        Task.objects.bulk_create(
            [
                Task(
                    workspace=self.workspace,
                    owner=owner,
                    title="Booking",
                    number=f"TZ{i}",
                    due_on=boundary.date(),
                    target_at=boundary + timedelta(hours=i),
                )
                for i in range(-1, 49)
            ]
        )
        dates = {"from_on": "2026-03-04", "through": "2026-03-05"}
        first = self.listing(**dates, order="time")
        second = self.listing(**dates, order="time", page=2)
        self.assertEqual(first["count"], 48)
        self.assertEqual(first["scopes"], {"all": 48, "mine": 48})
        self.assertEqual(second["types"], {"task": 48})
        self.assertEqual(first["windows"]["all"], 48)
        self.assertEqual(
            [row["number"] for row in first["results"] + second["results"]],
            [f"TZ{i}" for i in range(48)],
        )
        self.assertEqual(self.listing(through="2026-03-03")["count"], 1)
        self.assertEqual(self.listing(from_on="2026-03-06")["count"], 1)
        self.call("get", "decisions", dict(dates, through="2026-03-03"), 400)
        self.call("get", "decisions", dict(dates, through="2026-02-29"), 400)

    def test_draft_from_inbox_is_visible_only_under_permitted_scope(self):
        self.workspace.training = True
        self.workspace.save(update_fields=["training"])
        populate(self.workspace, self.owner)
        mail = next(r for r in self.actions(group="sales") if r["kind"] == "mail")
        self.assertEqual(Brief.objects.count(), 0)
        p = self.create("briefs", mail["proposal"])
        latest = next(i for i in self.actions(group="sales") if i["number"] == mail["number"])
        self.assertEqual(latest["plan"]["id"], p["id"])
        self.assertNotIn("proposal", latest)
        self.use(self.member("ops"), self.workspace)
        self.assertEqual(self.actions(group="plan"), [])
        self.assertNotIn(p["number"], str(self.listing()))
        self.assertFalse(self.actions(scope="review", group="sales"))
        self.use(self.member("viewer"), self.workspace)
        self.assertFalse(self.actions(group="sales"))
        self.assertFalse(any(s.get("proposal") for s in self.actions()))


class AirAgenda(Agenda, AirCase):
    def test_repeated_hour_does_not_extend_the_three_hour_cutoff_warning(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        self.base = datetime.fromisoformat("2026-11-01T04:30Z")
        with patch("django.utils.timezone.now", return_value=self.base) as clock:
            self.use(self.owner, self.workspace)
            self.setup_file()
            self.book([self.flight("PN304", "PVG", "FRA", 4.5, 16)])
            (row,) = self.actions(group="air", scope="mine")
            self.assertEqual(row["at"], "2026-11-01T03:00:00-05:00")
            self.assertEqual(row["priority"], 1)
            clock.return_value += timedelta(minutes=30)
            (row,) = self.actions(group="air", scope="mine")
            self.assertEqual(row["priority"], 0)

    def test_first_live_leg_cutoff_and_change_path(self):
        self.setup_file()
        p = self.flight("PN301", "PVG", "DOH", 3, 12)
        q = self.flight("PN302", "DOH", "FRA", 15, 22)
        self.flight("PN303", "DOH", "FRA", 20, 30)
        order = self.book([p, q])
        (row,) = self.actions(group="air", scope="mine")
        self.assertEqual(row["path"], order["link"])
        self.assertIn("PN301", row["refs"])
        self.assertNotIn("PN302", row["refs"])
        self.assertEqual(row["priority"], 0)
        self.assertEqual(row["due"], str(timezone.localdate(self.base + timedelta(hours=2))))
        self.assertEqual(datetime.fromisoformat(row["at"]), self.base + timedelta(hours=2))
        self.assertEqual(self.actions(window="late", group="air"), [])
        self.act(order, "accept", {"evidence": "Confirmation"})
        self.assertIn("收运", self.actions(group="air")[0]["label"][0])
        data = {"operation": "reschedule", "arrive": self.t(14), "evidence": "Delay of PN301"}
        change = self.act(p, "impact", data)["preview"]["options"][0]
        self.act(p, "apply", change["values"])
        (row,) = self.actions(group="air")
        self.assertEqual(row["kind"], "task")
        self.assertEqual(row["path"], order["link"])
        self.assertTrue(row["managed"])
        self.assertIn("PN301", row["title"])
        search = {"earliest": self.t(1), "latest": self.t(32)}
        options = self.act(order, "replan", search)["preview"]["options"]
        self.act(order, "replace", {**options[0]["values"], "evidence": "New connection"})
        (row,) = self.actions(group="air")
        self.assertEqual(row["kind"], "air")
        self.assertFalse(self.actions(q="PN302"))


class OceanAgenda(Agenda, SeaCase):
    def test_managed_booking_response_resolves_only_at_source(self):
        booking = self.booking()
        self.attach(booking, self.job())
        self.request(booking)
        (row,) = self.actions(group="sea")
        self.assertEqual(row["path"], booking["link"])
        self.assertTrue(row["managed"] and row["mine"])
        self.assertEqual(row["window"], "today")
        self.response(booking)
        self.assertEqual(self.actions(group="sea"), [])


class FinancialAgenda(Agenda, Control, EarningsCase):
    def test_review_eligibility_live_receipts_and_multi_line_bill(self):
        a, b = self.charge(direction="AP"), self.charge(1, direction="AP")
        bill = self.create(
            "bills",
            self.draft(
                a,
                b,
                reference="AP-552",
                evidence="Vendor copy",
                submit=True,
                issue_on=self.date(-12),
                due_on=self.date(-2),
            ),
        )
        self.create("credit-controls", self.proposal())
        order = self.advance()
        self.assertFalse(self.actions(scope="review"))
        self.use(self.peer, self.workspace)
        self.assertEqual(
            {r["kind"] for r in self.actions(scope="review")}, {"bill", "limit", "funds"}
        )
        approved = self.post(order, "decide", approve=True, opinion="Approved")
        self.act(bill, "approve")
        self.assertEqual([r["kind"] for r in self.actions(scope="review")], ["limit"])
        (row,) = self.actions(q="AP-552")
        self.assertEqual(row["window"], "late")
        self.assertIn("331.56", row["why"][0])
        self.assertEqual(row["path"], "/bills/" + str(bill["id"]))
        self.assertEqual(row["priority"], 1)
        self.use(self.owner, self.workspace)
        self.record(approved)
        self.assertFalse(self.actions(q=order["number"]))
        self.bank(a["charge"], "65.78", ref="PP001")
        self.assertIn("265.78", self.actions(q="AP-552")[0]["why"][0])
        for role in ("ops", "viewer", "sales", "auditor"):
            self.use(self.member(role), self.workspace)
            self.assertEqual(self.actions(group="money"), [])
            self.assertNotIn("AP-552", str(self.call("get", "overview")["alerts"]))

    def test_unbroken_promise_suppresses_contact_and_invoice_has_no_duplicate(self):
        self.issue()
        self.issue("EX002", index=1)
        (row,) = self.actions(group="money")
        self.assertIn("331.56", row["why"][0])
        self.assertIn("EX001", row["refs"])
        self.assertIn("EX002", row["refs"])
        self.assertIn("/collections?party=Aster+Forwarding", row["path"])
        self.promise()
        self.assertFalse(self.actions(group="money"))

    def test_pending_cost_and_payment_review_remove_duplicate_intent(self):
        fee = self.charge(direction="AP")
        self.create(
            "accruals",
            dict(items=[fee], service_on=self.date(-5), due_on=self.date(-1), evidence="Receipt"),
        )
        (item,) = self.actions(group="money")
        self.assertEqual(item["kind"], "accrual")
        self.assertIn("charge=" + str(fee["charge"]), item["path"])
        other = self.issue("VND-x", direction="AP", index=1)
        self.assertEqual(self.actions(q="VND-x")[0]["kind"], "overdue")
        self.create("funds", self.payout(dict(charge=other, version=2)))
        self.assertFalse(self.actions(q="VND-x"))
        self.use(self.peer, self.workspace)
        self.assertEqual([r["kind"] for r in self.actions(scope="review")], ["funds"])
