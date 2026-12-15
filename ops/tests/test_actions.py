# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from ops.actions.models import ActionProposal
from ops.air.models import AirBooking
from ops.billing.models import FreightBill
from ops.facts.models import FactRevision, Operation
from ops.models import Charge, Membership, Payment, Quote, Shipment, Workspace

from .air import AirCase
from .test_billing import BillCase
from .test_correspondence import IntakeCase


class Act:
    def preview(self, code, row=None, params=None, status=201, channel="ai", key=None):
        fields = dict(
            action=code, channel=channel, arguments=params or {}, purpose="Written approval on file"
        )
        if row:
            fields.update(target=row["id"], version=row["version"])
        return self.call(
            "post", "actions/preview", fields, status, HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )

    def confirm(self, plan, status=200, **override):
        payload = dict(confirm=True, fingerprint=plan["fingerprint"])
        return self.call("post", "actions/" + plan["uid"], {**payload, **override}, status)


class ProposalCases(Act, IntakeCase):
    def test_preview_accept_and_open_without_side_effects_or_replay(self):
        _, review = self.data()
        q = self.quote(review)
        approval = dict(decision="approved", note="Reviewed by regional lead")
        key = str(uuid4())
        plan = self.preview("quotes.review", q, approval, key=key)
        self.assertEqual(plan, self.preview("quotes.review", q, approval, key=key))
        self.preview("quotes.review", q, {**approval, "decision": "rejected"}, 409, key=key)
        self.assertEqual(Quote.objects.get().state, "draft")
        self.assertEqual(plan["impact"][0]["changes"]["state"], ["draft", "approved"])
        self.assertEqual(plan["impact"][0]["statement"]["totals"], q["totals"])
        self.confirm(plan, 400, confirm=False)
        self.confirm(plan, 400, confirm="true")
        self.confirm(plan, 400, fingerprint="wrong")
        self.confirm(plan, 400, decision="rejected")
        approved = self.confirm(plan)
        self.assertEqual(approved["status"], "executed")
        self.assertEqual(approved["result"]["state"], "approved")
        self.assertEqual(self.confirm(plan), approved)
        op = Operation.objects.get(uid=approved["operation"])
        self.assertEqual(op.context["proposal"], plan["uid"])
        self.assertEqual(op.authority["role"], "admin")
        count = Workspace.objects.get(pk=self.workspace.pk).sequence
        plan = self.preview(
            "quotes.accept",
            approved["result"],
            dict(evidence="Signed customer order"),
            channel="workflow",
        )
        self.assertFalse(Shipment.objects.exists())
        self.assertEqual(Workspace.objects.get(pk=self.workspace.pk).sequence, count)
        self.assertTrue(
            any(row["kind"] == "shipments" and row["effect"] == "create" for row in plan["impact"])
        )
        posted = self.confirm(plan)
        self.assertEqual(self.confirm(plan), posted)
        self.assertEqual(Shipment.objects.count(), 1)
        job = Shipment.objects.get()
        self.assertEqual(job.pk, posted["result"]["id"])
        self.assertEqual(
            FactRevision.objects.get(resource="shipment", target=job.pk).operation.context[
                "proposal"
            ],
            plan["uid"],
        )
        self.assertEqual(job.quote_id, q["id"])

    def test_changed_target_changed_associated_record_role_revocation_and_scope(self):
        _, review = self.data()
        q = self.quote(review)
        approval = dict(decision="approved", note="Current services")
        plan = self.preview("quotes.review", q, approval)
        self.use(self.member("manager"), self.workspace)
        self.confirm(plan, 404)
        self.use(self.owner, self.remote)
        self.confirm(plan, 404)
        self.use(self.member("ops"), self.workspace)
        self.preview("quotes.review", q, approval, 403)
        self.use(self.owner, self.workspace)
        self.call("patch", f"quotes/{q['id']}", {"sell": "6.3"}, version=q["version"])
        self.confirm(plan, 409)
        self.assertEqual(Quote.objects.get().state, "draft")
        Membership.objects.filter(user=self.owner, workspace=self.workspace).update(
            role="ops", version=2
        )
        self.confirm(plan, 403)
        self.call("get", "actions/" + plan["uid"], status=403)

    def test_all_commands_have_permissions_and_local_bindings(self):
        from ops.boards.base import BOARDS
        from ops.interfaces.commands import CONTROLLERS, bindings
        from ops.product import BASE

        commands = self.call("get", "actions")
        expected = {
            slug + "." + c.code
            for slug in BASE
            for c in BOARDS[slug].commands.values()
            if not c.preview
            and "admin" in BOARDS[slug].read
            and "admin" in (c.roles or BOARDS[slug].write)
        }
        self.assertEqual({o["code"] for o in commands if o["board"]}, expected)
        self.assertFalse(BOARDS["capacity-plans"].commands)
        for item in commands:
            command = bindings()[item["code"]]
            self.assertTrue(all(item["title"]))
            if command.board:
                original = BOARDS[command.kind].commands[command.verb]
                self.assertFalse(original.preview)
                self.assertTrue(hasattr(BOARDS[command.kind], original.method))
            else:
                self.assertTrue(callable(getattr(CONTROLLERS[command.kind], command.verb)))
                if command.creates:
                    form = self.call("get", "actions", dict(action=command.code))
                    self.assertTrue(form["parameters"])

    def test_form_schema_roles_and_exact_fields(self):
        options = self.call("get", "actions", dict(kind="quotes"))
        self.assertTrue(
            any(row["code"] == "quotes.review" and row["approval"] == "lead" for row in options)
        )
        self.assertTrue(all(row["confirmation"] and row["roles"] for row in options))
        form = self.call("get", "actions", dict(action="quotes.create"))
        self.assertTrue(
            {"enquiry", "enquiry_version", "rate_version", "buy", "sell"}
            <= {f["key"] for f in form["parameters"]}
        )
        self.preview("unknown.operation", status=404)
        self.preview("quotes.review", params={"decision": "approved"}, status=400)
        self.preview("customers.create", params={"name": "A", "foreign": True}, status=400)
        self.use(self.member("viewer"), self.workspace)
        self.assertFalse(self.call("get", "actions"))
        self.preview("customers.create", params={"name": "A"}, status=403)

    def test_expired_changed_and_cancelled_proposals_never_post(self):
        data = dict(name="Second customer")
        plan = self.preview("customers.create", params=data)
        self.call("post", "actions/" + plan["uid"], dict(cancel=True, reason="Hold off"))
        self.confirm(plan, 409)
        changed = self.preview("customers.create", params=data)
        ActionProposal.objects.filter(uid=changed["uid"]).update(arguments={"name": "Forged"})
        self.confirm(changed, 409)
        expires = self.preview("customers.create", params=data)
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(hours=26)):
            self.use(self.owner, self.workspace)
            self.confirm(expires, 409)
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(self.call("get", "customers", dict(q="Second"))["results"])


