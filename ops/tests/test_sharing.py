# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ops.finance import summarize
from ops.models import Charge, Role

from .test_hubs import HubCase


class SharingCase(HubCase):
    def setUp(self):
        super().setUp()
        self.manager = self.member(Role.MANAGER)
        self.a, self.b = self.agents[0]["id"], self.agents[1]["id"]
        self.review = {"decision": "approve", "evidence": "Double checked"}
        self.operating = {"reference": "CL1", "due": self.day, "evidence": "Mandate A"}

    def verify(self, item, command="review", code=200):
        self.use(self.manager, self.workspace)
        self.act(item, command, self.review, code)
        self.use(self.owner, self.workspace)

    def terms(self, sales="200.01", loss="weight", code="USD", ref="X"):
        rates = [
            {"name": "Transport", "account": "income", "basis": "job", "rate": sales},
            {
                "name": "Loading",
                "account": "pool",
                "basis": "final",
                "rate": 20,
                "provider": self.a,
            },
            {
                "name": "Crossdock",
                "account": "agent",
                "basis": "visit",
                "rate": 8,
                "provider": self.b,
                "bearer": self.a,
            },
            {
                "name": "Storage",
                "account": "firm",
                "basis": "cbm",
                "rate": 2,
                "minimum": 6,
                "provider": self.b,
            },
        ]
        partners = [{"agent": self.a, "points": 3000}, {"agent": self.b, "points": 2000}]
        return dict(
            self.lane,
            client=self.customer["id"],
            label=ref,
            partners=partners,
            rates=rates,
            currency=code,
            valid=self.day,
            expiry=self.day,
            loss=loss,
            evidence="Agreed",
        )

    def activate(self, *args, **kwargs):
        t = self.add("hub-terms", self.terms(*args, **kwargs))
        self.act(t, "review", self.review, 400)
        self.verify(t)
        return t

    def preview(self, t, p, **kwargs):
        return self.add("hub-clearing", dict(terms=t["id"], plan=p["id"], **kwargs), 200, "price")[
            "preview"
        ]["options"][0]["values"]

    def form_data(self, t, p, **kwargs):
        return dict(self.preview(t, p, **kwargs), **self.operating)


class SharingTests(SharingCase):
    def test_cost_owners_rounding_adjustments_and_reversal(self):
        j, p = self.finish()
        t = self.activate()
        src = self.form_data(t, p)
        self.add("hub-clearing", dict(src, snapshot="stale"), 409)
        item = self.add("hub-clearing", src)
        self.add("hub-clearing", src, 400)
        self.act(item, "review", self.review, 400)
        self.assertFalse(Charge.objects.exists())
        self.verify(item)
        report = self.extra(item)["current"]
        self.assertEqual(report["revenue"], "200.01")
        self.assertEqual(report["pool"], "40.00")
        self.assertEqual([x["balance"] for x in report["shares"]], ["74.01", "80.00", "46.00"])
        self.assertEqual(summarize(Charge.objects.all())["USD"]["margin"], "74.01")
        ar = Charge.objects.get(direction="AR")
        self.assertEqual(self.call("get", f"charges/{ar.pk}")["origin"]["number"], item["number"])
        self.call("post", f"charges/{ar.pk}/void", {"reason": "wrong page"}, 400, ar.version)
        targets = [dict(agent=self.a, amount="41.10"), dict(agent=self.b, amount="28")]
        proposal = self.act(item, "preview", {"targets": targets})["preview"]["options"][0][
            "values"
        ]
        adjustment = {**self.operating, **proposal, "reference": "CL2"}
        self.act(item, "adjust", adjustment)
        self.act(item, "decide", self.review, 400)
        self.assertEqual(self.extra(item)["current"], report)
        self.verify(item, "decide")
        self.assertEqual(self.extra(item)["current"]["retained"], "76.91")
        self.assertEqual(Charge.objects.get(invoice="CL2", direction="AR").amount, 4)
        self.assertEqual(Charge.objects.get(invoice="CL2", direction="AP").amount, Decimal("1.1"))
        self.assertEqual(summarize(Charge.objects.all())["USD"]["margin"], "76.91")
        self.act(item, "void", {"evidence": "wrong order"}, 400)
        self.act(item, "reverse", {"evidence": "Not agreed"})
        self.assertEqual(self.extra(item)["current"], report)
        self.assertEqual(self.extra(item)["changes"][0]["state"], "void")
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.call(
            "post",
            f"charges/{ar.pk}/pay",
            {"amount": "90", "reference": "Wire", "paid_on": self.day},
            version=ar.version,
        )
        self.act(item, "void", {"evidence": "Reverse"}, 400)
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", item["link"][1:], status=403)
        self.assertNotIn("hub-clearing", str(self.call("get", f"related/shipments/{j['id']}")))

    def test_loss_existing_income_and_withdraw(self):
        j, p = self.finish()
        base = dict(
            shipment=j["id"],
            currency="JPY",
            direction="AR",
            amount=10,
            item="Manual revenue",
            party=self.customer["name"],
        )
        prior = self.create("charges", base)
        self.call(
            "post",
            f"charges/{prior['id']}/invoice",
            {"invoice": "Sales", "due_on": self.day},
            version=prior["version"],
        )
        t = self.activate("10", "firm", "JPY")
        self.add("hub-clearing", dict(terms=t["id"], plan=p["id"]), 400, "price")
        item = self.add("hub-clearing", self.form_data(t, p, income=prior["id"]))
        self.verify(item)
        self.assertEqual(Charge.objects.filter(direction="AR").count(), 1)
        self.assertEqual(self.extra(item)["current"]["retained"], "-36")
        self.act(item, "void", {"evidence": "Unwind"})
        self.assertEqual(Charge.objects.get(pk=prior["id"]).state, "invoiced")
        self.assertFalse(self.call("get", f"charges/{prior['id']}")["origin"])
        t2 = self.activate("10", "weight", "JPY", "Y")
        item = self.add("hub-clearing", self.form_data(t2, p, income=prior["id"]))
        self.verify(item)
        self.assertEqual(self.extra(item)["current"]["retained"], "-21")
        self.assertEqual(summarize(Charge.objects.all())["JPY"]["margin"], "-21")

    def test_require_applicable_terms_and_recheck_before_posting(self):
        _, p = self.finish()
        invalid = self.terms()
        invalid["rates"][1]["provider"] = self.customer["id"]
        self.add("hub-terms", invalid, 400)
        invalid = self.terms()
        invalid["partners"][0]["points"] = 9000
        self.add("hub-terms", invalid, 400)
        t = self.activate()
        clear = self.add("hub-clearing", self.form_data(t, p))
        self.act(t, "retire", {"evidence": "Superseded"})
        self.verify(clear, code=400)
        self.assertFalse(Charge.objects.exists())
        self.use(self.manager, self.workspace)
        self.act(clear, "review", {"decision": "reject", "evidence": "Replace terms"})
        self.assertEqual(self.extra(clear)["state"], "rejected")
