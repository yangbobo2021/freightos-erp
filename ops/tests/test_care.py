# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.care.models import ServiceCase, ServicePosting
from ops.models import Charge, Membership, Task
from ops.teamwork.access import requirements

from .boards import BoardCase


class CaseDesk(BoardCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.when = str(self.day)
        self.client_org = self.create("customers", dict(name="Acacia Homes", address="Dock Street"))
        self.vendor = self.create("customers", dict(name="Private supply", relations=["vendor"]))
        self.job = self.make()
        self.extra_customer = self.create("customers", dict(name="Oak Joint"))
        self.manager = self.member("manager")
        self.service = self.member("service")
        self.operator = self.member("ops")
        self.worker = Membership.objects.get(user=self.operator)
        self.data = dict(
            shipment=self.job["id"],
            contact="Fang",
            reference="Extra-22",
            subject="Additional inspection",
            channel="mail",
            kind="extra",
            request="Counting and witness handover",
            due_on=self.when,
        )
        self.price = dict(
            scope="Tally one hundred packages",
            expiry=self.when,
            evidence="Internal vault",
            costs=[
                dict(
                    item="Tally", currency="USD", sell="250", buy="180", provider=self.vendor["id"]
                ),
                dict(
                    item="Internal support", currency="JPY", buy="2000", provider=self.vendor["id"]
                ),
                dict(item="Copies", currency="KWD", sell="1.125"),
            ],
        )
        self.proof = dict(evidence="Verified signature")
        self.deliver = dict(operator=self.worker.pk, due_on=self.when, evidence="Call customer")
        self.accept = dict(decision="accept", revision=1, evidence="Customer approval")
        self.ack = dict(decision="accept", evidence="Customer receipt")
        self.send = dict(recipient="Fang", evidence="Inbox confirmation")
        self.review = dict(decision="approve", evidence="Cost approved")

    def make(self):
        return self.create(
            "shipments",
            dict(
                customer=self.client_org["id"],
                origin="CNSHA",
                destination="DEHAM",
                equipment="40HQ",
                quantity=1,
            ),
        )

    def open(self, **kw):
        return self.add("service-cases", self.data | kw)

    def task(self, item):
        return Task.objects.get(work_link=item["link"], completed_at=None)

    def quote(self, item):
        self.act(item, "pricing", self.proof)
        self.act(item, "price", self.price)

    def approve(self, item):
        self.use(self.manager, self.workspace)
        self.act(item, "review", self.review)
        self.use(self.owner, self.workspace)

    def work(self, item):
        self.act(item, "start", self.deliver)
        self.use(self.operator, self.workspace)
        self.act(item, "deliver", dict(at=timezone.now().isoformat(), evidence="Work sheet"))
        self.use(self.owner, self.workspace)


class Requests(CaseDesk):
    def test_request_can_be_completed_after_missing_details_and_verified_handover(self):
        ticket = self.open(kind="information", shipment=None, customer=self.client_org["id"])
        self.add("service-cases", dict(self.data, reference="  eXTra-22 "), 409)
        self.add("service-cases", dict(self.data, customer=self.extra_customer["id"]), 400)
        self.assertEqual(self.task(ticket).shipment_id, None)
        self.act(ticket, "ask", dict(due_on=self.when, evidence="Missing packing list"))
        self.act(ticket, "bind", dict(shipment=self.job["id"], **self.proof))
        self.act(ticket, "reply", dict(evidence="Received customer copy"))
        self.assertEqual(self.task(ticket).shipment_id, self.job["id"])
        self.assertEqual(
            self.call("get", "work/service-cases", dict(shipment=self.job["id"]))["count"], 1
        )
        self.assertIn(
            ticket["link"], str(self.call("get", f"related/customers/{self.client_org['id']}"))
        )
        job = f"shipments/{self.job['id']}"
        self.call("patch", job, dict(customer=self.vendor["id"]), 400, 1)
        self.call(
            "post",
            job + "/advance",
            dict(stage="cancelled", occurred_on=self.when, **self.proof),
            400,
            1,
        )
        self.act(ticket, "start", self.deliver)
        task = self.task(ticket)
        self.assertEqual(task.owner_id, self.worker.pk)
        self.assertEqual(requirements(task).operation, "deliver")
        self.use(self.service, self.workspace)
        self.act(ticket, "deliver", dict(at=timezone.now().isoformat(), **self.proof), 403)
        self.use(self.operator, self.workspace)
        self.act(
            ticket,
            "deliver",
            dict(at=(timezone.now() + timedelta(hours=2)).isoformat(), **self.proof),
            400,
        )
        self.act(ticket, "deliver", dict(at=timezone.now().isoformat(), **self.proof))
        self.use(self.service, self.workspace)
        self.act(ticket, "finish", self.ack)
        self.assertEqual(self.extra(ticket)["state"], "done")
        self.assertFalse(Charge.objects.exists())
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.assertGreaterEqual(ServiceCase.objects.get().history.count(), 7)
        self.use(self.owner, self.remote)
        self.call("get", ticket["link"].lstrip("/"), status=404)
        self.add("service-cases", self.data, 400)

    def test_revisions_signoff_visibility_and_customer_copy(self):
        ticket = self.open()
        self.act(ticket, "start", self.deliver, 400)
        self.quote(ticket)
        self.act(ticket, "review", self.review, 400)
        task = self.task(ticket)
        self.assertEqual(
            requirements(task).exclusion(
                Membership.objects.get(user=self.owner, workspace=self.workspace)
            ),
            "author",
        )
        self.use(self.service, self.workspace)
        self.call("get", ticket["link"].lstrip("/") + "/review", status=403)
        self.assertNotIn("Internal vault", str(self.view(ticket)))
        self.assertNotIn("Private supply", str(self.view(ticket)))
        self.approve(ticket)
        copy = self.view(ticket)["content"]["prints"][0]
        self.assertIn("250.00", str(copy))
        self.assertIn("1.125", str(copy))
        for secret in ("Internal support", "Private supply", "JPY", "180.00", "Internal vault"):
            self.assertNotIn(secret, str(copy))
        self.act(ticket, "answer", self.accept, 400)
        self.act(ticket, "send", self.send)
        self.act(ticket, "answer", dict(self.accept, decision="change"))
        self.act(ticket, "price", dict(self.price, scope="200 packages"))
        self.approve(ticket)
        self.act(ticket, "send", self.send)
        self.act(ticket, "answer", self.accept, 409)
        self.act(ticket, "answer", dict(self.accept, revision=2))
        self.assertEqual(self.extra(ticket)["state"], "accepted")
        self.act(ticket, "void", self.proof, 400)
        self.use(self.operator, self.workspace)
        detail = self.view(ticket)
        self.assertIn("200 packages", str(detail))
        self.assertNotIn("Private supply", str(detail))
        self.assertNotIn("180.00", str(detail))
        self.assertNotIn("plan", detail["content"]["extra"])
        self.assertNotIn("Internal vault", str(self.call("get", "tasks")))
        self.assertFalse(Charge.objects.exists())

    def test_currency_supplier_and_shipment_guards_with_decline(self):
        ticket = self.open()
        self.act(ticket, "pricing", self.proof)
        self.act(
            ticket,
            "price",
            dict(self.price, costs=[dict(item="P", currency="JPY", sell="1.1")]),
            400,
        )
        self.act(
            ticket, "price", dict(self.price, costs=[dict(item="P", currency="USD", buy=8)]), 400
        )
        self.act(ticket, "price", dict(self.price, included=True), 400)
        self.act(ticket, "price", self.price)
        self.call("patch", f"shipments/{self.job['id']}", dict(quantity=2), 400, 1)
        self.call(
            "patch", f"customers/{self.vendor['id']}", dict(address="Changed address"), version=1
        )
        self.use(self.manager, self.workspace)
        self.act(ticket, "review", self.review, 409)
        self.act(ticket, "review", dict(self.review, decision="return"))
        self.use(self.owner, self.workspace)
        self.act(ticket, "price", self.price)
        self.approve(ticket)
        self.act(ticket, "send", self.send)
        self.act(ticket, "answer", dict(self.accept, decision="decline", revision=2))
        self.assertEqual(self.extra(ticket)["state"], "declined")
        self.assertFalse(Charge.objects.exists())
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_included_scope_does_not_bill_again(self):
        item = self.open()
        self.act(item, "pricing", self.proof)
        self.act(item, "price", dict(self.price, included=True, costs=[]))
        self.approve(item)
        self.act(item, "send", self.send)
        self.act(item, "answer", self.accept)
        self.work(item)
        self.use(self.operator, self.workspace)
        self.act(item, "finish", self.ack, 400)
        self.use(self.owner, self.workspace)
        self.act(item, "finish", self.ack)
        self.assertEqual(self.extra(item)["state"], "done")
        self.assertFalse(Charge.objects.exists())

    def test_dispute_rework_and_one_set_of_estimates_in_grouped_settlement(self):
        item = self.open()
        self.quote(item)
        self.approve(item)
        self.act(item, "send", self.send)
        self.act(item, "answer", self.accept)
        self.work(item)
        self.act(item, "finish", dict(self.ack, decision="dispute"))
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.extra(item)["state"], "disputed")
        self.work(item)
        previous = self.view(item)["version"]
        self.act(item, "finish", self.ack, 409, previous - 1)
        token = str(uuid4())
        for _ in range(2):
            self.act(item, "finish", self.ack, version=previous, HTTP_IDEMPOTENCY_KEY=token)
        self.act(item, "finish", self.ack, 400, previous)
        self.assertEqual(ServicePosting.objects.count(), 4)
        self.assertEqual(Charge.objects.count(), 4)
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        ar = Charge.objects.get(direction="AR", currency="USD")
        ap = Charge.objects.get(direction="AP", currency="USD")
        self.assertEqual(ap.directory["party"]["id"], self.vendor["id"])
        self.assertEqual(ar.directory["party"]["id"], self.client_org["id"])
        extra = self.create(
            "charges",
            dict(
                shipment=self.make()["id"],
                party=ar.party,
                item="Freight",
                direction="AR",
                currency="USD",
                amount="400",
            ),
        )
        bill = self.create(
            "bills",
            dict(
                issue_on=self.when,
                due_on=self.when,
                submit=True,
                lines=[
                    dict(charge=ar.pk, amount="250", version=ar.version),
                    dict(charge=extra["id"], amount="400", version=extra["version"]),
                ],
            ),
        )
        self.use(self.manager, self.workspace)
        bill = self.call("post", f"bills/{bill['id']}/approve", {}, version=bill["version"])
        fresh = self.call("get", f"charges/{ar.pk}")
        self.assertEqual(fresh["origin"]["number"], bill["number"])
        self.assertEqual(fresh["service"]["link"], item["link"])
        self.call(
            "post",
            f"charges/{ar.pk}/pay",
            dict(amount="250", reference="AR-bank", paid_on=self.when),
            version=fresh["version"],
        )
        self.assertEqual(self.call("get", f"bills/{bill['id']}")["balance"], "400.00")
        self.assertEqual(self.call("get", f"charges/{ar.pk}")["state"], "paid")
