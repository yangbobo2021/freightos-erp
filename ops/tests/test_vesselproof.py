# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Late proof from the line never replaces a house operation or advances a closed job."""

from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from ops.billing.models import FreightBill, JournalPage
from ops.models import Charge, Milestone, Payment, Shipment, Task
from ops.sea.models import Booking, CarrierRequest, SeaUnit, VoyageEvent

from . import test_seaprogress as workflow
from .test_oceanadvice import OceanAdviceCase


class LateCalls(OceanAdviceCase):
    check = workflow.OceanProgressTests.check
    post = workflow.OceanProgressTests.post
    loaded_import = workflow.OceanProgressTests.loaded_import
    call_at = workflow.OceanProgressTests.call_at

    def snapshot(self):
        return {
            m.__name__: list(m.objects.order_by("pk").values())
            for m in (
                Shipment,
                Milestone,
                SeaUnit,
                CarrierRequest,
                Task,
                Charge,
                FreightBill,
                Payment,
                JournalPage,
            )
        }

    def test_closed_export_adds_two_late_events_in_reverse_without_reopening_houses(self):
        # Use the same local business date for both movements, including on midnight CI runs.
        self.now = timezone.localtime().replace(hour=16, minute=0, second=0, microsecond=0)
        with patch("django.utils.timezone.now", return_value=self.now):
            self.author()
            self.lane["direction"] = "export"
            jobs = [self.job(), self.job(customer=self.other["id"])]
            r = self.confirmed(*jobs)
            unit = self.ready_unit(r)
            self.sailed(unit, jobs)
            self.arrived(unit, jobs)
            self.tally(unit)
            for j in jobs:
                self.advance(j, "delivered")
            self.move(unit, "return", 0)
            for j in jobs:
                self.advance(j, "closed")
            self.assertEqual(self.extra(r)["state"], "closed")
            self.assertFalse(VoyageEvent.objects.exists())
            before = self.snapshot()
            self.assertEqual([j["stage"] for j in before["Shipment"]], ["closed", "closed"])
            self.assertEqual([u["state"] for u in before["SeaUnit"]], ["returned"])
            self.call_at(r, "arrived", 400, at=self.when(-32))
            preview = self.act(r, "arrived", dict(at=self.when(-3), evidence="Port log 8"))[
                "preview"
            ]
            self.assertIn("仅补实船回执", str(preview))
            self.assertFalse(VoyageEvent.objects.exists())
            self.assertEqual(before, self.snapshot())
            arrival = preview["options"][0]["values"]
            prior_departure = self.call_at(r, at=self.when(-1))
            self.post(r, arrival)
            self.assertEqual(VoyageEvent.objects.get().stage, "arrived")
            self.call_at(r, "arrived", 400, at=self.when(-3))
            self.call_at(r, "sailed", 400, at=self.when(-1))
            self.call_at(r, "sailed", 400, at=self.when(-3))
            # The booking version has changed since this preview was signed.
            self.post(r, prior_departure, 400)
            self.assertEqual(VoyageEvent.objects.count(), 1)
            self.post(r, self.call_at(r, at=self.when(-7), evidence="Carrier log 2"))
            self.call_at(r, status=400, at=self.when(-7))
            self.assertEqual(before, self.snapshot())
            self.assertEqual(self.extra(r)["state"], "closed")
            self.assertEqual(Booking.objects.get().state, "closed")
            dep, arr = VoyageEvent.objects.order_by("at")
            for event, key, hrs, proof in [
                (dep, "departed", 7, "Carrier log 2"),
                (arr, "arrived", 3, "Port log 8"),
            ]:
                self.assertEqual(
                    (event.stage, event.evidence, event.at),
                    (key, proof, self.now - timedelta(hours=hrs)),
                )
                self.assertEqual(event.booking_id, r["id"])
                self.assertEqual(event.shipments, sorted(j["id"] for j in jobs))
            data = self.call("get", "performance", dict(report="sailings", by="arrival"))
            self.assertEqual(data["current"]["count"], 1)
            self.assertEqual(data["current"]["measures"]["dep_recorded"]["value"], "1")
            self.assertEqual(data["current"]["measures"]["arr_recorded"]["value"], "1")

    def test_received_import_requires_the_time_to_match_every_house_and_box(self):
        r, jobs = self.loaded_import()
        self.post(r, self.call_at(r))
        self.move(self.where(SeaUnit.objects.get()), "land", -7)
        for job in jobs:
            self.advance(job, "arrived", occurred_on=self.atday(-7))
        self.assertEqual(self.extra(r)["state"], "received")
        frozen = self.snapshot()
        self.call_at(r, "arrived", 400, at=self.when(-3))
        self.call_at(r, "arrived", 400, at=self.when(-31))
        self.call_at(r, "arrived", 400, vessel="Other")
        self.call_at(r, "arrived", 400, port="USLAX")
        self.call_at(r, "arrived", 400, voyage="NW88")
        self.assertFalse(VoyageEvent.objects.filter(stage="arrived").exists())
        self.post(r, self.call_at(r, "arrived", at=self.when(-7)))
        self.assertEqual(frozen, self.snapshot())
        self.assertEqual(self.extra(r)["state"], "received")
        self.assertEqual(
            VoyageEvent.objects.get(stage="arrived").shipments, sorted(j["id"] for j in jobs)
        )
