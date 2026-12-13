# SPDX-FileCopyrightText: 2026 yangbobo2021
from base64 import b64encode
from datetime import timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.utils import timezone
from openpyxl import Workbook

from ops.models import Role, Task
from ops.road.models import EnergyMatch, EnergyStatement, EnergyTicket, RoadReading

from .road import RoadCase


class FuelBilling(RoadCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(microsecond=0)
        self.vendor = self.create("customers", dict(name="Energy merchant"))
        self.headers = "reference,asset,at,fuel,quantity,amount,meter"
        self.local = self.now.astimezone(ZoneInfo("Europe/London")).date()

    def time(self, minutes):
        return (self.now + timedelta(minutes=minutes)).isoformat()

    def record(self, minutes, km=32100, qty=10, fuel="diesel"):
        self.act(
            self.asset,
            "read",
            dict(at=self.time(minutes), km=km, fuel=fuel, energy=qty, **self.proof),
        )
        return RoadReading.objects.filter(asset_id=self.asset["id"]).latest("pk").pk

    def row(self, n, ref="TR", qty="10", cost="20", meter="", fuel="diesel"):
        return f"{ref},TR1,{self.time(n)},{fuel},{qty},{cost},{meter}"

    def scan(self, *rows, code=200, **kw):
        d = dict(
            fleet=self.fleet["id"],
            vendor=self.vendor["id"],
            invoice="I-20",
            amount="20",
            currency="GBP",
            start=str(self.local - timedelta(days=3)),
            end=str(self.local),
            data="\n".join([self.headers, *rows]),
        )
        res = self.add("fleet-energy", dict(d, **kw), code, "match")
        if code == 200:
            return res["preview"]

    def plan(self, *rows, **kw):
        preview = self.scan(*rows, **kw)
        self.assertEqual(preview["next"], "new", str(preview)[:900])
        return preview["options"][0]["values"]

    def submit(self, values, code=201, **kw):
        return self.add("fleet-energy", dict(values, **self.proof, **kw), code)

    def post(self, r, code=200):
        self.act(r, "issue", dict(due=self.tomorrow, **self.proof), code)

    def test_conserve_matches_when_greedy_would_leave_one_unbilled(self):
        a = self.record(-180)
        b = self.record(-100, 32220)
        first = self.row(-135)
        earlier = self.row(-200, "TR2")
        v = self.plan(first, earlier, amount=40, hours=1)
        self.assertFalse(EnergyMatch.objects.exists())
        r = self.submit(v)
        facts = self.call("get", r["link"][1:] + "/download/detail", dict(version=1))["facts"]
        self.assertEqual([x["reading"] for x in facts["matched"]], [b, a])
        self.assertEqual([x["km"] for x in facts["matched"]], ["120", "100"])
        self.assertEqual(facts["matched"][0]["cost_km"], "0.166667")
        self.assertEqual(facts["matched"][1]["per_hundred"], "10")
        self.assertEqual(self.call("get", "work/fleet-energy", dict(q="TR2"))["count"], 1)
        self.act(r, "review", self.agree, 400)
        self.review(r)
        self.post(r)
        url = "charges/" + str(self.extra(r)["charge"])
        data = self.call("get", url)
        self.assertEqual(data["direction"], "AP")
        self.assertEqual(data["amount"], "40.00")
        self.assertEqual(data["service_customer"], self.vendor["id"])
        self.assertEqual(data["origin"]["link"], r["link"])
        self.call("post", url + "/void", dict(reason="Edit"), 400, data["version"])
        self.act(r, "dispute", dict(reference="D-1", **self.proof))
        held = self.call("get", url)
        self.assertTrue(held["origin"]["held"])
        self.call(
            "post",
            url + "/pay",
            dict(paid_on=str(self.today), amount=5, reference="BANK"),
            400,
            held["version"],
        )
        self.party(self.supervisor)
        self.act(r, "resolve", dict(decision="cancel", **self.proof))
        self.assertFalse(EnergyMatch.objects.filter(active=True).exists())
        self.assertFalse(EnergyTicket.objects.filter(active=True).exists())
        self.assertFalse(Task.objects.filter(source="fuel-dispute", completed_at=None).exists())
        self.assertEqual(self.call("get", url)["state"], "void")

    def test_two_equal_answers_need_explicit_meter_and_combined_transactions_match_once(self):
        a = self.record(-100)
        b = self.record(-80, 32200)
        at = self.row(-90)
        self.assertFalse(self.scan(at)["next"])
        self.assertIn("同优", str(self.scan(at)))
        self.assertFalse(self.scan(at, self.row(-90, "S"), amount=40)["next"])
        ref = "R" + str(a)
        plan = self.plan(
            self.row(-90, "T1", "6", "11", ref),
            self.row(-90, "T2", "4", "9", ref),
            self.row(-90),
            amount=40,
        )
        r = self.submit(plan)
        self.assertEqual(EnergyMatch.objects.count(), 2)
        self.assertEqual(EnergyTicket.objects.count(), 3)
        self.assertEqual(EnergyTicket.objects.get(reference="TR").match.reading_id, b)
        self.assertEqual(EnergyMatch.objects.get(reading_id=a).quantity, 10)
        self.scan(at, invoice="OTHER", code=400)
        self.assertFalse(self.scan(self.row(-90, "X"), invoice="NEXT")["next"])
        self.review(r, dict(decision="decline", **self.proof))
        self.assertFalse(EnergyTicket.objects.filter(active=True).exists())
        self.assertEqual(self.plan(self.row(-90, meter=ref))["invoice"], "I-20")

    def test_file_checks_currency_precision_xlsx_and_authority(self):
        self.record(-80)
        self.scan(self.row(-80, cost="20.1"), currency="JPY", amount="20.1", code=400)
        self.scan(self.row(-80), self.row(-60), amount=40, code=400)
        self.scan(self.row(-80), amount=21, code=400)
        self.scan(self.row(1), code=400)
        self.scan(self.row(-80), end=str(self.local - timedelta(days=2)), code=400)
        self.scan(self.row(-80), hours=80, code=400)
        self.scan(self.row(-80), tolerance="6", code=400)
        self.assertFalse(self.scan(self.row(-80, fuel="electric"))["next"])
        data = Workbook()
        data.active.append(["设备代码", "交易号", "交易时间", "能源", "用量", "金额"])
        data.active.append(["TR1", "X-5", self.time(-80), "柴油 L", 10, "=2*10"])

        def workbook():
            out = BytesIO()
            data.save(out)
            return "xlsx:" + b64encode(out.getvalue()).decode()

        self.scan(code=400, data=workbook())
        data.active["F2"] = 20
        self.party(self.desk)
        self.scan(code=403, data=workbook())
        self.party(self.member(Role.FINANCE))
        r = self.submit(self.plan(data=workbook()))
        self.assertIn("X-5", str(self.view(r)))
        self.party(workspace=self.remote)
        self.call("get", r["link"][1:], status=404)
        self.assertEqual(self.call("get", "work/fleet-energy")["count"], 0)

    def test_recompute_on_replay_change_and_hold_both_references(self):
        self.record(-170)
        x = self.row(-110)
        old = self.plan(x)
        self.record(-112, 32200)
        self.submit(old, 409)
        data = dict(self.plan(x), **self.proof)
        key = {"HTTP_IDEMPOTENCY_KEY": str(uuid4())}
        r = self.add("fleet-energy", data, **key)
        self.assertEqual(r, self.add("fleet-energy", data, **key))
        self.assertEqual(EnergyStatement.objects.count(), 1)
        self.scan(x, code=400)
        self.record(-110, 32300)
        self.review(r, code=409)
        self.act(r, "cancel", self.proof)
        r = self.submit(self.plan(x))
        self.review(r)
        self.post(r)
        self.assertEqual(EnergyMatch.objects.filter(active=True).count(), 1)
        self.assertEqual(EnergyTicket.objects.filter(active=True).count(), 1)

    def test_unit_cost_history_and_explicit_tolerance_require_review_notes(self):
        rows = []
        for n in range(5):
            at = -900 + 120 * n
            self.record(at, 32100 + 100 * n)
            rows.append(self.row(at, "PAY-" + str(n)))
        r = self.submit(self.plan(*rows, amount=100, hours=1))
        self.review(r)
        self.post(r)
        self.record(-20, 32500)
        x = self.row(-20, "HIGH", "10.12", "40.50")
        args = dict(amount="40.50", invoice="LATE")
        self.assertFalse(self.scan(x, **args)["next"])
        v = self.plan(x, tolerance="1.5", **args)
        self.submit(v, 400)
        later = self.submit(v, deviation="Checked fuel type and roundoff")
        data = EnergyStatement.objects.get(pk=later["id"]).facts
        self.assertTrue(self.extra(later)["warnings"])
        self.assertEqual(data["history"]["diesel"]["size"], 5)
        self.assertEqual(len(data["matched"][0]["warnings"]), 3)
        self.assertEqual(data["matched"][0]["cost_km"], "")
        self.assertEqual(data["matched"][0]["deviation"], "0.12")
