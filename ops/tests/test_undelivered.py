# SPDX-FileCopyrightText: 2026 yangbobo2021
"""No signature, release, charge waiver or cancellation for a verified zero outturn."""

from datetime import timedelta

from django.utils import timezone

from ops.air.models import AirFile, House
from ops.models import Audit, Milestone, Role, Task
from ops.sea.models import SeaClaim

from . import test_airshortage as air
from . import test_shortdelivery as ocean
from .air import GroundCase
from .containers import BoxCase
from .portal import ClientTools
from .test_feecheck import FeeCase
from .test_questions import Ask


def evidence(agreed):
    return dict(
        agreed_at=agreed,
        customer="PRIVATE letter 12",
        authority="PRIVATE disposition 72",
        accounts="PRIVATE reconciliation 45",
        evidence="PRIVATE final claim 36",
    )


class OceanException(ClientTools, Ask, BoxCase):
    resolve = ocean.OceanDelivery.resolve

    def setup_zero(self, damaged=False):
        self.j = j = self.job()
        self.unit = self.ready_unit(self.confirmed(j))
        self.sailed(self.unit, [j])
        self.arrived(self.unit, [j])
        self.tally(self.unit, received=5 if damaged else 0, damaged=5 if damaged else 0)
        self.resolve(SeaClaim.objects.get())
        self.entry = {"link": self.refresh(j)["delivery_variance"]["link"]}
        self.approval = dict(
            at=self.when(), decision="approve", evidence="Independent confirmation"
        )
        return self.entry

    def test_no_delivery_uses_independent_review_return_and_separate_customer_history(self):
        entry = self.setup_zero()
        j = self.j
        self.advance(j, "undelivered", 400)
        self.advance(j, "closed", 400)
        self.advance(j, "delivered", 400)
        self.act(entry, "no-delivery", evidence(self.when()), 400)
        self.move(self.unit, "return", 0)
        self.act(entry, "no-delivery", evidence(self.when(-3)), 400)
        self.act(entry, "no-delivery", dict(evidence(self.when()), authority=""), 400)
        self.act(entry, "no-delivery", evidence(self.when()))
        self.act(entry, "decide-close", self.approval, 400)
        self.reviewer()
        self.act(entry, "review", self.approval, 400)
        self.act(entry, "decide-close", dict(self.approval, decision="return"))
        self.author()
        self.act(entry, "no-delivery", dict(evidence(self.when()), customer="Letter 13"))
        self.act(entry, "withdraw", dict(evidence="Pending confirmation"))
        self.act(entry, "no-delivery", evidence(self.when()))
        self.reviewer()
        self.act(entry, "decide-close", dict(self.approval, at=self.when(-2)), 400)
        self.act(entry, "decide-close", self.approval)
        self.assertFalse(self.view(entry)["commands"])
        self.assertIn("Letter 13", str(self.view(entry)))
        self.assertEqual(self.extra(entry)["edition"], 3)
        self.assertFalse(Task.objects.filter(shipment_id=j["id"], completed_at=None).exists())
        data = self.refresh(j)
        self.assertEqual(data["stage"], "undelivered")
        self.assertNotIn("delivered", data["itinerary"])
        self.assertEqual(data["itinerary"][-1], "undelivered")
        reported = self.call("get", "shipments", dict(stage="undelivered"))["results"]
        self.assertEqual([s["itinerary"] for s in reported], [data["itinerary"]])
        self.assertIsNone(data["delivery_variance"]["released"])
        self.assertNotIn("PRIVATE", str(data))
        self.advance(j, "delivered", 400)
        self.advance(j, "cancelled", 400)
        self.patch(j, 400, goods="Recovery")
        answer = self.ask(j["number"] + " 可以结案吗")
        self.assertIn("未交付结案", answer["answer"])
        self.author()
        self.enter(self.owner_org, permissions=["track"])
        external = self.retrieve(f"jobs/{j['id']}")
        self.assertIsNone(external["signed_pieces"])
        self.assertIsNone(external["approved_pieces"])
        self.assertNotIn("PRIVATE", str(external))
        self.assertFalse(external["alerts"])
        self.assertNotIn("delivered", [e["stage"] for e in external["milestones"]])
        self.assertEqual(external["stage"], "undelivered")
        self.assertEqual(self.retrieve("jobs?view=done")["count"], 1)
        self.assertEqual(self.retrieve("jobs?view=live")["count"], 0)

    def test_all_damaged_is_not_a_zero_tally(self):
        entry = self.setup_zero(True)
        self.assertEqual(self.extra(entry)["minimum"], 0)
        self.assertNotIn("no-delivery", [c["code"] for c in self.view(entry)["commands"]])
        self.act(entry, "no-delivery", evidence(self.when()), 400)

    read = FeeCase.read
    apply = FeeCase.apply
    review = FeeCase.review
    policy = FeeCase.policy

    def test_fee_policy_and_changed_costs_prevent_silent_write_off(self):
        entry = self.setup_zero()
        self.move(self.unit, "return", 0)
        self.peer = self.member(Role.MANAGER, "invoice_lead")
        self.policy("both")
        self.path = f"fee-checks/{self.j['id']}"

        def submit(code):
            self.act(entry, "no-delivery", evidence(self.when()), code)

        question = self.j["number"] + " 能结案吗？"
        blocked = self.ask(question)
        self.assertIn("应收缺少费用", str(blocked))
        self.assertIn(entry["link"], str(blocked))
        submit(400)
        ar = self.apply()
        submit(400)
        self.review(ar)
        previous = self.review(self.apply("AP", "internal"))
        self.assertIn("可准备未交付结案申请", self.ask(question)["answer"])
        submit(200)
        self.assertIn("另一位主管", self.ask(question)["answer"])
        charge = self.create(
            "charges",
            dict(
                shipment=self.j["id"],
                direction="AP",
                currency="USD",
                amount="80",
                party="Local desk",
                item="Inspection",
            ),
        )
        self.reviewer()
        self.assertIn("仍有未核销费用", str(self.ask(question)))
        self.act(entry, "decide-close", self.approval, 400)
        self.assertEqual(self.extra(entry)["state"], "review")
        self.assertTrue(Task.objects.filter(work_link=entry["link"], completed_at=None).exists())
        self.author()
        self.call(
            "post",
            f"charges/{charge['id']}/void",
            dict(reason="Duplicate estimate"),
            version=charge["version"],
        )
        self.review(previous, "revoke", reviewer=self.owner)
        self.review(self.apply("AP", "direct"))
        self.reviewer()
        self.act(entry, "decide-close", self.approval, 400)
        self.act(entry, "decide-close", dict(self.approval, decision="return"))
        self.author()
        submit(200)
        self.reviewer()
        self.act(entry, "decide-close", self.approval)
        self.assertEqual(self.read()["stage"], "undelivered")
        self.assertFalse(self.read()["missing"])


