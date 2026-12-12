# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from ops.models import Role, Task
from ops.road.availability import compatible
from ops.road.models import RoadAsset

from .road import RoadCase, asset_data, driver_data, fleet_data, scope, when


class FleetTests(RoadCase):
    def test_owned_and_contract_carriers_validate_distinct_resources(self):
        self.add("fleets", fleet_data("EXT", kind="contract"), 400)
        self.add("fleets", fleet_data("EXT", partner=self.customer["id"]), 400)
        other = self.add("fleets", fleet_data("EXT", kind="contract", partner=self.customer["id"]))
        self.add("drivers", driver_data(other, "D2", identity="file-l1"), 409)
        self.add("road-assets", asset_data(other, "T2", registration="West Tr1"), 409)
        self.add("road-assets", asset_data(other, "T2", volume=42), 400)
        self.add("road-assets", asset_data(other, "T2", configuration="reefer", low=5, high=3), 400)
        self.add("road-assets", asset_data(other, "T2", kind="tractor", coupling=""), 400)
        self.add("road-assets", asset_data(other, "T2", kind="chassis", sizes=[]), 400)
        self.add("road-assets", asset_data(other, "T2", kind="tractor"))
        self.add("road-assets", asset_data(other, "H2", kind="chassis"))
        self.add("road-assets", asset_data(other, "T3", kind="trailer", coupling="X"))
        powered = RoadAsset.objects.get(code="T2")
        self.assertTrue(compatible(powered, RoadAsset.objects.get(code="H2")))
        self.assertFalse(compatible(powered, RoadAsset.objects.get(code="T3")))
        self.assertFalse(compatible(powered, None))
        self.party(workspace=self.remote)
        self.add("drivers", driver_data(other, "D3"), 400)
        self.party(self.member(Role.SALES))
        self.call("get", "work/drivers", status=403)
        self.call("get", "work/fleet-rights", status=403)

    def test_region_driver_category_approval_withdrawal_and_inactive_partner(self):
        self.assertEqual(len(self.gaps(self.driver)), 3)
        self.ready(**scope(("GB", "FR")))
        self.assertEqual(self.gaps(self.driver), [])
        self.assertEqual(self.gaps(self.asset), [])
        self.assertEqual(len(self.gaps(self.driver, power="tractor")), 1)
        self.assertEqual(len(self.gaps(self.asset, **scope(cats=("cold",)))), 3)
        self.assertEqual(len(self.gaps(self.asset, **scope(("FR", "DE")))), 3)
        self.act(self.licence, "revoke", self.proof)
        self.assertEqual(len(self.gaps(self.driver)), 1)
        self.assertFalse(
            Task.objects.filter(work_link=self.licence["link"], completed_at=None).exists()
        )
        self.act(self.fleet, "suspend", self.proof)
        self.assertTrue(self.gaps(self.asset))
        self.act(self.fleet, "resume", self.proof)
        p = self.file(self.driver, reference="New licence")
        self.act(p, "review", self.agree, 400)
        self.party(self.desk)
        self.act(p, "review", self.agree, 403)
        self.party()
        self.review(p)
        self.assertEqual(self.gaps(self.driver), [])
        sub = self.add(
            "fleets",
            fleet_data("SUB", kind="contract", partner=self.customer["id"], insurance=False),
        )
        self.permit(sub, "operator")
        self.assertEqual(self.gaps(sub), [])
        self.call(
            "patch",
            "customers/" + str(self.customer["id"]),
            {"active": False},
            200,
            version=self.customer["version"],
        )
        self.assertTrue(self.gaps(sub))

    def test_local_expiry_includes_last_operating_day_and_rechecks_at_midnight(self):
        self.ready(end=self.at(3))
        last = datetime.combine(self.today + timedelta(days=4), time.min, ZoneInfo("Europe/London"))
        d = dict(start=when(1), end=last.isoformat())
        self.assertFalse(self.gaps(self.asset, **d))
        d["end"] = (last + timedelta(seconds=1)).isoformat()
        self.assertEqual(len(self.gaps(self.asset, **d)), 3)
        self.assertEqual(len(self.gaps(self.asset, km="5000")), 1)
        self.assertEqual(len(self.gaps(self.asset, km="4999.999")), 0)

    def test_meter_history_fuel_and_planned_maintenance_block_only_relevant_intervals(self):
        self.ready()
        r = self.asset
        start, end = when(300), when(480)
        plan = dict(
            asset=r["id"],
            kind="service",
            start=start,
            end=end,
            topic="Workshop",
            responsible="West",
            **self.proof,
        )
        book = self.add("fleet-services", plan)
        self.add("fleet-services", plan, 400)
        self.assertEqual(len(self.gaps(r, start=start, end=end)), 1)
        self.assertEqual(self.gaps(r, end=start), [])
        self.act(book, "void", self.proof)
        self.assertEqual(self.gaps(r, start=start, end=end), [])
        a = dict(at=when(-2), km="32080.25", fuel="electric", energy="18.2", **self.proof)
        self.act(r, "read", dict(a, km=120), 400)
        self.act(r, "read", dict(a, fuel=""), 400)
        self.act(r, "read", a)
        self.act(r, "read", dict(a, at=when(-3)), 400)
        self.assertEqual(self.extra(r)["km"], "32080.25")
        self.act(r, "read", dict(a, at=when(-1), km="37000"))
        self.assertEqual(len(self.gaps(r)), 1)
        self.assertTrue(self.extra(r)["service_hold"])

    def test_two_defects_remain_blocked_until_each_has_independent_release(self):
        self.ready()
        r = self.asset
        issue = dict(at=when(-4), topic="Control check", responsible="Service A", **self.proof)
        first = self.act(r, "defect", issue)
        second = self.act(r, "defect", dict(issue, topic="Inspection B"))
        self.assertEqual(len(self.gaps(r)), 1)
        report = dict(
            at=when(-1),
            km=32003,
            inspect_by=self.at(120),
            service_km=39000,
            details="Report 4",
            **self.proof,
        )
        release = dict(decision="release", **self.proof)
        self.act(first, "report", dict(report, service_km="32003"), 400)
        self.act(first, "report", report)
        self.act(first, "review", release, 400)
        self.review(first, dict(release, decision="return"))
        self.act(first, "report", dict(report, at=when()))
        self.review(first, release)
        self.assertEqual(self.extra(first)["attempts"], 2)
        self.assertTrue(self.extra(r)["service_hold"])
        self.assertTrue(self.gaps(r))
        self.act(second, "report", dict(report, at=when()))
        self.review(second, release)
        self.assertFalse(self.extra(r)["service_hold"])
        self.assertFalse(self.gaps(r))
