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
from rest_framework.exceptions import ValidationError

from ops.cds import transport
from ops.cds.models import CDSNotice
from ops.cds.schemas import META, RES
from ops.entries.guards import guard, guard_step
from ops.models import Shipment, Stage, Task
from ops.ownership.inspection import inspect_office
from ops.ownership.models import DutySpan

from .cds import CDSCase


class NoticeTests(CDSCase):
    def setUp(self):
        super().setUp()
        self.training()
        self.conversation = str(uuid4())
        self.start = timezone.now().replace(microsecond=0) - timedelta(minutes=10)
        with patch("django.utils.timezone.now", return_value=self.start):
            self.m = self.stage(approve=True)
            data = self.extra(self.m)
            self.lrn = data["facts"]["lrn"]
            target = (self.workspace.pk, self.m["number"], self.owner.username)
            self.channel = dict(
                PORTFOLD_CDS_WORKSPACE=str(self.workspace.pk),
                PORTFOLD_CDS_ENVIRONMENT="sandbox",
                PORTFOLD_CDS_FILER=data["facts"]["declarant"],
                PORTFOLD_CDS_ACCESS_TOKEN="delegated-example",
                PORTFOLD_CDS_PULL_TOKEN="app-example",
            )
            with patch.dict(os.environ, self.channel, clear=True):
                transport.reserve(*target, "sandbox", data["checksum"], True)
                transport.finish(
                    *target,
                    data["checksum"],
                    transport.Delivery("sent", 202, "", self.conversation),
                )
        self.job_model = Shipment.objects.get(pk=self.job0["id"])

    def response(
        self, code, offset=60, edition=1, lrn=None, mrn="26GB0123456789AB00", errors="", ref=None
    ):
        stamp = (self.start + timedelta(seconds=offset)).strftime("%Y%m%d%H%M%SZ")
        return f"""<Response xmlns="{RES}">
        <FunctionCode>{code}</FunctionCode>
        <FunctionalReferenceID>{ref or uuid4().hex}</FunctionalReferenceID>
        <IssueDateTime><ds:DateTimeString formatCode="304">{stamp}</ds:DateTimeString></IssueDateTime>
        {errors}
        <Declaration>
        <FunctionalReferenceID>{lrn or self.lrn}</FunctionalReferenceID>
        <ID>{mrn}</ID><VersionID>{edition}</VersionID>
        </Declaration></Response>"""

    def xml(self, *responses):
        return f"""<md:MetaData xmlns:md="{META}" xmlns:ds="urn:wco:datamodel:WCO:Response_DS:DMS:2">
        <md:WCODataModelVersionCode>3.6</md:WCODataModelVersionCode><md:WCOTypeName>RES</md:WCOTypeName>
        {"".join(responses)}
        </md:MetaData>"""

    def record(self, xml, ref=None):
        return self.add(
            "cds-notices",
            dict(transmission=self.m["id"], reference=ref or str(uuid4()), xml=xml, **self.note),
        )

    def pending(self, *responses):
        n = self.record(self.xml(*responses))
        self.assertEqual(self.extra(n)["state"], "pending", self.extra(n)["issues"])
        return n

    def test_multiple_responses_in_time_order_identity_and_human_verification(self):
        n = self.pending(self.response("01", 100), self.response("02", 70))
        self.assertEqual([x["symbol"] for x in self.extra(n)["parts"]], ["DMSRCV", "DMSACC"])
        self.act(n, "apply", self.note)
        self.assertEqual(self.extra(self.f)["state"], "registered")
        self.assertEqual(self.extra(n)["cursor"], 1)
        self.act(n, "apply", self.note)
        self.assertEqual(self.extra(n)["state"], "applied")
        self.act(n, "apply", self.note, 400)
        self.assertEqual(self.extra(self.f)["state"], "accepted")
        late = self.pending(self.response("09", 200))
        early = self.pending(self.response("08", 150))
        self.act(late, "apply", self.note, 400)
        self.act(early, "apply", self.note)
        self.assertEqual(self.extra(self.f)["state"], "accepted")
        self.verified(self.f)
        with self.assertRaises(ValidationError):
            guard(self.job_model)
        self.act(late, "apply", self.note)
        guard(self.job_model)
        with self.assertRaises(ValidationError):
            guard_step(self.job_model, Stage.CLOSED, self.today)
        self.verified(self.f)
        guard_step(self.job_model, Stage.CLOSED, self.today)
        self.assertFalse(Task.objects.filter(source="cds-notice", completed_at=None).exists())
        self.assertIn(late["number"], str(self.view(self.m)))

    def test_bad_mrn_lrn_duplicate_and_outdated_version_are_not_release(self):
        original = self.xml(self.response("01", edition=2))
        accepted = self.record(original)
        self.act(accepted, "apply", self.note)
        for xml in (
            original,
            self.xml(self.response("09", lrn="DIFFERENT")),
            self.xml(self.response("09", mrn="26GB0123456789AB10")),
            self.xml(self.response("09", offset=-3600)),
            self.xml(self.response("99")),
            "<MetaData />",
            "not XML",
        ):
            n = self.record(xml)
            self.assertEqual(self.extra(n)["state"], "exception")
            self.act(n, "apply", self.note, 400)
            disposition = dict(resolution="mismatch", **self.note)
            self.act(n, "resolve", disposition, 400)
            self.use(self.supervisor, self.workspace)
            self.act(n, "resolve", disposition)
            self.use(self.owner, self.workspace)
        stale = self.pending(self.response("09", edition=1))
        self.act(stale, "apply", self.note, 400)
        self.assertEqual(self.extra(self.f)["state"], "accepted")

    def test_rejection_pointer_and_initial_context_must_be_confirmed(self):
        n = self.pending(
            self.response(
                "03",
                errors="<Error><ValidationCode>ERR12</ValidationCode><Pointer><DocumentSectionCode>42A</DocumentSectionCode><TagID>D013</TagID></Pointer></Error>",
            )
        )
        self.assertEqual(self.extra(n)["parts"][0]["errors"][0]["fields"], ["42A/D013"])
        self.act(n, "apply", self.note, 400)
        self.act(n, "apply", dict(initial=True, **self.note))
        self.assertEqual(self.extra(self.f)["state"], "held")
        self.verified(self.f)
        self.assertEqual(self.extra(self.e)["state"], "correction")

    def pull(self, *responses, environment="sandbox"):
        with (
            patch.dict(os.environ, self.channel, clear=True),
            patch("ops.cds.pull.httpx.Client.get", side_effect=responses) as get,
        ):
            call_command(
                "pull_cds",
                number=self.m["number"],
                workspace=self.workspace.pk,
                actor=self.owner.username,
                environment=environment,
                stdout=StringIO(),
            )
            return get.call_args_list

    def listing(self, identifier, phase, conversation=None):
        path = "/notifications/conversationId/" + (conversation or self.conversation)
        return httpx.Response(
            200,
            content=f'<resource href="{path}/"><link rel="self" href="{path}"/><link rel="notification" href="/notifications/{phase}/{identifier}"/></resource>',
        )

    def test_conversation_isolation_and_recovery_after_remote_dequeue(self):
        key = str(uuid4())
        with self.assertRaises(CommandError):
            self.pull(environment="production")
        with self.assertRaises(CommandError):
            self.pull(self.listing(key, "pulled", str(uuid4())))
        self.assertEqual(CDSNotice.objects.count(), 0)
        with self.assertRaises(CommandError):
            self.pull(self.listing(key, "unpulled"), httpx.ReadTimeout("Interrupted"))
        self.assertEqual(CDSNotice.objects.get().state, "fetching")
        history = DutySpan.objects.filter(workspace=self.workspace, resource="cdsnotice").order_by(
            "pk"
        )
        self.assertEqual(history.get().stage, "fetching")
        self.assertTrue(inspect_office(self.workspace)["ok"])
        message = self.xml(self.response("09"))
        calls = self.pull(
            self.listing(key, "pulled"), httpx.Response(200, content=message.encode())
        )
        self.assertEqual(calls[1].args[0], "/notifications/pulled/" + key)
        row = CDSNotice.objects.get()
        self.assertEqual(row.state, "pending", row.issues)
        self.assertEqual(list(history.values_list("stage", flat=True)), ["fetching", "pending"])
        self.assertEqual(history[0].until, history[1].since)
        self.assertTrue(inspect_office(self.workspace)["ok"])
        self.assertEqual(bytes(row.xml), message.encode())
        calls = self.pull(self.listing(key, "pulled"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(CDSNotice.objects.count(), 1)
        self.assertEqual(self.extra(self.f)["state"], "sent")
        self.act({"link": "/work/cds-notices/" + str(row.pk)}, "apply", self.note)
        self.verified(self.f)
        self.assertEqual(self.extra(self.f)["state"], "cleared")
