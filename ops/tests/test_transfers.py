# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.handover.models import OfficeTransfer
from ops.models import Audit, Shipment

from .packets import TransferCase


class PacketTests(TransferCase):
    def test_whole_consol_exact_scope_independent_publication_and_privacy(self):
        extra = self.source_job(goods="Accessories", packages=7, weight="133.004", volume="1.8")
        spec = dict(self.spec, kind="consol", source=self.master["id"], fields=["master"])
        key = str(uuid4())
        x = self.create("transfers", spec, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(x, self.create("transfers", spec, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(x["size"], 2)
        self.assertEqual(x["local"], [self.job["id"], extra["id"]])
        self.assertEqual(x["data"]["master"]["mbl"], "MA-1987")
        expected = [
            (self.job["number"], "HO-101", "Textiles", 20, "278.900", "5.130"),
            (extra["number"], "HO-102", "Accessories", 7, "133.004", "1.800"),
        ]

        def reconcile(packet):
            self.assertEqual(
                [
                    tuple(
                        h[key] for key in ("number", "hbl", "goods", "pieces", "weight", "volume")
                    )
                    for h in packet["data"]["houses"]
                ],
                expected,
            )

        reconcile(x)
        self.assertNotIn("shipper", x["data"]["houses"][0])
        self.assertNotIn("reference", x["data"]["houses"][0])
        self.call("post", "transfers", self.spec, 409)
        self.act_on(x, "publish", 409)
        self.use(self.operator, self.workspace)
        self.act_on(x, "publish", 403)
        self.act_on(x, "discard", 403)
        self.use(self.owner, self.remote)
        self.call("get", f"transfers/{x['id']}", status=404)
        self.assertEqual(self.call("get", "transfers")["count"], 0)
        self.use(self.issuing_lead, self.workspace)
        self.act_on(x, "publish", 409, digest="0" * 64)
        received = self.publish(x)
        self.assertEqual(received["state"], "sent")
        self.assertEqual(received["digest"], x["digest"])
        self.assertEqual(received["data"], x["data"])
        reconcile(received)
        self.assertEqual(received["local"], [None, None])
        self.assertEqual(received["connection"]["agent"]["name"], "Origin agency")
        for private in [
            "Private",
            "Internal",
            "Supplier A",
            "Distributor B",
            "PO-444",
            "Receiving agency",
            "margin",
            "BK-2084",
            "kira",
            "member_manager",
            "counterpart",
            "reviewer",
            "author",
            "basis",
        ]:
            self.assertNotIn(private, str(received))
        for row in received["data"]["houses"]:
            self.assertEqual(
                set(row),
                {
                    "number",
                    "hbl",
                    "direct",
                    "goods",
                    "category",
                    "equipment",
                    "quantity",
                    "pieces",
                    "weight",
                    "volume",
                },
            )
        self.assertEqual(self.call("get", "transfers", {"q": "North", "pending": 1})["count"], 1)
        self.assertEqual(self.call("get", "transfers", {"q": extra["number"]})["count"], 1)
        self.act_on(received, "recall", 404)
        self.use(self.owner, self.workspace)
        self.act_on(x, "publish", 409)
        self.assertEqual(Audit.objects.filter(action="transfer_published").count(), 1)

    def test_recheck_versions_content_authority_and_quantity_before_release(self):
        x = self.draft()
        self.use(self.issuing_lead, self.workspace)
        Shipment.objects.filter(pk=self.job["id"]).update(weight=0)
        self.act_on(x, "publish", 400)
        Shipment.objects.filter(pk=self.job["id"]).update(weight="278.9", version=2)
        self.act_on(x, "publish", 409)
        self.act_on(x, "discard")
        x = self.draft()
        self.use(self.owner, self.remote)
        self.call("post", self.endpoint + "/close", self.proof, version=3)
        self.use(self.owner, self.workspace)
        self.act_on(x, "publish", 409)
        self.call("post", "transfers", self.spec, 409)
        self.assertFalse(OfficeTransfer.objects.exclude(released=None).exists())
        self.act_on(x, "discard")

    def test_return_correction_supersession_recall_and_concurrent_review(self):
        received = self.publish(self.draft())
        self.assertIn("Supplier A", str(received["data"]))
        self.assertIn("PO-444", str(received["data"]))
        self.use(self.owner, self.workspace)
        x = self.draft(previous=received["id"], fields=[])
        self.use(self.owner, self.remote)
        self.act_on(received, "return", 400, result="Internal note")
        back = self.act_on(received, "return", result="party", evidence="Local note 890")
        self.assertTrue(back["receipt"].startswith("RX"))
        self.act_on(received, "return", 409, result="route")
        self.use(self.issuing_lead, self.workspace)
        self.act_on(x, "publish", 409)
        self.act_on(x, "discard")
        entry = self.call("get", f"transfers/{received['id']}")
        self.assertNotIn("Local note 890", str(entry))
        self.assertEqual(entry["result"], "party")
        self.use(self.owner, self.workspace)
        new = self.publish(self.draft(previous=entry["id"], fields=["parties"]))
        self.assertEqual(new["revision"], 2)
        old = self.call("get", f"transfers/{entry['id']}")
        self.assertFalse(old["current"])
        self.assertEqual(old["next"], new["id"])
        self.assertNotIn("PO-444", str(new["data"]))
        self.use(self.owner, self.workspace)
        self.act_on(new, "recall")
        self.call("post", "transfers", self.spec | {"previous": entry["id"]}, 409)
        self.use(self.owner, self.remote)
        self.act_on(new, "return", 409, result="scope")
        self.assertEqual(self.call("get", "transfers")["count"], 2)

    def test_only_modes_fields_and_sources_covered_by_the_agreement(self):
        self.activate(modes=["air"], fields=[])
        self.call("post", "transfers", self.spec | {"link": self.link["id"], "fields": []}, 400)
        self.activate(modes=["ocean"], fields=["progress"])
        self.call("post", "transfers", self.spec | {"link": self.link["id"]}, 400)
        self.call("post", "transfers", self.spec | {"fields": ["notes"]}, 400)
        self.call("post", "transfers", self.spec | {"fields": ["master", "master"]}, 400)
        self.use(self.owner, self.remote)
        self.call("post", "transfers", self.spec, 404)
