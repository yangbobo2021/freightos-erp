# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.models import Role
from ops.river.models import RiverCall, RiverHop, RiverLoad, RiverVoyage

from .river import RiverCase


class RiverLoads(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()

    def test_turnover_is_reserved_at_both_ends_and_released_once(self):
        run = self.dry_run(loose=24000)
        a, r = self.dry_order()
        _, other = self.dry_order("J2")
        stale = dict(self.choices(other)["options"][0]["values"], **self.proof)
        self.allocate(r)
        self.assertEqual(1, RiverLoad.objects.filter(active=True).count())
        self.assertEqual("planned", self.extra(r)["state"])
        self.assertEqual("booked", self.extra(run)["state"])
        self.act(other, "assign", stale, 400)
        self.act(run, "recall", self.receipt(-50), 400)
        no = self.choices(other)
        self.assertFalse(no["options"])
        self.assertIn("装卸余量", str(no["notes"]))
        self.act(r, "unplan", self.proof)
        self.assertEqual("void", self.extra(r)["plans"][0]["state"])
        self.act(other, "assign", stale, 400)
        self.allocate(other)
        self.assertEqual(RiverLoad.objects.filter(active=False).count(), 1)
        self.assertTrue(self.call("get", "work/river-voyages")["rows"])

    def test_transfer_requires_same_terminal_and_local_connection_time(self):
        first = self.dry_run([self.a, self.b])
        _, r = self.dry_order(transfers=1)
        self.dry_run([self.b, self.c], -56, "SHORT")
        self.assertFalse(self.choices(r)["options"])
        target = self.dry_run([self.b, self.c], -48, "CONNECTED")
        self.allocate(r, run=first["id"], via=self.b["id"])
        self.assertEqual(
            list(RiverHop.objects.order_by("seq").values_list("run_id", flat=True)),
            [first["id"], target["id"]],
        )
        self.assertEqual(RiverLoad.objects.count(), 2)
        _, other = self.dry_order("J2")
        self.assertFalse(self.choices(other)["options"])

    def test_recheck_held_resource_before_dispatch(self):
        self.dry_run()
        j, r = self.dry_order()
        self.allocate(r)
        for name in ["booked", "loaded", "cleared"]:
            self.step_job(j, name)
        self.act(self.wa, "pause", self.proof)
        self.step_job(j, "departed", 400)
        self.act(self.wa, "resume", self.proof)
        self.step_job(j, "departed")
        self.act(r, "unplan", self.proof, 400)
        self.step_job(j, "arrived", 400)

    def test_history_buffer_with_and_without_five_preexisting_observations(self):
        # Historical terminal observations outlive dispatch files, with the fifth arriving late.
        for i, delay in enumerate([1, 2, 3, 31, 80]):
            at = self.now - timedelta(days=18, hours=i * 3)
            run = RiverVoyage.objects.create(
                workspace=self.workspace,
                formation_id=self.set["id"],
                author=self.workspace.membership_set.first(),
                number=f"PAST{i}",
                voyage=f"HIST{i}",
                state="done",
                start=at - timedelta(hours=1),
                end=at,
                latest=at,
                plan={},
            )
            x = RiverCall.objects.create(
                workspace=self.workspace,
                run=run,
                window_id=self.wc["id"],
                terminal_id=self.c["id"],
                revision=1,
                seq=1,
                start=run.start,
                end=at,
                sail=0,
                idle=0,
                moves=1,
                loose=0,
                state="departed",
                held=False,
                departed=at + timedelta(minutes=delay),
            )
        x.departed = self.now
        x.save()
        run = self.dry_run()
        end = RiverVoyage.objects.get(pk=run["id"]).end
        _, r = self.dry_order(deadline=(end + timedelta(minutes=20)).isoformat())
        self.assertTrue(self.choices(r, policy="reliable")["options"])
        x.departed = at + timedelta(minutes=80)
        x.save()
        self.assertFalse(self.choices(r, policy="reliable")["options"])
        self.assertTrue(self.choices(r, policy="fast")["options"])
        _, s = self.dry_order("J2")
        self.allocate(s, policy="reliable")
        hop = RiverHop.objects.get()
        self.assertEqual((hop.delay, hop.samples), (31, 5))

    def test_crew_confirmation_and_foreign_operators(self):
        run = self.booked()
        r = self.reposition()
        self.unit(r)
        self.contract(r)
        self.party(self.member(Role.OPS))
        self.act(r, "routes", {}, 403)
        self.party()
        self.act(self.barge, "hold", self.proof)
        self.assertFalse(self.choices(r)["options"])
        self.act(self.barge, "resume", self.proof)
        self.allocate(r, run=run["id"])
        self.assertEqual(RiverLoad.objects.get().vessel_id, self.barge["id"])
        s = self.reposition("E2", operator=self.shipper["id"])
        self.unit(s, "MSCU6639870")
        self.contract(s)
        self.assertFalse(self.choices(s)["options"])


class SectionCapacity(RiverCase):
    def setUp(self):
        super().setUp()
        self.route()
        for site in [self.a, self.b, self.c]:
            self.window(site, kg_hour=10000000)

    def heavy(self, tag, weight, **kw):
        opts = dict(origin=kw.pop("place", "NLRTM"), destination=kw.pop("end", "DEDUI"))
        j = self.job(tag, weight=weight, **opts)
        r = self.order(j, tag, **kw)
        self.lot(r, items=[dict(packages=12, weight=weight, volume=12)])
        return self.contract(r)

    def test_contract_and_vessel_limits_are_distinct(self):
        self.dry_run(loose=2000000)
        r = self.heavy("UNSPLIT", 900001)
        self.assertIn("逐船", str(self.choices(r)["notes"]))
        a = self.heavy("EARLY", 800000)
        b = self.heavy("REST", 500001)
        self.allocate(a)
        self.assertIn("合同余量", str(self.choices(b)["notes"]))
        self.assertFalse(self.choices(b)["options"])

    def test_discharge_releases_next_section_and_reuses_same_vessel(self):
        self.dry_run(loose=1700000)
        a = self.heavy("ONE", 850000, end="BEANR", destination=self.b["id"])
        b = self.heavy("TWO", 850000, place="BEANR", origin=self.b["id"])
        self.allocate(a)
        self.allocate(b)
        self.assertEqual(len(set(RiverLoad.objects.values_list("vessel_id", flat=True))), 1)
        c = self.heavy("THREE", 10000)
        self.assertTrue(self.choices(c)["options"])

    def test_power_and_teu_are_both_binding(self):
        limited = self.review(
            self.add(
                "river-sets",
                self.formation(self.motor, self.barge, reference="SMALL", plugs=0, teu=2),
            )
        )
        self.booked(formation=limited["id"])
        j = self.job(equipment="40RF")
        r = self.order(j, service="box")
        self.lot(r, self.box(j), powered=True)
        self.contract(r)
        self.assertFalse(self.choices(r)["options"])
        x = self.reposition()
        self.unit(x, "MSCU6639870", equipment="45HQ")
        self.contract(x)
        self.assertFalse(self.choices(x)["options"])