class RealAccounts(Act, BillCase):
    def test_financial_approval_allocation_and_reversal_follow_the_same_rules(self):
        a = self.charge()
        draft = self.draft(
            a,
            dict(self.charge(1), amount="245.77", tax="5.77", reason="Terminal charge"),
            submit=True,
        )
        plan = self.preview("bills.create", params=draft, channel="human")
        self.assertFalse(FreightBill.objects.exists())
        self.assertEqual(sum(x["resource"] == "billline" for x in plan["impact"]), 2)
        bill = self.confirm(plan)["result"]
        self.preview("bills.approve", bill, status=403)
        self.use(self.peer, self.workspace)
        review = self.preview("bills.approve", bill)
        self.assertFalse(Charge.objects.exclude(state="estimated").exists())
        summary = next(row["statement"] for row in review["impact"] if row["kind"] == "bills")
        self.assertEqual(
            [
                summary[k]
                for k in ("party", "currency", "amount", "tax", "net", "balance", "variance")
            ],
            [self.party, "USD", "411.55", "5.77", "405.78", "411.55", "79.99"],
        )
        self.assertEqual(self.confirm(review)["result"]["balance"], "411.55")
        c = self.call("get", f"charges/{a['charge']}")
        pay = self.preview(
            "charges.pay",
            c,
            dict(amount="145.78", paid_on=str(self.today), reference="Bank-001"),
            channel="api",
        )
        applied = next(row["statement"] for row in pay["impact"] if row["kind"] == "charges")
        self.assertEqual(
            [applied[k] for k in ("currency", "amount", "paid", "outstanding", "shipment_number")],
            ["USD", "165.78", "145.78", "20.00", self.jobs[0]["number"]],
        )
        result = self.confirm(pay)
        self.assertEqual(self.confirm(pay), result)
        self.assertEqual(Payment.objects.count(), 1)
        row = result["result"]
        reverse = dict(payment=Payment.objects.get().pk, reason="Incorrect receipt")
        self.preview("charges.reverse", row, reverse, 403)
        self.use(self.owner, self.workspace)
        undo = self.preview("charges.reverse", row, reverse)
        reopened = next(row["statement"] for row in undo["impact"] if row["kind"] == "charges")
        self.assertEqual([reopened[k] for k in ("paid", "outstanding")], ["0.00", "165.78"])
        self.assertFalse(Payment.objects.get().reversed_reason)
        self.confirm(undo)
        self.assertEqual(Payment.objects.get().reversed_reason, reverse["reason"])
        self.assertEqual(self.call("get", f"charges/{row['id']}")["outstanding"], "165.78")

    def test_task_preview_shows_the_real_job_and_checks_the_assignment(self):
        job = self.jobs[0]
        assigned = Membership.objects.get(workspace=self.workspace, user=self.peer)
        values = dict(
            title="Confirm shortage",
            priority="high",
            owner=assigned.pk,
            shipment=job["id"],
            due_on=str(self.today),
        )
        plan = self.preview("tasks.create", params=values)
        statement = next(row["statement"] for row in plan["impact"] if row["kind"] == "tasks")
        self.assertEqual(
            [statement[k] for k in ("shipment_number", "shipment_version", "owner", "owner_name")],
            [
                job["number"],
                job["version"],
                assigned.pk,
                self.peer.first_name or self.peer.username,
            ],
        )
        self.call(
            "patch", f"shipments/{job['id']}", {"reference": "Amended booking"}, 200, job["version"]
        )
        self.confirm(plan, 409)
        self.assertFalse(self.call("get", "tasks")["results"])
        fresh = self.preview("tasks.create", params=values)
        Membership.objects.filter(pk=assigned.pk).update(version=assigned.version + 1)
        self.confirm(fresh, 409)
        self.assertFalse(self.call("get", "tasks")["results"])

    def test_changed_related_charge_rejects_confirmation_without_an_edition(self):
        a = self.charge()
        proposal = self.preview("bills.create", params=self.draft(a))
        Charge.objects.filter(pk=a["charge"]).update(version=2)
        self.confirm(proposal, 409)
        self.assertFalse(FreightBill.objects.exists())


class AirActions(Act, AirCase):
    def test_preview_reserves_no_capacity_then_applies_once(self):
        self.setup_file()
        flight = self.flight()
        plan = self.preview("air-files.request", self.view(self.file), self.book_data([flight]))
        self.assertFalse(AirBooking.objects.exists())
        self.assertTrue(any(row["kind"] == "air-bookings" for row in plan["impact"]))
        submitted = self.confirm(plan)
        self.assertEqual(self.confirm(plan), submitted)
        booking = AirBooking.objects.get()
        self.assertEqual(booking.state, "requested")
        detail = self.call("get", "actions", dict(action="air-bookings.accept", target=booking.pk))
        self.assertEqual(detail["current"], booking.version)
        self.assertTrue(detail["parameters"])
