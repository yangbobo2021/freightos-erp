# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role, Task

from .river import RiverCase


class RiverFleet(RiverCase):
    def test_site_network_scope_approval_and_unique_ris(self):
        self.add("river-terminals", self.site(services=[dict(service="rail")]), 400)
        self.add("river-terminals", self.site(zone="Local"), 400)
        self.add("river-terminals", self.site(categories=[]), 400)
        item = self.add("river-terminals", self.site(ris="TERM-1"))
        self.act(item, "review", self.accept, 400)
        self.add("river-terminals", self.site(), 409)
        self.add("river-terminals", self.site("XX", ris="TERM-1"), 409)
        self.review(item)
        self.assertIn("transfer", self.extra(item)["services"])
        self.assertEqual(
            1, self.call("get", "work/river-terminals", {"customer": self.operator["id"]})["count"]
        )
        self.act(item, "retire", self.proof)
        self.review(self.add("river-terminals", self.site(ris="TERM-1")))

    def test_identifier_scope_contract_deadline_and_format(self):
        for ident in ("1234567", "1234567a", "00000000", "１２３４５６７８"):
            self.add("river-fleet", self.boat(ident), 400)
        boat = self.craft()
        self.assertEqual("02345678", self.extra(boat)["serial"])
        self.add("river-fleet", self.boat(authority="Other"), 409)
        self.craft("XX23", scheme="local")
        self.craft("XX23", scheme="local", authority="Port")
        self.add("river-fleet", self.boat("xx23", scheme="local", authority="port"), 409)
        self.assertEqual(Task.objects.get(work_link=boat["link"]).due_on.isoformat(), self.date(52))
        self.act(boat, "retire", self.proof)
        self.assertTrue(Task.objects.get(work_link=boat["link"]).completed_at)

    def test_unavailable_or_inconsistent_vessel_cannot_gain_capacity(self):
        for d in [
            self.boat(kind="tow", payload=1),
            self.boat(services=[]),
            self.boat(teu=0),
            self.boat(plugs=82),
            self.boat(teu="80.1"),
            self.boat(inspection=self.date(-61)),
        ]:
            self.add("river-fleet", d, 400)
        pending = self.add("river-fleet", self.boat(inspection=self.date(-1)))
        self.review(pending, 400)
        self.review(pending, decision="decline")
        self.assertEqual("rejected", self.extra(pending)["state"])
        self.craft()

    def test_per_vessel_limits_and_combination_term(self):
        tug = self.craft("02000011", "tow")
        lighter = self.craft(kind="lighter")
        solo = self.craft("02000013")
        for bad in [
            self.formation(lighter),
            self.formation(tug),
            self.formation(tug, solo),
            self.formation(tug, lighter, lighter),
            self.formation(solo, lighter),
            self.formation(tug, lighter, teu=81),
            self.formation(solo, plugs=9),
            self.formation(solo, end=self.date(60)),
            self.formation(tug, lighter, payload=900001),
        ]:
            self.add("river-sets", bad, 400)
        unit = self.review(self.add("river-sets", self.formation(solo)))
        self.assertEqual([solo["id"]], self.extra(unit)["vessels"])
        self.assertEqual(1, self.call("get", "work/river-sets", {"craft": solo["id"]})["count"])

    def test_hold_recheck_and_retire_in_dependency_order(self):
        self.route()
        self.act(self.motor, "retire", self.proof, 400)
        pending = self.add("river-sets", self.formation(self.motor, self.barge, reference="SUB"))
        self.party(self.member(Role.OPS))
        self.act(self.barge, "hold", self.proof)
        self.act(self.barge, "resume", self.proof, 403)
        self.assertTrue(self.extra(self.set)["held"])
        self.review(pending, 400)
        self.add("river-sets", self.formation(self.motor, self.barge, reference="SUB2"), 400)
        self.act(self.barge, "resume", self.proof)
        self.review(pending)
        self.act(self.set, "retire", self.proof)
        self.act(self.motor, "retire", self.proof, 400)
        self.act(pending, "retire", self.proof)
        self.act(self.motor, "retire", self.proof)
        self.assertEqual("withdrawn", self.extra(self.motor)["state"])
        self.assertEqual(3, self.call("get", "work/river-fleet")["count"])

    def test_role_and_workspace_boundary(self):
        boat = self.craft()
        self.party(self.member(Role.AUDITOR))
        self.assertEqual([], self.view(boat)["commands"])
        self.add("river-fleet", self.boat(), 403)
        self.party(ws=self.remote)
        self.call("get", boat["link"].lstrip("/"), status=404)
        self.add("river-sets", self.formation(boat), 400)
        self.assertEqual(0, self.call("get", "work/river-fleet")["count"])
