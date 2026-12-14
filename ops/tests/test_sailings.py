# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One event per booking, irrespective of shipment count or individual manual milestones."""

from django.utils import timezone

from ops.sea.models import Booking

from . import test_questions as questions
from . import test_seaprogress as progress
from .sea import SeaCase
from .test_oceanadvice import OceanAdviceCase


class Schedule:
    def report(self, **kw):
        return self.call("get", "performance", dict(report="sailings", **kw))

    def alter(self, consol, **fields):
        row = self.call("get", f"consols/{consol}")
        payload = dict(consol=consol, notice="Documented revision", manual=fields)
        preview = self.call("post", "schedule/preview", payload, version=row["version"])
        self.create(
            "schedule", dict(payload, signature=preview["signature"]), version=row["version"]
        )


class SailingCommitments(Schedule, SeaCase):
    def test_water_modes_do_not_mix_end_to_end_multimodal_dates_with_ship_calls(self):
        entries = {}
        for mode in ("ocean", "river", "multimodal"):
            r = self.booking(consol=self.sailing(mode=mode)["id"])
            self.attach(r, self.job(mode=mode))
            self.request(r)
            self.response(r)
            entries[mode] = r["number"]
        data = self.report(group="mode", from_on=self.date(), through=self.date(15))
        self.assertEqual({g["key"] for g in data["groups"]}, {"ocean", "river"})
        self.assertEqual(
            {r["number"] for r in data["results"]}, {entries["ocean"], entries["river"]}
        )

    def test_rejected_original_later_accepted_revisions_and_actual_cancellation(self):
        r = self.booking()
        self.attach(r, self.job())

        def view(**kw):
            return self.report(from_on=self.date(1), through=self.date(30), **kw)

        self.assertEqual(view()["current"]["count"], 0)
        self.request(r)
        self.response(r, "change")
        self.assertFalse(view()["results"])
        self.alter(self.service["id"], eta=self.date(15))
        self.request(r, at=self.when(-23))
        self.response(r, at=self.when(-22))
        initial = view(by="original_eta")
        self.assertEqual(initial["current"]["count"], 1)
        self.assertEqual(initial["results"][0]["day"], self.date(15))
        self.assertEqual(initial["current"]["measures"]["changed"]["value"], "0")
        self.alter(self.service["id"], eta=self.date(17), vessel="Port Rose", voyage="J702")
        new = view(group="voyage")
        self.assertEqual(new["groups"][0]["key"], "J702")
        self.assertEqual(new["results"][0]["day"], self.date(17))
        self.assertEqual(new["current"]["measures"]["pending"]["value"], "1")
        self.assertEqual(new["current"]["measures"]["switched"]["value"], "1")
        self.act(r, "reconcile", dict(evidence="Booking amendment"))
        self.alter(self.service["id"], eta=self.date(19))
        self.act(r, "reconcile", dict(evidence="Second amendment"))
        moved = view(by="original_eta", f_vessel="Port Rose")
        (detail,) = moved["results"]
        self.assertEqual((detail["day"], detail["href"]), (self.date(15), r["link"]))
        self.assertEqual(moved["current"]["measures"]["pending"]["value"], "0")
        self.assertEqual(moved["current"]["measures"]["changed"]["value"], "1")
        self.assertEqual(view()["results"][0]["day"], self.date(19))
        self.assertFalse(view(by="arrival")["results"])
        self.act(r, "cancel", dict(at=timezone.now().isoformat(), evidence="Cancel trip"))
        self.assertEqual(view()["current"]["count"], 1)
        self.response(r, "accept", at=timezone.now().isoformat())
        self.assertFalse(view()["results"])

        commitments = []
        for count, days in [(1, 14), (2, 21)]:
            journey = self.sailing(eta=self.date(days))
            order = self.booking(consol=journey["id"])
            self.attach(order, *(self.job() for _ in range(count)))
            self.request(order)
            self.response(order)
            commitments.append((journey, order))
        first, second = [row[1] for row in commitments]

        def distinct(report, expected):
            self.assertEqual(report["current"]["count"], len(expected))
            self.assertCountEqual(
                [(row["href"], row["day"]) for row in report["results"]],
                [(order["link"], self.date(delay)) for order, delay in expected],
            )

        distinct(view(), [(first, 14), (second, 21)])
        self.alter(commitments[1][0]["id"], eta=self.date(24))
        self.act(second, "reconcile", dict(evidence="One pair amended"))
        distinct(view(by="original_eta"), [(first, 14), (second, 21)])
        distinct(view(), [(first, 14), (second, 24)])
        self.act(second, "cancel", dict(at=timezone.now().isoformat(), evidence="Release second"))
        distinct(view(), [(first, 14), (second, 24)])
        self.response(second, "accept", at=timezone.now().isoformat())
        distinct(view(), [(first, 14)])
        distinct(view(by="original_eta"), [(first, 14)])


