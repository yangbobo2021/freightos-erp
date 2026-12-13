# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task
from ops.supply.models import Forecast, InventoryReading, SalesObservation, TradeOrder

from .supply import SupplyCase


class ReplenishmentTests(SupplyCase):
    def setUp(self):
        super().setUp()
        self.params = dict(
            product=self.product["id"],
            seller=self.vendor["id"],
            channel="KIOSK",
            origin="CNSHA",
            destination="DEHAM",
            capacity=80,
            minimum=15,
            maximum=60,
            lead=3,
            horizon=4,
            evidence="Agreed commercial terms",
        )
        self.plan = self.add("replenishment", self.params)
        self.approval = {"decision": "agree", "evidence": "Internal approval"}
        self.issue = dict(
            currency="USD", incoterm="FCA", price="8.5000", evidence="Supply agreement 200"
        )

    def snapshot(self, code=200, **kw):
        return self.act(
            self.plan,
            "stock",
            {
                "day": self.date(),
                "stock": 50,
                "external": 5,
                "held": 5,
                "evidence": "Statement 44",
                **kw,
            },
            code,
        )

    def import_signals(self, values=(30, 30, 30, 30, 30), code=200):
        return self.act(
            self.plan,
            "signals",
            {
                "items": [
                    dict(end=self.date(-7 * i), sold=x, source=f"Sheet {i}")
                    for i, x in enumerate(values)
                    if x is not None
                ]
            },
            code,
        )

    def suggestions(self):
        return self.act(self.plan, "evaluate")["preview"]["options"]

    def offer(self, index=0):
        suggested = self.suggestions()[index]["values"]
        self.act(self.plan, "propose", {**suggested, "evidence": "Offer for both sides"})
        return suggested

    def reply(self, side="channel", decision="agree", code=200, **kwargs):
        return self.act(
            self.plan,
            "respond",
            dict({"side": side, "decision": decision, "evidence": "Reply " + side}, **kwargs),
            code,
        )

    def test_only_one_channel_pool_and_full_history_for_missing_weeks(self):
        self.add("replenishment", self.params, 409)
        self.add("replenishment", dict(self.params, channel="X", minimum=60), 400)
        self.snapshot(400, held=47)
        self.assertFalse(InventoryReading.objects.exists())
        self.snapshot()
        self.import_signals((0, None, 20, 15, 5))
        basis = self.extra(self.plan)["basis"]
        self.assertEqual(basis["history"][0]["sold"], "0")
        self.assertIsNone(basis["history"][1]["sold"])
        self.assertEqual(basis["estimate"]["n"], 4)
        self.assertEqual(set(basis["estimate"]["mae"]), {"last", "mean", "weighted"})
        self.offer()
        self.import_signals((10,))
        self.assertEqual(SalesObservation.objects.count(), 5)
        self.assertEqual(SalesObservation.objects.filter(current=True).count(), 4)
        self.assertEqual(self.extra(self.plan)["state"], "changed")
        self.assertTrue(self.extra(self.plan)["changed"])
        self.reply(code=400)
        self.offer()
        self.assertEqual(self.extra(self.plan)["revision"], 2)
        self.assertEqual(Forecast.objects.get(seq=1).state, "superseded")
        self.act(
            self.plan, "signals", {"items": [dict(end=self.date(-1), sold=50, source="Data")]}, 400
        )

    def test_confirmed_sales_reduce_atp_purchase_covers_usage_and_stale_input_blocks(self):
        self.snapshot()
        self.import_signals()
        suggestion = self.suggestions()[0]["values"]
        so = self.order(
            35,
            channel="KIOSK",
            kind="sale",
            buyer=self.vendor["id"],
            seller=self.client_org["id"],
            due=self.date(4),
        )
        self.assertFalse(self.suggestions())
        self.confirm(so)
        po = self.order(20, channel="KIOSK", due=self.date(5))
        self.confirm(po)
        self.act(self.plan, "propose", {**suggestion, "evidence": "Stale"}, 409)
        self.assertFalse(Forecast.objects.exists())
        self.offer()
        extra = self.extra(self.plan)
        self.assertEqual(extra["basis"]["available"], "40")
        self.assertEqual(extra["basis"]["atp"], "0")
        opening = extra["periods"][0]
        self.assertEqual(
            [opening[k] for k in ("demand", "used", "incoming", "orders", "ending", "supply")],
            ["30", "35", "20", "35", "25", "0"],
        )
        self.assertEqual(extra["periods"][1]["supply"], "70")
        self.reply()
        self.act(so, "cancel", {"evidence": "Customer cancelled"})
        self.assertTrue(self.extra(self.plan)["changed"])
        self.assertEqual(self.extra(self.plan)["state"], "changed")
        self.reply("seller", code=400)
        self.assertEqual(self.extra(self.plan)["basis"]["atp"], "25")
        self.use(self.owner, self.remote)
        self.call("get", self.plan["link"][1:], status=404)

    def test_counter_offer_recompute_independent_signoff_and_atomic_orders(self):
        self.snapshot()
        self.import_signals()
        terms = self.offer()
        self.assertEqual([r["supply"] for r in terms["items"]], ["50", "0", "60", "0"])
        self.reply("seller", "counter", items=[dict(due=self.date(7), amount=40)])
        self.reply()
        self.assertEqual(self.extra(self.plan)["state"], "conflict")
        self.act(self.plan, "approve", self.approval, 400)
        conflict = Task.objects.get(source="plan-conflict")
        self.assertTrue(conflict.managed)
        self.assertIn(
            conflict.work_link, [x.get("link") for x in self.call("get", "studio")["queue"]]
        )
        self.assertEqual(conflict.work_link, self.plan["link"])
        self.call(
            "post", f"tasks/{conflict.pk}/complete", {"resolution": "skip"}, 400, conflict.version
        )
        other = self.offer(1)
        self.assertEqual(other["items"][0]["supply"], "40")
        conflict.refresh_from_db()
        self.assertIsNotNone(conflict.completed_at)
        self.assertNotIn(
            conflict.work_link, [x.get("link") for x in self.call("get", "studio")["queue"]]
        )
        self.assertEqual(self.extra(self.plan)["periods"][0]["ending"], "50")
        self.reply()
        self.reply("seller", code=400, evidence="Reply channel")
        self.reply("seller")
        self.act(self.plan, "approve", self.approval, 400)
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.act(self.plan, "approve", self.approval, 403)
        self.use(self.member(Role.MANAGER), self.workspace)
        self.act(self.plan, "approve", self.approval)
        self.assertEqual(len(self.view(self.plan)["content"]["prints"]), 2)
        self.act(self.plan, "release", dict(self.issue, price="200000000000"), 400)
        self.assertFalse(TradeOrder.objects.exists())
        self.act(self.plan, "release", self.issue)
        self.assertEqual(len(self.extra(self.plan)["orders"]), 2)
        self.assertSetEqual(
            {str(r.due) for r in TradeOrder.objects.all()}, {self.date(7), self.date(21)}
        )
        self.assertEqual(TradeOrder.objects.filter(state="review").count(), 2)
        self.act(self.plan, "release", self.issue, 400)
        self.assertFalse(self.suggestions())
        for po in TradeOrder.objects.all():
            self.confirm({"link": f"/work/orders/{po.pk}"})
        self.offer()
        self.assertEqual(self.extra(self.plan)["periods"][0]["incoming"], "40")
        self.assertEqual(Forecast.objects.get(seq=2).state, "released")
        self.assertEqual(TradeOrder.objects.count(), 2)

    def test_lead_time_limits_expired_readings_and_zero_sales(self):
        self.snapshot(day=self.date(-7))
        self.assertFalse(self.suggestions())
        self.snapshot(day=self.date(-2), code=400)
        self.snapshot()
        self.assertEqual(self.extra(self.plan)["basis"]["estimate"]["model"], "manual")
        bad = self.suggestions()[0]["values"]
        bad["items"][0]["supply"] = "51"
        self.act(self.plan, "propose", {**bad, "evidence": "Not packed"}, 400)
        bad["items"][0]["supply"] = "100"
        self.act(self.plan, "propose", {**bad, "evidence": "Above cap"}, 400)
        self.import_signals((150, 150, 150, 150))
        offer = self.offer()
        self.assertEqual(offer["items"][0]["supply"], "80")
        self.assertEqual(self.extra(self.plan)["periods"][0]["gap"], "45")
        self.act(self.plan, "close", {"evidence": "New contract"})
        self.plan = self.add("replenishment", {**self.params, "lead": 8})
        self.snapshot()
        self.import_signals()
        late = self.suggestions()[0]["values"]
        self.assertEqual(late["items"][0]["supply"], "0")
        late["items"][0]["supply"] = "10"
        self.act(self.plan, "propose", {**late, "evidence": "Impossible"}, 400)

    def test_previous_day_backlog_does_not_hide_a_new_counteroffer_from_search(self):
        self.snapshot()
        self.import_signals()
        self.offer()
        self.reply("seller", "counter", items=[dict(due=self.date(7), amount=40)])
        conflict = Task.objects.get(source="plan-conflict")
        Task.objects.bulk_create(
            [
                Task(
                    workspace=self.workspace,
                    number=f"T-PREV-{i:03d}",
                    title="Prior office day",
                    managed=True,
                    work_link=self.plan["link"],
                    priority="high",
                    owner=conflict.owner,
                    due_on=self.date(-1),
                )
                for i in range(16)
            ]
        )
        self.assertNotIn(
            conflict.pk,
            [s["id"] for s in self.call("get", "studio")["queue"] if s["type"] == "operation"],
        )
        hits = self.call("get", "studio/backlog", {"mine": "1", "q": self.plan["number"]})["queue"]
        self.assertEqual([s["id"] for s in hits], [conflict.pk])
