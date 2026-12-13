# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ops.fulfilment.models import AllocationRun
from ops.warehouse.audit import audit

from .outbound import OutboundCase, outward
from .supply import SupplyCase
from .transit import job_input
from .warehouse import house_data, terms_data


class Releases(OutboundCase):
    def test_warehouse_choices_and_sales_channel_availability(self):
        other = self.add("warehouses", house_data("DC2"))
        cn = self.terms(site=other)
        b = self.bin("R", "pick", other)
        self.opening(self.row(4))
        self.opening(self.row(10, place=b), contract=cn)
        r = self.release()
        options = self.plans(r)
        self.assertEqual(
            [v["values"]["contract"] for v in options], [cn["id"], self.contract["id"]]
        )
        self.assertEqual(AllocationRun.objects.count(), 0)
        self.act(r, "reserve", dict(options[0]["values"], **self.proof))
        self.assertEqual(self.extra(r)["contract"], cn["id"])
        self.assertEqual(self.positions(bin_id=b["id"]).get().available, 0)
        self.assertEqual(
            self.call("get", "work/outbound", dict(channel="Web", product=self.prod["id"]))[
                "count"
            ],
            1,
        )
        self.act(r, "unreserve", self.proof)
        self.assertEqual(self.positions(bin_id=b["id"]).get().available, 10)
        self.assertEqual(audit(self.workspace)["errors"], 0)
        self.use(self.owner, self.remote)
        self.call("get", r["link"][1:], status=404)

    def test_constrained_demand_first_cases_and_life_by_delivery(self):
        p = self.product("BX", multiple=5, tracking="expiry")
        b = self.bin("B", zone="B")
        self.opening(
            self.row(9, p, batch="N1", expiry=self.expiry),
            self.row(7, p, b, batch="N2", expiry=str(self.today + timedelta(days=40))),
            self.row(60, p, batch="N3", expiry=str(self.today + timedelta(days=4))),
        )
        self.release(items=[self.demand(6, p, cases=True)], code=400)
        r = self.release(
            items=[
                self.demand(10, p, cases=True, min_days=10),
                self.demand(5, p, "L2", zone="A", batch="N1"),
            ]
        )
        self.reserve(r)
        data = self.extra(r)["latest"]
        self.assertEqual([v["batch"] for v in data["picks"]], ["N1", "N2"])
        self.assertIn("case", data["items"][-1]["why"])
        self.assertIn("expiry", data["items"][-1]["why"])
        self.assertEqual(self.extra(r)["state"], "partial")
        self.act(r, "void", self.proof)
        r = self.release(items=[self.demand(12, p, single=True, min_days=10)])
        self.reserve(r)
        self.assertEqual(self.extra(r)["items"][0]["allocated"], "9")
        self.opening(self.row(3, p, batch="N1", expiry=self.expiry), ref="SUPPLY")
        self.reserve(r)
        self.assertEqual(self.extra(r)["state"], "reserved")
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_stale_plan_after_competing_claim_backorder_and_void(self):
        self.opening(self.row(11))
        r = self.release()
        other = self.release(n=7, reference="R2")
        stale = self.plans(other)[0]["values"]
        self.reserve(r)
        self.act(other, "reserve", dict(stale, **self.proof), 409)
        self.reserve(other)
        child = self.act(other, "split", dict(reference="BACK", **self.proof))
        self.assertEqual(self.extra(other)["items"][0]["quantity"], "1")
        self.assertEqual(self.extra(child)["items"][0]["quantity"], "6")
        self.reserve(child)
        self.assertEqual(self.extra(child)["state"], "open")
        self.act(r, "void", self.proof)
        self.reserve(child)
        self.assertEqual(self.positions().get().available, 4)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_serial_number_is_unique_and_held_lot_is_excluded(self):
        p = self.product("SER", tracking="serial")
        self.opening(self.row(1, p, serial="001"), self.row(1, p, serial="002"))
        self.release(items=[self.demand(2, p, serial="001")], code=400)
        r = self.release(items=[self.demand(1, p, serial="002")])
        self.reserve(r)
        self.assertEqual(self.extra(r)["latest"]["picks"][0]["serial"], "002")
        pos = self.positions(lot__serial="002").get()
        self.act(
            dict(link=f"/work/stock-lots/{pos.lot_id}"),
            "hold",
            dict(scope="lot", reference="Quality", **self.proof),
        )
        self.act(r, "unreserve", self.proof)
        self.reserve(r)
        self.assertEqual(self.extra(r)["state"], "open")
        self.assertEqual(self.positions(lot__serial="001").get().available, 1)

    def test_forwarding_job_cannot_depart_cancel_or_change_route(self):
        job = self.create("shipments", dict(job_input(self.customer["id"]), origin="GBLHR"))
        r = self.release(shipment=job["id"])
        path = f"shipments/{job['id']}"
        self.call("patch", path, dict(destination="DEHAM"), 400, job["version"])
        self.call(
            "post",
            path + "/advance",
            dict(stage="cancelled", evidence="Cancelled", occurred_on=self.date),
            400,
            job["version"],
        )
        for stage in ("departed", "loaded"):
            resp = self.call(
                "post",
                path + "/advance",
                dict(stage=stage, evidence="Early", occurred_on=self.date),
                400,
                job["version"],
            )
            self.assertIn("仓库出库", str(resp))
        self.act(self.contract, "close", self.proof, 400)
        self.act(r, "void", self.proof)
        self.call("patch", path, dict(destination="DEHAM"), 200, job["version"])


class SaleToWarehouse(SupplyCase):
    extensions = SupplyCase.extensions + ("stock",)

    def setUp(self):
        super().setUp()
        site = self.add("warehouses", house_data(place="CNSHA"))
        cn = self.add("storage-contracts", terms_data(site, self.client_org))
        self.data = outward(cn, self.product, 40, channel="Factory", destination="DEHAM")
        self.sale = dict(kind="sale", seller=self.client_org["id"], buyer=self.vendor["id"])

    def test_sale_prefill_and_commitment_between_factory_and_warehouse(self):
        sale = self.ready(**self.sale)
        self.allocate(sale)
        fields = self.form(sale, "outbound")["fields"]
        rows = next(x["default"] for x in fields if x["name"] == "items")
        self.assertEqual(rows, [dict(line="L1", product=self.product["id"], quantity="20")])
        self.act(sale, "outbound", self.data, 400)
        r = self.act(sale, "outbound", dict(self.data, items=rows))
        self.assertEqual(self.line(sale)["reserved"], "100")
        self.act(r, "void", dict(evidence="Released"))
        self.assertEqual(self.line(sale)["available"], "20")

    def test_warehouse_counts_even_before_production_or_revision(self):
        sale = self.order(**self.sale)
        self.confirm(sale)
        r = self.act(sale, "outbound", self.data)
        self.assertEqual(self.line(sale)["reserved"], "40")
        self.act(sale, "cancel", dict(evidence="Drop"), 400)
        for rows in [self.lines(39), [dict(self.lines(10)[0], line="OTHER")]]:
            self.act(
                sale,
                "amend",
                dict(items=rows, ready=self.date(), due=self.date(5), evidence="New"),
                400,
            )
        self.progress(sale)
        self.progress(sale, "ready")
        self.assertEqual(self.line(sale)["available"], "60")
        self.allocate(sale)
        self.assertEqual(self.line(sale)["reserved"], "100")
        self.act(r, "void", dict(evidence="Drop"))
        self.assertEqual(self.line(sale)["available"], "40")