class VesselEvidence(Schedule, questions.Ask, OceanAdviceCase):
    checked = questions.Reporting.checked
    check = progress.OceanProgressTests.check
    post = progress.OceanProgressTests.post
    loaded_import = progress.OceanProgressTests.loaded_import
    call_at = progress.OceanProgressTests.call_at

    def test_chinese_and_english_questions_keep_ship_period_and_observed_denominator(self):
        r, _ = self.loaded_import()
        self.post(r, self.call_at(r))
        waiting = self.ask("近30天海运船期逾期缺抵港回执，按船名分组")
        a = self.checked(waiting, "1")
        self.assertEqual(
            (a["report"], a["group"], a["metric"]), ("sailings", "vessel", "arr_missing")
        )
        self.assertEqual(waiting["proof"]["report"]["matched"], 1)
        self.assertIn("include=positive", waiting["proof"]["report"]["matching"])
        self.assertIn("缺回执", waiting["proof"]["records"][0]["note"])
        self.assertEqual(waiting["proof"]["records"][0]["to"], r["link"])
        self.post(r, self.call_at(r, "arrived", at=self.when(-30)))
        confirmed = self.ask("刷新", waiting)
        self.checked(confirmed, "0")
        self.assertEqual(confirmed["proof"]["report"]["matched"], 0)
        self.assertEqual(confirmed["proof"]["records"], [])
        self.assertFalse(confirmed["proof"]["report"]["matching"])
        first = self.ask("近30天海运原订抵港准点率，按原订抵港日，船名“Core”，按航次分组")
        q = self.checked(first, "100.00")
        self.assertEqual(
            (q["report"], q["metric"], q["by"], q["group"], q["f_vessel"]),
            ("sailings", "arr_original", "original_eta", "voyage", "Core"),
        )
        self.assertEqual(first["proof"]["report"]["sample"], 1)
        fresh = self.ask("按实船到港日，航次“NW39”，按承运人分组", first)
        q = self.checked(fresh, "100.00")
        self.assertEqual(
            (q["by"], q["group"], q["f_vessel"], q["f_voyage"]),
            ("arrival", "carrier", "Core", "NW39"),
        )
        detail = self.ask("查询明细", fresh)
        self.assertEqual([x["to"] for x in detail["proof"]["records"]], [r["link"]])
        empty = self.ask("去掉船名限制，航次“NW40”", fresh)
        self.assertNotIn("f_vessel", self.checked(empty))
        self.assertEqual(empty["proof"]["report"]["sample"], 0)
        self.assertIsNone(empty["proof"]["report"]["value"])
        english = self.ask(
            'Sea current departure delay by actual vessel departure, by vessel, voyage "NW39" in the last 30 days',
            lang="en",
        )
        q = self.checked(english, "0.00")
        self.assertEqual(
            (q["by"], q["group"], q["metric"], q["f_voyage"]),
            ("departure", "vessel", "dep_current_delay", "NW39"),
        )
        self.ask("海运原订离港准点率，船名 Core", status=400)
        self.ask("Ocean current arrival punctuality for voyage NW39", status=400)
        self.ask("海运当前抵港准点率，航次“NW39”和航次“NW40”", status=400)
        self.ask("海运原订离港准点率，按原订抵港日和按实船抵港日", status=400)

    def test_two_houses_share_one_commitment_missing_both_calls_until_recorded(self):
        r, jobs = self.loaded_import()
        self.assertEqual(len(jobs), 2)
        before = self.report()
        self.assertEqual(before["current"]["count"], 1)
        values = before["current"]["measures"]
        self.assertEqual(values["dep_missing"]["value"], "1")
        self.assertEqual(values["arr_missing"]["value"], "1")
        for code in ("dep_original", "arr_original", "arr_original_delay", "arr_current"):
            self.assertIsNone(values[code]["value"])
            self.assertEqual(values[code]["n"], 0)
        self.advance(jobs[0], "departed", occurred_on=self.atday(-341))
        self.assertFalse(self.report(by="departure")["results"])
        self.post(r, self.call_at(r))
        self.assertEqual(self.report(by="departure")["results"][0]["day"], self.atday(-341))
        self.assertEqual(self.report()["current"]["measures"]["dep_missing"]["value"], "0")
        self.assertEqual(self.report()["current"]["measures"]["arr_missing"]["value"], "1")
        self.assertFalse(self.report(by="arrival")["results"])
        self.post(r, self.call_at(r, "arrived", at=self.when(-30)))
        data = self.report(by="arrival", group="vessel")
        self.assertEqual([x["key"] for x in data["groups"]], ["Core"])
        (row,) = data["results"]
        self.assertEqual(
            (row["number"], row["day"], row["href"]), (r["number"], self.atday(-30), r["link"])
        )
        self.assertEqual(row["dimensions"]["voyage"]["key"], "NW39")
        self.assertEqual(row["dimensions"]["booked_by"]["key"], "partner")
        self.assertEqual(row["details"][0][2], f"/consols/{Booking.objects.get().consol_id}")
        for key in ("dep_original", "dep_current", "arr_original", "arr_current"):
            self.assertEqual(data["current"]["measures"][key]["value"], "100.00")
            self.assertEqual(data["current"]["measures"][key]["n"], 1)
        self.assertFalse(self.report(f_voyage="NW40")["results"])
        self.use(self.owner, self.remote)
        self.assertEqual(self.report()["current"]["count"], 0)

    def test_changed_eta_does_not_erase_first_advice_or_late_local_arrival(self):
        r, jobs = self.loaded_import()
        c = Booking.objects.get(pk=r["id"]).consol
        self.alter(c.pk, eta=self.date(2))
        self.act(r, "reconcile", dict(evidence="New arrival date"))
        self.post(r, self.call_at(r))
        day_start = timezone.localtime(self.now).replace(hour=0, minute=0, second=0, microsecond=0)
        self.post(r, self.call_at(r, "arrived", at=day_start.isoformat()))
        cohort = self.report(by="original_eta", from_on=self.date(-1), through=self.date(-1))
        self.assertEqual(cohort["current"]["count"], 1)
        self.assertEqual(cohort["results"][0]["day"], self.date(-1))
        self.assertFalse(self.report()["results"])
        current = self.report(from_on=self.date(2), through=self.date(2))
        actual = self.report(by="arrival", from_on=self.date(), through=self.date())
        for data in (cohort, current, actual):
            values = data["current"]["measures"]
            self.assertEqual(values["bookings"]["value"], "1")
            self.assertEqual(values["arr_original"]["value"], "0.00")
            self.assertEqual(values["arr_original_delay"]["value"], "1.00")
            self.assertEqual(values["arr_current"]["value"], "100.00")
            self.assertEqual(values["arr_current_delay"]["value"], "0.00")
            self.assertEqual(values["pending"]["value"], "0")
            self.assertEqual(values["changed"]["value"], "1")
            self.assertEqual(values["arr_missing"]["value"], "0")
