# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from ops.billing.models import BillEdition, BillLine, FreightBill
from ops.models import Audit, Charge, Shipment

from .base import BusinessCase


class BillCase(BusinessCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.peer = self.member("accountant")
        self.party = "Aster Forwarding"
        self.customer = self.create("customers", dict(name=self.party))
        self.jobs = [
            self.create(
                "shipments",
                dict(
                    origin="CNSHA",
                    destination="NLRTM",
                    customer=self.customer["id"],
                    reference=ref,
                    equipment="20GP",
                    quantity=1,
                ),
            )
            for ref in ("PO-01", "PO-02")
        ]

    def charge(self, index=0, **attrs):
        c = self.create(
            "charges",
            dict(
                dict(
                    shipment=self.jobs[index]["id"],
                    party=self.party,
                    item="Cartage",
                    currency="USD",
                    amount="165.78",
                    direction="AR",
                ),
                **attrs,
            ),
        )
        return dict(charge=c["id"], version=c["version"], amount=c["amount"])

    def draft(self, *lines, **kw):
        return dict(
            dict(
                issue_on=str(self.today),
                due_on=str(self.today + timedelta(days=30)),
                lines=list(lines),
            ),
            **kw,
        )

    def act(self, b, code, status=200, **kw):
        return self.call("post", f"bills/{b['id']}/{code}", kw, status, b["version"])


class FreightBills(BillCase):
    def test_group_two_jobs_and_reconcile_customer_gross_and_balance(self):
        a = self.charge()
        b = self.charge(1, item="Delivery")
        data = self.draft(
            a,
            dict(b, amount="205.77", tax="5.77", reason="Extra stop", note="Delivered"),
            address="Finance Floor 5",
            submit=True,
        )
        key = str(uuid4())
        pending = self.create("bills", data, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(self.create("bills", data, HTTP_IDEMPOTENCY_KEY=key), pending)
        self.assertEqual(pending["jobs"], 2)
        self.assertEqual(
            (pending["amount"], pending["tax"], pending["net"], pending["variance"]),
            ("371.55", "5.77", "365.78", "39.99"),
        )
        self.assertEqual(pending["reference"], pending["number"])
        self.assertEqual(pending["balance"], "0.00")
        self.assertEqual(self.call("get", "aging")["count"], 0)
        self.assertEqual(self.call("get", "bills", dict(pending=1))["count"], 0)
        self.act(pending, "approve", 403)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", "bills", dict(pending=1))["count"], 1)
        posted = self.act(pending, "approve")
        self.act(pending, "approve", 409)
        self.assertEqual(posted["balance"], "371.55")
        self.assertEqual(posted["reviewer"], self.peer.username)
        self.assertEqual(self.call("get", "aging")["totals"]["USD"]["balance"], "371.55")
        self.assertEqual(
            self.call("get", "charges/" + str(a["charge"]))["origin"]["link"],
            f"/bills/{posted['id']}",
        )
        self.assertEqual(self.call("get", "bills", dict(shipment=self.jobs[1]["id"]))["count"], 1)
        self.assertEqual(self.call("get", "bills", dict(q=posted["number"]))["count"], 1)
        self.call(
            "post",
            f"charges/{b['charge']}/pay",
            dict(reference="R-1", amount="71.5", paid_on=str(self.today)),
            version=2,
        )
        paid = self.call("get", "bills/" + str(posted["id"]))
        self.assertEqual(paid["balance"], "300.05")
        self.assertEqual(paid["lines"][1]["payments"][0]["reference"], "R-1")
        self.assertEqual(paid["lines"][1]["estimate"], "165.78")
        self.assertTrue(
            Audit.objects.filter(resource="freightbill", action="approve", user=self.peer).exists()
        )

    def test_supplier_review_back_to_preparer_and_edition_history(self):
        line = self.charge(direction="AP", amount="206.371", currency="KWD")
        data = self.draft(line, reference="V-001")
        saved = self.create("bills", data)
        self.act(saved, "submit", 400)
        sent = self.act(saved, "edit", **dict(data, submit=True, evidence="Vendor invoice"))
        self.use(self.peer, self.workspace)
        returned = self.act(sent, "reject", reason="Wrong contract")
        self.act(returned, "submit", 400)
        self.use(self.owner, self.workspace)
        fixed = self.act(
            returned,
            "edit",
            **dict(data, lines=[dict(line, amount="206.315", reason="RX-12")], evidence="Addendum"),
        )
        self.assertEqual(fixed["edition"], 3)
        self.assertEqual(len(fixed["history"]), 2)
        self.assertEqual(BillEdition.objects.count(), 2)
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 1)
        version = self.call("get", f"bills/{fixed['id']}/edition", dict(number=2))
        self.assertEqual(version["amount"], "206.371")
        self.assertEqual(version["reason"], "Wrong contract")
        pending = self.act(fixed, "submit")
        self.use(self.peer, self.workspace)
        posted = self.act(pending, "approve")
        self.assertEqual(posted["variance"], "-0.056")
        self.assertEqual(
            self.call("get", "aging", dict(direction="AP"))["totals"]["KWD"]["balance"], "206.315"
        )
        self.assertEqual(
            self.call("get", f"bills/{fixed['id']}/edition", dict(number=2))["amount"], "206.371"
        )

    def test_reservation_keeps_jobs_and_manual_entries_consistent(self):
        line = self.charge()
        path = "charges/" + str(line["charge"])
        data = self.draft(line, reference="L-22")
        saved = self.create("bills", data)
        self.call("post", "bills", data, 400)
        self.assertEqual(self.call("get", "charges", dict(available=1))["count"], 0)
        self.call("post", path + "/invoice", dict(invoice="A", due_on=str(self.today)), 400, 1)
        self.call("post", path + "/void", dict(reason="No"), 400, 1)
        self.call(
            "post",
            f"shipments/{self.jobs[0]['id']}/advance",
            dict(stage="cancelled", evidence="Change", occurred_on=str(self.today)),
            400,
            self.jobs[0]["version"],
        )
        self.act(saved, "cancel", reason="Start again")
        self.assertEqual(self.call("get", "charges", dict(available=1))["count"], 1)
        self.create("bills", data)
        self.assertEqual(BillLine.objects.filter(reserved=True).count(), 1)
        self.assertEqual(BillLine.objects.count(), 2)

    def test_same_party_direction_currency_dates_reference_and_eligibility(self):
        line = self.charge()
        for other in [
            line,
            self.charge(direction="AP"),
            self.charge(currency="EUR"),
            self.charge(party="B"),
        ]:
            self.call("post", "bills", self.draft(line, other), 400)
        for bad in (
            dict(amount="8"),
            dict(tax="166"),
            dict(tax="0.001"),
            dict(amount="1.002", reason="X"),
        ):
            self.call("post", "bills", self.draft(dict(line, **bad)), 400)
        self.call("post", "bills", self.draft(dict(line, version=7)), 409)
        self.call(
            "post",
            "bills",
            self.draft(line, issue_on=str(self.today + timedelta(days=1)), submit=True),
            400,
        )
        self.call(
            "post", "bills", self.draft(line, due_on=str(self.today - timedelta(days=1))), 400
        )
        self.assertFalse(FreightBill.objects.exists())
        new = self.charge(1)
        self.create("bills", self.draft(line, reference="INV  1"))
        self.call("post", "bills", self.draft(new, reference="inv 1"), 409)
        self.call(
            "post",
            f"charges/{new['charge']}/invoice",
            dict(invoice="inv  1", due_on=str(self.today)),
            409,
            1,
        )
        self.assertEqual(BillLine.objects.count(), 1)

    def test_changed_job_reference_or_one_changed_charge_stops_entire_approval(self):
        a, b = self.charge(), self.charge(1)
        pending = self.create("bills", self.draft(a, b, submit=True))
        self.use(self.peer, self.workspace)
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(hbl="NEW-HOUSE")
        self.act(pending, "approve", 409)
        self.assertFalse(Charge.objects.exclude(state="estimated").exists())
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(hbl="")
        Charge.objects.filter(pk=b["charge"]).update(version=3)
        self.act(pending, "approve", 409)
        self.assertFalse(Charge.objects.exclude(state="estimated").exists())
        self.assertEqual(self.call("get", "aging")["count"], 0)

    def test_no_price_exposure_outside_the_office_or_role(self):
        a = self.charge()
        saved = self.create("bills", self.draft(a, reference="Hidden"))
        self.use(self.member("ops"), self.workspace)
        self.call("get", "bills", status=403)
        self.call("get", "audit", dict(resource="freightbill", target=saved["id"]), 403)
        self.assertEqual(self.call("get", "search", dict(q="Hidden")), [])
        self.use(self.member("sales"), self.workspace)
        self.assertEqual(self.call("get", "search", dict(q="Hidden"))[0]["kind"], "bills")
        self.act(saved, "submit", 403)
        self.use(self.owner, self.remote)
        self.call("post", "bills", self.draft(a), 409)
        self.call("get", f"bills/{saved['id']}", status=404)
        self.act(saved, "cancel", 404, reason="Stop")
        self.assertEqual(self.call("get", "bills")["count"], 0)

    def test_candidates_filter_by_house_or_party_and_exclude_reserved(self):
        a, b = self.charge(), self.charge(1)
        self.charge(direction="AP")
        self.charge(currency="KWD")
        data = self.call("get", "bills/candidates", dict(q="Aster"))
        self.assertEqual(data["count"], 3)
        match = next(g for g in data["results"] if g["count"] == 2)
        self.assertEqual(match["amount"], "331.56")
        self.assertEqual(match["jobs"], 2)
        self.assertEqual(match["terms"], 30)
        self.create("bills", self.draft(a))
        recent = self.call("get", "bills/candidates", dict(q="PO-02"))
        self.assertEqual(recent["count"], 1)
        self.assertEqual(recent["results"][0]["amount"], b["amount"])
        self.assertEqual(self.call("get", "bills/candidates", dict(charge=a["charge"]))["count"], 0)
