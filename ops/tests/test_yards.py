# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from ops.yard.models import YardGrant, YardPoint

from .yard import YardCase


class YardFacilities(YardCase):
    def test_site_links_location_schedule_services_and_limits(self):
        self.site("DUP", code=400)
        new = self.location(
            "AIR",
            kind="airport",
            always=False,
            hours=[dict(weekday="1", opens="07:00", closes="17:00")],
            classes=[dict(kind="van")],
            clearance=3,
            gross=5000,
        )
        self.site("Y2", new, 400, kind="warehouse")
        self.site("Y2", new, 400, services=[dict(service="load")] * 2)
        y = self.site("Y2", new, kind="air", operator=self.carrier["id"])
        self.assertIn("07:00", json.dumps(self.view(y)))
        self.facility("A", yard=y, code=400)
        self.facility("A", yard=y, code=400, gross=5000, height="3.01")
        self.facility("A", yard=y, code=400, gross=5000, classes=[dict(kind="rigid")])
        self.facility("A", yard=y, gross=5000, height="2.9")
        self.assertEqual(YardPoint.objects.get().classes, ["van"])
        self.act(new, "block", self.proof)
        self.facility("NEW", yard=y, code=400, gross=4000)
        self.act(self.y, "suspend", self.proof)
        self.facility("NEW", code=400)
        self.act(self.y, "resume", self.proof)
        self.facility("NEW")

    def test_stack_register_prevents_invalid_support_alias_or_power(self):
        self.stack(tier=2, code=400)
        self.stack(sizes=(), code=400)
        self.stack(plugged=True, code=400)
        self.stack(direction="out", code=400)
        self.stack(sizes=("20GP",))
        self.stack(tag="ALIAS", code=409)
        self.stack(tag="HIGH", tier=2, code=400)
        self.stack(tag="HIGH", tier=2, sizes=("20RF",), plugged=True)
        self.facility("F", kind="floor", code=400, tier=1)
        self.assertEqual(YardPoint.objects.count(), 2)

    def test_downtime_is_half_open_audited_and_withdrawn_by_lead(self):
        p = self.facility()
        self.block(p, 0, 0, 400)
        self.party(self.keeper)
        self.block(p, -60, 60)
        self.block(p, 50, 80, 400)
        self.block(p, 60, 80)
        self.reopen(p, 403)
        self.party()
        self.reopen(p)
        self.assertEqual(len(self.extra(p)["open_blocks"]), 1)
        self.block(p, 60, 80)
        self.assertEqual(YardPoint.objects.get().blocks.count(), 3)

    def test_clerk_sees_only_explicit_sites_and_loses_access_immediately(self):
        first = self.facility()
        other = self.site("S2", self.location("EAST"))
        hidden = self.facility("H2", yard=other)
        self.grant()
        self.grant(code=400)
        grant = YardGrant.objects.get()
        self.party(self.gate)
        for obj in (self.y, first):
            info = self.view(obj)
            self.assertFalse(info["commands"])
            self.assertNotIn(self.proof["evidence"], json.dumps(info))
        self.assertEqual(self.call("get", "work/yards")["count"], 1)
        self.assertEqual(self.call("get", "work/yard-points")["count"], 1)
        self.assertEqual([x["key"] for x in self.call("get", "work")], ["yard"])
        for x in (other, hidden):
            self.call("get", x["link"].lstrip("/"), status=404)
        for path in ("overview", "team", "customers", "work/road-places"):
            self.call("get", path, status=403)
        self.call("get", "work/stock-counts", status=404)
        self.act(self.y, "suspend", self.proof, 403)
        self.party()
        self.act(other, "revoke", dict(grant=grant.pk, **self.proof), 400)
        self.act(self.y, "revoke", dict(grant=grant.pk, **self.proof))
        self.party(self.gate)
        self.call("get", first["link"].lstrip("/"), status=404)
        self.assertEqual(self.call("get", "work/yards")["count"], 0)

    def test_role_change_expires_grants_and_another_workspace_cannot_assign(self):
        self.grant()
        self.party(ws=self.remote)
        p = self.location()
        y = self.site(place=p)
        self.grant(y, 400)
        self.party()
        for active in (False, True):
            self.call(
                "post", "team", dict(action="member", id=self.clerk.pk, role="gate", active=active)
            )
        self.party(self.gate)
        self.assertEqual(self.call("get", "work/yards")["count"], 0)
        self.party()
        self.grant()
        self.call(
            "post", "team", dict(action="member", id=self.clerk.pk, role="viewer", active=True)
        )
        self.assertFalse(YardGrant.objects.filter(ended=None).exists())
