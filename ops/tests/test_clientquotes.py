# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256
from uuid import uuid4

from ops.models import Audit, Charge, Quote, Role, Shipment
from ops.sales.models import QuoteContact, QuoteRelease
from ops.sales.presentation import canonical

from .base import BusinessCase
from .portal import ClientTools
from .test_offers import QuoteTools


class ClientQuoteTools(QuoteTools, ClientTools):
    def setUp(self):
        super().setUp()
        self.enter(self.c, permissions=["quotes"])

    def publish(self, q, status=200, **kw):
        return self.act(
            q,
            "publish",
            dict(
                dict(
                    digest=q["exchange"]["digest"],
                    contact=self.access["id"],
                    contact_version=self.access["version"],
                    follow_on=self.on(2),
                    evidence="INTERNAL COMMUNICATION",
                ),
                **kw,
            ),
            status,
        )

    def path(self, q):
        return "quotes/" + str(q["exchange"]["release"]["id"])

    def respond(self, q, action, code=200, key=None, **values):
        return self.post(
            self.path(q),
            dict(
                dict(
                    action=action, digest=q["exchange"]["release"]["digest"], note="Buyer approval"
                ),
                **values,
            ),
            code,
            version=q["version"],
            key=key,
        )


class ClientQuotes(ClientQuoteTools, BusinessCase):
    def test_scoped_price_terms_copy_and_revocation(self):
        q = self.approved()
        path = f"quotes/{q['id']}/recipients"
        self.assertEqual(len(self.call("get", path)), 1)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.call("get", path, status=403)
        self.publish(q, 403)
        self.use(self.owner, self.workspace)
        self.publish(q, 409, digest="wrong")
        self.publish(q, 409, contact_version=self.access["version"] + 1)
        self.assertFalse(QuoteRelease.objects.exists())
        q = self.publish(q)
        self.assertEqual(self.retrieve("quotes?q=JFK&view=waiting")["count"], 1)
        path = self.path(q)
        r = self.retrieve(path)
        self.assertEqual(r["copy"]["terms"], self.payload["customer_terms"])
        self.assertEqual(r["copy"]["lines"][0]["price"], "3.40")
        for secret in ("PRIVATE REBATE", "INTERNAL", "buy", "cost", "owner", "actor", "2.2"):
            self.assertNotIn(secret, str(r))
        copy = self.retrieve(path + "/copy")
        self.assertEqual(sha256(canonical(copy)).hexdigest(), r["digest"])
        self.assertEqual(copy, r["copy"])
        self.respond(q, "accepted", 409, digest="invalid")
        original = (self.access, self.visitor)
        self.enter(self.c, permissions=["quotes"], username="purchasing@example.org")
        self.assertEqual(self.retrieve("quotes")["count"], 0)
        self.retrieve(path, 404)
        self.retrieve(path + "/copy", 404)
        self.respond(q, "accepted", 404)
        self.access, self.visitor = original
        self.respond(q, "received")
        current = self.call("get", f"quotes/{q['id']}")
        latest = self.act(current, "hide", dict(reason="Price adjustment pending"))
        self.assertTrue(latest["exchange"]["release"]["hidden_at"])
        self.retrieve(path, 404)
        self.retrieve(path + "/copy", 404)
        self.assertEqual(QuoteContact.objects.count(), 2)
        self.assertEqual(QuoteRelease.objects.get().presentation, copy)

    def test_receipt_then_acceptance_awaits_conversion(self):
        q = self.publish(self.approved())
        path = self.path(q)
        self.respond(q, "received")
        self.respond(q, "accepted", 409)
        q = self.call("get", f"quotes/{q['id']}")
        self.respond(q, "received", 409)
        key = str(uuid4())
        self.respond(q, "accepted", key=key)
        self.respond(q, "accepted", key=key)
        self.assertEqual(self.retrieve("quotes?view=confirmed")["count"], 1)
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(QuoteContact.objects.filter(portal=self.grant_model).count(), 2)
        self.assertTrue(
            Audit.objects.filter(user=self.grant_model.user, action="quote_accepted").exists()
        )
        q = self.call("get", f"quotes/{q['id']}")
        self.assertEqual(q["exchange"]["release"]["events"][0]["client"], "Sora")
        self.assertIn("客户接受", str(self.follow()))
        self.respond(q, "declined", 409)
        self.act(q, "accept", dict(evidence="Capacity confirmed by team"), 201)
        r = self.retrieve(path)
        self.assertTrue(r["converted"])
        self.assertIsNone(r["shipment"])
        self.assertTrue(Shipment.objects.exists())

    def test_manual_issue_hidden_expiry_and_integrity(self):
        self.issue(self.approved())
        self.assertEqual(self.retrieve("quotes")["count"], 0)
        q = self.publish(self.approved())
        path = self.path(q)
        Quote.objects.filter(pk=q["id"]).update(valid_until=self.on(-1))
        self.respond(q, "accepted", 409)
        self.assertFalse(self.retrieve(path)["valid"])
        self.respond(q, "declined")
        self.assertEqual(self.retrieve(path)["status"], "declined")
        self.assertEqual(self.retrieve("quotes?view=closed")["count"], 1)
        QuoteRelease.objects.filter(quote_id=q["id"]).update(presentation={})
        self.retrieve(path, 409)
        self.retrieve(path + "/copy", 409)

    def test_source_contact_correction_blocks_acceptance_and_reopens_repricing(self):
        r = self.post(
            "inquiries",
            dict(
                subject="空运出口 PVG - JFK",
                body="普货 1 x LOOSE\n品名：Samples\n毛重：120 kg\n体积：1.12 CBM",
            ),
            format="multipart",
        )
        path = "inquiries/" + str(r["id"])
        mail = "inbox/" + str(r["id"])
        first = self.call("get", mail)
        info = self.call(
            "post",
            mail + "/review",
            dict(fields=first["fields"], customer=self.c["id"]),
            200,
            first["version"],
        )
        q = self.approved(enquiry=r["id"], enquiry_version=info["version"])
        a = self.access, self.visitor
        self.enter(self.c, permissions=["quotes"], username="second@example.org")
        self.publish(q, 404)
        self.access, self.visitor = a
        self.assertFalse(self.retrieve(path)["offers"])
        q = self.publish(q)
        item = self.retrieve(path)
        self.assertEqual(item["offers"][0]["number"], q["number"])
        self.post(
            path,
            dict(subject="Updated", body="Weight: 350 kg"),
            200,
            version=item["version"],
            format="multipart",
        )
        self.respond(q, "accepted", 409)
        self.respond(q, "change")
        self.assertEqual(self.retrieve(self.path(q))["status"], "change")
        self.assertEqual(Quote.objects.get().state, "void")
        self.assertIn("客户要求改价", str(self.follow()))
