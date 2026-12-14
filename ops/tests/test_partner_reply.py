# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Retain each partner response even when a newer attempt succeeds."""

from uuid import uuid4

from ops.handover.models import OfficeArrival, OfficeTransfer
from ops.models import Audit, Shipment

from .packets import ArrivalCase


class PartnerReply(ArrivalCase):
    def test_rejected_instructions_and_corrected_delivery_keep_distinct_receipts(self):
        def respond(transfer, op, key, status=200, **kw):
            return self.call(
                "post",
                f"transfers/{transfer['id']}/{op}",
                dict(digest=transfer["digest"], **kw),
                status,
                transfer["version"],
                HTTP_IDEMPOTENCY_KEY=key,
            )

        bad = self.publish(self.draft())
        before = self.read(bad)
        failure = dict(result="party", evidence="Consignee mismatch C108")
        back, done = str(uuid4()), str(uuid4())
        first = respond(bad, "return", back, **failure)
        self.assertEqual(first, respond(bad, "return", back, **failure))
        self.assertEqual(
            (first["state"], first["result"], first["revision"]), ("returned", "party", 1)
        )
        self.assertTrue(first["answered"])
        self.assertTrue(first["receipt"].startswith("RX"))
        self.receive(bad, before, status=409)
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        self.assertFalse(OfficeArrival.objects.exists())

        self.use(self.owner, self.workspace)
        path = f"shipments/{self.job['id']}"
        source = self.call("get", path)
        self.call(
            "patch", path, dict(consignee="Corrected customer 411"), version=source["version"]
        )
        revised = self.publish(self.draft(previous=bad["id"]))
        self.assertEqual((revised["revision"], revised["previous"]), (2, bad["id"]))
        self.assertNotEqual(revised["digest"], bad["digest"])
        self.assertEqual(revised["data"]["houses"][0]["consignee"], "Corrected customer 411")
        plan = self.read(revised)
        payload = dict(
            direction="import", rows=[self.map_row()], evidence="Reviewed against new order"
        )
        self.assertIn(
            "原始单据已变",
            str(respond(revised, "receive", done, 400, snapshot=before["snapshot"], **payload)),
        )
        self.assertFalse(Shipment.objects.filter(workspace=self.remote).exists())
        payload["snapshot"] = plan["snapshot"]
        final = respond(revised, "receive", done, **payload)
        self.assertEqual(respond(revised, "receive", done, **payload), final)
        self.assertEqual(respond(bad, "return", back, **failure), first)
        self.receive(revised, plan, status=409)
        self.assertEqual(final["state"], "accepted")
        self.assertTrue(final["answered"])
        self.assertTrue(final["receipt"].startswith("RX"))
        self.assertNotEqual(first["receipt"], final["receipt"])
        job = Shipment.objects.get(workspace=self.remote)
        self.assertEqual(
            (job.pk, job.consignee, job.stage),
            (final["local"][0], "Corrected customer 411", "draft"),
        )
        self.assertEqual(OfficeArrival.objects.get().transfer_id, revised["id"])
        self.assertEqual(OfficeTransfer.objects.count(), 2)

        for direction, ws in [("out", self.workspace), ("in", self.remote)]:
            self.use(self.owner, ws)
            for transfer, result, current, revision in [
                (first, "party", False, 1),
                (final, "", True, 2),
            ]:
                found = self.call(
                    "get", "transfers", dict(q=transfer["receipt"], direction=direction)
                )
                self.assertEqual(found["count"], 1)
                row = found["results"][0]
                self.assertEqual(
                    (
                        row["receipt"],
                        row["id"],
                        row["state"],
                        row["revision"],
                        row["result"],
                        row["current"],
                        row["answered"],
                    ),
                    (
                        transfer["receipt"],
                        transfer["id"],
                        transfer["state"],
                        revision,
                        result,
                        current,
                        transfer["answered"],
                    ),
                )
                record = self.call("get", f"transfers/{row['id']}")
                self.assertEqual(
                    record["local"],
                    [self.job["id"]] if direction == "out" else [job.pk if current else None],
                )
                if direction == "out":
                    self.assertNotIn("arrival", record)
                    for private in ("Local buyer", failure["evidence"], payload["evidence"]):
                        self.assertNotIn(private, str(record))
        events = Audit.objects.filter(
            workspace=self.remote, action__in=["transfer_returned", "transfer_accepted"]
        ).order_by("id")
        self.assertEqual(
            [(e.action, e.target, e.user_id) for e in events],
            [
                ("transfer_returned", bad["id"], self.owner.pk),
                ("transfer_accepted", revised["id"], self.owner.pk),
            ],
        )
        self.assertEqual([e.changes["digest"] for e in events], [bad["digest"], revised["digest"]])
        self.assertEqual(events[0].changes["basis"], failure["evidence"])
        self.assertEqual(events[1].changes["evidence"], payload["evidence"])
