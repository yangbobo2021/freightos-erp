# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import UTC, datetime

from ops.fulfilment.models import Fulfilment
from ops.fulfilment.packing import boxes
from ops.fulfilment.shipping import measures
from ops.models import Container, Task
from ops.road.models import RoadPlace
from ops.road.places import ranges

from .cartage import cartage, point
from .outward import ShippingCase
from .road import RoadCase, asset_data, when
from .warehouse import ago


class CartageTests(RoadCase):
    def setUp(self):
        super().setUp()
        self.a = self.add("road-places", point())
        self.b = self.add("road-places", point("B", 51.50, -0.24))
        self.c = self.add("road-places", point("C", 51.51, -0.21))
        self.order = cartage(self.customer, self.a, self.b)

    def create_move(self, code=201, **kw):
        return self.add("road-orders", dict(self.order, **kw), code)

    def test_calendar_uses_elapsed_minutes_for_clock_changes_and_closures(self):
        hours = [dict(weekday="7", opens="00:00", closes="03:00")]
        self.add("road-places", point("H", always=False, hours=hours * 2), 400)
        self.add(
            "road-places", point("H", always=False, hours=[dict(hours[0], closes="24:01")]), 400
        )
        s = self.add("road-places", point("H", always=False, hours=hours))
        p = RoadPlace.objects.get(pk=s["id"])
        march = datetime(2026, 3, 29, 0, tzinfo=UTC)
        october = datetime(2026, 10, 24, 23, tzinfo=UTC)
        self.assertEqual(ranges(p, march, march.replace(hour=4), 121), [])
        self.assertEqual(len(ranges(p, march, march.replace(hour=4), 120)), 1)
        self.assertEqual(len(ranges(p, october, datetime(2026, 10, 25, 4, tzinfo=UTC), 240)), 1)
        data = dict(start="2026-03-29", end="2026-03-29", **self.proof)
        self.act(s, "close", data)
        self.act(s, "close", data, 400)
        self.assertEqual(ranges(p, march, march.replace(hour=4), 120), [])
        self.act(s, "reopen", dict(closure=p.closures.get().pk, **self.proof))
        self.assertTrue(ranges(p, march, march.replace(hour=4), 120))

    def test_cross_zone_booking_and_retime_keep_the_original_window(self):
        hk = self.add(
            "road-places",
            point("HKG", 22.28, 114.15, place="HKHKG", zone="Asia/Hong_Kong", appointment=True),
        )
        self.create_move(400, unloading=hk["id"])
        self.create_move(400, due_from=when(1), due=when(4))
        self.create_move(400, loading=self.b["id"])
        r = self.create_move(
            unloading=hk["id"],
            delivery_ref="D-1",
            ready=when(180),
            collect_by=when(240),
            due_from=when(1100),
            due=when(1500),
        )
        self.assertIn("Asia/Hong_Kong", str(self.view(r)))
        self.act(hk, "close", dict(start=self.at(-1), end=self.at(5), **self.proof))
        self.assertTrue(self.view(r)["content"]["notes"])
        task = Task.objects.get(work_link=r["link"], completed_at=None)
        self.assertTrue(task.title.endswith("场地或交接需核实"))
        fields = {x["name"]: x["default"] for x in self.form(r, "retime")["fields"]}
        self.act(r, "retime", dict(fields, **self.proof), 400)
        self.act(
            r,
            "retime",
            dict(fields, due_from=when(60 * 24 * 7), due=when(60 * 24 * 8), **self.proof),
        )
        self.assertFalse(self.view(r)["content"]["notes"])
        self.assertIn("Rescheduled", str(self.view(r)))
        self.create_move(409, reference="plan")
        self.act(r, "void", self.proof)
        self.create_move()

    def job(self, **kw):
        return self.create(
            "shipments",
            dict(
                dict(
                    customer=self.customer["id"],
                    goods="Books",
                    origin="GBLHR",
                    destination="DEHAM",
                    quantity=1,
                    equipment="40HQ",
                    packages=10,
                    weight=600,
                    volume="2.4",
                ),
                **kw,
            ),
        )

    def test_deactivation_does_not_void_a_physical_commitment(self):
        import io

        from django.core.management import call_command

        j = self.job()
        order = self.create_move(shipment=j["id"])
        url = f"shipments/{j['id']}"

        def configure(*args):
            self.workspace.refresh_from_db()
            call_command(
                "product_scope",
                "--workspace",
                str(self.workspace.pk),
                "--revision",
                str(self.workspace.version),
                "--evidence",
                "Operator change",
                "--set",
                *args,
                stdout=io.StringIO(),
            )

        configure()
        self.call("get", order["link"][1:], status=404)
        self.call("patch", url, {"weight": "800"}, 400, version=j["version"])
        configure("road")
        self.act(order, "void", self.proof)
        self.call("patch", url, {"weight": "800"}, version=j["version"])

    def test_partial_capacity_and_linked_handoffs_protect_the_shipment(self):
        j = self.job()
        s = j["id"]
        url = f"shipments/{s}"
        other = self.create("customers", {"name": "Second"})
        self.create_move(400, shipment=s, customer=other["id"])
        a = self.create_move(shipment=s)
        self.create_move(400, shipment=s, reference="TWO", volume="1.201")
        self.create_move(shipment=s, reference="TWO")
        data = dict(
            shipment=s,
            reference="ONWARD",
            previous=a["id"],
            loading=self.b["id"],
            unloading=self.c["id"],
            ready=when(365),
            collect_by=when(425),
            due_from=when(440),
            due=when(560),
        )
        self.create_move(400, **dict(data, packages=3))
        self.create_move(400, **dict(data, ready=when(275)))
        self.create_move(400, **dict(data, loading=self.a["id"]))
        onward = self.create_move(**data)
        self.act(a, "void", self.proof, 400)
        self.call("patch", url, {"weight": "750"}, 400, version=j["version"])
        self.call(
            "post",
            url + "/advance",
            dict(stage="cancelled", occurred_on=self.at(0), **self.proof),
            400,
            j["version"],
        )
        self.create_move(400, shipment=s, reference="THREE")
        self.act(onward, "void", self.proof)
        self.act(a, "void", self.proof)

    def test_empty_and_loaded_boxes_do_not_consume_same_cargo_or_release_early(self):
        j = self.job(direction="import", quantity=2)
        b = self.create("containers", dict(shipment=j["id"], code="CSQU3054383"))
        peer = self.create("containers", dict(shipment=j["id"], code="MSCU6639870"))
        link = f"containers/{b['id']}/release"
        data = dict(
            shipment=j["id"],
            container=b["id"],
            kind="import",
            configuration="container",
            equipment="40HQ",
            tare=3600,
            exclusive=True,
        )
        self.create_move(400, **dict(data, equipment="20GP"))
        self.create_move(400, **dict(data, kind="export"))
        loaded = self.create_move(**data)
        self.create_move(**dict(data, container=peer["id"], reference="PEER"))
        self.call("post", link, {"reason": "Depot"}, 400, b["version"])
        self.assertFalse(Container.objects.filter(returned=True).exists())
        self.create_move(400, **dict(data, reference="SECOND"))
        self.create_move(400, **dict(data, reference="E", purpose="empty", kind="empty"))
        empty = self.create_move(
            **dict(
                data, reference="E", purpose="empty", kind="empty", weight=0, volume=0, packages=1
            )
        )
        self.act(loaded, "void", self.proof)
        self.call("post", link, {"reason": "Depot"}, 400, b["version"])
        self.act(empty, "void", self.proof)
        self.call("post", link, {"reason": "Depot"}, 200, b["version"])
        self.assertEqual(
            list(Container.objects.filter(returned=True).values_list("id", flat=True)), [b["id"]]
        )
        self.call(
            "post", f"containers/{peer['id']}/release", {"reason": "Depot"}, 400, peer["version"]
        )
        self.assertFalse(Container.objects.get(pk=peer["id"]).returned)
        self.create_move(400, **data)

    def test_chassis_and_special_goods_require_matching_actuals(self):
        self.create_move(400, category="cold")
        self.create_move(
            400, category="cold", clearances="yes", configuration="reefer", low=8, high=5
        )
        self.create_move(
            category="cold", clearances="Reviewed", configuration="reefer", low=2, high=8
        )
        chassis = self.add("road-assets", asset_data(self.fleet, "H", "chassis"))
        data = dict(
            kind="chassis",
            purpose="empty",
            configuration="prime",
            chassis=chassis["id"],
            packages=1,
            exclusive=True,
            reference="C",
        )
        self.create_move(400, **data)
        self.create_move(**dict(data, weight=4000, volume=0))


class CartageWarehouse(ShippingCase):
    extensions = ShippingCase.extensions + ("road",)

    def test_released_warehouse_assignment_uses_actual_cartons_and_blocks_duplicate_delivery(self):
        order, cartons = self.staged()
        self.release_boxes(order, cartons)
        r = Fulfilment.objects.get(pk=order["id"])
        a = self.add("road-places", point("W", kind="warehouse", warehouse=self.site["id"]))
        b = self.add(
            "road-places", point("D", 48.85, 2.35, place=r.destination, zone="Europe/Paris")
        )
        totals = measures(boxes(r))
        data = cartage(self.customer, a, b, outbound=r.pk, **{k: str(v) for k, v in totals.items()})
        self.add("road-orders", dict(data, weight=99), 400)
        job = self.add("road-orders", data)
        self.act(order, "revoke", dict(at=ago(11), **self.proof), 400)
        for box in cartons:
            self.act(box, "load", self.loading(box))
        self.act(order, "ship", self.truck)
        self.act(order, "pod", self.pod, 400)
        self.act(job, "void", self.proof)
        self.act(order, "pod", self.pod)
