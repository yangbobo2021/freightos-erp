# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile

from ops.models import Leg, Task
from ops.river.models import RiverLoad, RiverMovement, RiverNoticeEvent, RiverSignoff

from .river import RiverCase
from .test_roadproof import render


class BargeMovement(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()
        self.run = self.booked([self.a, self.c])
        self.j = self.job(equipment="40GP", direction="import")
        self.r = self.order(self.j, service="box")
        self.lot(self.r, self.box(self.j))
        self.contract(self.r)
        self.allocate(self.r)
        self.collect, self.deliver = self.notices(self.r)

    def arrive(self):
        self.step_job(self.j, "booked")
        self.motion(self.run, 1, "arrive", -60)

    def start(self):
        self.arrive()
        self.admit(self.collect, -60)
        self.motion(self.run, 1, "load", -59.9, self.r)
        self.step_job(self.j, "departed")
        self.motion(self.run, 1, "depart", -59)
        self.motion(self.run, 2, "arrive", -57)

    def finish(self):
        self.start()
        self.admit(self.deliver, -57)
        self.motion(self.run, 2, "unload", -56.8, self.r)
        self.motion(self.run, 2, "depart", -56)

    def test_load_requires_actual_approval_seal_and_time(self):
        run, r = self.run, self.r
        self.motion(run, 2, "arrive", -57, code=400)
        self.motion(run, 1, "arrive", -60, code=400, visit="CALL-X")
        self.motion(run, 1, "arrive", -60, code=400, lead="OTHER")
        self.motion(run, 1, "arrive", -61, code=400)
        self.arrive()
        self.motion(run, 1, "load", -59.8, r, 400)
        self.admit(self.collect, -60)
        for wrong in [
            dict(seal="BAD"),
            dict(serial="WRONG"),
            dict(box="MSCU6639870"),
            dict(weight="1"),
            dict(packages=2),
        ]:
            self.motion(run, 1, "load", -59.8, r, 400, **wrong)
        self.motion(run, 1, "depart", -59, code=400)
        self.motion(run, 1, "load", -59.5, r)
        self.motion(run, 1, "depart", -59.6, code=400)
        self.motion(run, 1, "depart", -59, code=400)
        self.assertFalse(RiverMovement.objects.filter(kind="depart").exists())
        self.assertEqual(self.extra(self.collect)["state"], "used")
        self.step_job(self.j, "departed")
        self.motion(run, 1, "depart", -59)
        self.assertEqual(self.extra(self.r)["state"], "moving")

    def test_accepted_notice_stale_negative_or_revoked_cannot_be_used(self):
        self.arrive()
        self.admit(self.collect, -61.7)
        self.motion(self.run, 1, "load", -59.5, self.r, 400)
        self.status(self.collect, -59.8, "NEG", "blocked")
        self.motion(self.run, 1, "load", -59.6, self.r, 400)
        self.status(self.collect, -59.5, "CLEAR")
        self.nt(self.collect, "revoke", -59.4, "RV1", correlates="AUTH")
        self.motion(self.run, 1, "load", -59.3, self.r, 400)
        self.assertEqual(RiverLoad.objects.get().state, "reserved")
        self.assertFalse(RiverNoticeEvent.objects.filter(kind="use").exists())

    def test_import_delivery_requires_release_and_authorised_receipt(self):
        self.finish()
        self.assertEqual(self.extra(self.run)["state"], "done")
        self.assertEqual(self.extra(self.r)["state"], "arrived")
        self.assertEqual(self.extra(self.deliver)["state"], "used")
        self.assertEqual(RiverNoticeEvent.objects.filter(kind="use").count(), 2)
        self.step_job(self.j, "arrived", 400, day=-4)
        self.step_job(self.j, "arrived", day=-1)
        self.signed(self.r, code=400)
        self.step_job(self.j, "cleared", day=-1)
        self.step_job(self.j, "delivered", 400, day=0)
        self.signed(self.r, code=400, signature=render())
        self.signed(self.r, authorised=True, signature=render(), photo=render())
        self.assertFalse(Task.objects.filter(work_link=self.r["link"], completed_at=None).exists())
        self.assertEqual(self.extra(self.r)["state"], "done")
        status = self.view(self.r)
        reply = self.client.get(
            "/api" + self.r["link"] + "/download/receipts/", dict(version=status["version"])
        )
        self.assertEqual(reply.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(reply.content)) as z:
            number = RiverSignoff.objects.get().number
            self.assertIn(number + "/signature.png", z.namelist())
            self.assertEqual(
                json.loads(z.read(number + "/record.json"))["lots"][0]["box"], "CSQU3054383"
            )
            self.assertIn("SHA256SUMS", z.namelist())
        self.step_job(self.j, "delivered", day=0)

    def test_refuse_early_unload_status_or_final_departure(self):
        self.start()
        self.motion(self.run, 2, "depart", -56, code=400)
        self.motion(self.run, 2, "unload", -56.6, self.r, 400)
        self.admit(self.deliver, -57)
        self.motion(self.run, 2, "unload", -56.6, self.r)
        self.motion(self.run, 2, "unload", -56.4, self.r, 400)
        self.step_job(self.j, "arrived", day=-1)


class MultiCall(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()

    def test_actual_sequence_transfer_and_partial_delivery(self):
        first = self.dry_run([self.a, self.b])
        last = self.dry_run([self.b, self.c], h=-53, voyage="V2")
        j = self.job()
        r = self.order(j, transfers=1)
        for mark in ("A", "B"):
            self.lot(r, mark=mark, items=[dict(packages=6, weight=12000, volume=6)])
        self.contract(r)
        self.allocate(r)
        self.shipped(j)
        for i, (run, h) in enumerate(((first, -60), (last, -53))):
            if i == 0:
                self.motion(last, 1, "arrive", -53, code=400)
            self.motion(run, 1, "arrive", h)
            for mark in ("A", "B"):
                self.motion(run, 1, "load", h + 0.3, r, mark=mark)
            self.motion(run, 1, "depart", h + 0.5)
            self.motion(run, 2, "arrive", h + 2.8)
            for mark in ("A", "B"):
                self.motion(run, 2, "unload", h + 3, r, mark=mark)
            self.motion(run, 2, "depart", h + 3.25)
        self.step_job(j, "arrived", day=-1)
        a = self.extra(r)["lots"][0]
        line = dict(lot=a["id"], packages=6, weight=12000)
        image = dict(signature=render(), authorised=True)
        self.signed(r, -18, "HAND", lines=[line], **image)
        self.assertEqual("arrived", self.extra(r)["state"])
        self.signed(r, -15, "REPEAT", 400, lines=[line])
        self.signed(r, -10, "COPIED", 400, **image)
        self.signed(r, -9, "REST")
        self.step_job(j, "delivered", day=0)

    def test_multimodal_segment_waits_for_previous_and_all_shares(self):
        first = self.dry_run([self.a, self.c])
        last = self.dry_run([self.a, self.c], h=-48, voyage="V2")
        j = self.job(mode="multimodal", origin="NLAMS")
        prev = self.leg(j, 1, "road", "NLAMS", "NLRTM", -95, -88)
        leg = self.leg(j, 2, "river", "NLRTM", "DEDUI", -60, -40)
        orders = []
        for k, run in enumerate([first, last]):
            r = self.order(j, "SHARE" + str(k), sequence=2)
            self.lot(r, items=[dict(packages=6, weight=12000, volume=6)])
            self.contract(r)
            self.allocate(r, run=run["id"])
            orders.append(r)
        self.shipped(j)
        for run, r, h in zip([first, last], orders, [-60, -48], strict=True):
            self.motion(run, 1, "arrive", h)
            if run == first:
                self.motion(run, 1, "load", h + 0.1, r, 400)
                for kind, at in (("depart", -94), ("arrive", -88)):
                    path = f"legs/{prev['id']}"
                    self.call(
                        "post",
                        path + "/event",
                        dict(kind=kind, when=self.at(at), **self.proof),
                        200,
                        self.call("get", path)["version"],
                    )
            self.motion(run, 1, "load", h + 0.2, r)
            self.motion(run, 1, "depart", h + 0.5)
            self.motion(run, 2, "arrive", h + 2.8)
            self.motion(run, 2, "unload", h + 3, r)
            self.motion(run, 2, "depart", h + 3.2)
            if run == first:
                self.assertIsNone(Leg.objects.get(pk=leg["id"]).arrived_at)
                self.step_job(j, "arrived", 400, day=-1)
        current = Leg.objects.get(pk=leg["id"])
        self.assertEqual(current.departed_at.isoformat(), self.at(-59.5))
        self.assertEqual(current.arrived_at.isoformat(), self.at(-45))
        self.step_job(j, "arrived", day=-1)
