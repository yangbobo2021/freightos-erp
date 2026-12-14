# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from ops.air.models import ULD, AirBooking, GroundReceipt, Hop, House, Packing

from .test_airadvice import AdviceCase
from .test_credit_control import Control


class StationCase(AdviceCase):
    def inbound(self, pair=False, sectors=None):
        manifest = self.manifest()
        if pair:
            manifest += "\n" + self.manifest("PA-771").splitlines()[1]
        file = self.accept(
            self.receipt(
                manifest=manifest,
                pieces=24 if pair else 12,
                weight="240" if pair else "120",
                volume="2.4" if pair else "1.2",
                sectors=sectors or [self.sector(depart=-16, arrive=-4)],
            )
        )
        self.file = file
        self.order = dict(link=f"/work/air-bookings/{AirBooking.objects.get().pk}")
        self.houses = self.extra(file)["houses"]
        self.jobs = [{"id": h["shipment"]} for h in self.houses]

    def review(self):
        for h in self.houses:
            self.act(
                self.file, "review", dict(house=h["id"], evidence="Checked against signed HAWB")
            )

    def handle(self, step, at=None, code=200, **data):
        if at is not None:
            data["at"] = self.t(at)
        if step == "station":
            data.setdefault("agent", "Elm Terminal")
        return self.act(self.order, step, {"evidence": "Proof " + step, **data}, code)


