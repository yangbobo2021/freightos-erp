# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.air.models import AirIncident, House, Packing
from ops.models import Role, Task

from .air import GroundCase


class GroundTests(GroundCase):
    def test_credentials_for_shipper_carrier_and_acceptance(self):
        f = self.setup_file()
        today = timezone.localdate()
        values = {
            "customer": self.customer["id"],
            "shipper": "Sail",
            "issuer": "Carrier",
            "reference": "QA-197",
            "origin": "PVG",
            "valid_from": str(today - timedelta(days=2)),
            "valid_until": str(today + timedelta(days=5)),
        }
        c = self.add("air-credentials", values)
        self.review(code=400, credential=c["id"])
        self.receipt(c, "verify")
        for seq, bad in enumerate(
            [
                {"origin": "HKG"},
                {"shipper": "Other"},
                {"valid_from": str(today + timedelta(days=4))},
            ]
        ):
            invalid = self.add("air-credentials", {**values, "reference": "TEST" + str(seq), **bad})
            self.receipt(invalid, "verify")
            self.review(code=400, credential=invalid["id"])
        self.review(credential=c["id"], shared_receipt="Receipt-22")
        self.assertEqual(House.objects.get().shared_receipt, "Receipt-22")
        order = self.history([self.flight(at=-10, eta=-2)])
        self.packed(order)
        self.receipt(c, "withdraw")
        self.receipt(order, "receive", -12, 400)
        self.review(code=400)
        current = self.add("air-credentials", {**values, "reference": "QA-replacement"})
        self.receipt(current, "verify")
        self.review(credential=current["id"])
        self.receipt(order, "receive", -12)
        self.assertIn("已收运", str(self.view(order)))
        self.assertIn("Sail", str(self.view(f)))

    def test_pack_units_across_houses_enforce_volume_seals_and_return(self):
        file = self.setup_file(2)
        flight = self.flight(at=-10, eta=-2)
        other = self.flight("PN77", at=-10, eta=-2)
        order = self.history([flight])
        for row in self.allocations:
            self.review(row["house"])
        self.advance("booked")
        a = self.unit(flight, gross_limit="200")
        self.unit(other, code=400)
        b = self.unit(flight, "AKE87654XY", cube_limit="1.199")
        x = self.unit(other, "AKE11111XY")
        loads = self.extra(order)["loads"]
        tight = self.unit(flight, "AKE11112XY", gross_limit="199.999", cube_limit="3")
        nofit = self.act(order, "propose", {"loose": False})
        self.assertEqual(nofit["preview"]["options"], [])
        candidate = self.act(order, "propose")["preview"]["options"][0]["values"]
        parts = candidate["packing"]
        self.assertEqual({r["unit"] for r in parts}, {str(a["id"]), "loose"})
        (on_unit,) = [r for r in parts if r["unit"] == str(a["id"])]
        (loose,) = [r for r in parts if r["unit"] == "loose"]
        for rows in [
            parts[:1],
            [parts[0], parts[0]],
            [on_unit, {**loose, "unit": str(a["id"])}],
            [{**on_unit, "unit": str(b["id"])}, loose],
            [{**on_unit, "unit": str(x["id"])}, loose],
            [{**on_unit, "unit": str(tight["id"])}, loose],
        ]:
            self.act(order, "pack", {"packing": rows, "receipt": "M"}, 400)
            self.assertFalse(Packing.objects.exists())
        self.act(order, "pack", {**candidate, "receipt": "Packed"})
        self.assertEqual(self.extra(a)["pieces"], 12)
        self.receipt(order, "cancel", code=400)
        self.receipt(order, "receive", -12)
        self.advance("loaded")
        self.advance("cleared")
        self.receipt(order, "depart", -10, 400)
        self.act(a, "seal", {"seal": "S-101"})
        self.receipt(order, "unpack", code=400)
        self.receipt(order, "depart", -10)
        self.advance("departed")
        self.receipt(a, "unseal", code=400)
        self.receipt(a, "return", code=400)
        self.receipt(order, "arrive", -2, 400, tallies=[{"load": loads[0]["id"], "pieces": 1}])
        self.assertFalse(AirIncident.objects.exists())
        self.receipt(order, "arrive", -2)
        self.receipt(a, "return", code=400)
        self.advance("arrived", code=400)
        self.receipt(order, "handover")
        self.advance("arrived")
        self.receipt(a, "return")
        self.unit(other)
        self.assertEqual(self.extra(a)["state"], "returned")
        self.receipt(file, "reconcile", received=self.t(-1))

    def test_split_import_short_landed_damage_and_release(self):
        self.route["direction"] = "import"
        self.route["origin"] = "DEFRA"
        self.route["destination"] = "CNPVG"
        file = self.setup_file()
        first = self.flight("PN9", "FRA", "PVG", -28, -17)
        next_f = self.flight("PN12", "FRA", "PVG", -14, -5)
        self.review()
        allocation = {
            "pieces": 5,
            "weight": "50",
            "volume": "0.5",
            "house": self.allocations[0]["house"],
        }
        o = self.history([first], allocations=[allocation])
        self.advance("booked", code=400)
        self.act(
            file,
            "request",
            self.book_data([next_f], "N", allocations=[{**allocation, "pieces": 7}]),
            400,
        )
        remaining = self.extra(file)["houses"][0]["remaining"]
        self.assertEqual(remaining["pieces"], 7)
        next_order = self.history(
            [next_f], "NEXT", allocations=[{**remaining, "house": allocation["house"]}]
        )
        self.advance("booked", at=-30)
        self.finish(o, -28, -17)
        self.receipt(file, "reconcile", code=400, received=self.t(-1))
        self.advance("departed", code=400)
        self.packed(next_order)
        self.receipt(next_order, "receive", -15)
        self.receipt(next_order, "depart", -14)
        self.advance("departed", at=-14)
        load = self.extra(next_order)["loads"][0]["id"]
        self.receipt(
            next_order,
            "arrive",
            -5,
            tallies=[dict(load=load, pieces=4, affected=1, condition="damage")],
        )
        self.receipt(next_order, "handover", code=400)
        self.advance("arrived", code=400)
        shortage = AirIncident.objects.get(kind="short")
        damage = AirIncident.objects.get(kind="damage")
        self.assertEqual(shortage.pieces, 3)
        self.assertEqual(damage.pieces, 1)
        self.assertNotEqual(damage.task_id, shortage.task_id)
        for issue in (shortage, damage):
            self.assertEqual(issue.hop.flight.code, "PN12")
            self.assertEqual(issue.house.shipment_id, self.jobs[0]["id"])
            t = issue.task
            self.assertTrue(t.managed)
            self.assertIsNone(t.completed_at)
            self.assertEqual(t.shipment_id, issue.house.shipment_id)
            self.assertEqual(t.owner.user_id, self.owner.pk)
            self.assertEqual(t.owner.workspace_id, self.workspace.pk)
            self.assertEqual(t.priority, "high")
            self.assertEqual(t.due_on, timezone.localdate())
            self.assertIn("PN12", t.notes)
            self.assertEqual(t.work_link, f"/work/air-incidents/{issue.pk}")
        self.call("post", f"tasks/{shortage.task_id}/complete", {"resolution": "early"}, 400, 1)

        def item(r):
            return {"link": f"/work/air-incidents/{r.pk}"}

        def recovered(pieces):
            trace = self.call("get", f"shipments/{self.jobs[0]['id']}/air-trace")
            self.assertEqual(
                trace["totals"],
                dict(
                    assigned=12,
                    untallied=0,
                    received=9,
                    recovered=pieces,
                    lost=0,
                    missing=3 - pieces,
                    recorded=9 + pieces,
                    open=1 if pieces == 3 else 2,
                ),
            )
            by_id = {issue["id"]: issue for issue in trace["issues"]}
            self.assertEqual(set(by_id), {shortage.pk, damage.pk})
            partial = by_id[shortage.pk]
            self.assertEqual((partial["recovered"], partial["outstanding"]), (pieces, 3 - pieces))
            self.assertEqual(partial["task"]["id"], shortage.task_id)
            self.assertEqual(bool(partial["task"]["completed"]), pieces == 3)
            self.assertEqual(partial["state"], "closed" if pieces == 3 else "open")
            self.assertEqual(
                [h["pieces"] for h in partial["history"]],
                [2, 1] if pieces == 3 else [2] if pieces else [],
            )
            self.assertEqual(by_id[damage.pk]["task"]["id"], damage.task_id)
            self.assertIsNone(by_id[damage.pk]["task"]["completed"])
            self.assertEqual(by_id[damage.pk]["state"], "open")
            self.assertEqual(
                Task.objects.get(pk=shortage.task_id).completed_at is not None, pieces == 3
            )
            self.assertIsNone(Task.objects.get(pk=damage.task_id).completed_at)

        self.receipt(item(shortage), "recover", -6, 400, pieces=2)
        recovered(0)
        self.receipt(item(shortage), "recover", -4, pieces=2)
        recovered(2)
        self.receipt(item(shortage), "recover", -3, 400, pieces=2)
        recovered(2)
        self.receipt(item(shortage), "recover", -3, pieces=1)
        recovered(3)
        shortage.task.refresh_from_db()
        damage.task.refresh_from_db()
        self.assertIsNotNone(shortage.task.completed_at)
        self.assertIsNone(damage.task.completed_at)
        self.use(self.member(Role.WAREHOUSE), self.workspace)
        self.receipt(item(damage), "resolve", -3, 403)
        self.use(self.owner, self.workspace)
        self.receipt(item(damage), "resolve", -3)
        self.assertFalse(
            Task.objects.filter(source__startswith="air-incident-", completed_at=None).exists()
        )
        self.receipt(next_order, "handover")
        self.advance("arrived", at=-3)
        self.receipt(file, "reconcile", code=400, received=self.t(-4))
        self.receipt(file, "reconcile", received=self.t(-2))
        release = dict(house=allocation["house"], release_to="Kim")
        self.receipt(file, "release", -1, 400, **release)
        self.advance("cleared", at=-2)
        self.advance("delivered", code=400)
        self.receipt(file, "release", -1, **release)
        house = House.objects.get()
        self.assertEqual(house.release_to, "Kim")
        self.assertEqual(house.receipt, "Reference release")
        self.assertEqual(house.released_at, self.base - timedelta(hours=1))
        self.advance("delivered")
        self.receipt(file, "release", -1, 400, **release)
        self.assertEqual(self.view(file)["state"]["tone"], "released")

    def test_short_shipped_rebook_and_trace_recovery(self):
        file = self.setup_file(direct=True)
        self.review()
        f = self.flight(at=-27, eta=-15)
        next_f = self.flight("PN55", at=-13, eta=-2)
        order = self.history([f])
        self.advance("booked")
        load = self.extra(order)["loads"][0]["id"]
        incident = self.receipt(
            order, "offload", -30, load=load, pieces=3, volume="0.3", weight="30"
        )
        self.assertEqual(self.extra(incident)["pieces"], 3)
        self.assertEqual(self.extra(f)["remaining"]["pieces"], 15)
        path = f"shipments/{self.jobs[0]['id']}/air-trace"
        waiting = self.call("get", path)
        self.assertTrue(waiting["direct"])
        self.assertEqual(waiting["label"], self.master_row["mbl"])
        self.assertEqual(waiting["mawb"], self.master_row["mbl"])
        self.assertEqual([r["kind"] for r in waiting["issues"]], ["offload"])
        self.assertEqual(waiting["totals"]["assigned"], 9)
        self.assertEqual(waiting["totals"]["open"], 1)
        opened = AirIncident.objects.get(pk=incident["id"])
        self.assertEqual(opened.house.shipment_id, self.jobs[0]["id"])
        first_task = opened.task_id
        first_number = opened.task.number
        owner = opened.task.owner_id
        self.assertEqual(first_task, waiting["issues"][0]["task"]["id"])
        self.assertEqual(first_number, waiting["issues"][0]["task"]["number"])
        self.assertEqual(opened.task.shipment_id, self.jobs[0]["id"])
        self.assertIsNotNone(opened.task.owner_id)
        self.assertEqual(opened.task.due_on, timezone.localdate())
        self.assertIsNone(opened.task.completed_at)
        self.assertEqual(opened.state, "open")
        self.assertIsNone(opened.recovery_id)
        self.assertIsNone(waiting["totals"]["received"])
        self.finish(order, -27, -15)
        self.advance("loaded", code=400)
        self.receipt(incident, "match", -1, 400, booking=order["id"])

        def check_task(*, completed=False):
            opened.refresh_from_db()
            self.assertEqual(opened.task_id, first_task)
            task = Task.objects.get(pk=first_task)
            self.assertEqual(task.shipment_id, self.jobs[0]["id"])
            self.assertEqual(task.number, first_number)
            self.assertEqual(task.owner_id, owner)
            self.assertEqual(task.completed_at is not None, completed)
            self.assertEqual(opened.state, "closed" if completed else "open")
            if not completed:
                self.assertIsNone(opened.recovery_id)
            self.assertEqual(
                list(
                    Task.objects.filter(
                        workspace=task.workspace, work_link=f"/work/air-incidents/{incident['id']}"
                    ).values_list("id", flat=True)
                ),
                [first_task],
            )

        check_task()
        replacement = self.history(
            [next_f],
            "PN55B",
            allocations=[
                {
                    "house": self.allocations[0]["house"],
                    "pieces": 3,
                    "weight": "30",
                    "volume": "0.3",
                }
            ],
        )
        self.receipt(incident, "match", -1, 400, booking=replacement["id"])
        check_task()
        self.finish(replacement, -13, -2)
        self.receipt(file, "reconcile", code=400, received=self.t(-1))
        check_task()
        self.receipt(incident, "match", -1, booking=replacement["id"])
        actual = self.call("get", path)
        self.assertEqual(
            actual["totals"],
            dict(
                assigned=12,
                untallied=0,
                received=12,
                recovered=0,
                lost=0,
                missing=0,
                recorded=12,
                open=0,
            ),
        )
        self.assertEqual([b["pieces"] for b in actual["batches"]], [9, 3])
        self.assertEqual([b["sectors"][0]["tally"]["pieces"] for b in actual["batches"]], [9, 3])
        (issue,) = actual["issues"]
        self.assertEqual(
            (
                issue["id"],
                issue["booking"],
                issue["flight"],
                issue["recovery"]["id"],
                issue["state"],
            ),
            (incident["id"], order["id"], "PN001", replacement["id"], "closed"),
        )
        self.assertEqual(issue["task"]["id"], first_task)
        self.assertEqual(issue["task"]["number"], first_number)
        self.assertTrue(issue["task"]["completed"])
        check_task(completed=True)
        self.assertEqual(opened.recovery_id, replacement["id"])
        self.receipt(file, "reconcile", received=self.t(-0.5))
        self.assertEqual(self.extra(incident)["state"], "closed")

    def test_actual_misconnection_rebooks_only_unflown_leg(self):
        self.setup_file(direct=True)
        self.review()
        f = self.flight("PN10", "PVG", "DOH", -32, -24)
        onward = self.flight("PN11", "DOH", "FRA", -20, -13)
        late = self.flight("PN12", "DOH", "FRA", -12, -5)
        order = self.history([f, onward])
        self.finish(order, -32, -21)
        segments = self.extra(order)["segments"]
        self.assertTrue(self.extra(order)["review"])
        self.receipt(order, "check", code=400)
        self.act(order, "pack", {"receipt": "PACK"}, 400)
        self.receipt(order, "replace", flights=[{"flight": late["id"]}], recorded=True)
        self.assertEqual(self.extra(order)["segments"][0], segments[0])
        self.assertEqual(self.extra(order)["segments"][1]["flight"], late["id"])
        self.packed(order)
        self.receipt(order, "receive", -22, 400)
        self.receipt(order, "receive", -14)
        self.receipt(order, "depart", -12)
        self.receipt(order, "arrive", -5)
        self.receipt(order, "handover")
        self.assertEqual(self.extra(order)["state"], "arrived")
