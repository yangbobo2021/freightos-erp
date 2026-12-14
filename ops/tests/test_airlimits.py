# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Allocation, deadlines and offloads when two files share part of a journey."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from ops.air.models import AirIncident, AirLoad, Flight, Hop, Packing
from ops.models import Task

from .air import AirCase, GroundCase
from .packets import ArrivalCase


class SharedEquipment(GroundCase):
    def test_two_masters_compete_for_weight_and_cube_on_one_uld(self):
        self.setup_file()
        self.review()
        flight = self.flight("PN411", at=-11, eta=-3)
        first = self.history([flight], "First group")
        self.setup_file()
        self.review()
        second = self.history([flight], "Second group")
        unit = self.unit(flight, gross_limit="260", cube_limit="1.8")
        code = str(unit["id"])

        def propose(row):
            return self.act(row, "propose", {"loose": False})["preview"]["options"]

        before = propose(second)[0]["values"]
        initial = propose(first)[0]["values"]
        self.assertEqual([p["unit"] for p in initial["packing"]], [code])
        self.assertEqual([p["unit"] for p in before["packing"]], [code])
        self.act(first, "pack", dict(initial, receipt="First reference"))
        self.assertEqual(self.extra(unit)["pieces"], 12)
        (old,) = list(Packing.objects.values())
        self.assertEqual(old["unit_id"], unit["id"])
        self.assertEqual(old["load_id"], AirLoad.objects.get(booking_id=first["id"]).pk)
        self.assertEqual(propose(second), [])
        self.act(second, "pack", dict(before, receipt="Obsolete reference"), 409)
        load = AirLoad.objects.get(booking_id=second["id"])
        self.assertNotEqual(
            load.house.file_id, AirLoad.objects.get(pk=old["load_id"]).house.file_id
        )

        def attempt(weight, cube, status):
            rows = [
                dict(load=str(load.pk), unit=code, pieces=6, weight=weight, volume=cube),
                dict(
                    load=str(load.pk),
                    unit="loose",
                    pieces=6,
                    weight=str(120 - Decimal(weight)),
                    volume=str(Decimal("1.2") - Decimal(cube)),
                ),
            ]
            result = self.act(second, "pack", dict(packing=rows, receipt="Partial load"), status)
            if status == 400:
                self.assertIn("集装器重量或体积超过登记余量", str(result))
                self.assertEqual(list(Packing.objects.values()), [old])
                self.assertEqual(self.extra(unit)["pieces"], 12)

        attempt("60.001", "0.600", 400)
        attempt("60.000", "0.601", 400)
        attempt("60.000", "0.600", 200)
        self.assertEqual(Packing.objects.filter(pk=old["id"]).values().get(), old)
        self.assertEqual(self.extra(unit)["pieces"], 18)
        self.assertEqual(
            list(
                Packing.objects.filter(load=load, active=True)
                .order_by("pk")
                .values_list("unit_id", "pieces", "weight", "volume")
            ),
            [
                (unit["id"], 6, Decimal("60"), Decimal("0.6")),
                (None, 6, Decimal("60"), Decimal("0.6")),
            ],
        )
        self.assertEqual(Packing.objects.filter(active=True).count(), 3)
        self.receipt(second, "unpack")
        self.assertEqual(self.extra(unit)["pieces"], 12)
        self.assertEqual(list(Packing.objects.filter(active=True).values()), [old])
        self.assertEqual(propose(second), [])
        self.receipt(first, "unpack")
        self.assertEqual(self.extra(unit)["pieces"], 0)
        self.assertFalse(Packing.objects.filter(active=True).exists())
        self.assertEqual(Packing.objects.filter(active=False).count(), 3)
        renewed = propose(second)[0]["values"]
        self.assertEqual([p["unit"] for p in renewed["packing"]], [code])
        self.act(second, "pack", dict(renewed, receipt="Reallocated to new master"))
        latest = Packing.objects.get(active=True)
        self.assertEqual((latest.load_id, latest.unit_id, latest.pieces), (load.pk, unit["id"], 12))
        self.assertEqual(self.extra(unit)["pieces"], 12)

    def test_second_house_offload_and_recovery_leave_first_waybill_untouched(self):
        self.setup_file(2)
        for allocation in self.allocations:
            self.review(allocation["house"])
        f = self.flight("PN341", at=-27, eta=-15)
        next_f = self.flight("PN345", at=-13, eta=-2)
        order = self.history([f])
        left, right = (
            AirLoad.objects.filter(booking_id=order["id"]).select_related("house").order_by("pk")
        )
        self.assertEqual(
            [left.house.shipment_id, right.house.shipment_id], [j["id"] for j in self.jobs]
        )
        before = AirLoad.objects.filter(pk=left.pk).values().get()
        piece = dict(pieces=4, weight="40", volume="0.4")
        case = self.receipt(order, "offload", -30, load=right.pk, **piece)
        issue = AirIncident.objects.get()
        task = issue.task_id
        self.assertEqual(
            (issue.pk, issue.house_id, issue.task.shipment_id),
            (case["id"], right.house_id, self.jobs[1]["id"]),
        )
        self.assertIsNone(issue.task.completed_at)
        right.refresh_from_db()
        self.assertEqual(
            (right.pieces, right.weight, right.volume), (8, Decimal("80"), Decimal("0.8"))
        )
        self.assertEqual(self.extra(f)["remaining"]["pieces"], 4)
        self.assertEqual(AirLoad.objects.filter(pk=left.pk).values().get(), before)

        def trace(i):
            return self.call("get", f"shipments/{self.jobs[i]['id']}/air-trace")

        a, b = trace(0), trace(1)
        self.assertEqual(a["totals"]["assigned"], 12)
        self.assertEqual(a["issues"], [])
        self.assertEqual(b["totals"]["assigned"], 8)
        self.assertEqual([x["task"]["id"] for x in b["issues"]], [task])
        self.finish(order, -27, -15)
        replacement = self.history(
            [next_f], "PN345B", allocations=[dict(piece, house=right.house_id)]
        )
        self.finish(replacement, -13, -2)
        self.receipt(case, "match", -1, booking=replacement["id"])
        a, b = trace(0), trace(1)
        self.assertEqual(a["issues"], [])
        self.assertEqual([(v["id"], v["pieces"]) for v in a["batches"]], [(order["id"], 12)])
        self.assertEqual(
            [(v["id"], v["pieces"]) for v in b["batches"]],
            [(order["id"], 8), (replacement["id"], 4)],
        )

        def arrivals(row):
            result = []
            for batch in row["batches"]:
                self.assertEqual(len(batch["sectors"]), 1)
                step = batch["sectors"][0]
                self.assertTrue(step["final"])
                self.assertIsNotNone(step["tally"])
                result.append(
                    (
                        batch["id"],
                        step["flight"],
                        step["code"],
                        step["tally"]["expected"],
                        step["tally"]["pieces"],
                    )
                )
            return result

        self.assertEqual(arrivals(a), [(order["id"], f["id"], "PN341", 12, 12)])
        self.assertEqual(
            arrivals(b),
            [
                (order["id"], f["id"], "PN341", 8, 8),
                (replacement["id"], next_f["id"], "PN345", 4, 4),
            ],
        )
        for row in (a, b):
            self.assertEqual(
                (
                    row["totals"]["recorded"],
                    row["totals"]["received"],
                    row["totals"]["recovered"],
                    row["totals"]["open"],
                ),
                (12, 12, 0, 0),
            )
        issue.refresh_from_db()
        self.assertEqual(
            (issue.house_id, issue.recovery_id, issue.task_id, issue.state),
            (right.house_id, replacement["id"], task, "closed"),
        )
        self.assertIsNotNone(Task.objects.get(pk=task).completed_at)
        self.assertFalse(
            Task.objects.filter(
                shipment_id=self.jobs[0]["id"], source__startswith="air-incident-"
            ).exists()
        )


