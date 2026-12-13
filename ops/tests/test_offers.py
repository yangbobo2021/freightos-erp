# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.models import Audit, Charge, Membership, Quote, Shipment
from ops.sales.models import QuoteContact, QuoteRelease
from ops.sales.presentation import checksum

from .base import BusinessCase


class QuoteTools:
    def setUp(self):
        super().setUp()
        self.c = self.create("customers", dict(name="Sunbeam", email="procurement@sample.test"))
        self.lane = dict(mode="air", direction="export", origin="CNPVG", destination="USJFK")
        self.base = dict(
            **self.lane,
            equipment="LOOSE",
            category="general",
            basis="chargeable",
            increment="0.5",
            currency="USD",
            carrier="S Air",
            buy="2.2",
            sell="3.4",
            valid_until=self.on(7),
        )
        self.payload = dict(
            **self.base,
            quantity=1,
            goods="Samples",
            customer=self.c["id"],
            volume="1.12",
            weight="120",
            notes="PRIVATE REBATE",
            customer_terms="Airport to airport, excludes local tax",
        )

    def on(self, offset=0):
        return str(timezone.localdate() + timedelta(days=offset))

    def act(self, q, action, data, status=200, **kwargs):
        return self.call("post", f"quotes/{q['id']}/{action}", data, status, q["version"], **kwargs)

    def approved(self, **more):
        q = self.create("quotes", dict(self.payload, **more))
        return self.act(q, "review", dict(decision="approved", note="INTERNAL APPROVAL"))

    def issue(self, q, status=200, key=None, **kw):
        values = dict(
            recipient="Purchasing",
            channel="email",
            evidence="MAIL-201",
            event_on=self.on(),
            follow_on=self.on(2),
            digest=q["exchange"]["digest"],
        )
        return self.act(
            q, "issue", dict(values, **kw), status, HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )

    def reply(self, q, kind, status=200, **kw):
        body = dict(channel="message", kind=kind, event_on=self.on(), evidence="C-101")
        return self.act(q, "respond", dict(body, **kw), status)

    def follow(self):
        return [
            r
            for r in self.call("get", "decisions", dict(group="sales"))["results"]
            if r["kind"] == "quote_follow"
        ]

    def report(self, **kw):
        return self.call("get", "performance", dict(report="quotes", **kw))["current"]["measures"]