class StationTests(Control, StationCase):
    def test_handler_receipt_differences_require_review_and_block_mixed_packing(self):
        self.inbound(pair=True)
        self.assertIn("航空档案", str(self.handle("station", -17, 400)))
        self.review()
        self.use(self.member("sales"), self.workspace)
        self.handle("station", -17, 403)
        self.use(self.owner, self.workspace)
        rows = [
            dict(load=str(r["id"]), pieces=12, weight="120", volume="1.2")
            for r in self.extra(self.order)["loads"]
        ]
        a, b = rows
        for group in [
            [a],
            [a, a],
            [a, dict(b, pieces=11)],
            [dict(a, weight="121"), b],
            [a, dict(b, volume="1.199")],
        ]:
            self.handle("station", -17, 400, tallies=group)
        self.handle("station", 1, 400)
        self.handle("station", -17, 400, agent="")
        self.handle("station", -17, 400, evidence="")
        self.assertFalse(GroundReceipt.objects.exists())
        self.act(self.order, "pack", {"receipt": "Local tally"})
        self.handle("station", -17, 400)
        self.handle("unpack")
        self.handle("station", -17)
        proof = GroundReceipt.objects.select_related("hop").get()
        self.assertEqual((proof.agent, proof.reference), ("Elm Terminal", "Proof station"))
        self.assertEqual(proof.accepted, self.base - timedelta(hours=17))
        self.assertEqual(proof.hop.accepted, proof.accepted)
        self.assertIsNone(proof.withdrawn)
        self.assertCountEqual(
            [
                (
                    int(row["load"]),
                    row["house"],
                    row["pieces"],
                    Decimal(row["weight"]),
                    Decimal(row["volume"]),
                )
                for row in proof.tallies
            ],
            [
                (int(x["load"]), label, 12, Decimal(120), Decimal("1.2"))
                for x, label in [(a, "PA-770"), (b, "PA-771")]
            ],
        )
        self.assertIn("Elm Terminal", str(self.view(self.order)))
        self.handle("station", -17, 400)
        self.act(self.order, "pack", {"receipt": "Local tally"}, 400)
        self.handle("unpack", code=400)
        self.handle("cancel", code=400)
        self.assertFalse(Packing.objects.filter(active=True).exists())
        self.assertFalse(ULD.objects.exists())

    def test_withdraw_and_reaccept_before_uplift_and_recheck_each_leg(self):
        self.inbound(
            sectors=[
                self.sector("PN11", "PVG", "DXB", -21, -14),
                self.sector("PN21", "DXB", "FRA", -10, -3),
            ]
        )
        self.review()
        self.handle("station", -22)
        path = f"shipments/{self.jobs[0]['id']}/air-trace"
        before = self.call("get", path)
        self.assertIn("Elm Terminal", str(before))
        self.assertIsNone(before["totals"]["received"])
        self.handle("withdraw", evidence="Correction 19")
        withdrawn = self.call("get", path)
        self.assertIsNone(withdrawn["batches"][0]["sectors"][0]["station"])
        self.assertNotIn("Elm Terminal", str(withdrawn))
        self.assertEqual(GroundReceipt.objects.get().reversal, "Correction 19")
        self.assertIsNone(Hop.objects.get(sequence=1).accepted)
        self.handle("depart", -21, 400)
        self.handle("station", -23, agent="Pine ground", evidence="Receipt 2")
        self.handle("depart", -24, 400)
        receipt = GroundReceipt.objects.get(withdrawn=None)
        GroundReceipt.objects.filter(pk=receipt.pk).update(
            tallies=[dict(receipt.tallies[0], pieces=1)]
        )
        self.handle("depart", -21, 400)
        GroundReceipt.objects.filter(pk=receipt.pk).update(tallies=receipt.tallies)
        self.handle("depart", -21)
        self.handle("withdraw", code=400)
        self.handle("arrive", -14)
        self.handle("handover")
        transit = self.call("get", path)
        first, last = transit["batches"][0]["sectors"]
        self.assertEqual([first["code"], last["code"]], ["PN11", "PN21"])
        self.assertEqual(first["station"]["agent"], "Pine ground")
        self.assertEqual(first["station"]["reference"], "Receipt 2")
        self.assertEqual(first["tally"]["pieces"], 12)
        self.assertFalse(first["final"])
        self.assertTrue(last["final"])
        self.assertIsNone(last["tally"])
        self.assertIsNone(transit["totals"]["recorded"])
        self.assertEqual(transit["totals"]["untallied"], 12)
        self.handle("station", -16, 400)
        self.handle("station", -11, agent="DXB partner")
        self.handle("depart", -10)
        self.handle("arrive", -3)
        self.handle("handover")
        self.assertEqual(self.extra(self.order)["state"], "arrived")
        self.assertEqual(GroundReceipt.objects.filter(withdrawn=None).count(), 2)
        self.assertIn("Correction 19", str(self.view(self.order)))
        actual = self.call("get", path)
        self.assertNotIn("Correction 19", str(actual))
        self.assertNotIn("Elm Terminal", str(actual))
        legs = actual["batches"][0]["sectors"]
        self.assertEqual([s["station"]["agent"] for s in legs], ["Pine ground", "DXB partner"])
        self.assertEqual([s["tally"]["pieces"] for s in legs], [12, 12])
        self.assertEqual(actual["totals"]["recorded"], 12)
        self.assertEqual(actual["totals"]["untallied"], 0)
        self.assertFalse(Packing.objects.exists())

    def test_release_honours_each_current_credit_exception_after_arrival(self):
        self.inbound(pair=True)
        self.review()
        self.reviewer = self.member("finance")
        for job in self.jobs:
            self.advance("booked", job, at=-19)
        self.handle("station", -17)
        self.handle("depart", -16)
        self.handle("arrive", -4)
        self.handle("handover")
        self.act(self.file, "reconcile", dict(received=self.t(-3), evidence="Breakdown"))
        for job in self.jobs:
            self.advance("departed", job, at=-16)
            self.advance("arrived", job, at=-4)
            self.advance("cleared", job, at=-2)
        policy = self.live(kind="hold")

        def release(idx, status=200):
            return self.act(
                self.file,
                "release",
                dict(
                    house=self.houses[idx]["id"], release_to="Luce", at=self.t(-1), evidence="Proof"
                ),
                status,
            )

        self.assertIn("财务复核", str(release(0, 400)))
        self.assertFalse(House.objects.filter(released_at__isnull=False).exists())
        self.decide(self.temporary(policy, self.jobs[0], "release"))
        release(0)
        release(1, 400)
        self.decide(self.temporary(policy, self.jobs[1], "release"))
        release(1)
        self.assertEqual(House.objects.filter(released_at__isnull=False).count(), 2)