class PendingProof(AirCase):
    def test_scheduled_flight_needs_confirmation_and_clear_review_before_reminder(self):
        self.setup_file()
        row = self.flight("PN711", at=2, eta=12)
        order = self.book([row])
        hop = Hop.objects.get(booking_id=order["id"])
        cutoff = self.base + timedelta(hours=1)
        self.assertEqual(hop.flight.cutoff, cutoff)

        def query(state, review, due):
            with patch("django.utils.timezone.now", return_value=cutoff):
                info = self.call("get", f"shipments/{self.jobs[0]['id']}")
            (batch,) = info["air_plan"]["batches"]
            self.assertEqual((batch["state"], batch["review"]), (state, review))
            self.assertEqual(batch["flights"][0]["status"], "scheduled")
            actions = [a["code"] for a in info["followups"] if a["code"].startswith("air-proof-")]
            if due:
                self.assertIsNotNone(batch["proof"])
                self.assertEqual(batch["proof"]["hop"], hop.pk)
                self.assertEqual(batch["proof"]["kind"], "accept")
                self.assertEqual(actions, [f"air-proof-accept-{hop.pk}"])
            else:
                self.assertIsNone(batch["proof"])
                self.assertEqual(actions, [])

        query("requested", False, False)
        self.act(order, "accept", dict(evidence="Original accepted"))
        query("confirmed", False, True)
        change = self.act(
            row, "impact", dict(operation="reschedule", arrive=self.t(17), evidence="New arrival")
        )["preview"]["options"][0]["values"]
        self.act(row, "apply", change)
        query("confirmed", True, False)
        self.act(order, "check", dict(evidence="New arrival verified"))
        query("confirmed", False, True)