class AirException(ClientTools, Ask, GroundCase):
    item = air.AirShortDelivery.item
    first = air.AirShortDelivery.first
    authorize = air.AirShortDelivery.authorize

    def setup_shipment(self, prebook=False):
        self.manager = self.member(Role.MANAGER)
        self.route.update(direction="import", origin="DEFRA", destination="CNPVG")
        f = self.setup_file(2)
        for row in self.allocations:
            self.review(row["house"])
        if prebook:
            key = self.jobs[0]["id"]
            options = self.add("carrier-orders", dict(shipment=key), 200, "prepare")["preview"][
                "options"
            ]
            plan = next(o for o in options if "Final" in o["title"][1])
            self.carrier = self.add(
                "carrier-orders",
                dict(
                    plan["values"],
                    carrier="Truck",
                    service="Final mile",
                    collect="FRA terminal",
                    deliver="Delivery site",
                    contact="Consignee",
                    ready_at=self.t(-8),
                    collect_by=self.t(-4),
                    due_at=self.t(12),
                ),
            )
        b = self.history([self.flight("PN91", "FRA", "PVG", -26, -14)])
        for j in self.jobs:
            self.advance("booked", j, at=-29)
        entry = self.first(b, -26, -14, [0, 12])
        for j in self.jobs:
            self.advance("departed", j, at=-26)
        self.authorize(entry, 12, -11)
        self.receipt(b, "handover")
        for j in self.jobs:
            self.advance("arrived", j, at=-10)
        self.receipt(f, "reconcile", received=self.t(-9))
        self.affected, self.other = self.jobs
        link = self.call("get", f"shipments/{self.affected['id']}")["delivery_variance"]["link"]
        self.case = {"link": link}
        self.f = f
        return f

    def release_other(self):
        self.advance("cleared", self.other, at=-7)
        self.receipt(
            self.f, "release", -5, house=self.allocations[1]["house"], release_to="Consignee"
        )
        self.advance("delivered", self.other, at=-4)
        self.advance("closed", self.other)

    def confirm(self):
        self.act(self.case, "no-delivery", evidence(self.t(-6)))
        self.use(self.manager, self.workspace)
        self.receipt(self.case, "decide-close", -3, decision="approve")
        self.use(self.owner, self.workspace)

    def verify_closed(self):
        h1, h2 = House.objects.order_by("pk")
        self.assertIsNone(h1.released_at)
        self.assertIsNotNone(h2.released_at)
        self.assertEqual(Audit.objects.filter(action="air_release").count(), 1)
        self.assertEqual(AirFile.objects.get().state, "completed")
        self.assertFalse(
            Milestone.objects.filter(
                shipment=h1.shipment, stage__in=["delivered", "cleared", "released"]
            ).exists()
        )
        self.assertEqual(h1.shipment.stage, "undelivered")
        self.assertEqual(h2.shipment.stage, "closed")
        self.assertNotIn("release", [c["code"] for c in self.view(self.f)["commands"]])
        reply = self.ask(self.affected["number"] + " Status update for the customer", lang="en")
        self.assertIn("without delivery", str(reply))
        self.assertNotIn("PRIVATE", str(reply))
        self.assertNotIn("confirm collection", str(reply))
        receipt = self.ask(self.affected["number"] + " 具体签收了几件？")
        self.assertIn("不再安排提货", receipt["answer"])
        self.assertNotIn("仍需核实", receipt["answer"])
        query = dict(report="service", metric="undelivered", by="arrive", group="mode")
        data = self.call("get", "performance", query)
        values = data["current"]["measures"]
        self.assertEqual(data["current"]["count"], 2)
        for check in ["undelivered", "delivered"]:
            self.assertEqual(values[check]["value"], "1")
        for check in ["delivery_review", "reduced", "shortfall", "awaiting"]:
            self.assertEqual(values[check]["value"], "0")
        self.assertIsNone(values["open_dwell"]["value"])
        self.ask("Jobs closed without delivery excluding air", status=400, lang="en")
        self.assertEqual(values["unquantified"]["value"], "1")
        for text, lang in (
            ("近30天未交付结案票数", "zh"),
            ("Jobs closed without delivery in the last 30 days", "en"),
        ):
            details = self.ask(text, lang=lang)["proof"]
            self.assertEqual(details["report"]["value"], "1")
            self.assertIn(self.case["link"], str(details["records"]))
            self.assertNotIn(h2.shipment.number, str(details["records"]))
        self.assertEqual(
            self.call("get", "performance", dict(report="feecheck", by="deliver", group="mode"))[
                "current"
            ]["count"],
            1,
        )

    def test_first_house_has_no_release_and_next_house_can_still_deliver(self):
        f = self.setup_shipment()
        self.confirm()
        self.assertEqual(AirFile.objects.get().state, "reconciled")
        self.receipt(
            f, "release", -2, 400, house=self.allocations[0]["house"], release_to="No goods"
        )
        self.release_other()
        self.verify_closed()

    def test_last_house_has_no_release_and_does_not_block_the_master(self):
        self.setup_shipment()
        self.release_other()
        self.confirm()
        self.verify_closed()

    def test_customer_approval_does_not_override_carrier_order_tasks_or_account_dates(self):
        self.base -= timedelta(days=1)
        self.setup_shipment(prebook=True)
        key = self.affected["id"]
        self.act(self.case, "no-delivery", evidence(self.t(-6)), 400)
        self.assertIn("末端委托未撤销", str(self.ask(self.affected["number"] + " 能结案吗")))
        self.act(
            self.carrier, "void", dict(at=self.t(-5), evidence="Carrier confirmed cancellation")
        )
        fee = self.create(
            "charges",
            dict(
                shipment=key,
                party="Arrival agent",
                item="Handling",
                currency="USD",
                direction="AP",
                amount="36.72",
            ),
        )
        path = f"charges/{fee['id']}"
        day = str(timezone.localdate())
        issued = self.call(
            "post",
            path + "/invoice",
            dict(invoice="SUP-197", due_on=day, issue_on=day),
            version=fee["version"],
        )
        self.act(self.case, "no-delivery", evidence(self.t(-6)), 400)
        paid = self.call(
            "post",
            path + "/pay",
            dict(reference="BANK-212", amount="36.72", paid_on=day),
            version=issued["version"],
        )
        self.act(self.case, "no-delivery", evidence(self.t(-4)))
        t = self.create("tasks", dict(shipment=key, title="Keep disposition letter", due_on=day))
        self.use(self.manager, self.workspace)
        self.receipt(self.case, "decide-close", 24, 400, decision="approve")
        self.assertIn("请处理未完成的任务", str(self.ask(self.affected["number"] + " 能结案吗")))
        self.call(
            "post", f"tasks/{t['id']}/complete", dict(resolution="Archived"), version=t["version"]
        )
        message = self.receipt(self.case, "decide-close", -3, 400, decision="approve")
        self.assertIn("最后一笔账务变动", str(message))
        self.receipt(self.case, "decide-close", 24, decision="approve")
        current = self.call("get", path)
        self.assertEqual(current["state"], "paid")
        self.assertEqual(current["payments"], paid["payments"])
        self.assertIn("BANK-212", str(current))
        self.call(
            "post",
            path + "/reverse",
            dict(payment=paid["payments"][0]["id"], reason="Test"),
            400,
            version=paid["version"],
        )
        self.assertEqual(self.call("get", path)["payments"], paid["payments"])
