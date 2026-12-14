# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from ops.models import Task

from .sea import SeaCase
from .test_oceanadvice import OceanAdviceCase
from .test_questions import Ask


class Watch(Ask, SeaCase):
    def setUp(self):
        super().setUp()
        self.zero = datetime.combine(self.day, time.min, ZoneInfo(self.workspace.time_zone))

    def stamp(self, hours):
        return (self.zero + timedelta(hours=hours)).isoformat()

    def submit(self, hours=-48, **kw):
        row = self.booking(consol=self.sailing(**kw)["id"])
        self.attach(row, self.job())
        self.request(row, at=self.stamp(hours), via="exchange")
        return row

    def answer(self, hours, duration, result="accept", **kw):
        row = self.submit(hours, **kw)
        self.response(row, result, at=self.stamp(hours + duration), via="manual")
        return row

    def compare(self, row, code=200, **options):
        return self.call("get", f"performance/forward/{row['id']}", options, code)

    def report(self, **kw):
        return self.call("get", "performance", dict(report="forward", **kw))

    def test_percentile_sample_excludes_self_and_pending_is_counted_only_once(self):
        past = [
            self.answer(-200 + i, i, "change" if i == 8 else "reject" if i == 9 else "accept")
            for i in range(1, 11)
        ]
        own = self.compare(past[0])
        self.assertTrue(own["excluded"])
        self.assertEqual(own["reference"]["count"], 9)
        self.assertIsNone(own["reference"]["p90"])
        self.assertEqual(own["reference"]["median"], "6.00")
        self.assertNotIn(past[0]["id"], [r["booking"] for r in own["samples"]])
        pending = self.submit(-48)
        equal = self.submit(-9)
        at_limit = self.compare(equal)
        self.assertFalse(at_limit["slow"])
        self.assertEqual(at_limit["flags"], ["soon"])
        before = Task.objects.count()
        item = self.compare(pending, limit=5)
        sample = item["reference"]
        self.assertEqual(
            (sample["count"], sample["accepted"], sample["rejected"], sample["amend"]),
            (10, 8, 1, 1),
        )
        self.assertEqual(
            (sample["median"], sample["p90"], sample["percent"]), ("5.50", "9.00", "80.00")
        )
        self.assertTrue(item["enough"])
        self.assertTrue(item["slow"])
        self.assertEqual(item["flags"], ["soon", "slow"])
        self.assertEqual(item["wait"], "48.00")
        self.assertEqual(item["work"][0]["owner"], self.owner.username)
        self.assertEqual(item["work"][0]["due"], self.date())
        again = self.compare(pending, limit=5, page=2, signature=item["signature"])
        self.assertEqual(
            [s["booking"] for s in item["samples"] + again["samples"]],
            [p["id"] for p in reversed(past)],
        )
        self.assertEqual(item["samples"][0]["hours"], "10.00")
        self.assertEqual(item["samples"][0]["revision"], 1)
        self.assertEqual(item["source"], pending["link"])
        summary = self.report(
            metric="watch",
            group="history_size",
            f_history_size="tail",
            f_attention="watch",
            f_booked_by="desk",
        )
        totals = summary["current"]["measures"]
        self.assertEqual(summary["current"]["count"], 2)
        self.assertEqual(
            (totals["watch"]["value"], totals["near"]["value"], totals["slow"]["value"]),
            ("2", "2", "1"),
        )
        self.assertEqual(totals["slow"]["n"], 2)
        self.assertEqual(totals["lead"]["value"], "9.00")
        match = next(v for v in summary["results"] if v["href"] == pending["link"])
        self.assertEqual(
            match["details"][0][2], f"/booking-review/{pending['id']}?signature={item['signature']}"
        )
        self.assertEqual(Task.objects.count(), before)
        self.response(pending, at=self.stamp(-1))
        self.compare(pending, 409, signature=item["signature"])
        resolved = self.compare(pending)
        self.assertEqual(resolved["flags"], [])
        self.assertEqual(resolved["work"], [])
        self.assertIsNone(resolved["wait"])
        self.assertEqual(
            self.report(metric="watch", q=pending["number"])["current"]["measures"]["watch"][
                "value"
            ],
            "0",
        )
        self.compare(equal, 409, signature=at_limit["signature"])

    def test_calendar_boundary_carrier_and_local_office_scope(self):
        within = self.answer(-90 * 24, 3)
        self.answer(-90 * 24 - 1, 3)
        self.answer(-1, 1)
        self.answer(-48, 5, carrier="Alternative")
        self.lane["destination"] = "NLRTM"
        self.answer(-72, 3)
        self.lane["destination"] = "DEHAM"
        pending = self.submit(0, cutoff=self.date(2), etd=self.date(3))
        data = self.compare(pending)
        self.assertEqual(data["zone"], self.workspace.time_zone)
        self.assertEqual((data["start"], data["end"]), (self.date(-90), self.date(-1)))
        self.assertEqual(data["reference"]["count"], 1)
        self.assertEqual(data["samples"][0]["booking"], within["id"])
        self.assertEqual(data["wait"], "0.00")
        self.assertIsNone(data["slow"])
        self.assertEqual(data["flags"], [])
        self.assertIsNone(self.report(metric="slow")["current"]["measures"]["slow"]["value"])
        self.use(self.member("viewer"), self.workspace)
        self.assertEqual(self.compare(pending)["samples"], data["samples"])
        self.use(self.owner, self.remote)
        self.compare(pending, 404)
        self.owner_org = self.create("customers", {"name": "Other client"})
        other = self.submit(-25)
        self.assertEqual(self.compare(other)["reference"]["count"], 0)
        self.assertIsNone(self.compare(other)["reference"]["percent"])

    def test_ask_forward_book_before_and_after_a_reply(self):
        good = self.answer(-86, 4)
        pending = self.submit(-25)
        result = self.ask("未来7天哪些海运订舱要优先跟进？按线路")
        proof = result["proof"]
        stats = proof["report"]
        scope = stats["scope"]
        self.assertEqual((scope["from_on"], scope["through"]), (self.date(), self.date(6)))
        self.assertEqual(
            (scope["report"], scope["metric"], scope["group"]), ("forward", "watch", "lane")
        )
        self.assertEqual((stats["value"], stats["total"], stats["matched"]), ("1", 2, 1))
        self.assertEqual([r["label"] for r in proof["records"]], [pending["number"]])
        self.assertIn("include=positive", stats["matching"])
        self.assertNotIn("include=", proof["to"])
        exact = self.call("get", "performance", scope)
        self.assertEqual(exact["digest"], stats["digest"])
        source = proof["records"][0]
        self.assertIn("截点临近", source["note"])
        self.assertIn(self.compare(pending)["signature"], source["to"])
        self.assertNotIn(good["number"], str(proof["records"]))
        self.response(pending, at=self.stamp(-1))
        fresh = self.ask("重新核对", result)
        self.assertIn("来源已变化", fresh["answer"])
        self.assertEqual(fresh["proof"]["report"]["matched"], 0)
        self.assertEqual(fresh["proof"]["records"], [])
        self.assertEqual(fresh["proof"]["report"]["scope"], scope)
        initial = self.ask("近7天海运订舱平均首次响应时间")
        self.assertEqual(initial["proof"]["report"]["value"], "14.00")
        conversion = self.ask("Ocean booking conversion rate by carrier", initial, lang="en")
        self.assertEqual(conversion["proof"]["report"]["value"], "100.00")

    def test_ask_forward_dates_follow_up_grouping_and_uncertainty(self):
        row = self.submit(-25)
        live = self.ask("有哪些待履行海运订舱，按订舱方")
        scope = live["proof"]["report"]["scope"]
        self.assertEqual((scope["from_on"], scope["through"]), (self.date(), self.date(29)))
        self.assertEqual(scope["group"], "booked_by")
        tomorrow = self.ask("Tomorrow, which ocean bookings need priority follow-up?", lang="en")
        self.assertEqual(tomorrow["proof"]["report"]["scope"]["from_on"], self.date(1))
        self.assertEqual(tomorrow["proof"]["records"][0]["label"], row["number"])
        week = self.ask("Next week instead", tomorrow, lang="en")
        next_monday = 7 - self.day.weekday()
        scope = week["proof"]["report"]["scope"]
        self.assertEqual(
            (scope["from_on"], scope["through"]),
            (self.date(next_monday), self.date(next_monday + 6)),
        )
        month = self.ask("换成下月", week)["proof"]["report"]["scope"]
        self.assertEqual(
            month["from_on"], str((self.day.replace(day=28) + timedelta(days=5)).replace(day=1))
        )
        near = self.ask("明天临近截点的海运订舱，按历史样本")
        self.assertEqual(near["proof"]["report"]["metric"], "near")
        self.assertEqual(near["proof"]["rows"][0]["label"], "无样本")
        self.assertEqual(near["proof"]["report"]["value"], "1")
        slow = self.ask("久候首次回执的海运订舱", near)
        self.assertIsNone(slow["proof"]["report"]["value"])
        self.assertFalse(slow["proof"]["records"])
        for text in [
            "明天票量",
            "下周一待履行订舱",
            "下月初待履行订舱",
            "未来367天待履行订舱",
            "预测明天待履行订舱",
            "明天和后天待履行订舱",
            "请自动提交明天待履行订舱",
        ]:
            with self.subTest(text=text):
                self.ask(text, status=400)

    def test_rework_cancel_and_deviation_track_the_actual_open_duty(self):
        row = self.answer(-100, 5, "change")
        self.assertEqual(self.compare(row)["flags"], ["correct", "soon"])
        self.request(row, at=self.stamp(-90))
        update = self.compare(row)
        self.assertEqual(update["submission"]["kind"], "amend")
        self.assertEqual(update["work"][0]["source"], "sea-response")
        self.response(row, at=self.stamp(-88))
        self.assertEqual(self.compare(row)["flags"], [])
        self.act(row, "cancel", dict(at=self.stamp(-48), evidence="Requested cancellation"))
        cancel = self.compare(row)
        self.assertEqual(cancel["submission"]["kind"], "cancel")
        self.assertIsNone(cancel["slow"])
        self.assertEqual(cancel["wait"], "48.00")
        self.response(row, at=self.stamp(-46))
        self.compare(row, 404)
        totals = self.call("get", "performance", dict(report="ocean"))["current"]["measures"]
        self.assertEqual(totals["converted"]["value"], "100.00")
        self.assertEqual(totals["acceptance"]["value"], "0.00")
        self.assertEqual(totals["first_response"]["value"], "5.00")
        self.assertEqual(totals["response"]["value"], "3.00")
        self.assertEqual(totals["cancelled"]["value"], "1")
        other = self.confirmed(self.job())
        plan = dict(consol=self.service["id"], notice=f"ETD {self.date(4)} ETA {self.date(17)}")
        rev = self.call("get", f"consols/{self.service['id']}")["version"]
        preview = self.call("post", "schedule/preview", plan, version=rev)
        self.create("schedule", dict(plan, signature=preview["signature"]), version=rev)
        review = self.compare(other)
        self.assertEqual(review["flags"], ["revision"])
        self.assertEqual(review["work"][0]["source"], "sea-change")
        self.act(other, "reconcile", dict(evidence="Updated details agreed"))
        after = self.compare(other)
        self.assertEqual(after["flags"], [])
        self.assertEqual(after["reference"]["count"], 1)
        self.assertEqual(after["reference"]["amend"], 1)
        self.assertEqual(after["reference"]["percent"], "0.00")


class PartnerHistory(OceanAdviceCase):
    def test_prealert_does_not_invent_a_local_request_or_wait(self):
        row = self.accept()
        data = self.call("get", f"performance/forward/{row['id']}")
        self.assertTrue(data["partner"])
        self.assertEqual(data["flags"], ["late"])
        for key in ("submission", "wait", "slow"):
            self.assertIsNone(data[key])
        report = self.call(
            "get",
            "performance",
            dict(
                report="forward", from_on=self.date(-16), through=self.date(), f_booked_by="partner"
            ),
        )
        self.assertEqual(report["current"]["count"], 1)
        self.assertEqual(report["current"]["measures"]["late"]["value"], "1")
        self.assertIsNone(report["current"]["measures"]["waiting"]["value"])
        self.assertEqual(
            self.call("get", "performance", dict(report="ocean"))["current"]["count"], 0
        )