class PairedProof(ArrivalCase, AirCase):
    def transfer_source(self):
        self.setup_file()
        return "consol", self.master_row["id"]

    def test_partner_and_local_on_one_flight_have_different_acceptance_deadlines(self):
        origin = self.flight("PN650", at=1, eta=13)
        self.book([origin], recorded=True, confirmation="Origin line")
        transfer = self.publish(self.draft())
        known = self.flight("PN650", at=1, eta=13)
        flight = Flight.objects.get(pk=known["id"])
        self.assertLess(flight.cutoff, flight.depart)
        selection = self.read(transfer, method="air")
        self.assertEqual(selection["transport"]["existing"], 1)
        self.receive(transfer, selection, method="air", checked=True)
        partner = Hop.objects.get(flight=flight)
        remote_job = AirLoad.objects.get(booking=partner.booking).house.shipment_id
        self.assertTrue(partner.partner)
        self.customer = self.branch
        self.setup_file()
        other = self.book([known], recorded=True, confirmation="Own account")
        local = Hop.objects.get(booking_id=other["id"])
        self.assertEqual((local.flight_id, local.partner), (flight.pk, False))
        local_job = self.jobs[0]["id"]
        self.assertNotEqual(remote_job, local_job)

        def at(moment, job):
            with patch("django.utils.timezone.now", return_value=moment):
                row = self.call("get", f"shipments/{job}")
            (batch,) = row["air_plan"]["batches"]
            self.assertEqual(batch["flights"][0]["id"], flight.pk)
            expected = [f"air-proof-accept-{batch['proof']['hop']}"] if batch["proof"] else []
            self.assertEqual(
                [a["code"] for a in row["followups"] if a["code"].startswith("air-proof-")],
                expected,
            )
            return batch["proof"]

        tick = timedelta(microseconds=1)
        for job in (local_job, remote_job):
            self.assertIsNone(at(flight.cutoff - tick, job))

        def check(observed, hop, stamp):
            self.assertIsNotNone(observed)
            self.assertEqual(
                (observed["kind"], observed["hop"], observed["flight"], observed["code"]),
                ("accept", hop.pk, flight.pk, "PN650"),
            )
            self.assertEqual(
                observed["at"],
                stamp.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M %z"),
            )

        for t in (flight.cutoff, flight.depart - tick):
            check(at(t, local_job), local, flight.cutoff)
            self.assertIsNone(at(t, remote_job))
        check(at(flight.depart, remote_job), partner, flight.depart)
        check(at(flight.depart, local_job), local, flight.cutoff)
