# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from ops.facts.models import FactRevision
from ops.models import Enquiry, Membership, Quote, Shipment
from ops.rfq.models import RfqEvent, RfqFile

from .portal import PortalCase
from .test_actions import Act
from .test_correspondence import IntakeCase
from .test_duties import Coverage
from .test_pipeline import lead


def ahead(minutes):
    return (timezone.now() + timedelta(minutes=minutes)).isoformat()


class DeskTools:
    def desk(self, mail):
        return self.call("get", f"rfqs/{mail['id']}")

    def command(self, item, cmd, data, status=200, **extra):
        return self.call(
            "post",
            f"rfqs/{item['id']}/{cmd}",
            dict(basis=item["basis"], **data),
            status,
            item["version"],
            **extra,
        )

    def agenda(self, scope, **other):
        return self.call("get", "decisions", dict(group="sales", scope=scope, **other))["results"]

    def enquiries(self, **filters):
        return self.call("get", "rfqs", filters)


class CustomerDesk(DeskTools, Act, IntakeCase):
    def setUp(self):
        super().setUp()
        self.me = Membership.objects.get(workspace=self.workspace, user=self.owner).pk
        self.sales = self.member("sales")
        self.other = Membership.objects.get(user=self.sales).pk
        self.follow = dict(next_at=ahead(120), next_step="Call for dimensions")

    def test_review_without_opportunity_stays_in_queue_and_double_claim_fails(self):
        mail = self.send(self.letter)
        pending = self.agenda("unowned")
        self.assertEqual([r["id"] for r in pending], [mail["id"]])
        self.assertEqual(pending[0]["path"], f"/rfqs/{mail['id']}")
        self.assertTrue(pending[0]["at"])
        initial = self.desk(mail)
        self.assertIn("体积", initial["draft"]["zh"])
        self.assertIsNone(initial["first_at"])
        review = self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )
        self.assertEqual(review["channel"], initial["channel"])
        self.assertEqual(self.agenda("unowned")[0]["number"], review["number"])
        (mine,) = self.agenda("mine")
        self.assertEqual(mine["owner"], self.me)
        self.assertIsNone(mine["assignee"])
        self.assertEqual(mine["responsibility"]["capacity"], "dispatch")
        self.assertEqual(self.enquiries(scope="mine")["count"], 1)
        self.assertEqual(self.enquiries(scope="unowned", mode="air", destination="DE")["count"], 1)
        self.command(initial, "assign", dict(owner=self.me, evidence="old source"), 409)
        current = self.desk(mail)
        plan = self.preview(
            "rfqs.assign", current, dict(owner=self.me, basis=current["basis"], evidence="CN shift")
        )
        self.assertIsNone(self.desk(mail)["owner"])
        self.assertEqual(self.confirm(plan), self.confirm(plan))
        self.assertEqual(self.agenda("mine")[0]["number"], mail["number"])
        self.assertEqual(self.enquiries(scope="unowned")["count"], 0)
        self.use(self.sales, self.workspace)
        self.command(current, "assign", dict(owner=self.other, evidence="Concurrent takeover"), 409)
        self.command(
            self.desk(mail), "assign", dict(owner=self.other, evidence="Unauthorized"), 403
        )
        self.assertEqual(RfqEvent.objects.count(), 1)
        self.assertFalse(Shipment.objects.exists())
        self.assertTrue(FactRevision.objects.filter(resource="rfqfile").exists())

    def test_action_preview_and_commit_are_an_offer_until_acknowledged(self):
        mail = self.send(self.letter)
        row = self.desk(mail)
        plan = self.preview(
            "rfqs.assign",
            row,
            dict(owner=self.other, basis=row["basis"], evidence="Pricing handover"),
        )
        self.assertIsNone(self.desk(mail)["responsibility"]["pending"])
        self.assertEqual(self.confirm(plan), self.confirm(plan))
        current = self.desk(mail)
        self.assertIsNone(current["owner"])
        self.assertEqual(current["responsibility"]["member"], self.me)
        self.assertEqual(current["responsibility"]["pending"]["recipient"], self.other)
        self.use(self.sales, self.workspace)
        (incoming,) = self.agenda("mine")
        self.assertEqual(incoming["owner"], self.me)
        where = f"responsibilities/enquiry/{mail['id']}"
        details = self.call("get", where)
        self.assertEqual(len(details["offers"]), 1)
        self.call(
            "post",
            where,
            dict(action="accept", reason="Ready to price", basis=details["basis"]),
            version=details["item"]["version"],
        )
        claimed = self.desk(mail)
        self.assertEqual(claimed["owner"], self.other)
        self.assertEqual(claimed["responsibility"]["member"], self.other)
        self.assertIsNone(claimed["responsibility"]["pending"])

    def test_logging_a_contact_cannot_silently_take_a_pending_assignment(self):
        mail = self.send(self.letter)
        self.command(self.desk(mail), "assign", dict(owner=self.other, evidence="Next shift"))
        self.use(self.sales, self.workspace)
        self.command(
            self.desk(mail), "contact", dict(self.follow, kind="note", evidence="New dimensions")
        )
        current = self.desk(mail)
        self.assertIsNone(current["owner"])
        self.assertEqual(current["responsibility"]["member"], self.me)
        self.assertEqual(current["responsibility"]["capacity"], "dispatch")
        self.use(self.owner, self.workspace)
        details = self.call("get", f"responsibilities/enquiry/{mail['id']}")
        self.assertEqual(details["offers"][0]["state"], "superseded")

    def test_office_clock_preserved_across_policy_change_escalation_and_first_contact(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        now = datetime(2026, 11, 1, 5, 45, tzinfo=UTC)
        policy = dict(
            version=0,
            reply_minutes=40,
            price_minutes=240,
            warning_minutes=10,
            routes=[dict(mode="air", direction="export", owner=self.other)],
            reason="Air desk",
        )
        self.call("post", "rfqs/configure", policy)
        self.call("post", "rfqs/configure", policy, 409)
        with patch("django.utils.timezone.now", return_value=now):
            mail = self.send(self.letter)
            item = self.desk(mail)
            self.assertEqual(item["owner"], self.other)
            self.assertEqual(datetime.fromisoformat(item["reply_due"]) - now, timedelta(minutes=40))
            self.assertEqual(self.enquiries(scope="soon")["count"], 0)
            self.call("post", "rfqs/configure", dict(policy, version=1, reply_minutes=60))
        with patch("django.utils.timezone.now", return_value=now + timedelta(minutes=35)):
            self.assertEqual(self.enquiries(scope="soon")["count"], 1)
            self.assertEqual(self.desk(mail)["reply_due"], item["reply_due"])
        with patch("django.utils.timezone.now", return_value=now + timedelta(minutes=44)):
            self.assertEqual(self.agenda("review")[0]["window"], "late")
            self.assertEqual(self.enquiries(scope="late")["count"], 1)
            self.use(self.sales, self.workspace)
            self.assertEqual(self.agenda("mine")[0]["window"], "late")
            later = dict(evidence="New timing", price_due=ahead(360))
            self.command(item, "promise", later, 403)
            self.command(
                item,
                "contact",
                dict(
                    kind="note",
                    evidence="Check original",
                    next_at=ahead(30),
                    next_step="Seek details",
                ),
            )
            self.assertIsNone(self.desk(mail)["first_at"])
            contact = dict(
                kind="clarify",
                evidence="EML-123",
                recipient="Lumen",
                channel="email",
                next_at=ahead(210),
                next_step="Call",
            )
            self.command(self.desk(mail), "contact", dict(contact, happened_at=ahead(3)), 400)
            self.command(self.desk(mail), "contact", dict(contact, happened_at=ahead(-46)), 400)
            key = str(uuid4())
            item = self.desk(mail)
            for _ in range(2):
                self.command(item, "contact", contact, HTTP_IDEMPOTENCY_KEY=key)
            after = self.desk(mail)
            self.assertEqual(after["stage"], "waiting")
            self.assertEqual(after["first_via"], "external")
            self.assertEqual(len(after["events"]), 2)
            self.assertEqual(after["clock"], "price")
            self.assertEqual(self.enquiries(scope="late")["count"], 0)
            self.use(self.owner, self.workspace)
            self.command(after, "promise", later)
            result = self.desk(mail)
            self.assertEqual(result["initial_due"], item["price_due"])
            self.assertNotEqual(result["price_due"], result["initial_due"])
            self.assertEqual(result["first_at"], after["first_at"])
            self.send(
                dict(subject="Cartons", body="Volume: 1.2 CBM", evidence="Client reply"),
                f"inbox/{mail['id']}/reply",
                200,
                mail["version"],
            )
            self.assertEqual(self.desk(mail)["stage"], "supplement")

    def test_release_is_distinct_from_approval_and_a_sale_only_counts_after_conversion(self):
        _, mail = self.data()
        a = self.quote(mail)
        b = self.quote(self.call("get", f"inbox/{mail['id']}"))
        self.assertEqual(self.desk(mail)["stage"], "approval")
        q = self.call(
            "post", f"quotes/{a['id']}/review", dict(decision="approved"), version=a["version"]
        )
        self.assertEqual(self.desk(mail)["stage"], "release")
        self.assertIsNone(self.desk(mail)["first_at"])
        issue = dict(
            recipient="Buyer",
            channel="call",
            evidence="ref",
            event_on=str(self.today),
            follow_on=str(self.today + timedelta(days=1)),
            digest=q["exchange"]["digest"],
        )
        sent = self.call("post", f"quotes/{q['id']}/issue", issue, version=q["version"])
        item = self.desk(mail)
        self.assertEqual((item["stage"], item["first_via"]), ("feedback", "quote"))
        self.assertEqual(item["issued_at"], item["first_at"])
        self.command(item, "promise", dict(price_due=ahead(300), evidence="Too late"), 400)
        accepted = self.call(
            "post",
            f"quotes/{q['id']}/respond",
            dict(channel="call", kind="accepted", event_on=str(self.today), evidence="PO-14"),
            version=sent["version"],
        )
        self.assertEqual(self.desk(mail)["stage"], "accepted")
        self.assertFalse(Shipment.objects.exists())
        self.assertEqual(self.enquiries(scope="open")["count"], 1)
        job = self.call(
            "post", f"quotes/{q['id']}/accept", dict(evidence="PO-14"), 201, accepted["version"]
        )
        self.assertEqual(self.enquiries(stage="won")["count"], 1)
        self.assertEqual(self.desk(mail)["shipment"], job)
        totals = self.enquiries(by="owner")["review"]["totals"]
        self.assertEqual((totals["total"], totals["won"], totals["win_rate"]), (1, 1, 100))
        self.assertEqual(Quote.objects.get(pk=b["id"]).state, "void")
        self.assertEqual(self.agenda("unowned"), [])
        self.assertEqual(self.enquiries(scope="open")["count"], 0)

    def test_loss_rechecks_alternatives_and_reopening_never_reactivates_quotes(self):
        _, mail = self.data()
        self.quote(mail)
        old = self.desk(mail)
        reason = dict(reason="response", evidence="Buyer confirmed lost on reply time")
        self.command(old, "loss", dict(reason, alternatives=[]), 409)
        plan = self.preview(
            "rfqs.loss", old, dict(reason, alternatives=old["alternatives"], basis=old["basis"])
        )
        self.quote(self.call("get", f"inbox/{mail['id']}"))
        self.confirm(plan, 409)
        current = self.desk(mail)
        self.command(current, "loss", dict(reason, alternatives=current["alternatives"]))
        closed = self.desk(mail)
        self.assertEqual(closed["stage"], "lost")
        path = f"responsibilities/enquiry/{mail['id']}"
        archive = self.call("get", path)
        self.assertTrue(archive["ended"])
        self.assertEqual(archive["actions"], [])
        self.assertEqual(Quote.objects.filter(state="void").count(), 2)
        self.assertEqual(self.enquiries(loss="response")["count"], 1)
        reopen = dict(self.follow, owner=self.other, evidence="New route")
        self.use(self.sales, self.workspace)
        self.command(closed, "reopen", reopen, 403)
        self.use(self.owner, self.workspace)
        self.command(closed, "reopen", reopen)
        item = self.desk(mail)
        self.assertEqual(item["stage"], "source")
        self.assertEqual(item["events"][-1]["kind"], "lost")
        new = self.call("get", path)
        self.assertFalse(new["ended"])
        self.assertNotIn(new["history"][-1]["phase"], {s["phase"] for s in archive["history"]})
        self.assertEqual(item["alternatives"], [])
        self.assertEqual(item["owner"], self.other)

    def test_opportunity_ownership_and_suppressed_commercial_material(self):
        _, mail = self.data()
        self.command(
            self.desk(mail), "assign", dict(owner=self.other, evidence="Private on-call terms")
        )
        self.assertIsNone(self.desk(mail)["owner"])
        self.use(self.sales, self.workspace)
        path = f"responsibilities/enquiry/{mail['id']}"
        pending = self.call("get", path)
        self.call(
            "post",
            path,
            dict(action="accept", reason="My shift", basis=pending["basis"]),
            version=pending["item"]["version"],
        )
        self.use(self.owner, self.workspace)
        opp = self.create(
            "pipeline", lead(self.client_org, enquiry=mail["id"], enquiry_version=mail["version"])
        )
        self.assertEqual(opp["owner"], self.other)
        q = self.quote(mail)
        current = self.desk(mail)
        self.assertEqual(current["opportunity"], opp["id"])
        self.command(
            current,
            "loss",
            dict(
                evidence="Needs postponed", reason="postponed", alternatives=current["alternatives"]
            ),
        )
        self.assertEqual(self.desk(mail)["stage"], "lost")
        self.assertEqual(self.call("get", f"pipeline/{opp['id']}")["phase"], "lost")
        self.command(
            self.desk(mail), "reopen", dict(self.follow, owner=self.me, evidence="New commitment")
        )
        self.assertEqual(self.call("get", f"pipeline/{opp['id']}")["owner"], self.me)
        self.use(self.member("ops"), self.workspace)
        limited = self.desk(mail)
        for field in ("basis", "events", "staff", "opportunity", "offers", "alternatives", "loss"):
            self.assertNotIn(field, limited)
        self.assertNotIn(q["number"], str(limited))
        self.call("get", "rfqs", dict(loss="price"), 403)
        self.call("post", f"rfqs/{mail['id']}/assign", {}, 403)
        self.use(self.member("viewer"), self.workspace)
        self.call("get", "rfqs", status=403)
        self.use(self.owner, self.remote)
        self.call("get", f"rfqs/{mail['id']}", status=404)
        self.assertEqual(self.enquiries()["count"], 0)


class Ownership(DeskTools, Coverage, IntakeCase):
    def test_ineligible_assignment_and_transfer_reuse_the_original_clocks(self):
        old = self.mid(self.member("sales"))
        target = self.mid(self.member("pricing"))
        policy = dict(
            version=0,
            reply_minutes=60,
            price_minutes=120,
            warning_minutes=15,
            routes=[dict(mode="", direction="", owner=old)],
            reason="Desk",
        )
        self.call("post", "rfqs/configure", policy)
        _, mail = self.data()
        due = self.desk(mail)["reply_due"]
        self.change(old, "ops")
        self.assertEqual(self.enquiries(scope="unowned")["count"], 1)
        self.assertTrue(self.desk(mail)["owner_missing"])
        self.assertEqual(self.agenda("review")[0]["number"], mail["number"])
        second = self.send(dict(self.letter, subject="Different source"))
        self.assertIsNone(self.desk(second)["owner"])
        rows = self.duty(old)
        self.assertEqual([r["kind"] for r in rows], ["rfq"])
        self.complete(self.preview(old, rows, target))
        result = self.desk(mail)
        self.assertEqual(result["owner"], target)
        self.assertEqual(result["reply_due"], due)
        self.assertEqual(result["events"][0]["details"]["before"], old)


class CustomerChannel(DeskTools, PortalCase):
    def test_shared_questions_count_as_responses_without_exposing_internal_notes(self):
        self.enter(permissions=["quotes"])
        mail = self.post(
            "inquiries", dict(subject="Customer", body="Air export PVG to FRA"), format="multipart"
        )
        item = self.desk(mail)
        self.assertEqual(item["channel"], "portal")
        inbox = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(inbox["channel"], item["channel"])
        self.command(
            item,
            "contact",
            dict(
                kind="note", evidence="Internal: check rates", next_step="Review", next_at=ahead(20)
            ),
        )
        self.assertFalse(self.desk(mail)["first_at"])
        self.call(
            "post",
            f"inbox/{mail['id']}/ask",
            dict(message="Please confirm cargo weight"),
            version=mail["version"],
        )
        updated = self.desk(mail)
        self.assertEqual((updated["first_via"], updated["stage"]), ("portal", "waiting"))
        self.assertNotIn("check rates", str(self.retrieve(f"inquiries/{mail['id']}")))
        self.assertEqual(RfqFile.objects.count(), 1)
        self.assertEqual(Enquiry.objects.count(), 1)
