# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Shipment, Task
from ops.sea.models import SeaEvent, SeaUnit

from .test_credit_control import Control
from .test_oceanadvice import OceanAdviceCase


class DestinationReleaseTests(Control, OceanAdviceCase):
    def discharge(self):
        r = self.accept(service="fcl")
        job = dict(id=self.extra(r)["shipments"][0])
        self.advance(job, "booked", occurred_on=self.atday(-400))
        self.board(r)
        main = self.draft(r)
        house = self.draft(r, self.extra(r)["references"][0])
        for b in (main, house):
            self.proofed(b, flow="receive")
            self.issue(b, issued_at=self.when(-338))
        self.order(main, n=-10)
        self.advance(job, "departed", occurred_on=self.atday(-340))
        unit = self.where(SeaUnit.objects.get())
        self.move(unit, "land", -9)
        self.advance(job, "arrived", occurred_on=self.atday(-8))
        return job, unit, house

    def transfer(self, u, status=200, **kw):
        return self.move(
            u,
            "transfer",
            -3,
            status,
            **(
                dict(
                    approved=self.when(-6),
                    facility="Authorized site B",
                    authority="External T-903",
                    custodian="Receiver B",
                )
                | kw
            ),
        )

    def acknowledge(self, u, status=200, **kw):
        return self.act(
            u,
            "custody",
            dict(
                station="Authorized site B",
                custodian="Receiver B",
                signed_by="Kim",
                evidence="Signed by Kim",
                at=self.when(-1),
            )
            | kw,
            status,
        )

    def test_fcl_requires_destination_and_both_orders_live_at_collection(self):
        job, u, b = self.discharge()
        self.assertIn("目的地放行", str(self.move(u, "out", -3, 400)))
        self.advance(job, "cleared", occurred_on=self.atday(-7))
        self.assertIn("放货指令", str(self.move(u, "out", -3, 400)))
        self.order(b, n=-6, valid_until=self.when(-4))
        self.assertIn("过期", str(self.move(u, "out", -3, 400)))
        self.act(b, "recall", self.proof(-3))
        self.order(b, n=-2)
        self.move(u, "out", -3, 400)
        self.move(u, "out", -1)
        self.act(b, "recall", self.proof(0), 400)
        self.assertEqual(SeaEvent.objects.filter(stage="out").count(), 1)
        self.assertFalse(SeaEvent.objects.get(stage="out").detail["controlled"])

    def test_active_credit_hold_checked_at_exit_without_exposing_the_limit(self):
        job, u, b = self.discharge()
        self.order(b, n=-6)
        self.advance(job, "cleared", occurred_on=self.atday(-7))
        self.reviewer = self.member(Role.FINANCE)
        policy = self.live(self.owner_org, kind="hold", reason="Confidential 1701")
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        detail = str(self.view(u))
        self.assertIn("待内部复核", detail)
        self.assertIn("目的地放行日", detail)
        self.assertIn(b["link"], detail)
        self.assertNotIn("Confidential 1701", detail)
        self.assertNotIn("ceiling", detail)
        self.assertIn("财务复核", str(self.move(u, "out", -3, 400)))
        self.author()
        self.assertIn("财务复核", str(self.transfer(u, 400)))
        self.assertFalse(SeaEvent.objects.filter(stage="out").exists())
        self.decide(self.temporary(policy, job, gate="release"))
        self.move(u, "out", -3)
        self.assertEqual(SeaUnit.objects.get().state, "out")

    def test_authorized_transfer_requires_separate_arrival_and_customer_release(self):
        job, u, b = self.discharge()
        self.use(self.member(Role.OPS), self.workspace)
        self.transfer(u, 403)
        self.author()
        self.transfer(u, 400, authority="")
        self.transfer(u, 400, approved=self.when(-1))
        self.transfer(u)
        self.assertIn("External T-903", str(self.view(u)))
        self.assertEqual(Shipment.objects.get().stage, "arrived")
        pending = Task.objects.filter(source="transfer-receipt", completed_at=None)
        self.assertTrue(pending.exists())
        self.act(u, "receive", {}, 400)
        self.acknowledge(u, 400, station="Site C")
        self.acknowledge(u, 400, custodian="Receiver C")
        self.acknowledge(u, 400, at=self.when(-4))
        self.assertTrue(pending.exists())
        self.advance(job, "cleared", occurred_on=self.atday(-2))
        self.assertIn("转场接收", str(self.advance(job, "delivered", 400)))
        self.acknowledge(u)
        self.assertFalse(pending.exists())
        self.acknowledge(u, 400)
        self.assertIn("Signed by Kim", str(self.view(u)))
        self.assertEqual(Shipment.objects.get().stage, "cleared")
        self.assertIn("放货指令", str(self.advance(job, "delivered", 400)))
        self.order(b, n=-1)
        self.advance(job, "delivered")
        self.tally(u)
        self.move(u, "return", 0)
        self.advance(job, "closed")
        receipt = SeaEvent.objects.get(stage="custody")
        self.assertEqual(receipt.detail["transfer"], SeaEvent.objects.get(stage="out").pk)
