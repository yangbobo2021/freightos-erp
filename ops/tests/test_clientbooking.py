# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from uuid import uuid4

from ops.models import Charge, Role, Shipment, Task
from ops.portal.models import FreightRequest
from ops.teamwork.access import requirements

from .base import BusinessCase
from .portal import PortalCase
from .test_clientquotes import ClientQuoteTools


class OrderTools:
    def data(self, cargo, **kw):
        return dict(
            cargo=cargo, instructions="空运出口 PVG - FRA\n品名：样品\n毛重：120 kg\n件数：15", **kw
        )

    def preview(self, d, code=200, version=None):
        return self.post("bookings/preview", d, code, version=version)

    def request(self, d, key=None):
        return self.post("bookings", dict(d, checksum=self.preview(d)["checksum"]), key=key)

    def office(self, r):
        return dict(link="/work/client-bookings/" + str(r["id"]))

    def current(self, r):
        return self.retrieve("bookings/" + str(r["id"]))


class DirectOrders(OrderTools, PortalCase):
    def setUp(self):
        super().setUp()
        self.enter(permissions=["booking", "track"])
        self.payload = dict(
            reference="A-008",
            mode="air",
            direction="export",
            category="general",
            origin="PVG",
            destination="FRA",
            goods="样品",
            quantity=1,
            equipment="LOOSE",
            packages=15,
            weight="125",
            volume="1.2",
            ready_on=self.date(1),
            deliver_by=self.date(15),
            incoterm="CPT",
            consignee="West Shore",
        )

    def test_preflight_route_dates_idempotent_request_and_withdrawal(self):
        instructions = self.data(self.payload)["instructions"]
        extracted = self.preview(dict(action="extract", instructions=instructions))
        self.assertEqual(extracted["fields"]["origin"], "CNPVG")
        self.assertEqual(extracted["fields"]["packages"], "15")
        d = self.data(self.payload)
        for diff in (
            dict(category="none"),
            dict(direction="domestic"),
            dict(weight="0"),
            dict(volume="-1"),
            dict(equipment="40HQ"),
            dict(origin="DEFRA"),
            dict(packages=0),
            dict(deliver_by=self.date(-1)),
            dict(reference=""),
        ):
            self.preview(self.data(dict(self.payload, **diff)), 400)
        item = self.preview(d)
        self.assertEqual(item["cargo"]["destination"], "DEFRA")
        self.assertFalse(FreightRequest.objects.exists())
        self.post("bookings", dict(d, checksum="stale"), 409)
        key = str(uuid4())
        r = self.post("bookings", dict(d, checksum=item["checksum"]), key=key)
        self.assertEqual(r, self.post("bookings", dict(d, checksum=item["checksum"]), key=key))
        self.assertEqual(self.retrieve("bookings?q=FRA")["count"], 1)
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(Charge.objects.exists())
        task = Task.objects.get(source="client-bookings")
        self.assertIn(Role.OPS, requirements(task).roles)
        self.preview(self.data(dict(self.payload, reference="ａ-008 ")), 409)
        self.post(
            "bookings/" + str(r["id"]),
            dict(action="withdraw", note="Cancelled"),
            200,
            version=r["version"],
        )
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.act(self.office(r), "accept", dict(answer="Ok", evidence="Reviewed"), 400)
        self.assertEqual(self.current(r)["state"], "withdrawn")
        self.request(d)

    def test_review_correction_opens_shipment_without_booking_or_exposing_notes(self):
        order = self.request(self.data(self.payload))
        board = self.office(order)
        self.assertIn("毛重 kg", self.extra(board)["differences"])
        self.act(board, "change", dict(answer="Confirm gross weight"))
        current = self.current(order)
        self.assertEqual(current["editions"][0]["answer"], "Confirm gross weight")
        updated = self.data(
            dict(self.payload, weight="130", deliver_by=self.date(12)),
            request=order["id"],
            action="amend",
        )
        self.preview(updated, 409, version=order["version"])
        v = current["version"]
        item = self.preview(updated, version=v)
        path = "bookings/" + str(order["id"])
        self.post(path, dict(updated, checksum=item["checksum"]), 200, version=v)
        self.act(board, "accept", dict(answer="Under review", evidence="INTERNAL"), 409, version=v)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.call("get", board["link"][1:], status=403)
        self.use(self.member(Role.OPS), self.workspace)
        self.act(board, "accept", dict(answer="Opened", evidence="INTERNAL"))
        row = self.current(order)
        self.assertEqual(row["state"], "opened")
        self.assertNotIn("INTERNAL", str(row))
        self.assertEqual(len(row["editions"]), 2)
        self.assertIsNone(row["shipment"])
        j = Shipment.objects.get()
        self.assertEqual(j.stage, "draft")
        self.assertEqual(j.reference, "A-008")
        self.assertEqual(j.weight, 130)
        self.assertEqual(str(j.accepted_due), self.date(12))
        state = self.call("get", f"shipments/{j.pk}/arrival-term")
        self.assertEqual(state["deadline"], self.date(12))
        self.assertEqual(state["booking"]["revision"], 2)
        self.assertEqual(state["booking"]["id"], order["id"])
        self.assertEqual(
            self.call("get", f"shipments/{j.pk}")["commitment"]["requested"], self.date(12)
        )
        self.assertNotIn("INTERNAL", str(state))
        # Simulate a previously accepted version that predates the stored copy.
        from importlib import import_module
        from types import SimpleNamespace

        from django.apps import apps
        from django.db import connection

        backfill = import_module("ops.migrations.0188_arrival_term").accepted_terms
        Shipment.objects.filter(pk=j.pk).update(accepted_due=None)
        backfill(apps, SimpleNamespace(connection=connection))
        j.refresh_from_db()
        self.assertEqual(str(j.accepted_due), self.date(12))
        self.assertEqual(j.customer_id, self.owner_org["id"])
        self.assertFalse(Charge.objects.exists())
        self.call("patch", f"shipments/{j.pk}", dict(customer=self.other["id"]), 400, j.version)
        self.post(path, dict(action="withdraw", note="late"), 400, version=row["version"])
        self.login()
        self.enter(username="other@example.org", permissions=["booking"])
        self.retrieve(path, 404)

    def test_inactive_grant_blocks_acceptance_and_prior_answer_survives_closure(self):
        order = self.request(self.data(self.payload))
        desk = self.office(order)
        self.grant(
            self.access, "change", permissions=["track"], scope="account", until=self.date(20)
        )
        self.act(desk, "accept", dict(answer="Opened", evidence="Checked"), 400)
        self.act(desk, "change", dict(answer="Check consignee"))
        self.act(desk, "decline", dict(answer="Deadline passed"))
        r = FreightRequest.objects.get()
        self.assertEqual(r.editions.get().answer, "Check consignee")
        self.assertEqual(r.withdrawal, "Deadline passed")
        self.assertFalse(Shipment.objects.exists())

    def test_seven_modes_apply_distinct_equipment_and_country_pairs(self):
        for mode, equipment, direction in [
            ("air", "LOOSE", "import"),
            ("rail", "WAGON", "transit"),
            ("road", "LTL", "domestic"),
            ("ocean", "LCL", "cross_trade"),
            ("river", "BULK", "export"),
            ("multimodal", "40HQ", "import"),
            ("parcel", "BAG", "domestic"),
        ]:
            cargo = dict(
                self.payload,
                origin="CNPVG",
                destination="CNSHA" if direction == "domestic" else "DEFRA",
                mode=mode,
                equipment=equipment,
                direction=direction,
                reference="B-" + mode,
            )
            r = self.request(self.data(cargo))
            self.act(self.office(r), "accept", dict(answer="Accepted", evidence="Checked"))
            j = Shipment.objects.get(reference=cargo["reference"])
            self.assertEqual((j.mode, j.direction, j.equipment), (mode, direction, equipment))


