# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An operator can repeat two documented business checks in a named sandbox."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import override_settings

from ops.accounts import initialize
from ops.billing.models import FreightBill
from ops.facts.history import validate
from ops.facts.models import FactRevision
from ops.models import Audit, Membership, Shipment
from ops.training import populate
from ops.training_air import comparison

from .base import BusinessCase
from .test_explore import QUESTION


class Trial(BusinessCase):
    @override_settings(SANDBOX="rehearsal")
    def test_air_samples_reconcile_and_retain_fictional_approvals(self):
        space = initialize("Practice", self.owner, training=True)
        populate(space, self.owner)
        self.assertEqual(space.shipment_set.count(), 40)
        self.assertEqual(
            set(space.shipment_set.values_list("mode", "direction")),
            {(m, d) for d in ("import", "export") for m in ("ocean", "air")},
        )
        self.assertFalse(Shipment.objects.exclude(workspace=space).exists())
        with self.assertRaises(ValidationError):
            populate(space, self.owner)
        for office in (self.workspace, space):
            with self.assertRaises(ValidationError):
                comparison(office, office.membership_set.get(user=self.owner))
        self.use(self.owner, space)
        r = self.call("post", "assist", dict(question=QUESTION, work={}))["interaction"]
        self.assertEqual(
            r["result"]["counts"], dict(population=40, matched=1, excluded=38, missing=1)
        )
        job = space.shipment_set.get(reference="LAB-A")
        row = self.call("post", "explore", dict(view=r["view"]))["rows"][0]
        self.assertEqual(row["id"], job.pk)
        self.assertEqual(Decimal(row["values"]["margin_pct"]), 2)
        self.assertEqual(Decimal(row["values"]["destination_overrun_pct"]), 40)
        missing = self.call("post", "explore", dict(view=r["view"], sample="missing"))["rows"]
        self.assertEqual([m["id"] for m in missing], [space.shipment_set.get(reference="LAB-D").pk])
        query = "查询毛利率低于 3% 且客户账期超过 60 天的业务"
        other = self.call("post", "assist", dict(question=query, work={}))["interaction"]
        rows = self.call("post", "explore", dict(view=other["view"]))["rows"]
        self.assertEqual([r["id"] for r in rows], [job.pk])
        bills = FreightBill.objects.filter(workspace=space, state="issued")
        self.assertEqual(bills.count(), 8)
        bill = bills.get(reference="LAB-AP-A")
        self.assertNotEqual(bill.reviewer_id, bill.preparer_id)
        self.assertFalse(
            Audit.objects.filter(workspace=space, user=self.owner, action="approve").exists()
        )
        staff = Membership.objects.filter(workspace=space).exclude(user=self.owner)
        self.assertEqual(staff.count(), 2)
        for m in staff:
            self.assertFalse(m.active or m.user.is_active or m.user.has_usable_password())
        changes = FactRevision.objects.filter(
            workspace=space, target=job.charges.get(direction="AP").pk, resource="charge"
        ).order_by("ordinal")
        self.assertEqual([Decimal(r.after["amount"]) for r in changes], [700, 990])
        self.assertTrue(all(validate(r) for r in changes))
        self.use(self.owner, self.workspace)
        empty = self.call("post", "assist", dict(question=QUESTION, work={}))["interaction"]
        self.assertEqual(empty["result"]["counts"]["population"], 0)

    @override_settings(SANDBOX="")
    def test_regular_training_stays_separate(self):
        space = initialize("Practice", self.owner, training=True)
        populate(space, self.owner)
        self.assertEqual(space.shipment_set.count(), 34)
        self.assertFalse(FreightBill.objects.exists())
        self.assertFalse(self.workspace.shipment_set.exists())
        self.assertEqual(space.membership_set.count(), 1)
        with self.assertRaises(ValidationError):
            comparison(space, space.membership_set.get())
