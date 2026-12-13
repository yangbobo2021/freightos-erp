# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase, tag
from rest_framework.exceptions import ValidationError

from ops.models import Role
from ops.railnet import ecn
from ops.railnet import ecn_schema as schema
from ops.railnet.models import RailEcn, RailEcnMessage

from .rail import RailCase

HOW = "Use manage.py ecn_schemas --install for the ECN 1.4 catalogue."
EVN = "338447961008"


@tag("operator")
class Catalogue(SimpleTestCase):
    def test_missing_substituted_source_or_schema(self):
        with (
            TemporaryDirectory() as tmp,
            self.settings(RAIL_ECN_CATALOGUE=tmp),
            self.assertRaises(ValidationError),
        ):
            schema.catalogue()
        with self.assertRaises(ValidationError):
            schema.compile_schema(b"other")
        with self.assertRaises(ValidationError):
            schema.extract(b"other")
        with self.assertRaises(ValidationError):
            schema.inspect("<Other/>")


@skipUnless(schema.location().is_file(), HOW)
class ElectronicConsignment(RailCase):
    def setUp(self):
        super().setUp()
        self.a = self.station("100000")
        self.b = self.station("200000", "DEHAM")
        self.d = self.station("300000", "PLPOZ")
        self.t = self.train(self.a, self.b, self.d, start=-82)
        self.w = self.wagon(EVN, scheme="evn")
        self.place(self.t, self.slot(self.w, last=3))
        self.j = self.job(destination="PLPOZ", direction="export")
        self.r = self.booking(self.j, destination=self.d["id"], ready=self.at(-100))
        self.lot(self.r)
        self.booked(self.r)
        self.allocate(self.r, [self.t])
        paper = self.paper(self.r, "joint", boundary=self.b["id"])
        self.n = self.signed(
            self.prepare(
                self.r,
                paper,
                "joint",
                ref="112345",
                codes=[dict(part=paper["codes"][0]["part"], code="012345")],
            )
        )

    def start(self, status=201, **kw):
        data = dict(
            note=self.n["id"],
            partner=self.vendor["id"],
            agreement="Interchange 14",
            usage="P",
            side="offer",
            local="3456",
            remote="4567",
            own="1234",
            other="2345",
            dossier="1234202501050000001",
            ship_country="DE",
            delivery_country="PL",
            ship_city="Berlin",
            delivery_city="Poznan",
            origin_uic=80,
            boundary_uic=80,
            boundary_rail="EX",
            destination_rail="YZ",
            currency="EUR",
            charged="24000",
            tariff="T",
            transit="EUR",
            prepaid="EUR",
            collect="PLN",
            item=1,
            km=72,
            conversion=self.at(-75),
            **self.proof,
        )
        self.link = self.add("rail-ecn", data | kw, status)
        if status == 201:
            self.review(self.link)
        return self.link

    def proposal(self, kind="ECN", number=1, hour=-96, status=200, **kw):
        body = dict(identifier=str(number), reference="OUT" + str(number), **self.proof)
        with patch("ops.railnet.ecn_flow.timezone") as clock:
            clock.now.return_value = self.now + timedelta(hours=hour)
            if kind == "INFE":
                return self.act(
                    self.link,
                    "correct",
                    dict(body, party="Consignee", field="PhoneNumber", value="012345678") | kw,
                    status,
                )
            return self.act(self.link, "prepare", dict(body, message=kind) | kw, status)

    def send(self, kind="ECN", number=1, hour=-96):
        m = self.proposal(kind, number, hour)
        self.review(m)
        self.act(m, "dispatch", self.trace(hour + 1, "S" + str(number)))
        return m

    def partner(self, kind="ACK", hour=-91, number=1, **kw):
        a = RailEcn.objects.get(pk=self.link["id"])
        a.own, a.other = a.other, a.own
        a.local, a.remote = a.remote, a.local
        prev = a.messages.filter(state__in=("sent", "applied")).order_by("-pk").first()
        return ecn.make(
            a,
            kind,
            dict(identifier=str(number), reference="IN" + str(number), **kw),
            self.now + timedelta(hours=hour),
            prev,
        )

    def receive(self, raw, hour=-90, status=200):
        return self.act(
            self.link, "receive", dict(received=self.at(hour), original=raw, **self.proof), status
        )

    def arrive(self):
        self.launch_job(self.j)
        self.train_out(self.t, self.r)
        self.train_event(self.t, "arrive", -76)

    def test_partner_reply_controls_physical_transition(self):
        self.start()
        self.arrive()
        self.authority(self.t, self.r, -75, "transition", code=400)
        packet = self.send()
        self.authority(self.t, self.r, -75, "transition", code=400)
        ack = self.receive(self.partner())
        self.act(ack, "review", self.accept, 400)
        self.authority(self.t, self.r, -75, "transition", code=400)
        self.review(ack)
        self.assertEqual(self.extra(self.link)["state"], "accepted")
        self.assertEqual(RailEcnMessage.objects.get(pk=ack["id"]).reply_to_id, packet["id"])
        self.authority(self.t, self.r, -75, "transition")
        self.assertIn("1234202501050000001", str(self.view(self.n)))
        self.assertTrue(self.extra(self.link)["exchanged"])

    def test_semantic_conflicts_after_schema_and_dossier_reconciliation(self):
        self.start()
        self.send()
        raw = self.partner()
        for old, new in [
            (EVN, "338447961009"),
            (">12</NumberOfPackages", ">11</NumberOfPackages"),
            ("24000</GrossMass>", "24001</GrossMass>"),
            ("012345</NHMCode", "012346</NHMCode"),
            (">300000<", ">200000<"),
            ("1234202501050000001", "1234202501050000002"),
            ("<ReceivingCarrier>1234", "<ReceivingCarrier>7890"),
            ("CIM-SMGS", "SMGS-CIM"),
            (">Buyer<", ">Other<"),
            ("ACK</MessageType", "PRN</MessageType"),
            (">0</ECNVersionNumber", ">1</ECNVersionNumber"),
            ("</InterchangeHeader>", "<TestIndicator>1</TestIndicator></InterchangeHeader>"),
        ]:
            with self.subTest(old=old):
                altered = raw.replace(old, new)
                self.assertNotEqual(raw, altered)
                schema.inspect(altered)
                self.receive(altered, status=400)
        self.receive(raw.replace("1.4</xsdVersion", "1.2</xsdVersion"), status=400)
        self.receive(raw, hour=-92, status=400)
        self.receive(raw[:200], status=400)
        self.assertEqual(RailEcnMessage.objects.count(), 1)

    def test_refusal_then_correction_preserves_change_history_and_ids(self):
        self.start()
        self.send("PRN")
        self.proposal("ECN", 1, -94, 400)
        self.send("ECN", 2, -94)
        self.review(self.receive(self.partner("NACK")))
        self.assertEqual(self.extra(self.link)["state"], "refused")
        self.arrive()
        self.authority(self.t, self.r, -75, "transition", code=400)
        update = self.send("INFE", 3, -89)
        self.assertEqual(self.extra(update)["edition"], 1)
        self.assertIn("012345678", str(self.view(update)))
        self.send("ECN", 4, -87)
        raw = self.partner("ACK", -85, 2)
        self.receive(raw.replace("012345678", "012345679"), -84, 400)
        self.receive(raw.replace('CarrierCode="1234"', 'CarrierCode="2345"'), -84, 400)
        self.review(self.receive(raw, -84))
        self.authority(self.t, self.r, -75, "transition")
        self.assertEqual(self.extra(self.link)["edition"], 1)

    def test_receiving_side_corrected_notification_acknowledges_exact_version(self):
        self.start(side="take")
        self.review(self.receive(self.partner("PRN", -108), -107))
        changed = self.partner(
            "INFE", -105, 2, party="Consignor", field="PostalCode", value="12345"
        )
        self.receive(changed.replace('CarrierCode="2345"', 'CarrierCode="1234"'), -104, 400)
        self.receive(
            changed.replace('NumberOfModifiedVersion="1"', 'NumberOfModifiedVersion="0"'), -104, 400
        )
        self.review(self.receive(changed, -104))
        handover = self.receive(self.partner("ECN", -102, 3), -101)
        self.review(handover)
        ack = self.send("ACK")
        result = RailEcnMessage.objects.get(pk=ack["id"])
        self.assertEqual(result.payload, result.reply_to.payload)
        self.assertEqual(result.reply_to_id, handover["id"])
        self.assertEqual(result.edition, 1)
        self.assertEqual(self.extra(self.link)["state"], "accepted")

    def test_nonmatching_original_unavailable_and_agreement_withdrawal(self):
        self.start()
        r = self.proposal()
        self.assertFalse(self.view(r)["downloads"])
        self.act(self.n, "revoke", self.trace(-75), 400)
        self.review(r)
        blob = self.client.get(
            "/api" + r["link"] + "/download/xml/", dict(version=self.view(r)["version"])
        )
        self.assertEqual(blob.status_code, 200)
        schema.inspect(blob.content)
        RailEcnMessage.objects.filter(pk=r["id"]).update(original="<Changed/>")
        self.act(r, "dispatch", self.trace(-95), 400)
        self.act(r, "withdraw", self.proof)
        self.act(self.link, "terminate", self.trace(-94))
        self.act(self.n, "revoke", self.trace(-93))
        self.assertEqual(self.extra(self.n)["state"], "void")

    def test_test_exchange_cannot_satisfy_active_production_agreement(self):
        self.start(usage="T")
        self.send()
        raw = self.partner()
        self.review(self.receive(raw))
        self.start()
        self.send()
        self.receive(raw, status=400)
        self.arrive()
        self.authority(self.t, self.r, -75, "transition", code=400)
        self.assertEqual(self.extra(self.link)["state"], "awaiting")

    def test_unapproved_terms_isolation_and_late_production(self):
        self.start(400, dossier="1234202502300000001")
        self.start(400, destination_rail="")
        self.start(400, local="4567")
        self.start(400, ship_country="ZZ")
        self.start(usage="T")
        self.party(self.member(Role.SERVICE))
        self.call("get", self.link["link"].lstrip("/"), status=403)
        self.party(ws=self.remote)
        self.call("get", self.link["link"].lstrip("/"), status=404)
        self.party()
        self.arrive()
        self.authority(self.t, self.r, -75, "transition")
        self.start(400)

    def test_delivery_advice_cannot_replace_physical_release(self):
        self.start()
        self.send()
        self.review(self.receive(self.partner()))
        premature = self.receive(self.partner("AOD", -88, 2), -87)
        self.review(premature, 400)
        self.review(premature, decision="decline")
        self.arrive()
        self.authority(self.t, self.r, -75, "transition")
        self.authority(self.t, self.r, -74, "exit")
        self.train_event(self.t, "depart", -71)
        self.train_event(self.t, "arrive", -68)
        self.authority(self.t, self.r, -66, "entry")
        self.board_hop(self.t, self.r, -65, key="unload")
        self.train_event(self.t, "detach", -64)
        self.train_event(self.t, "finish", -63)
        self.step_job(self.j, "arrived", day=-2)
        attrs = dict(place="Counter", authority="Release")
        self.act(self.r, "notify", self.trace(-40, "Notice", channel="mail", **attrs))
        self.act(
            self.r,
            "collect",
            self.trace(
                -20,
                "Collection",
                lines=[dict(lot=self.extra(self.r)["lots"][0]["id"], packages=12, damaged=0)],
                **attrs,
            ),
        )
        self.review(self.receive(self.partner("AOD", -19, 3), -18))
        self.assertEqual(self.extra(self.link)["state"], "delivered")

    def test_published_uti_pattern_is_retained(self):
        self.start(side="take")
        original = self.partner("ECN")
        uti = """<UTI><Shared><UTIDetails><LoadingStatus>loaded</LoadingStatus><UTIType>CN</UTIType><Prefix>MSCU</Prefix><Number>663987</Number><Checkdigit>1</Checkdigit><Dimensions><LengthCode>12</LengthCode></Dimensions></UTIDetails></Shared><CIM/></UTI>"""
        data = (
            original[: original.index("<Good>")] + uti + original[original.index("</Good>") + 7 :]
        )
        with self.assertRaises(ValidationError):
            schema.inspect(data.replace(">WLT<", ">CT<"))
        self.assertIn("Number", str(schema.catalogue().error_log))
