# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import json
from pathlib import Path
from unittest import skipUnless
from uuid import uuid4

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from jsonschema import Draft7Validator

from ops.boards.freight import canonical_digest
from ops.models import Membership, Role
from ops.warehouse import epcis
from ops.warehouse.audit import audit
from ops.warehouse.models import Bin, HandlingAttempt, HandlingReport, StockEvent

from .warehouse import WarehouseCase, ago, house_data

SCHEMA = Path(".local/research/epcis.json")


class HandlingTests(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.handler = self.member(Role.HANDLER)
        self.pick = self.bin("P22", "pick", weight=8)

    def key(self, user):
        return Membership.objects.get(workspace=self.workspace, user=user).pk

    def channel(self, kind="rf", code="WH1", weight=8, site=None):
        return self.add(
            "handling-channels",
            dict(
                warehouse=(site or self.site)["id"],
                code=code,
                name="Move",
                kind=kind,
                weight=weight,
                minutes=4,
                **self.proof,
            ),
        )

    def assign(self, channel, code=201, **kw):
        p = self.positions().first()
        return self.add(
            "handling-jobs",
            dict(
                dict(
                    channel=channel["id"],
                    position=p.pk,
                    quantity=5,
                    worker=self.key(self.handler),
                    target=self.pick["id"],
                    due=ago(-120),
                    **self.proof,
                ),
                **kw,
            ),
            code,
        )

    def verify(self, r, **kw):
        return dict(
            dict(job=r["number"], source="A01", scan="REF", target="P22", quantity=5, **self.proof),
            **kw,
        )

    def download(self, r, key="command", status=200):
        return self.call(
            "get", r["link"][1:] + "/download/" + key, dict(version=self.view(r)["version"]), status
        )

    def dispatched(self):
        self.opening(self.row(7))
        r = self.assign(self.channel("wcs"))
        self.act(r, "issue", self.proof)
        return r, self.download(r)

    def packet(self, msg, status="accepted", identifier="ACK-1", **kw):
        fields = {k: msg[k] for k in ("version", "command", "digest", "channel", "job", "attempt")}
        fields.update(at=timezone.now().isoformat(), status=status, message=identifier)
        if status == "completed":
            fields.update(source="A01", target="P22", quantity="5", label=msg["items"][0]["stock"])
        return dict(packet=json.dumps(dict(fields, **kw)), **self.proof)

    def test_assignment_weights_reservations_and_restricted_rf_station(self):
        self.opening(self.row(10))
        c = self.channel()
        self.assign(c, 400, quantity=9)
        self.assign(self.channel("robot", "SMALL", 4), 400)
        self.assign(c, 400, worker=self.key(self.broker))
        self.assign(c, 400, due=ago())
        self.assign(c, 400, target=self.rack["id"])
        r = self.assign(c)
        self.assertEqual(self.positions().get().reserved, 5)
        self.assertEqual(Bin.objects.get(pk=self.pick["id"]).expected_id, r["id"])
        self.assign(c, 400, quantity=2)
        self.expect(self.row(1, place=self.pick), ref="DURING", code=400)
        self.act(r, "confirm", self.verify(r), 400)
        self.use(self.handler, self.workspace)
        directory = self.call("get", "work")
        self.assertEqual([a["slug"] for m in directory for a in m["boards"]], ["handling-jobs"])
        for url in [
            "overview",
            "work/inventory",
            "work/stock-ledger",
            "work/handling-channels",
            "team",
            "customers",
            "work/handling-jobs/0/new",
        ]:
            self.call("get", url, status=403)
        self.assertNotIn("River College", str(self.view(r)))
        for key in ("source", "target", "job", "scan", "quantity"):
            self.act(r, "confirm", self.verify(r, **{key: "6"}), 400)
        self.assertEqual(self.positions().get().quantity, 10)
        self.act(r, "confirm", self.verify(r))
        self.assertEqual(self.extra(r)["state"], "done")
        self.assertEqual(self.positions(bin__code="P22").get().quantity, 5)
        self.assertEqual(self.positions(bin__code="A01").get().reserved, 0)
        self.use(self.owner, self.workspace)
        self.assertFalse(self.view(r)["downloads"])
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_audit_detects_missing_handling_lock(self):
        self.opening(self.row(5))
        self.assign(self.channel())
        self.assertEqual(audit(self.workspace)["errors"], 0)
        Bin.objects.filter(pk=self.pick["id"]).update(expected=None)
        self.assertEqual(audit(self.workspace)["first_errors"][0][0], "handling-job")

    def test_channel_reassign_and_release_before_issue(self):
        self.opening(self.row(7))
        c = self.channel("wcs")
        r = self.assign(c)
        self.act(c, "pause", self.proof)
        self.act(r, "issue", self.proof, 400)
        self.act(c, "resume", self.proof)
        self.act(r, "assign", dict(worker=self.key(self.keeper), **self.proof))
        self.use(self.handler, self.workspace)
        self.call("get", r["link"][1:], status=404)
        self.use(self.owner, self.workspace)
        self.act(r, "cancel", self.proof)
        self.assertFalse(Bin.objects.get(pk=self.pick["id"]).expected_id)
        self.assertEqual(self.positions().get().reserved, 0)
        self.assertEqual(HandlingAttempt.objects.count(), 0)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_device_sequence_identity_replay_and_human_verification(self):
        r, msg = self.dispatched()
        self.assertEqual(msg, self.download(r))
        self.assertEqual(
            msg["digest"], canonical_digest({k: v for k, v in msg.items() if k != "digest"})
        )
        self.act(r, "report", self.packet(msg, "completed"), 400)
        for change in (
            dict(at=ago()),
            dict(channel="WH2"),
            dict(digest="x"),
            dict(attempt=True),
            dict(job="other"),
            dict(extra="bad"),
            dict(at="2026-01-01T20:00:00"),
            dict(at=ago(-1)),
        ):
            self.act(r, "report", self.packet(msg, **change), 400)
        self.act(r, "report", dict(packet='{"job":1,"job":2}', **self.proof), 400)
        self.assertEqual(HandlingReport.objects.count(), 0)
        args = dict(version=self.view(r)["version"], HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        data = self.packet(msg)
        res = self.act(r, "report", data, **args)
        self.assertEqual(self.act(r, "report", data, **args), res)
        self.act(r, "report", data, 409)
        self.act(r, "report", self.packet(msg, "failed"), 409)
        self.assertEqual(HandlingReport.objects.count(), 1)
        self.assertEqual(self.extra(r)["state"], "ack")
        self.act(r, "report", self.packet(msg, "completed", "ACK-2"))
        self.assertEqual(self.extra(r)["state"], "reported")
        self.assertEqual(self.positions().get().reserved, 5)
        self.assertEqual(StockEvent.objects.filter(kind="move").count(), 0)
        self.use(self.handler, self.workspace)
        self.act(r, "confirm", self.verify(r))
        self.assertEqual(self.positions(bin__code="A01").get().quantity, 2)
        self.assertEqual(StockEvent.objects.filter(kind="move").count(), 1)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_exception_holds_both_ends_until_independent_retry_or_void(self):
        r, msg = self.dispatched()
        self.act(r, "problem", dict(timeout=True, **self.proof), 400)
        self.act(r, "report", self.packet(msg, "rejected"))
        self.assertEqual(self.extra(r)["state"], "exception")
        d = self.verify(r, outcome="retry", target="")
        self.act(r, "resolve", d, 400)
        self.use(self.supervisor, self.workspace)
        self.act(r, "resolve", self.verify(r, outcome="retry"), 400)
        self.act(r, "resolve", d)
        self.use(self.owner, self.workspace)
        self.act(r, "issue", self.proof)
        self.act(r, "report", self.packet(msg, "accepted", "OLD"), 400)
        new = self.download(r)
        self.assertEqual(new["attempt"], 2)
        self.assertNotEqual(new["command"], msg["command"])
        self.act(r, "report", self.packet(new, "accepted", "ACK-2"))
        self.act(r, "report", self.packet(new, "completed", "ACK-3", target="OTHER"))
        self.assertEqual(self.extra(r)["state"], "exception")
        self.assertTrue(Bin.objects.get(pk=self.pick["id"]).expected_id)
        self.assertEqual(self.positions().get().reserved, 5)
        self.use(self.supervisor, self.workspace)
        self.act(r, "resolve", dict(d, outcome="void"))
        self.assertEqual(self.extra(r)["state"], "void")
        self.assertEqual(self.positions().get().reserved, 0)
        self.assertEqual(HandlingReport.objects.count(), 3)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def test_late_ack_receipt_operator_cannot_self_approve(self):
        r, msg = self.dispatched()
        HandlingAttempt.objects.update(expires=parse_datetime(ago()))
        self.use(self.supervisor, self.workspace)
        self.act(r, "report", self.packet(msg))
        self.assertEqual(self.extra(r)["state"], "exception")
        d = self.verify(r, outcome="confirm")
        self.act(r, "resolve", d, 400)
        self.use(self.member(Role.ADMIN), self.workspace)
        self.act(r, "resolve", d)
        self.assertEqual(self.positions(bin__code="P22").get().quantity, 5)
        self.assertEqual(audit(self.workspace)["errors"], 0)

    def plate_event(self):
        plate = "(00)123456789012345675"
        site = self.add("warehouses", house_data("NEW", gln="4006381333931"))
        contract = self.terms(site)
        source = self.bin("A01", site=site)
        self.pick = self.bin("P22", "pick", site=site, gln_extension="P22")
        self.opening(
            self.row(3, place=source, plate=plate),
            self.row(2, self.product("MAP"), source, plate=plate),
            contract=contract,
        )
        c = self.channel(site=site)
        self.assign(c, 400, quantity=3)
        r = self.assign(c)
        self.expect(self.row(1, place=source, plate=plate), contract=contract, ref="MORE", code=400)
        self.use(self.handler, self.workspace)
        self.act(r, "confirm", self.verify(r), 400)
        self.act(r, "confirm", self.verify(r, scan="]C100123456789012345675"))
        self.assertEqual(self.positions(bin__code="P22").count(), 2)
        self.assertEqual(audit(self.workspace)["errors"], 0)
        self.use(self.owner, self.workspace)
        doc = self.download(r, "epcis")
        self.assertEqual(doc, self.download(r, "epcis"))
        return doc

    def test_verified_whole_plate_epcis_event(self):
        e = self.plate_event()["epcisBody"]["eventList"][0]
        self.assertEqual(e["epcList"], ["https://id.gs1.org/00/123456789012345675"])
        self.assertEqual(e["readPoint"]["id"], "https://id.gs1.org/414/4006381333931/254/P22")
        self.assertEqual(e["action"], "OBSERVE")
        self.assertEqual(e["eventTimeZoneOffset"], e["eventTime"][-6:])

    @skipUnless(SCHEMA.exists(), "Download GS1 2.0.1 schema per docs/devices.md")
    def test_epcis_against_published_gs1_json_schema(self):
        raw = SCHEMA.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), epcis.SHA256)
        schema = json.loads(raw)
        Draft7Validator.check_schema(schema)
        Draft7Validator(schema, format_checker=Draft7Validator.FORMAT_CHECKER).validate(
            self.plate_event()
        )
