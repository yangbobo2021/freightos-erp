# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task
from ops.teamwork.access import requirements

from .containers import BoxCase
from .test_station import StationCase
from .trade import TradeCase


class BrokerActions:
    def setUp(self):
        super().setUp()
        self.party = self.create("customers", dict(name="Dock Broker", relations=["broker"]))

    def opts(self, j, **kw):
        return self.add("broker-cases", dict(shipment=j["id"], **kw), 200, op="plan")["preview"][
            "options"
        ]

    def appoint(self, j, code=201, *, choice=None, idx=0, region="", **kw):
        opt = choice or self.opts(j, jurisdiction=region)[idx]["values"]
        return self.add(
            "broker-cases",
            dict(
                {
                    **opt,
                    "broker": self.party["id"],
                    "office": "Port",
                    "appointed": self.when(-12),
                    "due": self.date(),
                    "authorization": "Signed mandate",
                },
                **kw,
            ),
            code,
        )

    def collect(self, j, c, at=-10):
        p = self.extra(c)["packs"][-1]
        doc = self.document(j, "invoice")
        self.act(
            p,
            "list",
            dict(
                items=[dict(kind="invoice", name="Commercial", document=doc["id"])],
                evidence="Requested by agent",
            ),
        )
        self.submit(p)
        self.send(p, at)
        self.answer(p, (str(self.extra(p)["items"][0]["id"]), "accepted"), hours=at + 1)
        return doc

    def filing(self, c, code=200, at=-8):
        self.act(c, "lodge", self.event(at, reference="File-" + self.serial()), code)

    def event(self, at, **kw):
        return dict(origin="Agency desk", at=self.when(at), evidence="Receipt record", **kw)

    def receipt(self, c, code=200, at=-7, **kw):
        self.act(
            c,
            "release",
            dict(
                at=self.when(at),
                reference="Ref-" + self.serial(),
                authority="Authority",
                evidence="Confirmed by phone",
                **kw,
            ),
            code,
        )

    def verify_notice(self, c, code=200, decision="approve", actor=None):
        self.login(actor or self.broker)
        self.act(c, "review", dict(decision=decision, evidence="Official register extract"), code)
        self.login()

    def done(self, j, c):
        self.collect(j, c)
        self.filing(c)
        self.receipt(c)
        self.verify_notice(c)
        self.assertTrue(self.extra(c)["valid"])

    def archive(self, d):
        self.call(
            "post", f"documents/{d['id']}/archive", dict(reason="Superseded"), 200, d["version"]
        )