class CustomerQuotes(QuoteTools, BusinessCase):
    def test_sales_copy_keeps_billing_units_and_omits_purchase_only_costs(self):
        fees = [
            dict(
                item="Local",
                party="SECRET SUPPLIER",
                currency="EUR",
                basis="job",
                buy="1",
                sell="29.90",
            ),
            dict(
                item="INTERNAL ONLY", party="AGENT", currency="USD", basis="job", buy="40", sell="0"
            ),
        ]
        q = self.approved(surcharges=fees, minimum_sell="800", estimated_on=self.on(4))
        self.issue(q, 409, digest="abc")
        self.issue(q, 400, event_on=self.on(-1))
        self.issue(q, 400, event_on=self.on(1))
        self.issue(q, 400, follow_on=self.on(10))
        self.issue(q, 400, evidence="")
        self.assertFalse(QuoteRelease.objects.exists())
        key = str(uuid4())
        handover = self.issue(q, key=key)
        self.assertEqual(handover, self.issue(q, key=key))
        self.issue(q, 409, key=key, recipient="Other")
        self.issue(handover, 409)
        self.assertEqual(QuoteContact.objects.count(), 1)
        release = QuoteRelease.objects.get()
        self.assertEqual(release.version_sent, q["version"])
        self.assertEqual(release.digest, checksum(release.presentation))
        document = self.client.get(f"/api/quotes/{q['id']}/released_copy/")
        self.assertEqual(json.loads(document.content), release.presentation)
        self.assertEqual(hashlib.sha256(document.content).hexdigest(), release.digest)
        self.assertEqual(release.presentation["totals"], {"USD": "800.00", "EUR": "29.90"})
        items = release.presentation["lines"]
        self.assertEqual(len(items), 2)
        self.assertTrue(items[0]["minimum"])
        self.assertEqual(items[0]["units"], "187.000")
        self.assertEqual(release.presentation["terms"], self.payload["customer_terms"])
        for private in (
            "SECRET",
            "INTERNAL",
            "AGENT",
            "PRIVATE",
            "buy",
            "margin",
            "approved_by",
            "notes",
        ):
            self.assertNotIn(private, json.dumps(release.presentation))
        self.assertEqual(len(self.follow()), 1)
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(Charge.objects.exists())

    def test_reply_reassignment_and_commitment_are_separate_from_conversion(self):
        q = self.issue(self.approved())
        seller = self.member("sales")
        seller_id = Membership.objects.get(user=seller).pk
        receipt = self.reply(q, "received", owner=seller_id, follow_on=self.on(1))
        self.reply(q, "accepted", 409)
        self.reply(receipt, "received", 400, follow_on=self.on(2))
        next_q = self.reply(receipt, "follow", follow_on=self.on())
        self.assertEqual(self.follow()[0]["owner"], seller_id)
        self.use(seller, self.workspace)
        self.assertTrue(self.follow()[0]["mine"])
        accepted = self.reply(next_q, "accepted", evidence="Order 908")
        self.reply(accepted, "declined", 400)
        self.assertEqual(accepted["state"], "approved")
        self.assertEqual(accepted["exchange"]["release"]["status"], "accepted")
        self.assertFalse(Charge.objects.exists())
        measures = self.report(by="answered", group="customer_reply")
        self.assertEqual(measures["handover"]["value"], "1")
        self.assertEqual(measures["conversion"]["value"], "0.00")
        self.assertEqual(measures["accepted"]["value"], "0")
        shipment = self.act(accepted, "accept", dict(evidence="Order 908 checked"), 201)
        self.assertEqual(Shipment.objects.get().pk, shipment["id"])
        self.assertEqual(Charge.objects.count(), 2)
        self.assertEqual(len(self.follow()), 0)
        results = self.report(by="issued")
        for k, v in (("agreed", "1"), ("accepted", "1"), ("handover", "0"), ("issued", "1")):
            self.assertEqual(results[k]["value"], v)
        self.assertEqual(QuoteContact.objects.filter(kind="accepted").count(), 1)
        self.act(accepted, "accept", dict(evidence="Again"), 409)

    def test_requote_request_stays_in_its_scope_and_internal_closure_is_distinct(self):
        q = self.reply(self.issue(self.approved()), "change")
        self.assertEqual(q["state"], "void")
        self.assertEqual(self.follow()[0]["number"], q["number"])
        adjusted = dict(
            self.payload, sell="3.20", revision_of=q["id"], revision_version=q["version"]
        )
        other = self.create("customers", dict(name="Other client"))
        self.call("post", "quotes", dict(adjusted, customer=other["id"]), 400)
        self.call("post", "quotes", dict(adjusted, revision_version=1), 409)
        new = self.create("quotes", adjusted)
        self.assertEqual(new["exchange"]["previous"]["id"], q["id"])
        self.assertEqual(new["state"], "draft")
        self.assertIsNone(new["approved_by"])
        self.assertEqual(len(self.follow()), 0)
        self.call("post", "quotes", adjusted, 409)
        self.act(new, "review", dict(decision="rejected", note="Margin too low"))
        self.reply(self.issue(self.approved()), "declined")
        another = self.reply(self.issue(self.approved()), "change")
        self.act(another, "discontinue", dict(reason="Capacity no longer available"))
        self.assertEqual(len(self.follow()), 0)
        self.assertEqual(self.report()["declined"]["value"], "1")
        self.assertEqual(self.report()["client_declined"]["value"], "1")
        self.assertEqual(self.report()["revision"]["value"], "2")
        self.assertEqual(self.report()["stopped"]["value"], "1")
        self.assertFalse(Shipment.objects.exists())

    def test_deadline_basis_and_suspended_price(self):
        rate = self.create("rates", dict(self.base, valid_from=self.on(), transit_days=3))
        mail = self.create("inbox", dict(subject="Transit", body="Arrive by " + self.on(2)))
        path = f"inbox/{mail['id']}"
        self.call(
            "post", path + "/review", dict(customer=self.c["id"], fields=mail["fields"]), 200, 1
        )
        data = dict(self.payload, rate=rate["id"], enquiry=mail["id"], enquiry_version=2)
        self.call("post", "quotes", data, 400)
        manual = self.create("quotes", dict(data, rate=None))
        self.assertEqual(manual["exchange"]["risks"], ["unrated"])
        self.act(manual, "review", dict(decision="approved"), 400)
        self.call("patch", f"quotes/{manual['id']}", dict(estimated_on=self.on(3)), 400, 1)
        timed = self.call("patch", f"quotes/{manual['id']}", dict(estimated_on=self.on(2)), 200, 1)
        self.assertEqual(timed["timing"]["requested"], self.on(2))
        spot = self.approved(rate=rate["id"])
        self.assertEqual(spot["timing"]["estimated"], self.on(3))
        self.call("patch", f"rates/{rate['id']}", dict(active=False), 200, 1)
        self.issue(spot, 409)
        self.act(spot, "accept", dict(evidence="No valid rate"), 409)
        self.assertFalse(QuoteRelease.objects.exists())

    def test_owner_scope_role_and_expiry(self):
        q = self.approved()
        self.issue(q, 404, owner=Membership.objects.get(workspace=self.remote).pk)
        other = self.member("service")
        self.issue(q, 400, owner=Membership.objects.get(user=other).pk)
        self.use(other, self.workspace)
        self.issue(q, 403)
        self.assertFalse(self.follow())
        self.use(self.owner, self.workspace)
        sent = self.issue(q)
        self.use(self.member("finance"), self.workspace)
        self.reply(sent, "accepted", 403)
        self.use(self.owner, self.workspace)
        Quote.objects.filter(pk=q["id"]).update(valid_until=self.on(-1))
        self.reply(sent, "accepted", 400)
        self.act(sent, "accept", dict(evidence="Expired"), 400)
        self.reply(sent, "declined")
        self.assertEqual(self.follow(), [])

    def test_question_reply_rate_comparison_repricing_and_actual_arrival_trace(self):
        self.create("rates", dict(self.base, valid_from=self.on(), transit_days=2))
        self.create(
            "rates",
            dict(self.base, valid_from=self.on(), transit_days=5, carrier="Slow", buy="1.40"),
        )
        inquiry = self.create(
            "inbox",
            dict(
                subject="Air freight export PVG-JFK",
                sender="procurement@sample.test",
                body="General cargo 1 x LOOSE\nGoods: Samples\nPackages: 12\nGross weight: 120 kg",
            ),
        )
        path = f"inbox/{inquiry['id']}"

        def plan():
            result = self.create("briefs", dict(source=inquiry["id"], strategy="cost"))
            actions = result["brief"]["actions"]
            self.assertEqual(len(actions), 1)
            return self.call(
                "post", f"briefs/{result['id']}/execute", dict(choice=actions[0]["key"]), 200, 1
            )

        task = plan()
        self.assertTrue(task["task"])
        reply = self.call(
            "post",
            path + "/reply",
            dict(
                evidence="Client", subject="Size", body="Volume: 1.12 CBM\nDeliver by " + self.on(3)
            ),
            200,
            1,
        )
        self.call(
            "post", path + "/review", dict(customer=self.c["id"], fields=reply["fields"]), 200, 2
        )
        quoted = plan()
        draft = self.call("get", f"quotes/{quoted['quote']}")
        self.assertEqual(draft["carrier"], "S Air")
        old = self.reply(self.issue(self.act(draft, "review", dict(decision="approved"))), "change")
        alternative = plan()
        new = self.call("get", f"quotes/{alternative['quote']}")
        self.assertEqual(new["predecessor"], old["id"])
        self.assertTrue(Audit.objects.filter(action="replaced", target=old["id"]).exists())
        changed = self.call("patch", f"quotes/{new['id']}", dict(sell="3.30"), 200, 1)
        sent = self.issue(self.act(changed, "review", dict(decision="approved")))
        job = self.act(sent, "accept", dict(evidence="Revised price accepted"), 201)
        master = self.create(
            "consols",
            dict(
                **self.lane,
                carrier="S Air",
                mbl="MA-A",
                vessel="Freighter",
                voyage="SA86",
                etd=self.on(),
                eta=self.on(4),
            ),
        )
        url = f"shipments/{job['id']}"
        state = self.call(
            "patch", url, dict(hbl="HA-01", booking="B-180", consol=master["id"]), 200, 1
        )
        progress = self.call("get", path)["progress"]
        self.assertEqual(progress["shipment"]["result"], "risk")
        self.assertEqual(len(progress["quotes"]), 2)
        self.assertEqual(progress["shipment"]["id"], job["id"])
        for stage in ("booked", "loaded", "cleared", "departed", "arrived", "delivered"):
            state = self.call(
                "post",
                url + "/advance",
                dict(stage=stage, occurred_on=self.on(), evidence="Confirmed " + stage),
                200,
                state["version"],
            )
        self.assertEqual(state["commitment"]["result"], "met")
        self.assertEqual(state["commitment"]["delta"], -3)
        self.assertEqual(self.report()["conversion"]["value"], "50.00")
        self.use(self.member("ops"), self.workspace)
        end = self.call("get", path)["progress"]
        self.assertFalse(end["quotes"])
        self.assertEqual(end["shipment"]["delivered"], self.on())
        self.assertNotIn("sell", json.dumps(end))