class OfferOrders(OrderTools, ClientQuoteTools, BusinessCase):
    def setUp(self):
        super().setUp()
        self.access = self.grant(
            self.access,
            "change",
            permissions=["booking", "quotes"],
            scope="account",
            until=self.on(9),
        )
        q = self.publish(self.approved(ready_on=self.on(1)))
        self.respond(q, "accepted")
        self.q = self.call("get", f"quotes/{q['id']}")
        self.r = self.retrieve(self.path(q))
        self.cargo = dict(
            self.lane,
            reference="ORDER-01",
            quantity=1,
            goods="Samples",
            equipment="LOOSE",
            category="general",
            packages=40,
            weight="120",
            volume="1.12",
            ready_on=self.on(1),
            deliver_by=self.on(21),
        )
        self.values = dict(release=self.r["id"], offer_digest=self.r["digest"])

    def test_accepted_terms_bind_one_shipment_and_financial_estimates(self):
        self.assertTrue(self.r["can_book"])
        for change in [
            dict(weight="145"),
            dict(destination="DEFRA"),
            dict(ready_on=self.on(2)),
            dict(quantity=3),
        ]:
            self.preview(self.data(dict(self.cargo, **change), **self.values), 409)
        self.preview(self.data(self.cargo, **dict(self.values, offer_digest="other")), 409)
        another = self.data(dict(self.cargo, reference="Second"), **self.values)
        second = dict(another, checksum=self.preview(another)["checksum"])
        r = self.request(self.data(self.cargo, **self.values), key=str(uuid4()))
        self.preview(another, 409)
        self.post("bookings", second, 409, key=str(uuid4()))
        self.assertEqual(FreightRequest.objects.get().pk, r["id"])
        self.assertFalse(Shipment.objects.exists())
        self.act(self.q, "accept", dict(evidence="Bypass"), 409)
        self.act(self.q, "void", dict(reason="Bypass"), 409)
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.retrieve(self.path(self.q))["booking"]["id"], r["id"])
        self.assertNotIn(Role.OPS, requirements(Task.objects.get(source="client-bookings")).roles)
        path = self.office(r)["link"].lstrip("/") + "/convert"
        data = dict(
            answer="Purchase confirmed", evidence="Checked price", quote_version=self.q["version"]
        )
        self.use(self.member(Role.OPS), self.workspace)
        self.call("post", path, data, 403, r["version"])
        self.use(self.owner, self.workspace)
        self.call("post", path, dict(data, quote_version=1), 409, r["version"])
        self.call("post", path, data, 200, r["version"])
        j = Shipment.objects.get()
        self.assertEqual(j.quote_id, self.q["id"])
        self.assertEqual(j.packages, 40)
        self.assertEqual(str(j.accepted_due), self.on(21))
        self.assertEqual(
            self.call("get", f"shipments/{j.pk}/arrival-term")["terms"]["booking"], self.on(21)
        )
        self.assertEqual(j.reference, "ORDER-01")

        def estimates():
            self.assertCountEqual(
                Charge.objects.values_list(
                    "shipment_id", "currency", "state", "direction", "amount"
                ),
                [
                    (j.pk, "USD", "estimated", "AP", Decimal("411.40")),
                    (j.pk, "USD", "estimated", "AR", Decimal("635.80")),
                ],
            )

        estimates()
        original = list(Charge.objects.order_by("id").values())
        self.post("bookings", second, 409, key=str(uuid4()))
        estimates()
        self.assertEqual(list(Charge.objects.order_by("id").values()), original)
        self.assertEqual(FreightRequest.objects.get().pk, r["id"])
        self.assertEqual(Shipment.objects.get().pk, j.pk)
        self.assertEqual(Charge.objects.count(), 2)
        self.assertEqual(Charge.objects.filter(shipment=j).count(), 2)
        self.assertTrue(self.retrieve(self.path(self.q))["converted"])
        self.assertEqual(self.current(r)["state"], "opened")

    def test_hidden_offer_cannot_be_committed(self):
        r = self.request(self.data(self.cargo, **self.values))
        updated = self.act(self.q, "hide", dict(reason="Correct quote"))
        self.assertIsNone(self.current(r)["release"])
        path = self.office(r)["link"].lstrip("/") + "/convert"
        self.call(
            "post",
            path,
            dict(answer="OK", evidence="Verified", quote_version=updated["version"]),
            409,
            r["version"],
        )
        self.assertFalse(Shipment.objects.exists())
