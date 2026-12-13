# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ops.models import Consol, Shipment

from .containers import BoxCase


class TrafficReports(BoxCase):
    def report(self, **kw):
        return self.call("get", "performance", kw)

    def test_separate_units_weights_countries_missing_and_cancelled_jobs(self):
        self.job(7, equipment="40HQ", quantity=2, weight="123.457")
        self.job(4, equipment="45HQ", quantity=1, category="fresh", weight="4.444")
        self.job(
            4,
            equipment="LOOSE",
            quantity=753,
            mode="air",
            direction="import",
            category="food",
            origin="DEHAM",
            destination="CNPVG",
            weight=None,
            volume=None,
            packages=None,
        )
        self.job(3, equipment="WAGON", mode="rail", quantity=15, weight="11.201")
        gone = self.job(5, equipment="40GP", quantity=3)
        self.advance(gone, "cancelled")
        r = self.report(metric="kg", group="mode")
        self.assertEqual(r["current"]["count"], 4)
        vals = r["current"]["measures"]
        self.assertEqual(vals["kg"], dict(n=3, value="139.102"))
        self.assertEqual(vals["pieces"]["value"], "14")
        self.assertEqual(vals["missing_kg"]["value"], "1")
        self.assertEqual(vals["teu"]["value"], "6.25")
        self.assertEqual(vals["planned"]["value"], "3")
        self.assertEqual(vals["complete"], dict(n=4, value="75.00", sum="3", denominator="4"))
        self.assertEqual(r["groups"][-1]["key"], "air")
        self.assertIsNone(r["groups"][-1]["current"]["value"])
        filtered = self.report(
            metric="kg", group="from_country", f_direction="import", f_mode="air", include="absent"
        )
        self.assertEqual(filtered["groups"][0]["key"], "DE")
        self.assertEqual(filtered["selected"]["count"], 1)
        self.assertIsNone(filtered["current"]["measures"]["kg"]["value"])
        self.assertEqual(filtered["results"][0]["dimensions"]["category"]["key"], "food")
        self.assertEqual(sum(r["boxes"] for r in self.call("get", "analytics")["routes"]), 3)

    def test_one_shared_box_distinct_globally_and_within_either_customer(self):
        jobs = [self.job(), self.job(customer=self.other["id"])]
        booking = self.confirmed(*jobs)
        unit = self.box(booking)
        self.fill(unit)
        r = self.report(group="customer", metric="actual")
        self.assertEqual(r["current"]["measures"]["planned"]["value"], "0")
        self.assertEqual(r["current"]["measures"]["masters"]["value"], "1")
        self.assertEqual(r["current"]["measures"]["actual"], dict(value="1", n=2))
        self.assertEqual([g["current"]["value"] for g in r["groups"]], ["1", "1"])
        self.assertTrue(all(any(unit["link"] in d for d in x["details"]) for x in r["results"]))
        self.assertEqual(
            self.report(group="customer", metric="actual", segment=str(self.other["id"]))[
                "selected"
            ]["count"],
            1,
        )

    def test_registered_box_not_doubled_or_kept_after_unused_release(self):
        j = self.job(equipment="20GP")
        record = self.create("containers", dict(shipment=j["id"], code="CSQU3054383"))
        self.call(
            "post",
            f"containers/{record['id']}/release",
            dict(reason="Replaced"),
            version=record["version"],
        )
        self.assertEqual(self.report()["current"]["measures"]["actual"]["value"], "0")
        booking = self.confirmed(j, service="fcl")
        self.box(booking, part=self.extra(booking)["references"][0])
        self.assertEqual(self.report()["current"]["measures"]["actual"]["value"], "1")

    def test_local_date_comparison_and_drill_apply_the_same_filters_and_no_money(self):
        self.workspace.time_zone = "America/New_York"
        self.workspace.save(update_fields=["time_zone"])
        first = self.job(reference="CURRENT-AX", notes="private info")
        other = self.job(reference="BEFORE-AX", customer=self.other["id"])
        self.job(reference="LATER-AX")
        self.create(
            "charges",
            dict(
                shipment=first["id"],
                direction="AR",
                party="Bell",
                item="Freight",
                currency="USD",
                amount="123456.78",
            ),
        )
        boundary = datetime(2025, 3, 9, tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)
        Shipment.objects.filter(pk=first["id"]).update(created_at=boundary)
        Shipment.objects.filter(pk=other["id"]).update(created_at=boundary - timedelta(seconds=1))
        day = "2025-03-09"
        args = dict(
            from_on=day,
            through=day,
            q="AX",
            group="customer",
            slice=day,
            segment=str(self.owner_org["id"]),
        )
        self.use(self.member("ops"), self.workspace)
        r = self.report(**args)
        self.assertEqual(r["current"]["count"], 1)
        self.assertEqual(r["previous"]["count"], 1)
        self.assertEqual(r["selected"]["count"], 1)
        self.assertEqual(r["results"][0]["number"], first["number"])
        self.assertEqual(r["trend"][0]["current"]["value"], "1")
        self.assertEqual(len(r["groups"]), 2)
        self.assertEqual(r["previous_from"], "2025-03-08")
        self.assertNotIn("private info", str(r))
        self.assertNotIn("123456.78", str(r))
        self.assertEqual(self.report(**args, digest=r["digest"])["digest"], r["digest"])
        self.call("get", "performance", dict(args, digest="0" * 64), 409)
        self.call("get", "analytics", status=403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.report(**args)["group_count"], 0)

    def test_invalid_scopes_and_paginated_intersections(self):
        for bad in [
            dict(report="unknown"),
            dict(by="wat"),
            dict(group="money"),
            dict(f_fake=1),
            dict(from_on="2020-01-01", through="2021-02-02"),
            dict(slice="1777-11-20"),
            dict(page=0),
            dict(limit=200),
        ]:
            self.call("get", "performance", bad, 400)
        for i in range(5):
            self.job(n=i + 1, weight="0.001", reference="T-" + str(i))
        all_rows = self.report(group="direction", metric="kg", grain="week", limit=2)
        last = self.report(group="direction", metric="kg", grain="week", limit=2, page=3)
        self.assertEqual(all_rows["digest"], last["digest"])
        self.assertEqual(
            sum(Decimal(x["current"]["value"] or "0") for x in last["trend"]), Decimal("0.005")
        )
        self.assertEqual(last["selected"]["count"], 5)
        self.assertEqual(len(last["results"]), 1)
        week = next(x for x in all_rows["trend"] if x["count"])
        x = self.report(
            group="direction", metric="kg", grain="week", segment="export", slice=week["start"]
        )
        self.assertEqual(x["selected"]["measures"]["kg"]["value"], "0.005")
        self.assertEqual(self.report(metric="kg", include="absent")["selected"]["count"], 0)

    def test_service_initial_and_revised_schedule_missing_receipt_and_open_dwell(self):
        pk = self.service["id"]
        Consol.objects.filter(pk=pk).update(
            etd=self.date(-12), eta=self.date(-6), cutoff=self.date(-13)
        )

        def job():
            return self.job(booking="BOOKED", consol=pk, ready_on=self.date(-14))

        one = job()
        two = job()
        three = job()
        for n in (1, 3):
            payload = dict(consol=pk, notice=f"ETD {self.date(-12 + n)} ETA {self.date(-6 + n)}")
            version = Consol.objects.get(pk=pk).version
            data = self.call("post", "schedule/preview", payload, version=version)
            self.create("schedule", dict(payload, signature=data["signature"]), version=version)
        for j in (one, two, three):
            for stage, when in (
                ("booked", -14),
                ("loaded", -13),
                ("cleared", -13),
                ("departed", -11),
            ):
                self.advance(j, stage, occurred_on=self.date(when))
        self.advance(one, "arrived", occurred_on=self.date(-4))
        self.advance(one, "delivered", occurred_on=self.date(-1))
        self.advance(two, "arrived", occurred_on=self.date(-7))
        panel = self.call("get", f"shipments/{one['id']}/outcome")
        self.assertEqual(panel["timing"]["initial_eta"], self.date(-6))
        self.assertEqual(panel["timing"]["eta"], self.date(-3))
        self.assertTrue(panel["service"]["current_eta_hit"])
        self.assertFalse(panel["service"]["eta_hit"])
        self.assertEqual(panel["service"]["dwell"], 3)
        self.assertEqual(
            self.call("get", f"shipments/{two['id']}/outcome")["service"]["open_dwell"], 7
        )
        self.assertTrue(
            self.call("get", f"shipments/{three['id']}/outcome")["service"]["missing_arr"]
        )
        r = self.report(report="service")
        values = r["current"]["measures"]
        self.assertEqual(values["eta_hit"], dict(n=2, value="50.00", sum="1", denominator="2"))
        self.assertEqual(values["etd_hit"]["value"], "0.00")
        self.assertEqual(values["current_eta_hit"]["value"], "100.00")
        self.assertEqual(values["arr_delay"]["value"], "1.00")
        self.assertEqual(values["missing_arr"]["value"], "1")
        self.assertEqual(values["changed"]["value"], "3")
        self.assertEqual(values["dwell"]["value"], "3.00")
        self.assertEqual(values["open_dwell"]["value"], "7.00")
        missing = self.report(report="service", include="absent", metric="eta_hit")
        self.assertEqual(missing["results"][0]["number"], three["number"])
        self.assertEqual(self.report(report="service", by="deliver")["current"]["count"], 1)
        self.assertEqual(self.report(report="service", by="arrive")["current"]["count"], 2)
