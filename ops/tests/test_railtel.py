# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase, tag
from rest_framework.exceptions import ValidationError

from ops.models import Role
from ops.rail.models import RailEvent
from ops.railnet import telematics as tel
from ops.railnet import xsd
from ops.railnet.models import RailChannel, RailPacket, RailResponse

from .rail import RailCase

VERIFIED = xsd.folder().joinpath(xsd.MAIN).exists()
HOW = "Use manage.py rail_schemas --install for the official ERA TD105 verification."
EVN = "338447961008"


@tag("operator")
class Catalogue(SimpleTestCase):
    def test_unavailable_and_nonmatching_files_fail_closed(self):
        with (
            TemporaryDirectory() as tmp,
            self.settings(RAIL_TEL_CATALOGUE=tmp),
            self.assertRaises(ValidationError),
        ):
            xsd.schemas()
        with self.assertRaises(ValidationError):
            xsd.verify({xsd.ACK: b"other"})
        with self.assertRaises(ValidationError):
            xsd.inspect("<Other/>")

    @skipUnless(VERIFIED, HOW)
    def test_real_era_catalogue_checks_children_and_namespace(self):
        self.assertEqual(len(xsd.schemas()), 2)
        with self.assertRaises(ValidationError):
            xsd.inspect(f'<WagonStatusMessages xmlns="{xsd.NS}"/>')


def ci(m, status="ACK", key="Ack-1"):
    return f"""<LI_TechnicalAck>
    <ResponseStatus>{status}</ResponseStatus><AckIndentifier>{key}</AckIndentifier>
    <MessageReference><MessageType>{m.message}</MessageType>
    <MessageTypeVersion>{m.edition}</MessageTypeVersion>
    <MessageIdentifier>{m.identifier}</MessageIdentifier>
    <MessageDateTime>{m.prepared.isoformat()}</MessageDateTime></MessageReference>
    <Sender>{m.sender}</Sender><Recipient>{m.recipient}</Recipient>
    <RemoteLIName>Rail-CI</RemoteLIName><RemoteLIInstanceNumber>2</RemoteLIInstanceNumber>
    <MessageTransportMechanism>WEBSERVICE</MessageTransportMechanism></LI_TechnicalAck>"""


