# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.care.models import CaseEvent, ServiceCase, ServicePlan, ServicePosting
from ops.models import Charge
from ops.teamwork.access import requirements

from .portal import ClientTools
from .test_care import CaseDesk


class ClientServices(ClientTools, CaseDesk):
    def setUp(self):
        super().setUp()
        self.enter(
            self.client_org,
            permissions=["track", "service", "extras"],
            scope="selected",
            jobs=[self.job["id"]],
        )

    def case(self, **kw):
        answer = self.post("services", dict(self.data, **kw), version=self.job["version"])
        self.path = "services/" + str(answer["id"])
        self.board = dict(link="/work/service-cases/" + str(answer["id"]))
        return self.board

    def last(self):
        return self.retrieve(self.path)

    def say(self, action, code=200, note="Confirmed in portal", key=None, version=None, **kw):
        return self.post(
            self.path,
            dict(action=action, note=note, **kw),
            code,
            version=version or self.last()["version"],
            key=key,
        )

    def proposed(self):
        desk = self.case()
        self.quote(desk)
        self.approve(desk)
        self.assertFalse(self.last()["offers"])
        self.act(desk, "send", self.send, 400)
        self.act(desk, "publish", self.proof)
        self.assertEqual(self.last()["state"], "sent")
        return self.last()["offers"][0]

    def answer(self, decision, code=200, **kw):
        row = self.last()["offers"][0]
        self.say(
            "decide",
            code,
            **dict(
                dict(decision=decision, digest=row["digest"], revision=row["copy"]["revision"]),
                **kw,
            ),
        )

    def complete(self, extra="Done"):
        self.act(self.board, "start", self.deliver)
        self.use(self.operator, self.workspace)
        self.act(
            self.board,
            "deliver",
            dict(at=timezone.now().isoformat(), evidence="INTERNAL", message=extra),
        )
        self.use(self.owner, self.workspace)

    def test_messages_questions_and_client_boundaries(self):
        item = self.case(kind="question")
        self.post("services", self.data, 409, version=self.job["version"])
        self.assertIsNone(ServiceCase.objects.get().created_by_id)
        self.assertEqual(ServiceCase.objects.get().contact, "Sora")
        self.act(item, "note", dict(evidence="INTERNAL"))
        self.act(item, "share", dict(message="Tracking the route"))
        self.act(item, "ask", dict(evidence="Which location?", due_on=self.when))
        self.assertEqual(self.retrieve("services?view=action")["count"], 1)
        self.assertEqual(self.last()["messages"][0]["text"], "Which location?")
        self.assertNotIn("INTERNAL", str(self.last()))
        self.act(item, "reply", self.proof, 400)
        self.say("reply", note="Arrival terminal")
        self.assertEqual(self.last()["state"], "new")
        self.assertIn("Arrival terminal", str(self.view(item)))
        self.say("message", note="Please reply today")
        self.assertEqual(CaseEvent.objects.filter(portal=self.grant_model).count(), 3)
        self.say("withdraw")
        self.say("message", 400)
        self.assertEqual(self.last()["state"], "void")
        self.enter(
            self.client_org,
            username="other@example.org",
            permissions=["track", "service", "extras"],
            scope="selected",
            jobs=[self.job["id"]],
        )
        self.retrieve(self.path, 404)
        self.assertEqual(self.retrieve("services")["count"], 0)

    def test_approved_terms_rework_then_independent_verification(self):
        v = self.proposed()
        self.assertTrue(v["available"])
        self.assertEqual(
            v["copy"]["totals"],
            [dict(currency="KWD", sell="1.125"), dict(currency="USD", sell="250.00")],
        )
        for private in [
            "Private supply",
            "Internal support",
            "Internal vault",
            "Cost approved",
            "buy",
            "margin",
            "Verified signature",
        ]:
            self.assertNotIn(private, str(self.last()))
        self.answer("accept", 409, digest="stale")
        self.answer("accept", 409, revision=9)
        self.act(self.board, "answer", self.accept, 400)
        self.answer("accept")
        self.assertFalse(Charge.objects.exists())
        self.complete("Inspected")
        self.assertNotIn("INTERNAL", str(self.last()))
        self.assertEqual(self.last()["messages"][0]["text"], "Inspected")
        self.act(self.board, "finish", self.ack, 400)
        self.act(self.board, "verify", self.proof, 400)
        self.say("dispute", note="Check carton count")
        self.assertEqual(self.last()["state"], "disputed")
        self.assertFalse(Charge.objects.exists())
        self.complete("100 cartons counted")
        key = str(uuid4())
        version = self.last()["version"]
        self.say("accept", key=key, version=version)
        self.say("accept", key=key, version=version)
        self.assertEqual(self.last()["state"], "confirming")
        self.assertFalse(Charge.objects.exists())
        self.assertIn(self.worker.pk, requirements(self.task(self.board)).blocked)
        self.use(self.operator, self.workspace)
        self.act(self.board, "verify", self.proof, 400)
        self.use(self.owner, self.workspace)
        self.act(self.board, "verify", self.proof)
        self.act(self.board, "verify", self.proof, 400)
        self.assertEqual(self.last()["state"], "done")
        self.assertEqual(ServicePosting.objects.count(), 4)
        self.assertEqual(Charge.objects.filter(direction="AR").count(), 2)
        self.assertEqual(Charge.objects.filter(direction="AP").count(), 2)

    def test_expiry_repricing_digest_and_scope_revocation(self):
        self.proposed()
        ServicePlan.objects.update(expiry=timezone.localdate() - timedelta(days=1))
        self.answer("accept", 409)
        self.answer("change")
        self.assertEqual(self.last()["state"], "pricing")
        self.act(self.board, "price", self.price)
        self.approve(self.board)
        self.act(self.board, "publish", self.proof)
        self.assertEqual(len(self.last()["offers"]), 2)
        self.answer("accept", 409, revision=1)
        self.answer("decline")
        self.assertFalse(ServicePosting.objects.exists())
        ServicePlan.objects.filter(revision=2).update(public={})
        self.retrieve(self.path, 409)
        self.access = self.grant(
            self.access,
            "change",
            permissions=["track", "service"],
            scope="selected",
            jobs=[self.job["id"]],
            until=self.expiry(),
        )
        self.retrieve(self.path, 404)
        self.post(
            "services", dict(self.data, reference="A new request"), 403, version=self.job["version"]
        )

    def test_scoped_service_and_approval_are_separate(self):
        self.post("services", dict(self.data, shipment=None), 400)
        self.post("services", dict(self.data, shipment=self.make()["id"]), 404, version=1)
        self.post("services", self.data, 409, version=7)
        self.grant(
            self.access,
            "change",
            400,
            scope="account",
            permissions=["extras", "track"],
            until=self.expiry(),
        )
        self.access = self.grant(
            self.access, "change", scope="account", permissions=["service"], until=self.expiry()
        )
        self.case(kind="issue", shipment=None)
        self.assertEqual(self.last()["kind"], "issue")
        self.act(self.board, "bind", dict(shipment=self.job["id"], evidence="manual"), 400)
        self.post("services", dict(self.data, reference="B", kind="issue"), 403, version=1)
        self.assertEqual(self.retrieve("services?kind=issue")["count"], 1)
