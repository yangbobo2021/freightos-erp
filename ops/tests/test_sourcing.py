# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from ops.models import Charge, Document, Quote, Rate, Shipment
from ops.rfq.models import BidDocument, BidSelection, SupplierBid

from .test_actions import Act
from .test_correspondence import IntakeCase, upload
from .test_rfq import DeskTools, ahead


class Sourcing(DeskTools, Act, IntakeCase):
    def setUp(self):
        super().setUp()
        self.lane, self.mail = self.data()
        self.day = timezone.localdate()
        self.valid = str(self.day + timedelta(days=10))
        self.ask = dict(
            supplier="Private agent",
            service="Airport to airport",
            due_at=ahead(30),
            channel="email",
            evidence="RFQ-101",
        )
        self.terms = dict(
            currency="USD",
            carrier="Public Airline",
            rate_basis="chargeable",
            buy="2.15",
            minimum_buy="200.00",
            divisor=6000,
            increment="0.5",
            valid_until=self.valid,
            transit_days=4,
            conditions="Do not publish our rebate",
            extras=[dict(item="Handling", basis="job", buy="10.40")],
        )
        self.price = dict(
            sell="3.25",
            valid_until=self.valid,
            customer_terms="Airport to airport",
            evidence="Fastest available",
        )
        self.endpoint = f"rfqs/{self.mail['id']}"

    def latest(self):
        return self.desk(self.mail)

    def plan(self, verb, **fields):
        before = self.latest()
        return self.preview("rfqs." + verb, before, dict(basis=before["basis"], **fields))

    def ask_for(self, supplier="Private agent", **extra):
        args = {**self.ask, "supplier": supplier, **extra}
        return self.command(self.latest(), "source", args)["bid"]

    def priced(self, bid, **updates):
        return self.command(
            self.latest(),
            "bid",
            dict(
                bid=bid,
                status="priced",
                terms={**self.terms, **updates},
                evidence="Carrier email 45A",
            ),
        )

    def quote_action(self, q, action, values, status=200):
        return self.call("post", f"quotes/{q['id']}/{action}", values, status, q["version"])

    def test_air_bid_documents_cost_proof_and_payable_without_customer_leakage(self):
        supplier = self.create("customers", dict(name="Private agent", relations=["vendor"]))
        request = self.plan(
            "source", **self.ask, party=dict(id=supplier["id"], version=supplier["version"])
        )
        self.assertFalse(SupplierBid.objects.exists())
        selected = self.confirm(request)
        self.assertEqual(self.confirm(request), selected)
        bid = selected["result"]["bid"]
        self.assertEqual(self.latest()["stage"], "buying")
        self.assertEqual(self.latest()["clock"], "supplier")
        self.assertIsNone(self.latest()["first_at"])
        self.command(self.latest(), "source", self.ask, 409)
        current = self.latest()
        proof = b"Private purchase reference 45A"
        attachment = self.call(
            "post",
            self.endpoint + "/attach",
            dict(
                bid=bid,
                basis=current["basis"],
                evidence="Original 45A",
                file=upload("buy.txt", proof),
            ),
            version=current["version"],
            format="multipart",
        )
        file_url = f"/api/{self.endpoint}/file/?id={attachment['document']}"
        self.assertEqual(b"".join(self.client.get(file_url).streaming_content), proof)
        response = self.plan(
            "bid", bid=bid, status="priced", terms=self.terms, evidence="Carrier email 45A"
        )
        self.confirm(response)
        after = self.latest()
        self.assertEqual(after["stage"], "price")
        terms = after["bids"][0]["terms"]
        self.assertEqual(Decimal(terms["units"]), 217)
        self.assertEqual(terms["total"], "476.95")
        preview = self.plan("select", bid=bid, **self.price)
        self.assertFalse(Quote.objects.exists())
        effect = next(i for i in preview["impact"] if i["kind"] == "quotes")
        self.assertEqual(
            effect["statement"]["totals"]["USD"], dict(buy="476.95", sell="705.25", margin="228.30")
        )
        draft = self.confirm(preview)
        self.assertEqual(draft, self.confirm(preview))
        q = self.call("get", f"quotes/{draft['result']['quote']}")
        self.assertEqual(q["state"], "draft")
        self.assertEqual(q["sourcing"]["supplier"], "Private agent")
        self.assertFalse(Rate.objects.exists())
        self.assertEqual(BidSelection.objects.count(), 1)
        self.command(self.latest(), "withdraw", dict(bid=bid, evidence="Wrong version"), 409)
        self.command(self.latest(), "select", dict(bid=bid, **self.price), 409)
        self.call("patch", f"quotes/{q['id']}", dict(buy="1.20"), 409, q["version"])
        q = self.call("patch", f"quotes/{q['id']}", dict(sell="3.50"), version=q["version"])
        q = self.quote_action(q, "review", dict(decision="approved"))
        sent = self.quote_action(
            q,
            "issue",
            dict(
                recipient="Buyer",
                channel="email",
                event_on=str(self.day),
                follow_on=str(self.day + timedelta(days=1)),
                evidence="QT-19",
                digest=q["exchange"]["digest"],
            ),
        )
        presented = self.client.get(f"/api/quotes/{q['id']}/released_copy/").content
        self.assertIn(b"Public Airline", presented)
        for token in (b"Private agent", b"Handling", b"rebate", b"476.95", b"buy.txt"):
            self.assertNotIn(token, presented)
        accepted = self.quote_action(
            sent,
            "respond",
            dict(kind="accepted", channel="email", event_on=str(self.day), evidence="PO-890"),
        )
        self.assertFalse(Shipment.objects.exists())
        order = self.preview("quotes.accept", accepted, dict(evidence="PO-890"))
        job = self.confirm(order)["result"]
        self.assertEqual(self.confirm(order)["result"], job)
        self.assertEqual(self.latest()["shipment"], job)
        self.assertEqual(Shipment.objects.count(), 1)
        costs = Charge.objects.filter(direction="AP")
        self.assertEqual(sum(x.amount for x in costs), Decimal("476.95"))
        self.assertEqual({x.party for x in costs}, {"Private agent"})
        self.assertEqual({x.directory["party"]["id"] for x in costs}, {supplier["id"]})
        self.assertEqual(Charge.objects.get(direction="AR").amount, Decimal("759.50"))
        self.assertFalse(Document.objects.filter(filename="buy.txt").exists())
        self.assertTrue(BidDocument.objects.filter(filename="buy.txt").exists())
        self.use(self.member("ops"), self.workspace)
        self.assertEqual(self.client.get(file_url).status_code, 403)
        self.assertNotIn("bids", self.latest())
        self.assertNotIn("Private agent", str(self.latest()))

    def test_only_comparable_current_bids_rank_and_supplement_stops_old_selection(self):
        a = self.ask_for()
        b = self.ask_for("Fast")
        c = self.ask_for("Different currency")
        d = self.ask_for("Different service", service="Door to door")
        e = self.ask_for("Declined")
        self.priced(a)
        self.priced(b, buy="2.35", transit_days=2)
        self.priced(c, currency="EUR")
        self.priced(d, buy="1.80", transit_days=1)
        self.command(self.latest(), "bid", dict(bid=e, status="declined", evidence="No space"))
        bids = {r["id"]: r for r in self.latest()["bids"]}
        self.assertEqual(bids[a]["tags"], ["cost"])
        self.assertEqual(bids[b]["tags"], ["speed"])
        self.assertEqual(bids[c]["tags"], [])
        self.assertEqual(bids[d]["tags"], [])
        self.assertEqual(bids[e]["block"], "declined")
        plan = self.plan("select", bid=b, **self.price)
        self.send(
            dict(subject="Cargo changed", body="Updated weight: 550kg", evidence="PO-20"),
            self.lane + "/reply",
            200,
            self.latest()["version"],
        )
        self.confirm(plan, 409)
        self.assertFalse(Quote.objects.exists())
        self.assertEqual(self.latest()["stage"], "supplement")
        self.assertTrue(all(r["block"] == "superseded" for r in self.latest()["bids"]))
        self.command(self.latest(), "select", dict(bid=b, **self.price), 409)

    def test_repricing_validity_and_correction_preserve_supplier_history(self):
        now = self.latest()
        self.call(
            "post",
            self.lane + "/review",
            dict(
                fields=dict(now["fields"], deliver_by=str(self.day + timedelta(days=3))),
                customer=now["customer"],
            ),
            version=now["version"],
        )
        late = self.ask_for("Late")
        expired = self.ask_for("Expired")
        self.priced(late)
        self.priced(expired, valid_until=str(self.day - timedelta(days=1)))
        self.assertEqual({b["block"] for b in self.latest()["bids"]}, {"late", "expired"})
        self.command(self.latest(), "select", dict(bid=late, **self.price), 409)
        self.command(self.latest(), "withdraw", dict(bid=expired, evidence="Expired schedule"))
        bid = self.ask_for()
        self.priced(bid, transit_days=2)
        draft = self.confirm(self.plan("select", bid=bid, **self.price))["result"]
        q = self.call("get", f"quotes/{draft['quote']}")
        q = self.quote_action(q, "review", dict(decision="approved"))
        q = self.quote_action(
            q,
            "issue",
            dict(
                recipient="Buyer",
                channel="email",
                event_on=str(self.day),
                follow_on=str(self.day),
                evidence="QT-20",
                digest=q["exchange"]["digest"],
            ),
        )
        self.quote_action(
            q,
            "respond",
            dict(kind="change", channel="call", event_on=str(self.day), evidence="Lower price"),
        )
        self.assertEqual(self.latest()["stage"], "revise")
        self.command(self.latest(), "select", dict(bid=bid, **self.price), 409)
        second = self.confirm(
            self.plan("select", bid=bid, revision_of=q["id"], **dict(self.price, sell="3.15"))
        )["result"]
        revised = Quote.objects.get(pk=second["quote"])
        self.assertEqual(revised.state, "draft")
        self.assertEqual(revised.predecessor_id, q["id"])
        self.assertEqual(revised.predecessor.state, "void")
        self.assertEqual(revised.selection.bid_id, bid)

    def test_ocean_import_weight_measure_minimum_and_unrelated_supplier_are_checked(self):
        fields = dict(
            mode="ocean",
            direction="import",
            origin="DEHAM",
            destination="CNSHA",
            equipment="LCL",
            quantity="1",
            category="general",
            goods="Paper",
            volume="1.25",
            weight="2700",
        )
        self.call(
            "post",
            self.lane + "/review",
            dict(fields=fields, customer=self.client_org["id"]),
            version=self.mail["version"],
        )
        bid = self.ask_for(service="CFS to CFS")
        self.priced(
            bid, rate_basis="wm", buy="30.125", increment="0.1", minimum_buy="100", extras=[]
        )
        calculated = self.latest()["bids"][0]["terms"]
        self.assertEqual(Decimal(calculated["units"]), Decimal("2.7"))
        self.assertEqual(calculated["total"], "100.00")
        other = self.send(dict(self.letter, subject="Another route"))
        self.command(self.desk(other), "select", dict(bid=bid, **self.price), 409)
        self.assertEqual(self.latest()["bids"][0]["status"], "priced")
        quote = self.confirm(self.plan("select", bid=bid, **dict(self.price, sell="80")))["result"]
        self.assertEqual(quote["totals"]["USD"]["margin"], "116.00")
