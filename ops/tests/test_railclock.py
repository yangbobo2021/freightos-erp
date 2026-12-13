# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase, tag

from ops.models import Role
from ops.rail import railclock as clock

from .railrate import RailRates


@tag("operator")
class Measurement(SimpleTestCase):
    def test_spring_gap_fall_fold_and_wall_time_cut(self):
        zone = ZoneInfo("Europe/Berlin")
        t = SimpleNamespace(
            station=SimpleNamespace(zone="Europe/Berlin"),
            calendar_id=None,
            free=0,
            terms=dict(step=1440, rounding="start", cut="00:00", first="current"),
        )
        for d, hours in [(date(2025, 3, 30), 23), (date(2025, 10, 26), 25)]:
            start = datetime(d.year, d.month, d.day, tzinfo=zone).astimezone(UTC)
            end = start + timedelta(hours=hours)
            self.assertEqual(end.astimezone(zone).hour, 0)
            price = clock.service_days(t, start, end, [])
            self.assertEqual(price["debits"], 1)
            self.assertEqual(price["rows"][0]["minutes"], hours * 60)
            self.assertEqual(clock.elapsed(t, start, end, [])["debits"], 1 if hours == 23 else 2)
            cut = clock.local_edge(d, datetime.min.time().replace(hour=2, minute=30), zone)
            self.assertEqual(
                cut.astimezone(zone).strftime("%H:%M"), "03:00" if hours == 23 else "02:30"
            )
            self.assertEqual(cut.astimezone(zone).fold, 0)

    def test_elapsed_boundary_credit_and_end_rounding(self):
        t = SimpleNamespace(free=2, terms=dict(step=60, rounding="start"))
        start = datetime(2025, 5, 1, tzinfo=UTC)
        hour = timedelta(hours=1)
        excluded = [(start + hour, start + 3 * hour), (start + 4 * hour, start + 5 * hour)]
        end = start + 5 * hour
        x = clock.elapsed(t, start, end, excluded)
        self.assertEqual((x["debits"], x["exposure"]), (0, end.isoformat()))
        self.assertEqual(
            clock.elapsed(t, start, end + timedelta(microseconds=1), excluded)["debits"], 1
        )
        t.terms["rounding"] = "full"
        self.assertEqual(
            clock.elapsed(t, start, end + timedelta(seconds=3599), excluded)["debits"], 0
        )
        self.assertEqual(clock.elapsed(t, start, end + hour, excluded)["debits"], 1)


class Terms(RailRates):
    def test_approval_tariff_scope_edition_and_currency_limits(self):
        self.tariff(400, start=self.date(7))
        self.tariff(400, tiers=[dict(through=3, rate=7)])
        self.tariff(400, tiers=[dict(rate=7), dict(rate=10)])
        self.tariff(400, tiers=[dict(through=3, rate=7), dict(through=2, rate=8), dict(rate=9)])
        self.tariff(400, charges=[dict(kind="weigh", code="W", unit="car", rate=3)] * 2)
        self.tariff(400, trigger="placed", pause=True)
        self.tariff(400, step=None)
        self.tariff(400, method="local", step=None, cut="24:00")
        self.tariff(400, method="local", step=None, free_days="working")
        self.tariff(400, currency="JPY", floor="42.77")
        self.tariff(400, cap=9, floor=10)
        r = self.tariff()
        self.act(r, "review", self.accept, 400)
        self.review(r)
        self.tariff(400)
        self.rate(direction="AR")
        self.rate(equipment="box", service="storage")
        self.act(r, "retire", self.proof)
        self.rate(agreement="Second edition")

    def test_real_placement_cost_and_scope(self):
        self.freight()
        self.unload()
        r = self.released(self.stay(), -60)
        t = self.rate()
        result = self.estimate(t, r)
        self.assertEqual(
            (result["debits"], result["free_used"], result["total"]), (14, 3, "159.20")
        )
        self.assertTrue(result["actual"])
        self.estimate(self.rate(agreement="Late", direction="AR", start=self.date(-1)), r, 400)
        self.estimate(self.rate(operator=self.vendor["id"]), r, 400)
        self.estimate(self.rate(trigger="notified", service="holding"), r, 400)
        self.estimate(self.rate(equipment="box", service="storage"), r, 400)
        self.party(self.member(Role.DISPATCH))
        self.call("get", t["link"][1:], status=403)

    def test_waivers_merged_with_order_in_exclusions(self):
        s = self.empty(
            "Q1",
            -90,
            constructive=self.at(-91),
            notified=self.at(-90.9),
            notification="N",
            ordered=self.at(-90.5),
        )
        t = self.empty_rate(trigger="constructive", pause=True, free=0)
        self.pause(t, s, -92, -85, "FIRST", 400)
        x = self.pause(t, s, -90.25, -89)
        self.assertEqual(self.estimate(t, s, until=self.at(-88))["active_seconds"], "9000")
        self.act(x, "review", self.accept, 400)
        self.review(x)
        self.pause(t, s, -89.5, -87, "DUPE", 400)
        self.act(s, "release", self.trace(-89.5), 400)
        self.act(s, "withdraw", self.proof, 400)
        self.released(s, -88)
        self.assertEqual(self.estimate(t, s)["active_seconds"], "5400")
        self.assertEqual(self.estimate(t, s)["debits"], 2)
        self.pause(t, s, -89, -87, "LATE", 400)
        self.act(x, "withdraw", self.proof)
        self.assertEqual(self.estimate(t, s)["debits"], 3)

    def test_local_exception_counter_cutoffs_and_caps(self):
        cal = self.add(
            "calendars",
            dict(
                code="ST",
                name="Station shifts",
                weekdays="1234567",
                zone="Europe/Berlin",
                country="DE",
                **self.proof,
            ),
        )
        t = self.empty_rate(
            method="local",
            step=None,
            first="next",
            free=1,
            calendar=cal["id"],
            charge_days="working",
            free_days="working",
            cap=11,
            cut="07:00",
        )
        r = self.released(self.empty(hour=-140), -10)
        initial = self.estimate(t, r)
        self.assertEqual(initial["rows"][0]["status"], "skip")
        self.assertEqual(initial["rows"][1]["status"], "free")
        self.assertEqual(initial["total"], "11.00")
        self.act(
            cal,
            "exceptions",
            dict(
                items=[dict(day=initial["rows"][1]["day"], working=False, reason="Local closure")]
            ),
        )
        new = self.estimate(t, r)
        self.assertEqual([x["status"] for x in new["rows"][:3]], ["skip", "closed", "free"])
        self.assertEqual(initial["debits"], new["debits"] + 1)
        self.assertNotEqual(initial["exposure"], new["exposure"])

    def test_open_estimate_never_uses_predicted_release_as_actual(self):
        for i in range(5):
            self.released(self.empty("E" + str(i), -152 + i * 3), -148 + i * 3)
        s = self.empty("CHECK", -80)
        t = self.empty_rate(free=1, currency="JPY", floor=50)
        data = self.estimate(t, s, until=self.at(-79))
        self.assertFalse(data["actual"])
        self.assertEqual(data["total"], "0")
        self.assertEqual(data["prediction"]["total"], "50")
        self.estimate(t, s, 400, until=self.at(2))
        self.estimate(t, s, 400, until=self.at(-93))
