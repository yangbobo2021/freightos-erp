# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from urllib.parse import parse_qsl, urlsplit

from django.utils import timezone

from ops.models import Shipment

from .test_profit import EarningsCase
from .test_questions import Ask


class QuestionScope(Ask, EarningsCase):
    def follow(self, report, question="哪些变化最大？", **kw):
        return self.ask(question, context=report["question_context"], **kw)

    def single(self, **kw):
        return self.report("volume", from_on=self.date(), through=self.date(), **kw)

    def detail(self, path):
        target = urlsplit(path)
        self.assertEqual(target.path, "/analytics")
        return self.call("get", "performance", dict(parse_qsl(target.query)))

    def backdate(self, *ids):
        office_midday = timezone.localtime().replace(hour=12) - timedelta(days=1)
        Shipment.objects.filter(pk__in=ids).update(created_at=office_midday)

    def test_headline_text_filter_grain_and_amounts_survive_both_directions(self):
        self.charge(amount="120")
        self.charge(1, amount="180", currency="JPY")
        table = self.rate()
        source = self.report(
            group="mode",
            sheet=table,
            currency="USD",
            valuation_on=self.date(-1),
            grain="week",
            sort="label",
            f_mode="ocean",
            q=self.party,
        )
        fresh = self.follow(source, "重新核对")
        result = fresh["proof"]["report"]
        self.assertEqual(result["digest"], source["digest"])
        self.assertEqual(result["scope"], source["scope"])
        self.assertEqual(result["value"], "121.20")
        for label in ("FY-1", self.party, "换算至 USD", self.date(-1)):
            self.assertIn(label, fresh["answer"])
        self.assertNotIn("来源已变化", fresh["answer"])
        yen = self.ask("改看日元", fresh)
        self.assertEqual(yen["proof"]["report"]["value"], "18180")
        self.assertEqual(yen["proof"]["report"]["scope"]["sheet"], str(table))
        raw = self.ask("切回原币", yen)
        self.assertEqual(raw["proof"]["report"]["value"], "180")
        self.assertEqual(raw["proof"]["report"]["scope"]["sheet"], "")
        self.assertIn("仅核对原币 JPY", raw["answer"])
        self.charge(amount="240")
        changed = self.follow(source)
        self.assertIn("来源已变化", changed["answer"])
        self.assertEqual(changed["proof"]["report"]["value"], "361.20")
        self.use(self.peer, self.workspace)
        self.follow(source, status=403)

    def test_previous_only_group_outranks_current_first_page_with_both_record_links(self):
        self.backdate(*(j["id"] for j in self.jobs))
        for i in range(10):
            customer = self.create("customers", dict(name=f"Site {i}"))
            self.create(
                "shipments",
                dict(
                    origin="CNSHA",
                    destination="NLRTM",
                    equipment="20GP",
                    quantity=1,
                    customer=customer["id"],
                ),
            )
        base = self.single(group="customer", group_limit=1)
        self.assertEqual(len(base["groups"]), 1)
        reply = self.follow(base)
        self.assertIn("增加合计 +10", reply["answer"])
        self.assertIn("减少合计 -2", reply["answer"])
        self.assertIn("较上期 +8", reply["answer"])
        proof = reply["proof"]
        self.assertEqual(len(proof["rows"]), 8)
        top = proof["rows"][0]
        self.assertEqual((top["label"], top["value"]), (self.party, "-2"))
        self.assertEqual(self.detail(top["to"])["selected"]["count"], 0)
        old = self.detail(top["prior"])
        self.assertEqual({r["number"] for r in old["results"]}, {j["number"] for j in self.jobs})
        self.assertEqual(old["scope"]["through"], self.date(-1))
        self.assertNotIn(self.party, str(base["groups"]))
        self.assertEqual(proof["report"]["digest"], base["digest"])

    def test_rate_changes_preserve_percentage_points_and_undetermined_samples(self):
        self.backdate(self.jobs[0]["id"])
        Shipment.objects.filter(pk=self.jobs[1]["id"]).update(packages=5, weight=7, volume=8)
        source = self.single(metric="complete", group="mode", segment="air")
        self.assertEqual(source["selected"]["count"], 0)
        answer = self.follow(source)
        proof = answer["proof"]
        self.assertIn("100.00 个百分点", answer["answer"])
        self.assertNotIn("增加合计", answer["answer"])
        self.assertIn("明细", str(proof["notes"]))
        self.assertEqual(proof["rows"][0]["value"], "+100.00 个百分点")
        self.assertEqual(self.detail(proof["rows"][0]["prior"])["selected"]["count"], 1)
        weight = self.follow(self.single(metric="kg", group="mode"), "Biggest changes?", lang="en")
        self.assertIn("Unavailable", weight["answer"])
        self.assertIn("1 without comparable data", weight["answer"])
        self.assertEqual(weight["proof"]["rows"], [])
        self.assertEqual(weight["proof"]["report"]["value"], "7.000")
        self.assertNotIn("百分点", weight["answer"])
