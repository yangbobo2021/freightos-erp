# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Container, Role, Task
from ops.sea.loads import check_digit
from ops.sea.models import GrossMass, SeaClaim, SeaUnit, Stuffing

from .containers import BoxCase


class ContainerTests(BoxCase):
    def test_fcl_identifier_tare_unique_assignment_and_cancellation_gates(self):
        self.assertEqual(check_digit("CSQU305438"), "3")
        j = self.job(n=10, equipment="20GP", quantity=2)
        r = self.confirmed(j, service="fcl", slots=2)
        part = self.extra(r)["references"][0]
        self.box(r, code="CSQU3054385", part=part, status=400)
        self.box(r, part=part, tare=0, status=400)
        other_code = "CSQU305439" + check_digit("CSQU305439")
        first = self.create("containers", dict(shipment=j["id"], code=other_code))
        existing = self.create("containers", dict(shipment=j["id"], code="CSQU3054383"))
        other = self.box(r, code=other_code, part=part, cube_limit=6)
        self.assertEqual(self.extra(other)["container"], first["id"])
        self.fill(other)
        self.seal(other)
        self.advance(j, "loaded", 400)
        u = self.box(r, code="csqu 305438-3", part=part)
        self.assertEqual(self.extra(u)["container"], existing["id"])
        self.call(
            "post",
            f"containers/{existing['id']}/release",
            dict(reason="bypass"),
            400,
            existing["version"],
        )
        self.call(
            "patch", f"containers/{existing['id']}", dict(seal="bypass"), 400, existing["version"]
        )
        self.act(r, "cancel", dict(at=self.when(), evidence="Cancel"), 400)
        self.act(u, "void", dict(evidence="Discrepancy"))
        self.assertFalse(Container.objects.filter(returned=True).exists())
        self.assertEqual(SeaUnit.objects.get(pk=u["id"]).state, "void")
        u = self.box(r, part=part)
        self.assertEqual(self.extra(u)["container"], existing["id"])
        self.fill(u)
        self.act(u, "void", dict(evidence="Incorrect assignment"), 400)
        self.act(
            u, "unpack", dict(row=self.extra(u)["items"][0], at=self.when(-21), evidence="Recount")
        )
        self.assertEqual(self.extra(u)["total"]["packages"], 0)
        self.assertEqual(Stuffing.objects.exclude(voided="").get().unit_id, u["id"])
        self.fill(u)
        self.act(u, "seal", dict(at=self.when(-20), seal="SEAL-02", evidence="Second box"))
        for unit, box, code, seal, pieces in (
            (other, first, other_code, "SEAL-01", 6),
            (u, existing, "CSQU3054383", "SEAL-02", 4),
        ):
            details = self.extra(unit)
            self.assertEqual(details["container"], box["id"])
            self.assertEqual(details["total"]["packages"], pieces)
            saved = Container.objects.get(pk=box["id"])
            self.assertEqual((saved.shipment_id, saved.code, saved.seal), (j["id"], code, seal))
            actual = SeaUnit.objects.get(pk=unit["id"])
            self.assertEqual(
                (actual.container_id, actual.code, actual.seal), (box["id"], code, seal)
            )
            linked = self.call("get", "related/containers/" + str(box["id"]))
            (related,) = (x["records"] for x in linked if x["slug"] == "sea-units")
            self.assertIn(unit["link"], {x["to"] for x in related})
            other_unit = other if unit is u else u
            self.assertNotIn(other_unit["link"], {x["to"] for x in related})
        self.advance(j, "loaded")

    def test_cross_container_split_and_stale_allocation_with_cargo_rows(self):
        j = self.job(n=10)
        cargo = self.create(
            "cargo",
            dict(
                shipment=j["id"],
                category="general",
                country="CN",
                goods="Lights",
                packages=10,
                weight=500,
                volume=10,
                package_type="CTN",
            ),
        )
        r = self.confirmed(j, slots=2, max_volume=6, max_weight=355)
        a = self.box(r)
        second = "CSQU305439"
        self.box(r, status=409)
        b = self.box(r, second + check_digit(second))
        self.assertEqual(self.plan(a, False), [])
        suggestion = self.plan(b)[0]["values"]
        self.assertEqual(suggestion["items"][0]["packages"], 6)
        self.fill(a)
        self.act(b, "pack", dict(suggestion, at=self.when(-21), evidence="Stale packing"), 409)
        self.call("patch", f"cargo/{cargo['id']}", dict(goods="Changed"), 400, cargo["version"])
        self.assertEqual(
            self.extra(a)["total"], dict(slots=0, packages=6, weight="300", volume="6")
        )
        self.seal(a)
        self.advance(j, "loaded", 400)
        self.fill(b)
        self.assertEqual(
            self.extra(b)["total"], dict(slots=0, packages=4, weight="200", volume="4")
        )
        actual = []
        for box in (a, b):
            (row,) = self.extra(box)["items"]
            saved = Stuffing.objects.get(pk=row, voided="")
            actual.append(
                (
                    saved.unit_id,
                    saved.line_id,
                    saved.part.shipment_id,
                    saved.packages,
                    saved.weight,
                    saved.volume,
                )
            )
        self.assertEqual(
            actual,
            [
                (a["id"], cargo["id"], j["id"], 6, 300, 6),
                (b["id"], cargo["id"], j["id"], 4, 200, 4),
            ],
        )
        self.assertEqual(
            tuple(sum(col) for col in list(zip(*actual, strict=True))[3:]), (10, 500, 10)
        )
        self.assertFalse(self.plan(b))
        self.seal(b)
        self.advance(j, "loaded")
        self.advance(j, "cleared")
        self.advance(j, "departed", 400)
        self.assertEqual(Stuffing.objects.count(), 2)

    def test_verified_mass_revisions_variance_and_both_recipients(self):
        j = self.job()
        r = self.confirmed(j)
        u = self.box(r)
        self.fill(u)
        self.weigh(u, 2250, 400)
        self.seal(u)
        self.weigh(u, 2251, 400, variance="Difference")
        self.weigh(u, 30001, 400, method="packed", variance="Scale")
        self.weigh(u, 3001, 400, method="packed", variance="Over booking limit")
        self.weigh(u, 2251, 400, method="packed")
        self.weigh(u, 2251, method="packed", variance="Scale uncertainty")
        self.assertEqual(self.extra(u)["vgm"], "review")
        self.acknowledgments(u, 400)
        self.act(u, "review-mass", dict(evidence="Self"), 400)
        self.use(self.member(Role.MANAGER), self.workspace)
        self.act(u, "review-mass", dict(evidence="Checked re-weighing"))
        self.acknowledgments(u)
        self.act(u, "void-mass", dict(evidence="Replaced file after correction"))
        self.assertIsNone(self.extra(u)["vgm"])
        self.move(u, "gate", -16)
        self.move(u, "board", -13, 400)
        self.weigh(u, 2250)
        self.acknowledgments(u, 400, terminal_at=self.when(-21))
        self.acknowledgments(u)
        self.assertEqual(GrossMass.objects.count(), 2)
        self.assertEqual(GrossMass.objects.get(status="accepted").kg, 2250)
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.move(u, "board", -17, 400)
        self.move(u, "board", -13)
        self.act(u, "void-mass", dict(evidence="Too late"), 400)

    def test_cross_house_outturn_shortage_and_damage_workflow(self):
        a, b = self.job(), self.job(customer=self.other["id"])
        r = self.confirmed(a, b)
        unit = self.ready_unit(r)
        self.assertEqual(self.extra(unit)["total"]["packages"], 10)
        self.assertEqual(len(self.view(unit)["content"]["prints"]), 1)
        self.sailed(unit, [a, b])
        self.assertEqual(self.call("get", "overview")["boxes"], 1)
        self.advance(b, "arrived", 400)
        self.arrived(unit, [a, b])
        self.advance(a, "delivered", 400)
        items = self.extra(unit)["items"]
        self.act(
            unit,
            "receive",
            dict(
                at=self.when(),
                evidence="Dest receipt",
                items=[
                    dict(row=items[0], received=4, damaged=1, discharge="Short"),
                    dict(row=items[1], received=5, damaged=0, discharge="OK"),
                ],
            ),
        )
        self.assertEqual(self.extra(unit)["state"], "stripped")
        row = SeaClaim.objects.get()
        self.assertTrue(row.task.managed)
        j = {"id": row.item.part.shipment_id}
        self.advance(j, "delivered", 400)
        self.move(unit, "return", 0, 400)
        claim = {"link": f"/work/sea-claims/{row.pk}"}
        outcome = dict(action="recovered", at=self.when(), evidence="Extra delivery")
        self.act(claim, "resolve", dict(outcome, recovered=1), 400)
        self.act(claim, "resolve", dict(outcome, recovered=2))
        row.refresh_from_db()
        self.assertIsNotNone(row.task.completed_at)
        self.assertEqual(row.item.received, 4)
        for job in (a, b):
            self.advance(job, "delivered")
            self.advance(job, "closed", 400)
        self.move(unit, "return", 0)
        for job in (a, b):
            self.advance(job, "closed")
        self.assertEqual(self.extra(r)["state"], "closed")
        self.assertFalse(Task.objects.filter(completed_at=None).exists())

    def test_unreviewed_special_cargo_cannot_enter_physical_load(self):
        j = self.job(category="medical")
        r = self.confirmed(j, category="medical")
        u = self.box(r)
        plan = self.plan(u)[0]["values"]
        self.act(u, "pack", dict(plan, at=self.when(-21), evidence="Missing approval"), 400)
        self.create(
            "cargo",
            dict(
                shipment=j["id"],
                category="medical",
                country="CN",
                goods="Special",
                packages=5,
                weight=250,
                volume=5,
                package_type="CTN",
                clearance_ref="Approved record",
            ),
        )
        self.fill(u)
        self.assertEqual(self.extra(u)["total"]["packages"], 5)

    def test_bulk_zero_volume_has_no_mass_or_empty_return_obligation(self):
        job = self.job(volume=0, equipment="BULK")
        r = self.confirmed(job, service="loose", equipment="BULK")
        unit = self.box(r, code="LOT-Q25", tare=0)
        self.fill(unit)
        self.seal(unit)
        self.weigh(unit, 250, 400)
        self.move(unit, "gate", -16)
        self.sailed(unit, [job])
        self.assertEqual(self.call("get", "overview")["boxes"], 0)
        self.arrived(unit, [job])
        self.tally(unit)
        self.advance(job, "delivered")
        self.advance(job, "closed")
        self.assertEqual(self.extra(unit)["state"], "returned")
        self.assertFalse(GrossMass.objects.exists())

    def test_lcl_does_not_occupy_existing_or_later_fcl_number(self):
        r = self.confirmed(self.job())
        j = self.job(equipment="20GP", quantity=2)
        self.create("containers", dict(shipment=j["id"], code="CSQU3054383"))
        self.box(r, status=400)
        code = "CSQU305439" + check_digit("CSQU305439")
        self.box(r, code)
        self.call("post", "containers", dict(shipment=j["id"], code=code), 400)

    def test_fcl_actual_units_match_all_promised_boxes(self):
        j = self.job(equipment="20GP", quantity=2)
        r = self.confirmed(j, service="fcl", slots=2)
        self.create(
            "containers", dict(shipment=j["id"], code="CSQU305439" + check_digit("CSQU305439"))
        )
        u = self.box(r, part=self.extra(r)["references"][0])
        self.fill(u)
        self.seal(u)
        self.advance(j, "loaded", 400)
