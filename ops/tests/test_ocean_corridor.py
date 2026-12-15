# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Two LCL shipments share a box but keep distinct releases and financial lines."""

from datetime import timedelta

from django.utils import timezone

from ops.handover.models import ExchangeHouse
from ops.models import Shipment
from ops.sea.models import GrossMass, SeaUnit

from .containers import BoxCase
from .corridor import PairedOffices
from .packets import ArrivalCase


class OceanCorridor(PairedOffices, ArrivalCase, BoxCase):
    def sailing(self):
        self.lane["destination"] = "USLAX"
        self.base = (timezone.now() - timedelta(days=1)).replace(
            hour=18, minute=0, second=0, microsecond=0
        )
        self.start = -18 * 24
        self.now = self.base + timedelta(hours=self.start)
        self.day = timezone.localdate(self.now)
        return super().sailing(
            etd=self.atday(-10), eta=self.atday(-36 - self.start), cutoff=self.atday(-15)
        )

    def transfer_source(self):
        return "consol", self.service["id"]

    def sync(self, book, command="progress", at=None):
        data = {} if at is None else dict(at=self.when(at), evidence="Carrier report " + command)
        option = self.act(book, command, data)["preview"]["options"][0]
        self.assertTrue(option["values"], option)
        self.act(
            book, "post-progress", dict(option["values"], evidence="Checked terminal evidence")
        )

    def issue_bills(self, booking, flow):
        bills = [BoxCase.draft(self, booking)]
        for ref in self.extra(booking)["references"]:
            bills.append(BoxCase.draft(self, booking, ref, issuer="Harbor logistics"))
        self.assertEqual(len(bills), 3)
        ws = self.active_office
        for bill in bills:
            self.act(bill, "send", BoxCase.proof(self, -14, flow=flow))
            self.desk(ws, "manager")
            self.act(bill, "review", BoxCase.proof(self, -14, decision="approve"))
            self.desk(ws, "ops")
            self.act(
                bill,
                "issue",
                BoxCase.proof(
                    self, -12, issued_at=self.when(-12), signed_by="Agent", clause="board"
                ),
            )
        return bills

    def test_two_lcl_shipments_cross_offices_without_duplicate_equipment_or_imported_clearance(
        self,
    ):
        self.assertFalse(self.workspace.extensions or self.remote.extensions)
        touched, operators = self.queries
        self.desk(self.workspace, "ops")
        origin = [
            self.job(hbl="LCL-PFA", goods="Desk lamps"),
            self.job(hbl="LCL-PFB", goods="Wall lights"),
        ]
        self.assertEqual(len({o["id"] for o in origin}), 2)
        book = self.booking(consignee="Los Angeles agent")
        self.attach(book, *origin)
        self.request(book)
        self.response(book)
        self.sync(book)
        self.desk(self.workspace, "warehouse")
        box = self.ready_unit(book)
        self.sync(book)
        self.desk(self.workspace, "customs")
        outbound = [j["id"] for j in origin]
        for job in outbound:
            self.event(job, "cleared", self.start - 15)
        self.desk(self.workspace, "ops")
        self.move(box, "board", -13)
        originals = self.issue_bills(book, "send")
        self.sync(book, "sailed", -10)
        packet = self.publish(self.draft())
        self.assertNotIn("CFS sheet", str(packet))
        self.assertNotIn("VGM report", str(packet))
        rows = [self.map_row(), self.map_row(2)]
        preview = self.read(packet, rows, method="ocean")
        result = self.receive(packet, preview, rows, method="ocean", checked=True)
        self.assertEqual(result["arrival"]["transport"]["count"], 1)
        local = SeaUnit.objects.get(workspace=self.remote)
        inbound_box = dict(id=local.pk, link=f"/work/sea-units/{local.pk}")
        arrival = dict(id=local.booking_id, link=f"/work/ocean-bookings/{local.booking_id}")
        self.desk(self.remote, "ops")
        inbound = self.extra(arrival)["shipments"]
        links = ExchangeHouse.objects.filter(transfer_id=packet["id"])
        received = [links.get(source_id=j["id"]).arrival_id for j in origin]
        self.assertEqual(len(set(received)), 2)
        self.assertCountEqual(inbound, received)
        self.assertFalse(set(received) & set(outbound))
        initial = {}
        for job, (label, goods) in zip(
            received, [("LCL-PFA", "Desk lamps"), ("LCL-PFB", "Wall lights")], strict=True
        ):
            info = self.call("get", f"shipments/{job}")
            self.assertEqual(
                (info["id"], info["direction"], info["stage"], info["hbl"], info["goods"]),
                (job, "import", "draft", label, goods),
            )
            initial[job] = info["number"]
        self.assertEqual(len(set(initial.values())), 2)
        self.assertEqual(local.state, "advised")
        self.assertFalse(GrossMass.objects.filter(workspace=self.remote).exists())
        self.sync(arrival)
        self.act(
            arrival,
            "origin",
            dict(at=self.when(-13), station="Terminal CN", evidence="Agent load report"),
        )
        receipts = self.issue_bills(arrival, "receive")
        self.sync(arrival, "sailed", -10)
        self.now = self.base
        for ws, r, unit, bills, jobs in [
            (self.remote, arrival, inbound_box, receipts, inbound),
            (self.workspace, book, box, originals, outbound),
        ]:
            self.desk(ws, "ops")
            self.sync(r, "arrived", -36)
            self.assertEqual(Shipment.objects.filter(workspace=ws, stage="arrived").count(), 2)
            self.assertEqual(SeaUnit.objects.get(pk=unit["id"]).state, "aboard")
            self.move(unit, "land", -32)
            if ws == self.remote:
                self.desk(ws, "customs")
                for job in jobs:
                    self.event(job, "cleared", -26)
                self.desk(ws, "ops")
            for bill in bills:
                self.act(bill, "release", {}, 403)
            self.desk(ws, "manager")
            for bill in bills:
                self.act(
                    bill,
                    "release",
                    BoxCase.proof(
                        self,
                        -24,
                        authority="Confirmed",
                        order="D-" + self.serial(),
                        valid_until=self.when(24),
                    ),
                )
            self.desk(ws, "ops")
            self.move(unit, "out", -20)
            for job in jobs:
                self.event(job, "delivered", -19, 400)
                self.assertNotEqual(self.call("get", f"shipments/{job}")["stage"], "delivered")
            self.act(
                unit,
                "receive",
                dict(
                    at=self.when(-16),
                    evidence="CFS tally",
                    items=[
                        dict(row=i, received=5, damaged=0, discharge="LAX")
                        for i in self.extra(unit)["items"]
                    ],
                ),
            )
            for job in jobs:
                self.event(job, "delivered", -10)
            self.desk(ws, "manager")
            for job in jobs:
                closeout = self.call("get", f"shipments/{job}/closeout")
                self.assertFalse(closeout["ready"])
                self.assertEqual(closeout["stage"], "delivered")
                reasons = [i["reason"] for i in closeout["issues"] if i["key"] == "sea"]
                self.assertEqual(len(reasons), 1)
                self.assertTrue(reasons[0])
                rejected = self.event(job, "closed", 0, 400)
                self.assertIn(reasons[0], str(rejected))
                self.assertEqual(self.call("get", f"shipments/{job}/closeout"), closeout)
                self.assertEqual(self.call("get", f"shipments/{job}")["stage"], "delivered")
            self.move(unit, "return", -8)
            for job in jobs:
                updated = self.call("get", f"shipments/{job}/closeout")
                self.assertNotIn("sea", [i["key"] for i in updated["issues"]])
            report = self.call("get", "performance", dict(report="porttime", by="arrival"))
            self.assertEqual(report["current"]["count"], 1)
            self.assertEqual(report["current"]["measures"]["before_discharge"]["value"], "4.00")
            if ws == self.remote:
                self.account(jobs, currency="USD", sale="64.50", cost="18.65")
                self.assertEqual(
                    Shipment.objects.filter(workspace=self.workspace, stage="departed").count(), 2
                )
            else:
                self.account(jobs, currency="CNY", sale="869.30", cost="184.26")
            for j in origin:
                row = j["id"] if ws == self.workspace else links.get(source_id=j["id"]).arrival_id
                local_number = j["number"] if ws == self.workspace else initial[row]
                info = self.call("get", f"shipments/{row}")
                direction = "export" if ws == self.workspace else "import"
                self.assertEqual(
                    (
                        info["id"],
                        info["number"],
                        info["hbl"],
                        info["direction"],
                        info["stage"],
                        info["goods"],
                    ),
                    (row, local_number, j["hbl"], direction, "closed", j["goods"]),
                )
            ws.refresh_from_db()
            self.assertEqual((ws.extensions, ws.retained_extensions), ([], []))
        self.assertEqual(Shipment.objects.filter(stage="closed").count(), 4)
        self.assertTrue({"ops_shipment", "ops_milestone"} <= touched)
        self.assertFalse(touched & operators, touched & operators)
