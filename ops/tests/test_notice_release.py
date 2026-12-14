# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Drafting, second-person review and evidence of actual delivery are distinct."""

from ops.dispatches.models import DispatchEdition, DispatchLog, DispatchNotice

from .portal import ClientTools
from .test_dispatches import DispatchCase


class NoticeRelease(ClientTools, DispatchCase):
    def test_each_recipient_and_new_edition_requires_review_before_delivery(self):
        customer = self.enter(self.client_org, permissions=["track"])
        job = self.booked()
        internal = "Hold payment. Keep this text internal."
        suggestions = [
            self.plan(job, topic="confirm", instruction=internal),
            self.plan(job, topic="confirm", agent=self.agent["id"], instruction=internal),
        ]
        self.assertFalse(DispatchNotice.objects.exists() or DispatchEdition.objects.exists())
        self.assertEqual(self.retrieve("notices")["count"], 0)
        notices = [self.draft(p, reply=True) for p in suggestions]
        self.assertEqual(DispatchNotice.objects.count(), 2)

        def publish(item, status):
            self.act(
                item,
                "publish",
                dict(contact=customer["id"], evidence="Named and authorized"),
                status,
            )

        def stopped(item, state):
            saved = self.edition(item)
            self.assertEqual((self.extra(item)["state"], saved.state), (state, state))
            before = DispatchEdition.objects.values().get(pk=saved.pk)
            self.assertIsNone(saved.sent_at)
            self.assertIsNone(saved.sender_id)
            self.assertIsNone(saved.portal_id)
            self.assertFalse(saved.reference or saved.channel or saved.outcome)
            self.copy(item, 404)
            self.sent(item, 400)
            publish(item, 400)
            self.retrieve(f"notices/{saved.pk}", 404)
            self.assertEqual(self.retrieve("notices")["count"], 0)
            self.assertEqual(DispatchEdition.objects.values().get(pk=saved.pk), before)
            self.assertFalse(DispatchLog.objects.filter(kind="send").exists())

        def export_only(item, recipient):
            version = self.edition(item)
            self.assertEqual(version.state, "ready")
            self.assertNotEqual(version.author_id, version.reviewer_id)
            self.assertIsNotNone(version.reviewed_at)
            before = DispatchEdition.objects.values().get(pk=version.pk)
            message = self.copy(item)
            self.assertEqual(str(message["To"]), recipient["email"])
            self.assertEqual(str(message["X-Unsent"]), "1")
            self.assertNotIn(internal, message.get_content())
            self.assertEqual(DispatchEdition.objects.values().get(pk=version.pk), before)
            self.assertFalse(DispatchLog.objects.filter(kind="send").exists())
            self.assertEqual(self.retrieve("notices")["count"], 0)

        for item in notices:
            self.review(item, 403, as_user=self.owner)
            stopped(item, "review")
        self.review(notices[1], result="reject")
        stopped(notices[1], "change")
        self.review(notices[0])
        export_only(notices[0], self.client_org)
        stopped(notices[1], "change")
        # A changed destination invalidates an approved edition.
        org = self.client_org
        updated = self.call(
            "patch",
            f"customers/{org['id']}",
            dict(email="new-booking@example.org"),
            200,
            org["version"],
        )
        self.assertEqual(updated["email"], "new-booking@example.org")
        stopped(notices[0], "change")
        for item, recipient in zip(notices, (updated, self.agent), strict=True):
            replan = self.act(item, "replan")["preview"]["options"][0]["values"]
            self.act(
                item,
                "amend",
                dict(replan, due=self.date(2), authority="New instructions", reply=True),
            )
            self.assertEqual(self.edition(item).revision, 2)
            stopped(item, "review")
            self.review(item, as_user=self.desk)
            export_only(item, recipient)
            initial = DispatchEdition.objects.get(notice_id=item["id"], revision=1)
            self.assertEqual(initial.state, "superseded")
            self.assertIsNone(initial.sent_at)
            self.retrieve(f"notices/{initial.pk}", 404)

        publish(notices[1], 400)
        self.sent(notices[1], reference="AGENT-MAIL-72")
        agent = self.edition(notices[1])
        self.assertEqual(
            (agent.state, agent.channel, agent.reference), ("sent", "email", "AGENT-MAIL-72")
        )
        self.assertIsNone(agent.portal_id)
        self.assertIsNotNone(agent.sent_at)
        self.assertEqual(self.retrieve("notices")["count"], 0)
        self.assertEqual(self.edition(notices[0]).state, "ready")
        publish(notices[0], 200)
        delivered = self.edition(notices[0])
        self.assertEqual(
            (delivered.state, delivered.channel, delivered.portal_id),
            ("sent", "portal", customer["id"]),
        )
        self.assertIsNotNone(delivered.sent_at)
        self.assertEqual(self.retrieve("notices")["count"], 1)
        self.assertEqual(self.retrieve(f"notices/{delivered.pk}")["text"], delivered.text)
        self.retrieve(f"notices/{agent.pk}", 404)
        self.assertEqual(DispatchLog.objects.filter(kind="send").count(), 2)
        self.assertFalse(DispatchEdition.objects.filter(revision=1, sent_at__isnull=False).exists())
