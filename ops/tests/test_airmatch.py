# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.air.guards import waybill_code
from ops.air.models import AirBooking, AirFile, Waybill
from ops.models import Audit, Charge, Consol, Shipment

from .test_airservice import AirTargetCase


class Assemble(AirTargetCase):
    def ready(self, **kw):
        data = dict(
            **self.route,
            customer=self.customer["id"],
            equipment="LOOSE",
            quantity=1,
            goods="Textiles",
            weight="120",
            volume="1.2",
            packages=12,
            shipper="Pine",
        )
        return self.create("shipments", {**data, **kw})

    def match(self, *jobs, code=200, **kw):
        query = dict(jobs=list(jobs), **kw)
        result = self.add("air-files", query, code, "match")
        if code == 200:
            return result["preview"]["options"]

    def answer(self, choice, code=201, key=None, **kw):
        data = dict(
            choice["values"],
            external=waybill_code("919", 717),
            origin_agent="Pine PVG",
            destination_agent="Pine FRA",
            prealert="Agent 71",
            request_ref="P-Request",
            evidence="Approved manifest",
        )
        return self.add(
            "air-files", {**data, **kw}, code, "assemble", HTTP_IDEMPOTENCY_KEY=key or str(uuid4())
        )

    def test_group_quote_and_standalone_jobs_rank_routes_and_link_charges_once(self):
        a, b = self.quoted(), self.ready(hbl="L2")
        self.flight("PN111", at=14, eta=34)
        self.flight("BC333", carrier="Birch Air", at=10, eta=27)
        self.flight("PN444", at=20, eta=80)
        self.flight("PN555", at=14, eta=30, weight="220")
        best, second, late = self.match(
            dict(shipment=a["id"], house="L1", pieces=12), dict(shipment=b["id"])
        )
        self.assertEqual([c["title"][0] for c in [best, second, late]], ["PN111", "BC333", "PN444"])
        self.assertIn("晚于", late["tag"][0])
        self.assertFalse(Consol.objects.exists())
        self.assertFalse(AirBooking.objects.exists())
        for choice in (second, late):
            self.answer(choice, 400)
        self.assertFalse(Waybill.objects.exists())
        key = str(uuid4())
        file = self.answer(best, key=key)
        self.assertEqual(self.answer(best, key=key), file)
        self.assertEqual(Charge.objects.filter(shipment_id=a["id"]).count(), 2)
        self.assertEqual(Charge.objects.count(), 2)
        self.assertEqual(AirFile.objects.count(), 1)
        self.assertEqual(AirBooking.objects.get().state, "requested")
        self.assertEqual(AirBooking.objects.get().pieces, 24)
        self.assertFalse(AirBooking.objects.get().confirmation)
        self.assertEqual(AirBooking.objects.get().hops.get().flight.code, "PN111")
        master = Consol.objects.get()
        self.assertEqual((master.mode, master.direction), ("air", "export"))
        self.assertEqual(
            (master.carrier, master.vessel, master.voyage), ("Pine Air", "A330", "PN111")
        )
        self.assertEqual((master.origin, master.destination), ("CNPVG", "DEFRA"))
        self.assertEqual(master.mbl, waybill_code("919", 717))
        self.assertEqual(master.eta.isoformat(), self.day(34))
        self.assertEqual(
            dict(Shipment.objects.values_list("pk", "hbl")), {a["id"]: "L1", b["id"]: "L2"}
        )
        self.assertEqual(set(Shipment.objects.values_list("consol_id", flat=True)), {master.pk})
        houses = self.extra(file)["houses"]
        self.assertCountEqual(
            [(h["shipment"], h["label"]) for h in houses], [(a["id"], "L1"), (b["id"], "L2")]
        )
        self.assertEqual(Audit.objects.filter(action="air_assembly").count(), 2)
        self.answer(best, 409)
        self.assertEqual(Shipment.objects.count(), 2)
        self.assertEqual(Shipment.objects.get(pk=a["id"]).packages, 12)
        self.assertEqual(Shipment.objects.get(pk=a["id"]).stage, "draft")

    def test_first_active_arrival_deadline_controls_ranking_and_invalidates_a_prior_match(self):
        j = self.ready(hbl="P77")
        self.flight("PN863", at=36, eta=82)
        (proposal,) = self.match(dict(shipment=j["id"]))
        self.arrival_term(j, self.day(40))
        self.answer(proposal, 409)
        (late,) = self.match(dict(shipment=j["id"]))
        self.assertIn("晚于", late["tag"][0])
        self.answer(late, 400)
        self.arrival_term(j, None)
        self.answer(late, 409, deviation="Confirmed exception")
        (restored,) = self.match(dict(shipment=j["id"]))
        self.assertNotIn("晚于", restored["tag"][0])
        self.answer(restored)
        self.assertEqual(AirBooking.objects.count(), 1)

    def test_same_last_space_two_proposals_and_stock_assignment(self):
        a = self.ready(direct=True)
        b = self.ready(direct=True)
        f = self.flight(pieces=12)
        stock = self.add(
            "waybills",
            dict(prefix="901", start=180, quantity=3, supply="Carrier", carrier="Pine Air"),
        )
        one, two = [self.match(dict(shipment=x["id"]))[0] for x in (a, b)]
        self.answer(one, 400, stock=stock["id"])
        file = self.answer(one, stock=stock["id"], external="")
        self.assertEqual(self.extra(file)["mawb"], stock["number"])
        self.assertEqual(self.extra(file)["houses"][0]["label"], stock["number"])
        self.assertEqual(self.extra(f)["remaining"]["pieces"], 0)
        self.answer(two, 409)
        self.assertFalse(self.match(dict(shipment=b["id"])))
        self.assertEqual(Waybill.objects.filter(state="issued").count(), 1)
        self.assertFalse(Shipment.objects.get(pk=b["id"]).consol_id)

    def test_block_cross_branch_and_changed_content_before_assignment(self):
        a = self.ready(hbl="ORIG")
        payload = dict(shipment=a["id"])
        self.flight()
        choice = self.match(payload)[0]
        bad = {
            **choice,
            "values": dict(choice["values"], snapshot=choice["values"]["snapshot"] + "X"),
        }
        self.answer(bad, 400)
        self.use(self.member("sales"), self.workspace)
        self.match(payload, code=403)
        self.answer(choice, 403)
        self.use(self.owner, self.remote)
        self.match(payload, code=400)
        self.answer(choice, 400)
        self.use(self.owner, self.workspace)
        self.update(a, weight="115")
        self.answer(choice, 409)
        self.assertFalse(Consol.objects.exists())

    def test_late_departure_after_ready_and_explicit_deviation(self):
        a = self.update(self.quoted(), ready_on=self.day(48), direct=True, packages=12)
        self.flight("PN007", at=12, eta=23)
        self.flight("PN009", at=74, eta=96)
        (choice,) = self.match(dict(shipment=a["id"]))
        self.assertEqual(choice["title"][0], "PN009")
        self.answer(choice, 400)
        self.answer(choice, deviation="Customer approved extended arrival")
        self.assertEqual(
            Audit.objects.get(action="assemble_request").changes["deviation"],
            "Customer approved extended arrival",
        )

    def test_mixed_direction_duplicates_and_direct_overlap_blocked(self):
        a = self.ready(hbl="HA-71")
        b = self.ready(direction="import", hbl="HA-72")
        c = self.ready(direct=True)
        d = self.ready()
        j = dict(shipment=a["id"])
        self.match(j, dict(shipment=d["id"], house="HA-71"), code=400)
        for item in (a, b, c):
            self.match(j, dict(shipment=item["id"]), code=400)
        for name, value in (("pieces", 11), ("house", "HA-73"), ("direct", True)):
            self.match({**j, name: value}, code=400)
        self.assertFalse(AirFile.objects.exists())

    def test_late_failure_rolls_back_new_master_issued_waybill_and_join(self):
        a, b = self.ready(direct=True), self.ready(direct=True)
        self.flight()
        self.answer(self.match(dict(shipment=a["id"]))[0])
        stock = self.add(
            "waybills", dict(prefix="908", start=111, quantity=1, supply="TAC", carrier="Pine Air")
        )
        second = self.match(dict(shipment=b["id"]))[0]
        self.answer(second, 409, stock=stock["id"], external="")
        self.assertEqual(Waybill.objects.get(pk=stock["id"]).state, "available")
        self.assertIsNone(Shipment.objects.get(pk=b["id"]).consol_id)
        self.assertEqual(Consol.objects.count(), 1)
        self.assertEqual(AirFile.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action="air_assembly").count(), 1)
