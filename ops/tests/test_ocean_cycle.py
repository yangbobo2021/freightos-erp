# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run one corrected ocean LCL instruction to destination, collections and assessment."""

from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from ops.models import Charge, Enquiry, Membership, Quote

from .boundary import watch_operations
from .containers import BoxCase
from .test_questions import Ask


class OceanBusiness(Ask, BoxCase):
    # The clock advances at each office handover. Operational dates are entered via the API.
    def setUp(self):
        initial = (timezone.now() - timedelta(days=20)).replace(
            hour=8, minute=0, second=0, microsecond=0
        )
        timer = patch("django.utils.timezone.now", return_value=initial)
        self.clock = timer.start()
        self.addCleanup(timer.stop)
        self.start = initial
        super().setUp()
        self.person = {
            k: self.member(k)
            for k in (
                "pricing",
                "ops",
                "manager",
                "warehouse",
                "customs",
                "finance",
                "accountant",
                "auditor",
            )
        }

    def at(self, n, role):
        self.now = self.start + timedelta(days=n)
        self.clock.return_value = self.now
        self.use(self.person[role], self.workspace)

    def sailing(self):
        return super().sailing(etd=self.date(3), eta=self.date(15), cutoff=self.date(2))

    def quote_plan(self):
        self.at(0, "pricing")
        self.create(
            "rates",
            dict(
                **self.lane,
                carrier="Test Line",
                mode="ocean",
                equipment="LCL",
                basis="wm",
                increment="0.1",
                category="general",
                currency="USD",
                buy="100",
                sell="160",
                transit_days=12,
                valid_from=self.date(),
                valid_until=self.date(31),
            ),
        )
        text = (
            "Ocean freight export CNSHA to DEHAM, 1 x LCL\nGeneral cargo\nGoods: Lamps\n"
            "Packages: 5\nGross weight: 250 kg\nVolume: 4 m3\nCorrection: volume 5 CBM\n"
            "Shipper: Sunrise Works\nConsignee: Ritter Imports\nIncoterm: FOB\n"
            "Deliver by " + self.date(13)
        )
        params = dict(text=text, customer=self.owner_org["id"], strategy="cost")
        draft = self.create("briefs", params)
        first = draft["brief"]
        self.assertEqual(first["conflicts"], ["volume"], first["facts"])
        self.assertFalse(first["actions"])
        self.assertFalse(first["offers"])
        self.assertFalse(
            Quote.objects.filter(workspace=self.workspace).exists()
            or Enquiry.objects.filter(workspace=self.workspace).exists()
        )
        decided = self.create(
            f"briefs/{draft['id']}/replan",
            dict(params, fields={"volume": "5"}, reason="Counterparty confirmed second line"),
            version=draft["version"],
        )
        details = decided["brief"]
        self.assertEqual(details["changes"]["volume"], [None, "5"])
        self.assertEqual(details["sources"]["volume"], "user")
        self.assertTrue(
            details["offers"],
            str({k: details.get(k) for k in ("block", "facts", "missing", "conflicts")}),
        )
        offer = details["offers"][0]
        self.assertEqual(
            [offer[k] for k in ("buy", "sell", "margin")], ["500.00", "800.00", "300.00"]
        )
        key = str(uuid4())

        def confirm():
            return self.call(
                "post",
                f"briefs/{decided['id']}/execute",
                dict(choice=details["actions"][0]["key"]),
                version=decided["version"],
                HTTP_IDEMPOTENCY_KEY=key,
            )

        done = confirm()
        self.assertEqual(confirm(), done)
        self.assertEqual(Quote.objects.filter(workspace=self.workspace).count(), 1)
        self.assertEqual(self.call("get", f"inbox/{done['enquiry']}")["fields"]["volume"], "5")
        path = f"quotes/{done['quote']}"
        self.call("post", path + "/review", dict(decision="approved"), 403, 1)
        self.at(0, "manager")
        q = self.call("post", path + "/review", dict(decision="approved"), version=1)
        self.assertEqual(q["totals"]["USD"]["margin"], "300.00")
        self.at(0, "pricing")
        issued = self.call(
            "post",
            path + "/issue",
            dict(
                recipient="Buyer",
                channel="email",
                evidence="Copy of quote",
                event_on=self.date(),
                follow_on=self.date(2),
                digest=q["exchange"]["digest"],
            ),
            version=q["version"],
        )
        job = self.create(
            path + "/accept", dict(evidence="Customer order 18"), version=issued["version"]
        )
        self.call(
            "post", f"briefs/{done['id']}/feedback", dict(outcome="useful"), version=done["version"]
        )
        return done, job

    def sync(self, booking, event="progress", n=0):
        params = dict(at=self.when(n), evidence="Manifest " + event) if event != "progress" else {}
        changes = self.act(booking, event, params)["preview"]["options"][0]["values"]
        self.assertTrue(changes)
        self.act(booking, "post-progress", dict(changes, evidence="Operator verified"))

    def perform(self, j):
        self.at(2, "ops")
        self.patch(j, hbl="HBL 17051")
        booking = self.booking()
        self.attach(booking, j, code=400)
        self.assertIsNone(self.refresh(j)["consol"])
        reason = (
            "Revised schedule accepted in order supplement S-18; retain original requested date"
        )
        self.attach(booking, j, variance=reason)
        self.request(booking, 400)
        self.request(booking, variance=reason)
        self.response(booking)
        self.sync(booking)
        self.at(2, "warehouse")
        unit = self.ready_unit(booking)
        self.at(2, "ops")
        self.sync(booking)
        self.at(2, "customs")
        self.advance(j, "cleared", occurred_on=self.atday(-15))
        self.at(2, "ops")
        self.move(unit, "board", -13)
        scope = self.extra(booking)["references"]
        self.assertEqual(len(scope), 1)
        master = self.draft(booking)
        house = self.draft(booking, scope[0], issuer="Meridian Forwarding")
        for doc in (master, house):
            self.act(doc, "send", self.proof(-14, flow="send"))
            self.at(2, "manager")
            self.act(doc, "review", self.proof(-14, decision="approve"))
            self.at(2, "ops")
            self.issue(doc, -12)
        self.at(3, "ops")
        self.sync(booking, "sailed", -1)
        self.assertEqual(self.refresh(j)["stage"], "departed")
        self.at(16, "ops")
        self.sync(booking, "arrived", -8)
        self.move(unit, "land", -7)
        self.move(unit, "out", -6, 400)
        self.at(16, "manager")
        self.order(master, -5)
        self.order(house, -5)
        self.at(16, "ops")
        self.move(unit, "out", -3)
        self.advance(j, "delivered", 400, occurred_on=self.date(16))
        self.tally(unit)
        self.at(17, "ops")
        self.advance(j, "delivered", occurred_on=self.date(17))
        self.at(17, "manager")
        self.move(unit, "return", 0)
        return self.refresh(j)

    def bill(self, j, side, amount):
        self.at(17, "finance")
        row = Charge.objects.get(workspace=self.workspace, shipment_id=j["id"], direction=side)
        lines = [
            dict(
                charge=row.pk,
                amount=amount,
                version=row.version,
                reason="Destination handling adjustment from carrier" if side == "AP" else "",
            )
        ]
        draft = self.create(
            "bills",
            dict(
                lines=lines,
                submit=True,
                issue_on=self.date(17),
                due_on=self.date(17),
                evidence="Agreed tariff",
                reference="SO-17-" + side,
            ),
        )
        path = f"bills/{draft['id']}/approve"
        self.call("post", path, {}, 403, draft["version"])
        self.at(17, "accountant")
        return self.call("post", path, {}, version=draft["version"])

    def receive(self, bill, amount, n):
        self.at(n, "finance")
        fee = Charge.objects.get(workspace=self.workspace, pk=bill["lines"][0]["charge"])
        return self.create(
            "remittances",
            dict(
                paid_on=self.date(n),
                reference="WIRE-" + str(n),
                amount=amount,
                items=[dict(charge=fee.pk, version=fee.version, amount=amount)],
            ),
        )

    def pay(self, bill):
        self.at(18, "finance")
        plan = self.create("briefs", dict(bill=bill["id"]))
        self.assertEqual(plan["brief"]["bill"]["variance"], "45.00")
        self.assertEqual(plan["brief"]["block"], "variance")
        data = dict(
            choice="payment", reason="Reviewed additional handling", evidence="Supplement S-18"
        )
        path = f"briefs/{plan['id']}/execute"
        self.call("post", path, data, 400, plan["version"])
        done = self.call("post", path, dict(data, verified=True), version=plan["version"])
        money = f"funds/{done['payout']}"
        order = self.call("get", money)
        self.assertEqual(order["amount"], "545.00")
        self.assertEqual(order["state"], "review")
        decision = dict(approve=True, opinion="Carrier invoice confirmed")
        self.call("post", money + "/decide", decision, 403, order["version"])
        self.at(18, "accountant")
        approved = self.call("post", money + "/decide", decision, version=order["version"])
        self.at(18, "finance")
        paid = self.call(
            "post",
            money + "/record",
            dict(paid_on=self.date(18), reference="Bank AP", amount="545", evidence="Advice A18"),
            version=approved["version"],
        )
        self.assertEqual(paid["state"], "posted")
        return done

    def collect(self, bill):
        self.at(18, "finance")
        plan = self.create("briefs", dict(bill=bill["id"]))
        self.assertEqual(plan["brief"]["account"]["collectible"], "200.00")
        self.assertEqual(plan["brief"]["actions"][0]["key"], "contact")
        self.assertIn("200.00", self.ask(bill["number"])["answer"])
        owner = Membership.objects.get(workspace=self.workspace, user=self.person["finance"])
        payload = dict(
            choice="promise",
            reason="Customer confirmed next transfer",
            evidence="Reply 18",
            promised="200",
            contacted=True,
            channel="email",
            pay_by=self.date(19),
            next_on=self.date(19),
            owner=owner.pk,
        )
        result = self.call("post", f"briefs/{plan['id']}/execute", payload, version=plan["version"])
        self.assertTrue(result["collection"])
        return result

    @patch("ops.assistant.model_response", side_effect=AssertionError("Local route"))
    def deliver_and_settle_lcl(self, _):
        self.assertFalse(self.workspace.extensions)
        p, j = self.quote_plan()
        self.at(0, "ops")
        current = self.refresh(j)
        self.assertEqual(current["packages"], 5)
        self.assertEqual(current["volume"], "5.000")
        self.assertEqual(current["shipper"], "Sunrise Works")
        self.assertEqual(current["consignee"], "Ritter Imports")
        self.assertEqual(current["incoterm"], "FOB")
        self.assertEqual(current["commitment"]["requested"], self.date(13))
        self.assertEqual(
            self.call("get", "briefs/related", dict(kind="shipments", target=j["id"]))["origin"],
            None,
        )
        completed = self.perform(j)
        self.assertEqual(completed["stage"], "delivered")
        self.assertEqual(completed["commitment"]["delta"], 3)
        outcome = self.call("get", f"briefs/{p['id']}/results")
        actual = outcome["evidence"]
        self.assertEqual(actual["feedback"], "useful")
        self.assertEqual(actual["job"]["delta"], 3)
        self.assertEqual(actual["job"]["forecast_delta"], 4)
        self.assertFalse(actual["money"]["settled"])
        self.assertEqual(actual["money"]["currencies"]["USD"]["margin"], "300.00")
        ar = self.bill(j, "AR", "800")
        ap = self.bill(j, "AP", "545")
        self.receive(ar, "600", 17)
        self.at(17, "manager")
        closeout = f"shipments/{j['id']}/closeout"
        outstanding = self.call("get", closeout)
        self.assertFalse(outstanding["ready"])
        self.assertIn("charges", [x["key"] for x in outstanding["issues"]])
        self.advance(j, "closed", 400, occurred_on=self.date(17))
        self.assertEqual(self.refresh(j)["stage"], "delivered")
        payout = self.pay(ap)
        follow = self.collect(ar)
        self.assertTrue(payout["payout"])
        self.receive(ar, "200", 19)
        progress = self.call("get", f"briefs/{follow['id']}/results")
        self.assertEqual(progress["evidence"]["bill"]["promise"]["state"], "kept")
        self.assertEqual(progress["evidence"]["bill"]["balance"], "0.00")
        self.at(19, "manager")
        assessment = f"briefs/{p['id']}/assess"
        vote = dict(
            verdict="partial",
            reason="timing",
            comment="Delayed delivery and carrier adjustment",
            digest=outcome["digest"],
        )
        self.call("post", assessment, vote, 409, outcome["version"])
        current = self.call("get", f"briefs/{p['id']}/results")
        money = current["evidence"]["money"]
        self.assertTrue(money["settled"])
        self.assertEqual(money["currencies"]["USD"]["margin"], "255.00")
        result = self.call("get", f"shipments/{j['id']}/outcome")["financial"]["currencies"]["USD"]
        self.assertEqual(
            [
                result["profit"][k]
                for k in ("quoted_profit", "cost_delta", "profit_delta", "billed_profit")
            ],
            ["300.00", "45.00", "-45.00", "255.00"],
        )
        self.assertEqual(result["open_count"], 0)
        self.at(19, "pricing")
        enquiry = dict(
            customer=self.owner_org["id"],
            text="Ocean freight export CNSHA to DEHAM, 1 x LCL\nGeneral cargo\nGoods: Lamps\nPackages: 5\nGross weight: 250 kg\nVolume: 5 m3",
        )
        before = self.create("briefs", enquiry)["brief"]["objective"]
        self.assertEqual(before["learning"]["late"], 1)
        self.assertEqual(before["learning"]["support"], 0)
        self.assertIsNone(before["history"])
        self.at(19, "manager")
        reviewed = self.call(
            "post", assessment, dict(vote, digest=current["digest"]), 200, current["version"]
        )
        self.assertEqual(reviewed["reviews"][0]["verdict"], "partial")
        self.at(19, "auditor")
        self.assertEqual(
            self.call("get", "briefs/related", dict(kind="shipments", target=j["id"]))["origin"][
                "verdict"
            ],
            "partial",
        )
        fields = self.call(
            "get",
            "performance",
            dict(report="advice", q=p["number"], from_on=self.date(), through=self.date(19)),
        )["current"]["measures"]
        for indicator, value in {
            "won": "1",
            "useful": "100.00",
            "on_time": "0.00",
            "late_days": "3.00",
            "settled": "100.00",
            "met": "0.00",
        }.items():
            self.assertEqual(fields[indicator]["value"], value, indicator)
        report = self.ask("建议成效 · 按要求到达")
        all_period = self.ask("近30天", report)
        self.assertEqual(all_period["proof"]["report"]["value"], "0.00")
        self.assertEqual(all_period["proof"]["report"]["sample"], 1)
        self.assertIn(p["number"], str(all_period["proof"]["records"]))
        fixed = self.ask("业务毛利 · 毛利较报价", all_period)
        self.assertEqual(fixed["proof"]["report"]["value"], "-45.00")
        self.assertIn(j["number"], str(fixed["proof"]["records"]))
        self.at(19, "pricing")
        after = self.create("briefs", dict(enquiry, text=enquiry["text"] + "\nPO 137"))["brief"][
            "objective"
        ]
        self.assertEqual(after["learning"]["excluded"], 0)
        self.assertEqual(after["learning"]["late"], 1)
        self.assertEqual(after["learning"]["samples"], 1)
        self.assertIsNone(after["history"])
        self.assertEqual(Quote.objects.filter(workspace=self.workspace).count(), 1)

        return p, j, closeout

    def test_lcl_volume_correction_late_arrival_extra_cost_and_recovered_balance(self):
        touched, operators = watch_operations(self)
        p, j, closeout = self.deliver_and_settle_lcl()
        self.at(19, "manager")
        ready = self.call("get", closeout)
        self.assertTrue(ready["ready"], ready["issues"])
        self.advance(j, "closed", occurred_on=self.date(19))
        actual = self.refresh(j)
        self.assertEqual(
            (actual["id"], actual["stage"], actual["number"]), (j["id"], "closed", j["number"])
        )
        self.assertEqual(actual["quote"], p["quote"])
        evidence = self.call("get", f"briefs/{p['id']}/results")["evidence"]
        self.assertEqual(evidence["source"]["id"], p["enquiry"])
        self.assertEqual(evidence["job"]["id"], j["id"])
        self.assertEqual(evidence["quote"]["id"], p["quote"])
        self.assertTrue(evidence["money"]["settled"])
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.extensions, [])
        self.assertEqual(self.workspace.retained_extensions, [])
        self.assertTrue({"ops_shipment", "ops_milestone"} <= touched)
        self.assertFalse(touched & operators, touched & operators)
