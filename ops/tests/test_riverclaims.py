# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile

from ops.models import Task
from ops.river.models import RiverLot, RiverMovement, RiverReceiptLot, RiverSignoff, RiverVariance

from .river import RiverCase


class QuayShortage(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()
        self.first = self.dry_run([self.a, self.b])
        self.next = self.dry_run([self.b, self.c], h=-53, voyage="NEXT")
        self.j, self.r = self.dry_order(transfers=1)
        self.allocate(self.r)
        self.shipped(self.j)
        self.motion(self.first, 1, "arrive", -60)
        self.motion(self.first, 1, "load", -59.8, self.r)
        self.motion(self.first, 1, "depart", -59.5)
        self.motion(self.first, 2, "arrive", -57.2)
        self.actual = dict(packages=11, weight=22000)
        self.custody = "Port shed C / witness 47"
        self.accepted = dict(at=self.at(-57), claim="CLM1", authority="Insurer, owner, and carrier")

    def observe(self, code=200, **kw):
        return self.motion(
            self.first, 2, "variance", -57.1, self.r, code, custody=self.custody, **kw
        )

    def test_mismatch_controls_and_independent_review(self):
        for d in (
            dict(),
            dict(packages=13),
            dict(weight=25000),
            dict(packages=0),
            dict(packages=0, weight=0),
            dict(seal="NEW"),
            dict(serial="FAKE", damage="wet"),
            dict(box="XXX", damage="wet"),
        ):
            self.observe(400, **d)
        issue = self.observe(**self.actual)
        self.observe(400, damage="water", reference="CHECK-2")
        self.assertEqual(Task.objects.filter(work_link=issue["link"], completed_at=None).count(), 1)
        self.motion(self.first, 2, "unload", -57, self.r, 400)
        self.act(issue, "review", dict(self.accept, **self.accepted), 400)
        self.review(issue, 400, at=self.at(-57))
        self.review(issue, 400, **dict(self.accepted, at=self.at(-57.3)))
        self.review(issue, **self.accepted)
        self.motion(self.first, 2, "unload", -57.06, self.r, 400, **self.actual)
        self.motion(self.first, 2, "unload", -56.9, self.r, 400)
        self.motion(self.first, 2, "unload", -56.9, self.r, **self.actual)
        self.assertEqual(self.extra(issue)["state"], "applied")
        self.assertEqual(RiverVariance.objects.get().movement.facts["packages"], 11)

    def test_transfer_carries_actual_signed_quantities_and_settlement(self):
        issue = self.observe(**self.actual)
        self.review(issue, **self.accepted)
        self.motion(self.first, 2, "unload", -56.9, self.r, **self.actual)
        self.motion(self.first, 2, "depart", -56.8)
        self.motion(self.next, 1, "arrive", -53)
        self.motion(self.next, 1, "load", -52.8, self.r, 400)
        self.motion(self.next, 1, "load", -52.8, self.r, **self.actual)
        self.motion(self.next, 1, "depart", -52.5)
        self.motion(self.next, 2, "arrive", -50.2)
        self.motion(self.next, 2, "unload", -50, self.r, 400)
        self.motion(self.next, 2, "unload", -50, self.r, **self.actual)
        self.motion(self.next, 2, "depart", -49.8)
        self.step_job(self.j, "arrived", day=-1)
        self.signed(self.r, code=400)
        lot = RiverLot.objects.get()
        self.signed(self.r, lines=[dict(lot=lot.pk, **self.actual)])
        self.step_job(self.j, "delivered", day=0)
        self.assertEqual(lot.packages, 12)
        self.assertEqual(RiverReceiptLot.objects.get().packages, 11)
        self.assertEqual(
            list(
                RiverMovement.objects.filter(kind="load")
                .order_by("at")
                .values_list("facts__packages", flat=True)
            ),
            [12, 11],
        )
        reply = self.client.get(
            "/api" + self.r["link"] + "/download/receipts/",
            dict(version=self.view(self.r)["version"]),
        )
        with zipfile.ZipFile(io.BytesIO(reply.content)) as z:
            doc = json.loads(z.read(RiverSignoff.objects.get().number + "/record.json"))
            discrepancy = doc["lots"][0]["discrepancies"][0]
            self.assertEqual(discrepancy["before"]["packages"], 12)
            self.assertEqual(discrepancy["after"]["packages"], 11)
        self.step_job(self.j, "closed", 400, day=0)
        self.act(issue, "settle", self.receipt(-57, "COMP", outcome="settled"), 400)
        self.act(issue, "settle", self.receipt(-1, "COMP", outcome="settled"))
        self.assertEqual(self.extra(issue)["state"], "resolved")
        self.assertFalse(Task.objects.filter(work_link=issue["link"], completed_at=None).exists())
        self.step_job(self.j, "closed", day=0)

    def test_rejected_damage_releases_clean_discharge_only_after_review(self):
        issue = self.observe(damage="Wet carton outside")
        self.review(issue, decision="decline", at=self.at(-57))
        self.assertEqual(self.extra(issue)["state"], "rejected")
        self.motion(self.first, 2, "unload", -57.05, self.r, 400)
        self.motion(self.first, 2, "unload", -56.9, self.r)

    def test_follow_on_variance_uses_last_measured_values(self):
        issue = self.observe(**self.actual)
        self.review(issue, **self.accepted)
        self.motion(self.first, 2, "unload", -56.9, self.r, **self.actual)
        self.motion(self.first, 2, "depart", -56.8)
        self.motion(self.next, 1, "arrive", -53)
        self.motion(self.next, 1, "load", -52.8, self.r, **self.actual)
        self.motion(self.next, 1, "depart", -52.5)
        self.motion(self.next, 2, "arrive", -50.2)
        self.motion(
            self.next,
            2,
            "variance",
            -50,
            self.r,
            400,
            custody=self.custody,
            packages=12,
            weight=21000,
        )
        second = self.motion(
            self.next, 2, "variance", -50, self.r, custody=self.custody, packages=0, weight=0
        )
        self.assertEqual(self.extra(second)["expected"]["packages"], 11)
        self.review(second, claim="CLM2", authority="Fully lost, file claim", at=self.at(-49.95))
        self.motion(self.next, 2, "unload", -49.9, self.r, packages=0, weight=0)
        self.step_job(self.j, "arrived", day=-1)
        self.signed(
            self.r,
            lines=[dict(lot=RiverLot.objects.get().pk, packages=0, weight=0)],
            authority="Loss acknowledgement",
        )


class SealCheck(RiverCase):
    def test_replacement_seal_respects_notice_and_original_box(self):
        self.canal()
        run = self.booked([self.a, self.c])
        j = self.job(equipment="40GP", direction="import")
        r = self.order(j, service="box")
        self.lot(r, self.box(j))
        self.contract(r)
        self.allocate(r)
        collect, deliver = self.notices(r)
        self.step_job(j, "booked")
        self.motion(run, 1, "arrive", -60)
        self.admit(collect, -60)
        self.motion(run, 1, "load", -59.9, r)
        self.step_job(j, "departed")
        self.motion(run, 1, "depart", -59)
        self.motion(run, 2, "arrive", -57)
        self.motion(run, 2, "variance", -56.9, r, 400, seal="", custody="Importer")
        self.motion(run, 2, "variance", -56.9, r, 400, seal="X", custody="Importer", weight=900)
        issue = self.motion(run, 2, "variance", -56.9, r, seal="X", custody="Importer")
        self.review(
            issue, claim="CASE", at=self.at(-56.8), authority="Official inspection and replacement"
        )
        self.motion(run, 2, "unload", -56.6, r, 400, seal="X")
        self.admit(deliver, -57)
        self.motion(run, 2, "unload", -56.6, r, 400)
        self.motion(run, 2, "unload", -56.6, r, seal="X")
        self.assertEqual(self.extra(deliver)["state"], "used")
        self.step_job(j, "arrived", day=-1)
        self.step_job(j, "cleared", day=-1)
        lot = RiverLot.objects.select_related("box").get()
        self.assertEqual(lot.box.seal, "SEA-95")
        self.signed(r, code=400)
        self.signed(r, lines=[dict(lot=lot.pk, weight=str(lot.gross), packages=12, seal="X")])
        self.assertEqual(RiverReceiptLot.objects.get().seal, "X")