class BrokerageCases(BrokerActions, TradeCase):
    def test_sea_origin_receipts_and_independent_post(self):
        j = self.job(consol=self.service["id"], booking="Ready")
        c = self.appoint(j)
        self.advance(j, "booked")
        self.advance(j, "loaded")
        self.advance(j, "cleared", 400)
        self.filing(c, 400)
        self.collect(j, c)
        self.filing(c, 400, -10)
        self.filing(c)
        self.advance(j, "cleared", 400)
        self.receipt(c, 400, -9)
        self.receipt(c, 400, original=self.document(self.job())["id"])
        self.receipt(c)
        self.verify_notice(c, 403, actor=self.owner)
        task = Task.objects.get(work_link=c["link"], completed_at=None)
        self.assertEqual(requirements(task).operation, "review")
        self.verify_notice(c, decision="reject")
        self.advance(j, "cleared", 400)
        self.receipt(c, at=-6)
        self.verify_notice(c)
        self.assertEqual(self.extra(c)["revision"], 2)
        self.login(self.broker)
        self.act(c, "apply", dict(day=self.date(-2), evidence="Too early"), 400)
        self.act(c, "apply", dict(day=self.date(), evidence="Check completed"))
        self.assertEqual(self.refresh(j)["stage"], "cleared")
        self.assertFalse(Task.objects.filter(work_link=c["link"], completed_at=None).exists())

    def test_history_scoped_party_and_country(self):
        j = self.job()
        values = self.opts(j)[0]["values"]
        self.assertIsNone(values["broker"])
        self.appoint(j, 400, broker=self.owner_org["id"])
        self.appoint(j, 400, appointed=self.when(6))
        self.patch(j, reference="Q2")
        self.appoint(j, 409, choice=values)
        c = self.appoint(j)
        self.assertEqual(self.extra(c)["country"], "CN")
        self.patch(j, 400, destination="USLAX")
        self.done(j, c)
        option = self.opts(self.job())[0]
        self.assertEqual(option["values"]["broker"], self.party["id"])
        self.assertIsNone(self.opts(self.job(customer=self.other["id"]))[0]["values"]["broker"])
        self.assertIsNone(self.opts(self.job(), jurisdiction="NL")[0]["values"]["broker"])
        self.assertIsNone(
            self.opts(self.job(mode="air", origin="CNPVG", destination="DEFRA", equipment="LOOSE"))[
                0
            ]["values"]["broker"]
        )
        self.assertEqual(len(self.opts(j)), 1)
        c2 = self.appoint(j, region="NL")
        self.assertEqual(self.extra(c2)["country"], "NL")
        self.assertEqual(self.extra(c2)["side"], "export")

    def test_holds_evidence_changes_supplements_and_multiple_regions(self):
        j = self.job(consol=self.service["id"], booking="Ready", direction="export")
        self.advance(j, "booked")
        self.advance(j, "loaded")
        c = self.appoint(j)
        first = self.collect(j, c)
        self.filing(c)
        original = self.document(j)
        self.receipt(c, original=original["id"])
        self.verify_notice(c)
        self.archive(original)
        self.assertEqual(self.extra(c)["state"], "lodged")
        self.advance(j, "cleared", 400)
        self.receipt(c, at=-6)
        self.verify_notice(c)
        self.act(c, "hold", self.event(-5))
        self.act(c, "void", self.event(-5), 400)
        self.act(c, "ask", self.event(-5, due=self.date()))
        self.assertEqual(self.extra(c)["state"], "hold")
        self.collect(j, c, -4)
        self.act(c, "resume", self.event(-2))
        self.filing(c, at=-2)
        self.receipt(c, at=-1)
        self.verify_notice(c)
        extra = self.appoint(j, region="NL")
        self.act(c, "apply", dict(day=self.date(), evidence="One incomplete"), 400)
        self.done(j, extra)
        self.act(c, "apply", dict(day=self.date(), evidence="All complete"))
        self.archive(first)
        self.assertEqual(self.extra(c)["state"], "change")
        self.advance(j, "departed", 400)
        p = self.extra(c)["packs"][0]
        doc = self.document(j, "invoice")
        item = self.extra(p)["items"][0]["id"]
        self.act(
            p,
            "supply",
            dict(items=[dict(item=str(item), document=doc["id"])], evidence="New invoice"),
        )
        self.submit(p)
        self.send(p, 0)
        self.answer(p, (str(item), "accepted"))
        self.filing(c, at=0)
        self.receipt(c, at=0)
        self.verify_notice(c)
        self.advance(j, "departed")
        self.act(c, "void", self.event(0), 400)

    def test_import_stage_and_jurisdiction_on_cross_trade(self):
        for direction, gate in (("import", "cleared"), ("cross_trade", "released")):
            service = self.sailing(direction=direction)
            j = self.job(direction=direction, consol=service["id"], booking="Ready")
            c = self.appoint(j, idx=0 if direction == "import" else 1)
            self.assertEqual(self.extra(c)["gate"], gate)
            self.advance(j, "booked")
            if direction == "cross_trade":
                self.advance(j, "loaded")
                self.advance(j, "cleared")
            self.advance(j, "departed")
            self.advance(j, "arrived")
            self.advance(j, gate, 400)
            self.done(j, c)
            self.act(c, "apply", dict(day=self.date(), evidence="Agent release"))
            self.assertEqual(self.refresh(j)["stage"], gate)

    def test_withdraw_preserves_documents_and_authorization(self):
        j = self.job()
        c = self.appoint(j)
        self.login(self.member(Role.OPS))
        self.act(c, "void", self.event(-3), 403)
        self.login()
        self.act(c, "void", self.event(-3))
        self.assertEqual(self.extra(c)["state"], "void")
        self.assertEqual(len(self.opts(j)), 2)
        self.assertEqual(self.extra(c)["packs"][0]["state"], "collect")

    def test_filing_basis_is_current_when_goods_or_references_change(self):
        j = self.job(consol=self.service["id"], booking="Ready")
        c = self.appoint(j)
        self.done(j, c)
        self.patch(j, reference="Harmless customer PO")
        self.assertTrue(self.extra(c)["valid"])
        self.patch(j, hbl="Updated house")
        self.assertEqual(self.extra(c)["state"], "change")
        self.assertEqual(self.extra(c)["packs"][0]["state"], "complete")
        self.filing(c, at=-5)
        self.receipt(c, at=-4)
        self.verify_notice(c)
        self.patch(j, goods="Updated goods")
        self.assertEqual(self.extra(c)["packs"][0]["state"], "change")
        self.assertFalse(self.refresh(j)["broker_cases"][0]["valid"])


class BrokerBoarding(BrokerActions, TradeCase, BoxCase):
    def test_boarding_requires_effective_release_at_actual_time(self):
        j = self.job()
        b = self.confirmed(j)
        u = self.ready_unit(b)
        c = self.appoint(j)
        self.advance(j, "loaded")
        self.move(u, "board", -12, 400)
        self.done(j, c)
        self.advance(j, "cleared")
        self.move(u, "board", -8, 400)
        self.move(u, "board", -6)


class BrokerUplift(StationCase):
    def test_accept_freight_but_hold_uplift_for_origin_clearance(self):
        self.inbound()
        self.review()
        j = self.jobs[0]
        org = self.create("customers", dict(name="Airport Broker", relations=["broker"]))
        o = self.add("broker-cases", dict(shipment=j["id"]), 200, op="plan")["preview"]["options"]
        self.add(
            "broker-cases",
            dict(
                o[1]["values"],
                broker=org["id"],
                office="Shanghai Pudong",
                appointed=self.t(-21),
                due=self.day(-15),
                authorization="Mandate",
            ),
        )
        self.handle("station", -17)
        self.assertIn("放行", str(self.handle("depart", -16, 400)))
