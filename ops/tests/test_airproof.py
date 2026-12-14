# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from ops.air import one_record as wire
from ops.air.models import AirDisclosure, House
from ops.models import Role, Task
from ops.teamwork.access import requirements

from .air import GroundCase


class Exchange(GroundCase):
    def setUp(self):
        super().setUp()
        self.manager = self.member(Role.MANAGER)
        self.credential = None
        self.day = timezone.localdate()

    def operator(self, user=None):
        self.use(user or self.owner, self.workspace)

    def start(self, direct=False, n=1):
        self.setup_file(n, direct)
        self.credential = self.license("QA-11")
        self.review(credential=self.credential["id"])
        self.h = House.objects.get(pk=self.allocations[0]["house"])

    def license(self, reference):
        row = self.add(
            "air-credentials",
            dict(
                customer=self.customer["id"],
                shipper="Sail",
                issuer="Agent",
                reference=reference,
                origin="PVG",
                valid_from=str(self.day - timedelta(days=5)),
                valid_until=str(self.day + timedelta(days=5)),
            ),
        )
        self.operator(self.manager)
        self.receipt(row, "verify")
        self.operator()
        return row

    def values(self, suffix="01"):
        d = {
            k: "https://partner.example.org/objects/" + k + "/" + suffix
            for k in wire.FIELDS
            if k != "master_id" or not self.h.shipment.direct
        }
        return dict(d, issued_on=wire.time(self.t(-42)), status="NSC")

    def original(self, raw=None, *, job=0, checked=True, kind="other"):
        if raw is None:
            raw = wire.encoded(
                wire.graph(self.master_row["mbl"], self.h.shipment.hbl, self.values())
            ).decode()
        doc = self.create("documents", dict(shipment=self.jobs[job]["id"], kind=kind, text=raw))
        if checked:
            doc = self.call(
                "post",
                f"documents/{doc['id']}/review",
                dict(fields={}, note="Confirmed"),
                200,
                doc["version"],
            )
        return doc

    def basis(self, doc, status=200, **other):
        d = dict(
            dict(
                original=doc["id"],
                recipient="Maple Cargo",
                gate="receive",
                channel="Partner dashboard",
                deadline=str(self.day + timedelta(days=1)),
            ),
            **other,
        )
        r = self.act(self.file, "proof", d, status)
        if status == 200:
            return dict(
                r["preview"]["options"][0]["values"], authority="Signed disclosure authority"
            )

    def submit(self, doc, **other):
        return self.act(self.file, "prepare-proof", self.basis(doc, **other))

    def approve(self, row):
        decision = dict(evidence="Compare original", decision="approved")
        self.act(row, "review", decision, 400)
        self.operator(self.manager)
        self.act(row, "review", decision)
        self.operator()

    def download(self, row, key="one-record", status=200, version=None):
        url = "/api" + row["link"] + "/download/" + key + "/"
        response = self.client.get(url, dict(version=version or self.view(row)["version"]))
        self.assertEqual(response.status_code, status)
        if status == 200:
            return response.content

    def send(self, row, reference="P-10", status=200, **other):
        request = dict(
            reference=reference,
            checksum=self.extra(row)["checksum"],
            sent=timezone.now().isoformat(),
            evidence="Transmission confirmation",
        )
        self.act(row, "send", dict(request, **other), status)

    def reply(self, row, reference="P-10", status=200, **other):
        request = dict(
            transmission=reference,
            reference="ANS-" + reference,
            decision="accepted",
            at=timezone.now().isoformat(),
            evidence="Channel record",
        )
        self.act(row, "reply", dict(request, **other), status)

    def duty(self, row):
        return Task.objects.get(workspace=self.workspace, work_link=row["link"], completed_at=None)

    def test_linked_original_independent_approval_and_recipient_history_for_one_house(self):
        self.start(n=2)
        doc = self.original()
        proposed = self.basis(doc)
        for key, value in self.values().items():
            self.assertEqual(proposed[key], value)
        self.act(self.file, "prepare-proof", dict(proposed, status="SCO"), 400)
        self.act(self.file, "prepare-proof", dict(proposed, recipient="Different"), 409)
        row = self.act(self.file, "prepare-proof", proposed)
        self.assertIn(AirDisclosure.objects.get().prepared_id, requirements(self.duty(row)).blocked)
        self.download(row, status=404)
        self.approve(row)
        self.assertEqual(requirements(self.duty(row)).operation, "send")
        data = self.download(row)
        self.assertEqual(sha256(data).hexdigest(), self.extra(row)["checksum"])
        self.assertEqual(
            wire.extract(data.decode(), self.master_row["mbl"], self.h.label), self.values()
        )
        self.assertEqual(len(json.loads(data)["@graph"]), 4)
        for withheld in (
            "Maple Cargo",
            "Signed disclosure authority",
            "QA-11",
            self.jobs[1]["hbl"],
            "Sail",
        ):
            self.assertNotIn(withheld, data.decode())
        self.assertIsNone(self.extra(row)["history"][-1].get("occurred"))
        self.assertEqual(self.extra(row)["state"], "ready")
        self.send(row, status=409, checksum="5" * 64)
        self.send(row, status=400, sent=self.t(-5))
        self.send(row)
        self.assertEqual(self.duty(row).source, "proof-sent")
        self.reply(row, reference="P-99", status=400)
        self.reply(row, status=400, at=self.t(-2))
        self.reply(row)
        self.assertFalse(Task.objects.filter(work_link=row["link"], completed_at=None).exists())
        self.reply(row, status=400)
        self.basis(doc, status=400, recipient="MAPLE  cargo")
        self.assertEqual(self.extra(row)["state"], "accepted")
        self.assertEqual(
            json.loads(self.download(row, "evidence"))["history"][-1]["event"], "accepted"
        )
        self.assertIn(row["link"], str(self.view(self.file)))
        self.assertIn(row["link"], str(self.view(self.credential)))

    def test_direct_manual_links_need_distinct_iris_and_current_originals(self):
        self.start(True)
        doc = self.original("Original statement from partner")
        proposal = self.basis(doc)
        self.assertNotIn("status", proposal)
        self.assertNotIn("issuer_id", proposal)
        d = dict(proposal, **self.values())
        for key, value in (
            ("status", "UNKNOWN"),
            ("master_id", "https://example.org/a"),
            ("issued_on", self.t(2)),
            ("issuer_id", d["waybill_id"]),
            ("issuer_id", "unverified"),
            ("issued_on", self.t(-310)),
        ):
            self.act(self.file, "prepare-proof", dict(d, **{key: value}), 400)
        row = self.act(self.file, "prepare-proof", d)
        self.approve(row)
        data = json.loads(self.download(row))
        self.assertEqual(len(data["@graph"]), 3)
        self.assertEqual(
            data["@graph"][0][wire.CARGO + "waybillType"], {"@id": wire.CARGO + "DIRECT"}
        )
        self.assertNotIn(wire.CARGO + "masterWaybill", data["@graph"][0])
        self.call(
            "post", f"documents/{doc['id']}/archive", dict(reason="Changed"), 200, doc["version"]
        )
        self.assertEqual(self.extra(row)["state"], "invalid")
        self.assertEqual(self.duty(row).source, "proof-invalid")
        self.download(row, status=404)
        self.send(row, status=400)
        self.act(self.file, "prepare-proof", d, 409)

    def test_different_house_wrong_graph_and_unreviewed_paper_are_not_accepted(self):
        self.start(n=2)
        self.basis(self.original(job=1), 400)
        self.basis(self.original("Not checked", checked=False), 400)
        self.basis(self.original("Invoice", kind="invoice"), 400)
        base = wire.graph(self.master_row["mbl"], self.h.label, self.values())
        data = wire.encoded(base).decode()
        for broken in (
            data.replace(self.h.label, self.jobs[1]["hbl"]),
            data.replace("shipment_id/01", "other", 1),
            data.replace("NSC", "XYZ"),
            data.replace("securityDeclarations", "supplement"),
            data.replace('"@graph":', '"@context":"https://example.org/other","@graph":'),
            data.replace('"@graph":', '"@graph":[],"@graph":'),
        ):
            self.assertNotEqual(data, broken)
            self.basis(self.original(broken), 400)
        self.assertFalse(AirDisclosure.objects.exists())

    def test_replaced_transmission_keeps_a_late_response_without_authorizing_new_edition(self):
        self.start()
        doc = self.original()
        row = self.submit(doc)
        self.approve(row)
        self.send(row)
        self.receipt(self.credential, "withdraw")
        self.assertEqual(self.extra(row)["state"], "invalid")
        self.download(row, status=404)
        self.review(credential=self.license("QA-12")["id"])
        new_doc = self.original("Reissued statement")
        self.basis(new_doc, 400, gate="record")
        fresh = self.act(self.file, "prepare-proof", dict(self.basis(new_doc), **self.values("02")))
        self.assertEqual(self.extra(fresh)["edition"], 2)
        self.reply(row)
        self.assertFalse(self.extra(row)["active"])
        self.assertEqual(self.extra(row)["history"][-1]["event"], "late")
        self.assertEqual(self.extra(fresh)["state"], "review")
        self.approve(fresh)
        self.send(fresh, status=400)
        self.send(fresh, "P-12")
        self.reply(fresh, "P-12", decision="returned")
        self.assertEqual(self.extra(fresh)["state"], "returned")
        self.assertEqual(self.duty(fresh).source, "proof-returned")
        self.operator(self.manager)
        self.act(fresh, "cancel", dict(evidence="Written withdrawal and confirmed disposition"))
        self.assertFalse(self.extra(fresh)["active"])
        self.assertFalse(Task.objects.filter(work_link=fresh["link"], completed_at=None).exists())

    def test_acceptance_cutoff_by_recipient_rechecked_on_both_flight_events(self):
        self.start()
        doc = self.original()
        with patch("django.utils.timezone.now", return_value=self.base - timedelta(hours=24)):
            one = self.submit(doc)
            self.approve(one)
            self.send(one)
            two = self.submit(doc, recipient="Other carrier", gate="depart")
            self.approve(two)
            self.send(two, "D-10")
        # Resume the current day's shift after replaying yesterday's approvals.
        self.operator()
        order = self.history([self.flight(at=-10, eta=-2)])
        self.packed(order)
        self.receipt(order, "receive", -16, 400)
        self.reply(one, at=self.t(-15))
        self.receipt(order, "receive", -16, 400)
        self.receipt(order, "receive", -14)
        self.receipt(order, "depart", -10, 400)
        self.reply(two, "D-10", at=self.t(-12))
        self.review(credential=self.credential["id"])
        self.assertEqual(self.extra(two)["state"], "invalid")
        self.receipt(order, "depart", -10, 400)
        self.act(one, "cancel", dict(evidence="Recipient has withdrawn the condition"))
        self.act(two, "cancel", dict(evidence="Written agreement"))
        self.receipt(order, "depart", -10)

    def test_office_role_and_stale_download_isolation(self):
        self.start()
        row = self.submit(self.original())
        self.approve(row)
        self.download(row, status=409, version=1)
        self.operator(self.member(Role.AUDITOR))
        self.download(row, status=404)
        self.download(row, "evidence")
        self.act(row, "cancel", dict(evidence="No"), 403)
        self.operator(self.member(Role.SALES))
        self.call("get", row["link"].lstrip("/"), status=403)
        self.assertNotIn(row["number"], str(self.view(self.file)))
        self.use(self.owner, self.remote)
        self.call("get", row["link"].lstrip("/"), status=404)

    def test_upload_original_bytes_for_a_single_house_then_compare_an_independent_download(self):
        self.start(n=2)
        graph = wire.graph(self.master_row["mbl"], self.h.label, self.values())
        raw = wire.encoded(graph)

        def upload(data, expected, job=0, kind="other"):
            return self.call(
                "post",
                "documents",
                dict(
                    file=SimpleUploadedFile("prior.jsonld", data),
                    shipment=self.jobs[job]["id"],
                    kind=kind,
                ),
                expected,
                format="multipart",
            )

        upload(raw, 400, job=1)
        upload(raw, 400, kind="invoice")
        for data in [
            b"missing",
            b"\xff",
            raw + b" " * 60000,
            raw + b"\x00",
            raw[:-50],
            raw + b"{}",
        ]:
            upload(data, 400)
        item = upload(raw, 201)
        self.assertEqual(item["fields"], {})
        self.basis(item, 400)
        original = self.client.get(f"/api/documents/{item['id']}/original/")
        self.assertEqual(b"".join(original.streaming_content), raw)
        self.call(
            "post",
            f"documents/{item['id']}/review",
            dict(fields={}, note="Original checked"),
            200,
            item["version"],
        )
        row = self.submit(item)
        self.approve(row)
        self.assertEqual(self.download(row), raw)

    def test_origin_midnight_suspends_disclosure_and_prompts_replacement(self):
        self.start()
        row = self.submit(self.original())
        self.approve(row)
        self.send(row)
        self.reply(row)
        valid_until = self.day + timedelta(days=5)
        midnight = datetime.combine(valid_until, datetime.min.time(), tzinfo=UTC) + timedelta(
            hours=16
        )
        with timezone.override("America/Los_Angeles"):
            with patch("django.utils.timezone.now", return_value=midnight - timedelta(seconds=1)):
                self.operator()
                self.download(row)
                self.act(row, "mark-invalid", dict(evidence="Still in force"), 400)
            with patch("django.utils.timezone.now", return_value=midnight):
                self.assertEqual(timezone.localdate(), valid_until)
                self.download(row, status=404)
                self.assertIn("资料失效", str(self.view(row)["state"]))
                self.act(row, "mark-invalid", dict(evidence="Expired at the station"))
                self.assertEqual(self.extra(row)["state"], "invalid")
                self.assertEqual(self.duty(row).source, "proof-invalid")
                self.assertEqual(self.extra(row)["history"][-2]["event"], "accepted")
