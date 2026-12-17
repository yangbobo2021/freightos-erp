# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from ops.borders.models import FilingEvent
from ops.cds.models import CDSTransmission
from ops.facts.models import Operation
from ops.models import Audit, Task
from ops.ownership.inspection import inspect_office
from ops.ownership.models import DutySpan

from .cds import CDSCase


class GatewayTests(CDSCase):
    def setUp(self):
        super().setUp()
        self.training()
        self.m = self.stage(approve=True)
        self.request = CDSTransmission.objects.get()
        self.identity = dict(
            workspace=self.workspace.pk,
            actor=self.owner.username,
            number=self.m["number"],
            environment="sandbox",
            sha256=self.request.checksum,
        )
        self.channel = dict(
            PORTFOLD_CDS_WORKSPACE=str(self.workspace.pk),
            PORTFOLD_CDS_ENVIRONMENT="sandbox",
            PORTFOLD_CDS_FILER=self.request.facts["declarant"],
            PORTFOLD_CDS_ACCESS_TOKEN="synthetic-for-contract-test",
            PORTFOLD_CDS_CSP="1",
        )
        self.conversation = str(uuid4())
        self.receipt = httpx.Response(202, headers={"X-Conversation-ID": self.conversation})

    def invoke(self, *, prefix=None, **options):
        stream = StringIO()
        with patch.dict(os.environ, prefix if prefix is not None else self.channel, clear=True):
            call_command("send_cds", stdout=stream, **{**self.identity, "send": True, **options})
        return stream.getvalue()

    def current_stage(self):
        check = inspect_office(self.workspace)
        self.assertTrue(check["ok"], check["examples"])
        return DutySpan.objects.filter(
            workspace=self.workspace, resource="cdstransmission", target=self.request.pk, until=None
        ).first()

    def test_claim_and_result_keep_separate_durable_duties_on_failed_local_commit(self):
        before = self.current_stage()
        self.assertEqual(before.stage, "approved")
        self.invoke(send=False, prefix={})
        self.assertEqual(self.current_stage(), before)
        calls = Operation.objects.filter(
            workspace=self.workspace, source__startswith="HOST send_cds/"
        )
        self.assertFalse(calls.exists())
        with patch("ops.cds.transport.httpx.Client.post", return_value=self.receipt) as post:
            with patch("ops.ownership.sync.reconcile", side_effect=RuntimeError("rollback claim")):
                with self.assertRaisesRegex(RuntimeError, "rollback claim"):
                    self.invoke()
            self.assertEqual(self.current_stage(), before)
            self.assertFalse(calls.exists())
            post.assert_not_called()

            def answer(*args, **kwargs):
                self.assertEqual(self.current_stage().stage, "sending")
                return self.receipt

            post.side_effect = answer
            from ops.ownership.sync import reconcile

            def fail_result(clock, targets=None):
                stamp = reconcile(clock, targets)
                if FilingEvent.objects.exists():
                    raise RuntimeError("rollback receipt")
                return stamp

            with patch("ops.ownership.sync.reconcile", side_effect=fail_result):
                with self.assertRaisesRegex(RuntimeError, "rollback receipt"):
                    self.invoke()
            self.assertFalse(FilingEvent.objects.exists())
            self.assertEqual(self.current_stage().stage, "sending")
            self.assertEqual(calls.get().source, "HOST send_cds/reserve")
            with self.assertRaises(CommandError):
                self.invoke()
            post.assert_called_once()

    def test_send_only_approved_environment_and_exact_bytes_once(self):
        with patch("ops.cds.transport.httpx.Client.post", return_value=self.receipt) as post:
            self.assertIn("no transmission", self.invoke(send=False, prefix={}))
            for changes in (
                dict(prefix={}),
                dict(workspace=self.remote.pk),
                dict(sha256="b" * 64),
                dict(actor="unknown"),
                dict(environment="production"),
                dict(prefix={**self.channel, "PORTFOLD_CDS_FILER": "WRONG"}),
            ):
                with self.assertRaises(CommandError):
                    self.invoke(**changes)
            post.assert_not_called()
            self.assertIn("official decision pending", self.invoke())
            with self.assertRaises(CommandError):
                self.invoke()
            post.assert_called_once()
            args, kwargs = post.call_args
            self.assertEqual(args[0], "https://test-api.service.hmrc.gov.uk/customs/declarations/")
            self.assertEqual(
                kwargs["headers"]["X-Submitter-Identifier"], self.request.facts["declarant"]
            )
            self.assertEqual(kwargs["headers"]["Accept"], "application/vnd.hmrc.1.0+xml")
            self.assertEqual(kwargs["headers"]["Content-Type"], "application/xml; charset=UTF-8")
            self.assertEqual(kwargs["content"], self.request.xml.encode())
        self.assertEqual(self.extra(self.m)["conversation"], self.conversation)
        self.assertEqual(self.extra(self.f)["state"], "sent")
        self.assertFalse(self.extra(self.f)["authority_ref"])
        self.assertEqual(FilingEvent.objects.get().channel, "cds")
        self.assertIsNone(self.current_stage())
        stages = DutySpan.objects.filter(
            workspace=self.workspace, resource="cdstransmission", target=self.request.pk
        ).order_by("pk")
        self.assertEqual(
            list(stages.values_list("stage", flat=True)), ["draft", "approved", "sending"]
        )
        self.assertEqual(stages[0].capacity, "review")
        self.assertNotEqual(stages[0].owner_id, self.request.author_id)
        self.assertEqual(stages[1].until, stages[2].since)
        self.assertEqual(
            Operation.objects.get(uid=stages[2].operation).source, "HOST send_cds/reserve"
        )
        self.assertEqual(
            Operation.objects.get(uid=stages[2].end_operation).source, "HOST send_cds/result"
        )
        self.assertNotIn(
            self.channel["PORTFOLD_CDS_ACCESS_TOKEN"], str(list(Audit.objects.values("changes")))
        )
        self.assertFalse(Task.objects.filter(work_link=self.m["link"], completed_at=None).exists())

    def test_timeout_prevents_replay_until_verified_resolution(self):
        with patch(
            "ops.cds.transport.httpx.Client.post", side_effect=httpx.ReadTimeout("Disconnected")
        ) as post:
            for _ in range(2):
                with self.assertRaises(CommandError):
                    self.invoke()
            post.assert_called_once()
        self.assertEqual(self.extra(self.m)["state"], "uncertain")
        self.assertEqual(self.current_stage().stage, "uncertain")
        self.send(self.f, code=400)
        self.act(self.m, "recall", self.note, 400)
        data = dict(outcome="received", **self.note)
        self.act(self.m, "reconcile", dict(data, conversation="unknown"), 400)
        self.use(self.broker, self.workspace)
        self.act(self.m, "reconcile", dict(data, conversation=self.conversation), 403)
        self.use(self.supervisor, self.workspace)
        self.act(self.m, "reconcile", dict(data, conversation=self.conversation))
        self.assertEqual(self.extra(self.m)["state"], "sent")
        self.assertEqual(self.extra(self.f)["state"], "sent")

    def test_missing_conversation_cannot_register_filing(self):
        with patch("ops.cds.transport.httpx.Client.post", return_value=httpx.Response(202)):
            with self.assertRaises(CommandError):
                self.invoke()
        self.assertEqual(self.extra(self.m)["state"], "uncertain")
        self.assertEqual(self.extra(self.f)["state"], "approved")
        self.act(self.m, "reconcile", dict(outcome="absent", **self.note))
        self.assertEqual(self.extra(self.m)["state"], "failed")
        self.assertEqual(self.extra(self.f)["state"], "approved")
        second = self.add("cds-transmissions", dict(self.preview(), **self.note))
        self.assertEqual(self.extra(second)["state"], "draft")

    def test_remote_validation_failure_keeps_entry_unsent_and_discards_payload(self):
        with patch(
            "ops.cds.transport.httpx.Client.post",
            return_value=httpx.Response(400, content=b"remote-body-private"),
        ):
            with self.assertRaises(CommandError):
                self.invoke()
        self.assertEqual(self.extra(self.m)["state"], "failed")
        self.assertNotIn("remote-body-private", str(self.view(self.m)))
        self.assertEqual(self.extra(self.f)["events"], [])
        self.assertTrue(Task.objects.filter(work_link=self.f["link"], completed_at=None).exists())

    def test_after_interrupted_transport_claim_requires_wait_before_verification(self):
        with patch(
            "ops.cds.transport.httpx.Client.post", side_effect=RuntimeError("process interrupted")
        ):
            with self.assertRaises(RuntimeError):
                self.invoke()
        self.assertEqual(self.extra(self.m)["state"], "sending")
        from ops.continuity.departure import change, current

        review = current()
        self.assertEqual(review["in_transit"], 1)
        with self.assertRaisesMessage(CommandError, "outstanding exchanges"):
            change("pause", review["confirm"], "Suspension planned")
        data = dict(outcome="absent", **self.note)
        self.act(self.m, "reconcile", data, 400)
        CDSTransmission.objects.update(started_at=timezone.now() - timedelta(minutes=11))
        self.act(self.m, "reconcile", data)
        self.assertEqual(self.extra(self.m)["state"], "failed")

    def test_ack_survives_concurrent_profile_change_and_flags_review(self):
        def change(*a, **kw):
            self.act(self.p, "withdraw", self.note)
            return self.receipt

        with patch("ops.cds.transport.httpx.Client.post", side_effect=change):
            self.invoke()
        self.assertEqual(self.extra(self.m)["state"], "sent")
        self.assertEqual(self.extra(self.f)["state"], "sent")
        self.assertTrue(
            Task.objects.filter(
                work_link=self.e["link"], source="declaration-evidence", completed_at=None
            ).exists()
        )
