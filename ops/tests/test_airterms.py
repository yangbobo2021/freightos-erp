# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Confirm the public and operational meaning of status codes on real shipment records."""

from django.utils import timezone

from .air import AirCase


class ProgressWords(AirCase):
    def advance(self, job, stage, status=200):
        return self.call(
            "post",
            f"shipments/{job['id']}/advance",
            dict(stage=stage, evidence="Station 18", occurred_on=timezone.localdate().isoformat()),
            status,
            job["version"],
        )

    def plan(self, job, lang):
        return self.create("briefs", dict(shipment=job["id"], lang=lang))

    def assist(self, job, question, lang="zh"):
        return self.call("post", "assist", dict(shipment=job["id"], question=question, lang=lang))[
            "answer"
        ]

    def test_air_import_prealert_replaces_booking_in_draft_current_facts_and_change_review(self):
        self.route["direction"] = "import"
        self.route.update(origin="DEFRA", destination="CNPVG")
        master = self.master()
        j = self.job(master, booking="FRA-2026")
        saved = self.call("get", f"shipments/{j['id']}")
        task = next(a for a in saved["followups"] if a["code"] == "booking")
        self.assertEqual(task["title"], ["核对并登记进口预报", "Verify and record the pre-alert"])
        p = self.plan(j, "zh")
        b = p["brief"]
        self.assertEqual(b["stage_label"], ["待预报", "Awaiting pre-alert"])
        self.assertIn("待预报", b["summary"])
        self.assertIn("已预报", b["summary"])
        self.assertIn("待预报", b["draft"])
        self.assertNotIn("订舱", b["summary"] + b["draft"])
        self.assertIn("待预报", self.assist(j, "请写一封客户进度邮件"))
        before = self.plan(j, "en")["brief"]
        self.assertEqual(before["stage_label"], ["待预报", "Awaiting pre-alert"])
        for value in [
            before["summary"],
            before["draft"],
            self.assist(j, "Draft an update for the customer", "en"),
        ]:
            self.assertIn("Awaiting pre-alert", value)
            self.assertNotIn("book", value.lower())
        now = self.advance(j, "booked")
        self.assertEqual(now["stage"], "booked")
        self.assertNotIn("loaded", now["itinerary"])
        en = self.plan(now, "en")["brief"]
        self.assertEqual(en["stage_label"], ["已预报", "Pre-alerted"])
        self.assertIn("Pre-alerted", en["summary"])
        self.assertIn("Pre-alerted", en["draft"])
        self.assertNotIn("book", en["draft"].lower())
        zh = self.plan(now, "zh")["brief"]
        self.assertEqual(zh["stage_label"], ["已预报", "Pre-alerted"])
        for value in [zh["summary"], zh["draft"]]:
            self.assertIn("已预报", value)
            self.assertNotIn("订舱", value)
            self.assertNotIn("待预报", value)
        self.assertIn("已预报", self.assist(now, "请写一封客户进度邮件"))
        self.assertIn("Pre-alerted", self.assist(now, "Draft an update for the customer", "en"))
        updated = self.call("get", f"briefs/{p['id']}/changes")
        job = next(r for r in updated["rows"] if r["kind"] == "job")
        self.assertIn("待预报", job["before"][0])
        self.assertIn("Pre-alerted", job["after"][1])
        self.assertEqual(updated["status"], "expired")

    def test_export_uses_flight_and_loose_freight_with_no_container_milestone(self):
        master = self.master()
        j = self.job(master, booking="PVG-2026")
        self.assertFalse(j["requires_boxes"])
        self.assertEqual(j["equipment"], "LOOSE")
        self.assertEqual(self.plan(j, "zh")["brief"]["stage_label"], ["待订舱", "Awaiting booking"])
        booked = self.advance(j, "booked")
        self.assertIn("已装载", self.plan(booked, "zh")["brief"]["summary"])
        loaded = self.advance(booked, "loaded")
        self.assertEqual(loaded["stage"], "loaded")
        reviewed = self.plan(loaded, "zh")["brief"]
        self.assertEqual(reviewed["stage_label"], ["已装载", "Loaded"])
        for text in (
            reviewed["draft"],
            reviewed["summary"],
            self.assist(loaded, "请草拟一封客户进度邮件"),
        ):
            self.assertIn("已装载", text)
            self.assertNotIn("装箱", text)
        denied = self.advance(loaded, "cancelled", 400)
        self.assertIn("订舱", str(denied))
        self.assertNotIn("装箱", str(denied))
        dates = self.call(
            "patch", f"consols/{master['id']}", dict(eta=self.t(96)[:10]), 400, master["version"]
        )
        self.assertIn("班期变更", str(dates))
        self.assertNotIn("船期", str(dates))
        wrong = self.call(
            "patch", f"consols/{master['id']}", dict(cutoff=self.t(96)[:10]), 400, master["version"]
        )
        self.assertIn("截止日", str(wrong))
        self.assertNotIn("截关", str(wrong))

    def test_missing_air_waybill_identifies_the_correct_roles_with_or_without_a_house(self):
        for name in ("H", ""):
            with self.subTest(house=name):
                master = self.master(mbl="")
                j = self.job(master, name, booking="Booking 76")
                booked = self.advance(j, "booked")
                loaded = self.advance(booked, "loaded")
                task = next(a for a in loaded["followups"] if a["code"] == "bills")
                self.assertIn("MAWB —", task["notes"])
                self.assertNotIn("MBL", task["notes"])
                if name:
                    self.assertIn("HAWB " + j["hbl"], task["notes"])
                    self.assertIn("分单", task["title"][0])
                else:
                    self.assertNotIn("HAWB", task["notes"])
                    self.assertEqual(task["title"], ["核对主单号", "Check master number"])

    def test_true_box_packing_is_preserved_for_container_shipments(self):
        self.route.update(mode="ocean", origin="CNSHA", destination="NLRTM")
        master = self.master(mbl="OC3870")
        j = self.job(master, booking="Ocean booking", equipment="20GP")
        self.assertTrue(j["requires_boxes"])
        booked = self.advance(j, "booked")
        self.assertIn("已装箱", self.plan(booked, "zh")["brief"]["summary"])
        self.assertIn("货柜", str(self.advance(booked, "loaded", 400)))
