# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Consol, Role, Shipment
from ops.sea.models import Booking, CarrierRequest, SeaPart

from .sea import SeaCase


class SeaAssemblyTests(SeaCase):
    def plan(self, *jobs, status=200, **kw):
        data = dict(
            carrier="Test Line",
            vessel="Polaris",
            voyage="T31",
            cutoff=self.date(1),
            etd=self.date(3),
            eta=self.date(16),
            container="40HQ",
            slots=1,
            max_weight=3000,
            max_volume=12,
            jobs=[dict(shipment=j["id"]) for j in jobs],
        )
        res = self.add("ocean-bookings", data | kw, status, "match")
        if status == 200:
            return res["preview"]["options"]
        return res

    def apply_plan(self, opt, status=201, **kw):
        d = dict(
            service_ref="Instruction 33",
            shipper="FWD CN",
            consignee="FWD DE",
            evidence="Authorized by customer",
            relation="outbound",
            partner=self.other["id"],
        )
        return self.add("ocean-bookings", d | opt["values"] | kw, status, "assemble")

    def test_proposals_keep_selected_lcl_and_separate_direct_or_infeasible_jobs(self):
        first = self.job(n=5, reference="Order 17")
        second = self.job(n=7, customer=self.other["id"], reference="Order 23")
        exclusions = [
            self.job(1, ready_on=self.date(2)),
            self.job(8),
            self.job(3, origin="CNNGB"),
            self.job(2, direct=True, hbl=""),
        ]
        options = self.plan(first)
        self.assertEqual(len(options), 2)
        self.assertEqual(len(self.plan(first, suggest=False)), 1)
        self.assertEqual(len(self.plan(first, dedicated=True)), 1)
        self.assertFalse(Booking.objects.exists())
        self.assertEqual(Consol.objects.count(), 1)
        for opt in options:
            self.assertIn(first["number"], str(opt["sections"]))
            for excluded in exclusions:
                self.assertNotIn(excluded["number"], str(opt["sections"]))
        self.assertIn(second["number"], str(options[0]["sections"]))
        self.assertNotIn(second["number"], str(options[-1]["sections"]))
        plan = self.apply_plan(options[0])
        self.assertEqual(self.extra(plan)["total"]["packages"], 12)
        self.assertEqual(self.extra(plan)["state"], "draft")
        self.assertFalse(CarrierRequest.objects.exists())
        r = Booking.objects.get()
        self.assertEqual(r.consol.vessel, "Polaris")
        self.assertEqual(r.consol.shipments.count(), 2)
        self.assertEqual(r.service, "lcl")
        self.assertEqual(r.partner_id, self.other["id"])
        self.assertEqual(set(r.parts.values_list("party_ref", flat=True)), {"Order 17", "Order 23"})
        self.assertFalse(Shipment.objects.exclude(stage="draft").exists())
        self.request(plan)
        self.assertEqual(self.extra(plan)["state"], "requested")
        self.response(plan)
        self.assertEqual(self.extra(plan)["state"], "confirmed")

    def test_fcl_and_non_container_job_inherit_physical_type(self):
        direct = self.job(equipment="20GP", quantity=2, direct=True, hbl="")
        self.job(1, equipment="20GP")
        self.plan(direct, status=400, container="job")
        self.plan(direct, status=400, slots=2)
        options = self.plan(direct, container="job", slots=2)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["values"]["shipper"], direct["shipper"])
        r = self.apply_plan(options[0])
        self.assertEqual(self.extra(r)["total"]["slots"], 2)
        self.assertEqual(Booking.objects.get().service, "fcl")
        loose = self.job(equipment="BREAK", direction="domestic", mode="river", destination="CNNGB")
        self.apply_plan(self.plan(loose, container="job")[0], service_ref="Barge job")
        r = Booking.objects.get(service="loose")
        self.assertEqual(r.equipment, "BREAK")
        self.assertEqual(r.consol.mode, "river")
        self.assertEqual(r.consol.direction, "domestic")

    def test_selected_jobs_must_match_and_unknown_ready_date_needs_authority(self):
        job = self.job(n=5, ready_on=None)
        self.plan(job, job, status=400)
        self.plan(job, status=400, container="job")
        self.plan(job, status=400, eta=self.date(2))
        for other in (
            self.job(equipment="20GP"),
            self.job(8),
            self.job(category="food"),
            self.job(direct=True, hbl=""),
            self.job(direction="import"),
        ):
            self.plan(job, other, status=400)
        proposal = self.plan(job, suggest=False)[0]
        self.assertIn("备货日待确认", str(proposal))
        self.apply_plan(proposal, 400)
        self.apply_plan(proposal, 400, variance="Authorization", partner=None)
        self.assertFalse(Booking.objects.exists())
        self.assertEqual(Consol.objects.count(), 1)
        self.apply_plan(proposal, variance="Approved")
        self.assertEqual(SeaPart.objects.count(), 1)

    def test_unchosen_changes_are_immaterial_but_selected_cargo_and_membership_rechecked(self):
        first = self.job(n=2)
        second = self.job(n=3)
        options = self.plan(first)
        self.patch(second, goods="Small lamps")
        self.apply_plan(options[0], 409)
        self.assertFalse(SeaPart.objects.exists())
        self.use(self.member(Role.OPS), self.workspace)
        self.apply_plan(options[-1], 400)
        self.use(self.owner, self.workspace)
        self.apply_plan(options[-1])
        self.assertIsNone(self.refresh(second)["consol"])
        self.apply_plan(options[-1], 400, service_ref="Second")
        self.assertEqual(Booking.objects.count(), 1)
        solo = self.plan(second)[0]
        self.create(
            "cargo",
            dict(
                shipment=second["id"],
                category="general",
                country="CN",
                goods="Small lamps",
                packages=3,
                weight=150,
                volume=3,
                package_type="CTN",
            ),
        )
        self.apply_plan(solo, 409, service_ref="New service")
        self.assertEqual(Consol.objects.count(), 2)

    def test_sold_commitment_survives_the_move_from_inbox_to_space_request(self):
        mail = self.create("inbox", dict(subject="ETA", body="Arrive by " + self.date(10)))
        self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.owner_org["id"], fields=mail["fields"]),
            version=1,
        )
        q = self.create(
            "quotes",
            dict(
                **self.lane,
                equipment="20GP",
                category="general",
                goods="Books",
                quantity=1,
                volume=7,
                weight=700,
                currency="USD",
                carrier="Original Line",
                buy="150",
                sell="250",
                estimated_on=self.date(8),
                valid_until=self.date(4),
                customer=self.owner_org["id"],
                enquiry=mail["id"],
                enquiry_version=2,
            ),
        )
        self.call("post", f"quotes/{q['id']}/review", dict(decision="approved"), version=1)
        job = self.call("post", f"quotes/{q['id']}/accept", dict(evidence="Confirmed"), 201, 2)
        self.patch(job, ready_on=self.date(), packages=10)
        option = self.plan(job, container="job")[0]
        self.assertIn("与报价承运人不同", str(option))
        self.assertIn("预计晚于交期", str(option))
        self.assertIn(self.date(10), str(option))
        self.assertNotIn("buy", str(option["sections"]))
        self.apply_plan(option, 400)
        r = self.apply_plan(option, variance="Accepted both deviations")
        self.request(r, 400)
        self.request(r, variance="Reconfirmed with customer")
        self.assertEqual(CarrierRequest.objects.get().reply, "pending")
