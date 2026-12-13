# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
from unittest.mock import patch

from rest_framework.exceptions import ValidationError

from ops.models import Container, Shipment
from ops.sea.loads import check_digit
from ops.sea.models import (
    Booking,
    CarrierRequest,
    GrossMass,
    OceanAdvice,
    SeaEvent,
    SeaUnit,
    Stuffing,
)

from .containers import BoxCase
from .packets import ArrivalCase


class OceanTransferTests(ArrivalCase, BoxCase):
    def transfer_source(self):
        return "consol", self.service["id"]

    def packed(self, b, **kw):
        u = self.box(b, **kw)
        self.fill(u)
        self.seal(u)
        return u

    def accept_advice(self, x, rows=None):
        p = self.read(x, rows, method="ocean")
        return self.receive(x, p, rows, method="ocean", checked=True)

    def test_multi_house_lcl_units_require_full_scope_and_no_original_evidence(self):
        j, k = self.job(), self.job()
        b = self.confirmed(j, k)
        self.packed(b)
        limited = self.draft(source=j["id"], kind="shipment")
        self.assertNotIn("ocean", limited["data"]["master"])
        self.act_on(limited, "discard")
        limited = self.draft(fields=["master"])
        self.assertNotIn("ocean", limited["data"]["master"])
        self.act_on(limited, "discard")
        x = self.publish(self.draft())
        source = x["data"]["master"]["ocean"]
        self.assertEqual(len(source["units"][0]["contents"]), 2)
        self.assertNotIn("Line response", str(source))
        self.assertNotIn("CFS sheet", str(source))
        rows = [self.map_row(), self.map_row(2)]
        self.read(x, rows, 400, method="air")
        result = self.accept_advice(x, rows)
        self.assertEqual(result["arrival"]["transport"]["count"], 1)
        booking = Booking.objects.get(workspace=self.remote)
        self.assertTrue(booking.partner_space)
        self.assertEqual(booking.partner_id, self.sender.pk)
        self.assertEqual(booking.parts.count(), 2)
        self.assertEqual(booking.units.get().state, "advised")
        self.assertEqual(Stuffing.objects.filter(workspace=self.remote).count(), 2)
        for model in (Container, CarrierRequest, GrossMass, SeaEvent):
            self.assertFalse(model.objects.filter(workspace=self.remote).exists())
        a = OceanAdvice.objects.get(workspace=self.remote)
        self.assertEqual(a.kind, "office")
        self.assertEqual(a.checksum, hashlib.sha256(bytes(a.source)).hexdigest())
        self.assertIn(self.branch["number"].encode(), bytes(a.source))
        self.assertTrue(
            all(j.stage == "draft" for j in Shipment.objects.filter(workspace=self.remote))
        )
        self.use(self.owner, self.workspace)
        received = self.call("get", f"transfers/{x['id']}")
        self.assertNotIn("Local buyer", str(received))
        self.assertNotIn("arrival", received)

    def test_fcl_across_two_containers_conserves_quantities_and_rolls_back(self):
        j = self.job(n=10, quantity=2, equipment="20GP")
        b = self.confirmed(j, service="fcl", slots=2, max_volume=6, max_weight=355)
        part = self.extra(b)["references"][0]
        self.packed(b, part=part)
        draft = self.draft()
        self.assertNotIn("ocean", draft["data"]["master"])
        self.act_on(draft, "discard")
        self.packed(b, part=part, code="CSQU305439" + check_digit("CSQU305439"))
        x = self.publish(self.draft())
        units = x["data"]["master"]["ocean"]["units"]
        self.assertEqual(len(units), 2)
        self.assertEqual(sum(u["contents"][0]["pieces"] for u in units), 10)
        p = self.read(x, method="ocean")
        with patch("ops.sea.advice.write_units", side_effect=ValidationError("Interrupted")):
            self.receive(x, p, status=400, method="ocean", checked=True)
        self.assertFalse(Booking.objects.filter(workspace=self.remote).exists())
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        self.receive(x, p, method="ocean", checked=True)
        self.assertEqual(Container.objects.filter(workspace=self.remote).count(), 2)
        j = Shipment.objects.get(workspace=self.remote)
        self.assertEqual((j.packages, j.quantity, j.containers.count()), (10, 2, 2))

    def test_container_reuse_conflict_rechecks_after_preview(self):
        b = self.confirmed(self.job())
        self.packed(b)
        x = self.publish(self.draft())
        p = self.read(x, method="ocean")
        unrelated = self.existing()
        self.create("containers", dict(shipment=unrelated["id"], code="CSQU3054383"))
        self.receive(x, p, status=400, method="ocean", checked=True)
        self.assertFalse(SeaUnit.objects.filter(workspace=self.remote).exists())

    def test_non_container_lot_accepts_explicit_zero_volume(self):
        j = self.job(volume=0, equipment="BULK")
        b = self.confirmed(j, service="loose", equipment="BULK")
        self.packed(b, code="LOT-Y72", tare=0)
        x = self.publish(self.draft())
        self.accept_advice(x)
        local = SeaUnit.objects.get(workspace=self.remote)
        self.assertEqual(local.code, "LOT-Y72")
        self.assertEqual(local.contents.get().volume, 0)
        self.assertFalse(Container.objects.filter(workspace=self.remote).exists())
