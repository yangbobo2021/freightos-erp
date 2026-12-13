# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile

from ops.models import Role, Task
from ops.rail import delivery
from ops.rail.models import RailDelivery, RailOrder, RailVariance

from .rail import RailCase
from .test_roadproof import render


class RailReceiving(RailCase):
    def setUp(self):
        super().setUp()
        self.line()
        self.j, self.r, self.t, self.w, self.n = self.ready_train()
        self.train_out(self.t, self.r)
        self.train_event(self.t, "arrive", -77)
        self.lot_id = self.extra(self.r)["lots"][0]["id"]

    def observe(self, packages=11, damaged=1, weight=22000, code=200):
        return self.act(
            self.t,
            "variance",
            self.trace(
                -76,
                "REP",
                hop=self.hop(self.r).pk,
                place="Secure shelf",
                lines=[dict(mark="LOT", packages=packages, weight=weight, damaged=damaged)],
            ),
            code,
        )

    def apply(self, record, decision="settle"):
        return self.review(record, decision=decision, report="Claim A2", at=self.at(-74))

    def handoff(self, n, key="collect", code=200, packages=12, damaged=0, **kw):
        data = self.trace(n, key + str(n), place="Counter", authority="Release 34")
        if key == "notify":
            data.update(channel="mail")
        elif key != "settle":
            data.update(lines=[dict(lot=self.lot_id, packages=packages, damaged=damaged)])
        return self.act(self.r, key, data | kw, code)

    def accept_variance(self, n, kg):
        self.board_hop(self.t, self.r, -72, key="unload", packages=n, weight=kg)
        self.train_event(self.t, "detach", -71)
        self.train_event(self.t, "finish", -70)
        self.step_job(self.j, "arrived", day=-3)
        self.handoff(-61, "notify")

    def test_short_quantity_and_damaged_release_under_independent_settlement(self):
        self.observe(12, 0, 24000, 400)
        self.observe(8, 9, 16000, 400)
        v = self.observe()
        self.act(
            v, "review", dict(decision="settle", report="No", at=self.at(-75), **self.proof), 400
        )
        self.board_hop(self.t, self.r, -74, key="unload", code=400)
        self.apply(v)
        self.board_hop(self.t, self.r, -73, key="unload", code=400)
        self.accept_variance(11, 22000)
        self.assertEqual(self.extra(v)["state"], "applied")
        self.handoff(-22, packages=12, damaged=1, code=400)
        self.handoff(-22, packages=11, damaged=0, code=400)
        self.handoff(-22, packages=10)
        self.handoff(-20, packages=1, damaged=1)
        self.assertEqual(self.extra(self.r)["state"], "arrived")
        self.handoff(-19, "settle", 400)
        self.party(self.lead)
        self.handoff(-18, "settle")
        self.party()
        self.assertEqual(self.extra(self.r)["state"], "done")
        self.assertFalse(
            Task.objects.filter(source__startswith="rail-", completed_at=None).exists()
        )
        self.step_job(self.j, "delivered", 400, day=-2)
        self.step_job(self.j, "delivered", day=0)

    def test_surplus_quarantines_extra_pieces_outside_customer_release(self):
        v = self.observe(14, 0, 25000)
        self.apply(v)
        self.accept_variance(14, 25000)
        self.handoff(-20, packages=13, code=400)
        self.handoff(-20)
        self.party(self.lead)
        self.handoff(-19, "settle")
        self.assertEqual(self.extra(self.r)["state"], "done")
        row = delivery.balances(RailOrder.objects.get())[self.lot_id]
        self.assertEqual(row.observed.total, 14)
        self.assertEqual(row.collected.total, 12)

    def test_recount_refusal_restore_with_evidence_and_download(self):
        self.apply(self.observe(), "recount")
        self.accept_variance(12, 24000)
        self.handoff(-60, "refuse", packages=4)
        self.handoff(-55, "resolve", 400, packages=4, action="restore")
        self.handoff(-27, packages=9, code=400)
        self.handoff(-27, packages=8, signature=render(), code=400)
        self.handoff(-27, packages=8, signature=render(), authorised=True)
        self.party(self.lead)
        self.handoff(-26, "resolve", packages=4, action="restore")
        self.handoff(-25, packages=4, signature=render(), authorised=True, code=400)
        self.handoff(-24, packages=4)
        self.assertEqual(RailVariance.objects.get().state, "recount")
        data = RailDelivery.objects.exclude(signed_hash="").get()
        obj = dict(link=f"/work/rail-deliveries/{data.pk}")

        def archive():
            return self.client.get(
                "/api" + obj["link"] + "/download/proof/", dict(version=data.version)
            )

        with zipfile.ZipFile(io.BytesIO(archive().content)) as z:
            self.assertIn("signature.png", z.namelist())
            self.assertEqual(json.loads(z.read("receipt.json"))["lines"][0]["packages"], 8)
        self.assertEqual(self.extra(self.r)["state"], "done")
        self.party(self.member(Role.SERVICE))
        self.assertFalse(self.view(obj)["downloads"])
        self.assertEqual(archive().status_code, 404)
        self.party(ws=self.remote)
        self.assertEqual(archive().status_code, 404)

    def test_refusal_return_does_not_certify_delivery(self):
        self.accept_variance(12, 24000)
        self.handoff(-20, "refuse")
        self.party(self.lead)
        self.handoff(-19, "resolve", action="return")
        self.handoff(-18, "settle")
        self.step_job(self.j, "delivered", 400, day=0)

    def test_prior_refusal_actor_cannot_approve_a_later_pooled_resolution(self):
        self.accept_variance(12, 24000)
        self.handoff(-20, "refuse", packages=3)
        self.party(self.lead)
        self.handoff(-19, "refuse", packages=1)
        self.party()
        self.handoff(-18, "resolve", 400, packages=4, action="restore")
        self.assertEqual(delivery.balances(RailOrder.objects.get())[self.lot_id].held.total, 4)

    def test_complete_shortage_requires_settlement_without_claiming_a_delivery(self):
        self.apply(self.observe(0, 0, 0))
        self.accept_variance(0, 0)
        self.handoff(-20, packages=1, code=400)
        self.party(self.lead)
        self.handoff(-19, "settle")
        self.step_job(self.j, "delivered", 400, day=0)

    def test_prior_notification_and_release_milestones_required(self):
        self.board_hop(self.t, self.r, -72, key="unload")
        self.handoff(-71, code=400)
        self.handoff(-70, "notify")
        self.handoff(-65, code=400)
        self.step_job(self.j, "arrived", day=-2)
        self.handoff(-100, code=400)
        self.handoff(-18)
        self.step_job(self.j, "delivered", day=0)
        self.step_job(self.j, "closed", day=0)