@skipUnless(VERIFIED, HOW)
class Telematics(RailCase):
    def setUp(self):
        super().setUp()
        self.line()
        self.t = self.train(start=-82)
        self.w = self.wagon(EVN, scheme="evn")
        self.place(self.t, self.slot(self.w))
        self.locations = [
            dict(station=self.a["id"], primary=321),
            dict(station=self.b["id"], primary=142),
        ]

    def setup_channel(self, status=201, **kw):
        return self.add(
            "rail-channels",
            dict(
                dict(
                    train=self.t["id"],
                    partner=self.vendor["id"],
                    local="ZA01",
                    remote="ZB02",
                    service="EX12",
                    agreement="Data agreement",
                    instance=2,
                    remote_name="Rail-CI",
                    locations=self.locations,
                    scope="both",
                    **self.proof,
                ),
                **kw,
            ),
            status,
        )

    def start(self, depart=True, **kw):
        self.ch = self.setup_channel(**kw)
        self.review(self.ch)
        self.train_event(self.t, "activate", -82)
        self.train_event(self.t, "couple", -81.9)
        if depart:
            self.train_event(self.t, "depart", -81)

    def out(self, message="4005", code=200):
        event = RailEvent.objects.get(kind="depart")
        return self.act(
            self.ch, "prepare", dict(message=message, event=event.pk, **self.proof), code
        )

    def send(self, message="4005"):
        with patch("django.utils.timezone.now", return_value=self.now - timedelta(hours=60)):
            item = self.out(message)
        self.review(item)
        self.act(item, "dispatch", dict(at=self.at(-59), reference="REF" + message, **self.proof))
        return item, RailPacket.objects.get(pk=item["id"])

    def receive(self, original, code=200, n=-10):
        return self.act(
            self.ch, "receive", dict(original=original, received=self.at(n), **self.proof), code
        )

    def inbound(self, kind, key, body, n=-20):
        root = tel.ROOTS[kind]
        return f"""<{root} xmlns="{xsd.NS}">
          <MessageHeader><MessageReference><MessageType>{kind}</MessageType>
          <MessageTypeVersion>4.0.0</MessageTypeVersion><MessageIdentifier>{key}</MessageIdentifier>
          <MessageDateTime>{self.at(n)}</MessageDateTime></MessageReference>
          <Sender>ZB02</Sender><Recipient>ZA01</Recipient></MessageHeader>
          {body}</{root}>"""

    def actual(self, kind="4005", key="Incoming", when=-77, status="1"):
        return self.inbound(
            kind,
            key,
            f"""<MessageStatus>{status}</MessageStatus>
          <OperationalTrainNumberIdentifier><OperationalTrainNumber>EX12</OperationalTrainNumber></OperationalTrainNumberIdentifier>
          <TrainLocationReport><Location><CountryCodeISO>DE</CountryCodeISO><LocationPrimaryCode>00142</LocationPrimaryCode></Location>
          <LocationDateTime>{self.at(when)}</LocationDateTime><TrainLocationStatus>01</TrainLocationStatus>
          <BookedLocationDateTime>{self.at(-77)}</BookedLocationDateTime></TrainLocationReport>""",
        )

    def test_channel_scope_and_frozen_schedule(self):
        self.setup_channel(400, local="A")
        self.setup_channel(400, edition="3.5.1")
        self.setup_channel(400, locations=[self.locations[0]] * 2)
        self.setup_channel(400, remote="ZA01")
        ch = self.setup_channel()
        self.act(ch, "review", self.accept, 400)
        self.review(ch)
        change = dict(first=1, minutes=10, reference="T1", **self.proof)
        self.act(self.t, "change", change, 400)
        self.act(ch, "retire", self.proof)
        self.act(self.t, "change", change)
        self.start(scope="im")
        self.out("5020", 400)
        self.party(ws=self.remote)
        self.call("get", self.ch["link"][1:], status=404)

    def test_originating_actual_and_wagons_go_through_schema_and_handoff(self):
        self.start()
        actual, row = self.send()
        original = xsd.inspect(row.original)
        self.assertEqual(original.findtext("{*}TrainLocationReport/{*}TrainLocationStatus"), "02")
        self.assertEqual(self.extra(actual)["state"], "sent")
        wagon = self.out("5020")
        self.act(wagon, "review", self.accept, 400)
        self.review(wagon)
        self.assertEqual(self.extra(wagon)["state"], "ready")
        doc = RailPacket.objects.get(pk=wagon["id"])
        self.assertIn(EVN, doc.original)
        self.assertEqual(doc.details["rows"][0]["status"], "03")
        response = self.client.get(
            "/api" + wagon["link"] + "/download/xml/", dict(version=doc.version)
        )
        self.assertEqual(response.content.decode(), doc.original)
        self.act(wagon, "dispatch", dict(at=self.at(-2), reference="R", **self.proof), 400)
        self.act(wagon, "withdraw", self.proof)
        self.assertEqual(self.extra(wagon)["state"], "void")
        self.act(self.ch, "retire", self.proof, 400)
        self.party(self.member(Role.WAREHOUSE))
        self.call("get", wagon["link"][1:], status=403)

    def test_positive_technical_ack_and_receipt_do_not_decide_business_outcome(self):
        self.start()
        packet, m = self.send()
        for source in (
            ci(m).replace("ZA01", "ZX01"),
            ci(m).replace("Rail-CI", "Invalid"),
            ci(m).replace(m.identifier, "unknown"),
            ci(m).replace("4.0.0", "3.5.1"),
        ):
            self.receive(source, 400)
        item = self.receive(ci(m))
        self.receive(ci(m), 400)
        self.review(item)
        self.assertEqual(self.extra(packet)["ack"], "ack")
        self.assertEqual(self.extra(packet)["state"], "sent")
        self.receive(ci(m, key="Ack-2"), 400)
        reply = self.inbound(
            "2007",
            "Notice",
            f"""<RelatedReference><RelatedType>4005</RelatedType>
             <RelatedIdentifier>{m.identifier}</RelatedIdentifier>
             <RelatedMessageDateTime>{m.prepared.isoformat()}</RelatedMessageDateTime></RelatedReference>""",
        )
        receipt = self.receive(reply)
        self.review(receipt)
        self.assertEqual(self.extra(packet)["state"], "sent")
        self.assertEqual(RailResponse.objects.count(), 2)
        self.party(self.lead)
        self.act(packet, "settle", self.trace(-4, decision="accept"))
        self.assertEqual(self.extra(packet)["result"], "accept")
        self.assertEqual(self.extra(self.t)["state"], "running")

    def test_negative_transport_response_and_processing_error(self):
        self.start()
        packet, m = self.send()
        self.review(self.receive(ci(m, "NACK")))
        self.assertEqual(self.extra(packet)["state"], "failed")
        packet, m = self.send("5020")
        error = self.inbound(
            "9000",
            "Err-1",
            f"""<MessageStatus>1</MessageStatus>
          <AdministrativeContactInformation><Name>Test</Name></AdministrativeContactInformation>
          <ErrorCauseReference><MessageReference><MessageType>5020</MessageType>
          <MessageTypeVersion>4.0.0</MessageTypeVersion><MessageIdentifier>{m.identifier}</MessageIdentifier>
          <MessageDateTime>{m.prepared.isoformat()}</MessageDateTime></MessageReference></ErrorCauseReference>
          <Error><TypeOfError>1</TypeOfError><Severity>2</Severity><ErrorCode>6001</ErrorCode>
          <FreeTextField>Service not found</FreeTextField></Error>""",
        )
        self.review(self.receive(error))
        self.assertEqual(self.extra(packet)["result"], "error")
        self.assertEqual(self.extra(packet)["state"], "failed")

    def test_inbound_actual_requires_correct_station_service_and_independent_execution(self):
        self.start()
        doc = self.actual()
        for prior, error in (
            ("EX12", "OTHER"),
            ("00142", "00321"),
            ("ZB02", "ZA01"),
            ("4.0.0", "3.0.0"),
            ("4005", "4004"),
            ("DE", "GB"),
            ("TAFTSI/4.0", "TAFTSI/3.0"),
        ):
            self.receive(doc.replace(prior, error), 400)
        self.receive(doc, 400, n=-55)
        packet = self.receive(doc)
        self.receive(doc, 400)
        self.review(packet)
        self.assertEqual(self.extra(self.t)["state"], "running")
        receipt = self.act(self.ch, "receipt", dict(reference=packet["id"], **self.proof))
        self.review(receipt)
        self.assertEqual(self.extra(receipt)["kind"], "2007")
        args = dict(wagons=1, **self.proof)
        self.act(packet, "adopt", args, 400)
        self.party(self.lead)
        self.act(packet, "adopt", dict(args, wagons=2), 400)
        self.act(packet, "adopt", args)
        self.assertEqual(self.extra(self.t)["state"], "present")
        self.assertEqual(self.extra(packet)["event"], RailEvent.objects.get(kind="arrive").pk)
        self.assertEqual(self.extra(self.w)["station"], self.b["id"])

    def test_forecast_modification_and_interruptions_remain_evidence(self):
        self.start()
        event = self.inbound(
            "4006",
            "I1",
            f"""<MessageStatus>1</MessageStatus>
          <OperationalTrainNumberIdentifier><OperationalTrainNumber>EX12</OperationalTrainNumber></OperationalTrainNumberIdentifier>
          <InterruptionPoint><Location><CountryCodeISO>DE</CountryCodeISO><LocationPrimaryCode>00321</LocationPrimaryCode></Location>
          <Interruption><InterruptionDateTime>{self.at(-79)}</InterruptionDateTime></Interruption></InterruptionPoint>""",
        )
        for source in [
            self.actual("4004", "Prediction", 3),
            self.actual(key="Changed", status="2"),
            event,
        ]:
            packet = self.receive(source)
            self.review(packet)
            self.assertEqual(self.extra(packet)["state"], "checked")
            self.act(packet, "adopt", dict(wagons=1, **self.proof), 400)
        self.assertEqual(self.extra(self.t)["state"], "running")

    def test_unresolved_or_confirmed_revision_stops_adoption_of_initial_report(self):
        self.start()
        primary = self.receive(self.actual())
        self.review(primary)
        change = self.receive(self.actual(key="Revision", status="2", when=-76))
        args = dict(wagons=1, **self.proof)
        self.party(self.lead)
        self.act(primary, "adopt", args, 400)
        self.party()
        self.review(change)
        self.party(self.lead)
        self.act(primary, "adopt", args, 400)
        self.assertEqual(self.extra(self.t)["state"], "running")
        self.train_event(self.t, "arrive", -76)
        self.assertEqual(self.extra(self.t)["state"], "present")

    def test_partner_wagon_event_matches_real_train_and_unique_vehicle(self):
        self.start()
        row = f"""<WagonStatusMessage><ReportingRU>ZB02</ReportingRU>
        <MessageCreationDateTime>{self.at(-45)}</MessageCreationDateTime>
        <WagonNumberFreight>{EVN}</WagonNumberFreight>
        <Event><EventType>03</EventType><EventDateTime>{self.at(-81)}</EventDateTime>
        <EventLocationInformation><EventLocation><CountryCodeISO>DE</CountryCodeISO>
        <LocationPrimaryCode>00321</LocationPrimaryCode></EventLocation></EventLocationInformation></Event>
        <Train><OperationalTrainNumberIdentifier><OperationalTrainNumber>EX12</OperationalTrainNumber></OperationalTrainNumberIdentifier></Train>
        </WagonStatusMessage>"""
        self.receive(self.inbound("5020", "W1", row + row), 400)
        self.receive(self.inbound("5020", "W2", row.replace(EVN, "338447961009")), 400)
        self.review(self.receive(self.inbound("5020", "W3", row)))
        self.assertTrue(RailChannel.objects.get().packets.filter(state="checked").exists())
