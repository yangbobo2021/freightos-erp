# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Synthetic EDI fixtures exercise partner correlation without sending to a network."""

from datetime import timedelta
from unittest.mock import patch

from ops.railnet.models import RailInstruction

from .rail import RailCase


class Carload(RailCase):
    def profile(self, status=201, **kw):
        opts = dict(
            carrier=self.carrier["id"],
            profile="cn8050",
            usage="P",
            sender="SITE",
            qualifier="ZZ",
            application="APP",
            separator="tilde",
            zone="UTC",
            agreement="Carrier authority 10",
            **self.proof,
        )
        return self.add("rail-mailboxes", opts | kw, status)

    def begin(self, origin="USCHI", destination="USNYC", usage="P", bnsf=False):
        self.a = self.station("OR", origin)
        self.b = self.station("DES", destination)
        self.mail = self.profile(
            usage=usage,
            **(dict(profile="bnsf4010", qualifier="02", separator="hex15") if bnsf else {}),
        )
        self.review(self.mail)
        self.origin = origin
        self.destination = destination
        self.note = self.document(1)

    def document(self, i):
        domestic = self.origin[:2] == self.destination[:2]
        tag = str(i)
        t = self.train(reference="RUN" + tag, service="S" + tag)
        self.place(t, self.slot(self.wagon(f"TSTX12345{i}", scheme="mark")))
        job = self.job(
            tag,
            origin=self.origin,
            destination=self.destination,
            direction="domestic" if domestic else "export",
        )
        r = self.booking(job, "O" + tag)
        self.lot(r)
        self.booked(r, "K" + tag)
        self.allocate(r, [t])
        n = self.prepare(r, self.paper(r, "na"), "na", ref="WB" + tag)
        self.review(n)
        return n

    def proposed(self):
        return self.act(self.mail, "assemble", dict(note=self.note["id"]))["preview"]

    def build(self, status=200, seq=1, **kw):
        preview = self.proposed()
        template = preview["next"]
        data = dict(
            preview["options"][0]["values"],
            interchange=f"{seq:09d}",
            batch=str(90 + seq),
            transaction="0001",
            start_city="Chicago",
            start_region="IL",
            start_postal="60601",
            end_city="New York",
            end_region="NY",
            end_postal="10001",
            contact="Contact",
            phone="2025550134",
            scale="Scale reference",
            authority="Shipper authority",
            **self.proof,
        )
        data.update(
            dict(net_lb=50000) if template in ("prepare-USCA", "prepare-USUS") else dict(net=23000)
        )
        if template not in ("prepare-USUS", "prepare-CACA"):
            data["section"] = "N"
        if template == "prepare-bnsf":
            data.update(payment="PP", price_kind="CT", price="C104", price_issuer="BNSF")
        else:
            data.update(release=True, pack="PCS", email="freight@example.org")
        if self.origin[:2] == "CA":
            data.update(start_city="Toronto", start_postal="M5V 1A1", start_region="ON")
        if self.destination[:2] == "CA":
            data.update(end_city="Vancouver", end_postal="V6B 1P1", end_region="BC")
        if template in ("prepare-CAUS", "prepare-USCA"):
            data.update(
                origin=self.origin[:2],
                hs="111111",
                broker="Brokers",
                broker_address="Third Street",
                broker_city=data["end_city"],
                broker_region=data["end_region"],
                broker_postal=data["end_postal"],
                broker_authority="Agent appointment",
                cross_proof="Approved schedule",
                seal="SS12",
            )
        if template == "prepare-CAUS":
            data.update(
                same_importer=True, proforma=True, unit="EA", value="14200.31", currency="USD"
            )
        if template == "prepare-USCA":
            data.update(filing="ITN", export_ref="TEST001")
        with patch("ops.railnet.instructions.timezone") as clock:
            clock.now.return_value = self.now - timedelta(hours=6)
            return self.act(self.mail, template, data | kw, status)

    def dispatch(self, **kw):
        self.doc = self.build(**kw)
        self.review(self.doc)
        self.act(self.doc, "dispatch", dict(at=self.at(-5), reference="Transfer", **self.proof))
        return self.doc

    def reply(self, status="A", ic=None, env="P", changes=None):
        day = (self.now - timedelta(hours=4)).strftime("%Y%m%d")
        hm = (self.now - timedelta(hours=4)).strftime("%H%M")
        if len(status) == 1:
            action = "997"
            group = "FA"
            ic = ic or 201
            rows = ["AK1*SR*91", "AK2*404*0001"]
            if status != "A":
                rows += ["AK3*BX*2**8", "AK4*1*353*7*00"]
            rows += ["AK5*" + status, "AK9*" + status + "*1*1*" + ("0" if status == "R" else "1")]
        else:
            action = "824"
            group = "AG"
            ic = ic or 202
            rows = [
                f"BGN*00*404*{day}*{hm}",
                f"OTI*{status}*BM*WB1***{day}*{hm}*91*0001",
                "REF*EQ*TSTX123451",
                "REF*WY*12345",
            ]
            if status != "TA":
                rows += ["TED*024*Check carrier code", "NTE*MSG*Contact the carrier"]
        raw = "~".join(
            [
                f"ISA*00*          *00*          *02*{'CN':15}*ZZ*{'SITE':15}*{day[2:]}*{hm}*^*00805*{ic:09d}*0*{env}*:",
                f"GS*{group}*CN*APP*{day}*{hm}*20*X*008050",
                f"ST*{action}*0002",
                *rows,
                f"SE*{len(rows) + 2}*0002",
                "GE*1*20",
                f"IEA*1*{ic:09d}",
                "",
            ]
        )
        for k, v in (changes or {}).items():
            self.assertIn(k, raw)
            raw = raw.replace(k, v)
        return raw

    def receive(self, status="A", code=200, received=-3, **kw):
        return self.act(
            self.doc,
            "receive",
            dict(original=self.reply(status, **kw), received=self.at(received), **self.proof),
            code,
        )

    def sign(self, status=200, hour=-1):
        return self.act(
            self.note,
            "accept",
            self.trace(hour, "CERT", signature="Verified receipt", original="Records vault"),
            status,
        )

    def test_404_requires_evidence_rebuild_and_separate_original(self):
        self.begin()
        self.build(400, release=False)
        self.build(400, net_lb="52911")
        self.build(400, net="23000")
        self.build(400, start_region="BC")
        self.build(400, transaction="31")
        self.build(400, start_city="X*CHICAGO")
        r = self.build()
        self.doc = r
        self.sign(400)
        self.act(r, "review", self.accept, 400)
        self.assertFalse(self.view(r)["downloads"])
        self.review(r)
        doc = RailInstruction.objects.get(pk=r["id"])
        response = self.client.get("/api" + r["link"] + "/download/edi/", dict(version=doc.version))
        self.assertEqual(response.content.decode(), doc.original)
        self.assertEqual(doc.original[105], "~")
        self.assertIn("M3*R*", doc.original)
        self.assertIn("N7*TSTX*123451*50000*N", doc.original)
        self.assertIn("BX*00*R*PP*WB1*CN*L*B~", doc.original)
        self.assertEqual(doc.summary["kg"], "22679.6185")
        self.build(400, seq=2)
        self.act(r, "dispatch", dict(at=self.at(-5), reference="Transfer", **self.proof))
        self.review(self.receive("A"))
        self.assertEqual(self.extra(r)["state"], "sent")
        self.sign(400)
        self.review(self.receive("TA", received=-2))
        self.assertEqual(self.extra(r)["state"], "accepted")
        self.assertEqual(self.extra(self.note)["state"], "verified")
        self.sign(400, -3)
        self.sign()

    def resolve(self, decision="accept", code=200):
        self.party(self.lead)
        self.act(self.doc, "settle", self.trace(-2, "CONFIRM", decision=decision), code)
        self.party()

    def test_out_of_order_and_duplicate_advice_cannot_mask_errors(self):
        self.begin()
        self.dispatch()
        notice = self.receive("TE")
        self.act(notice, "review", self.accept, 400)
        self.resolve(code=400)
        self.review(notice)
        self.assertEqual(self.extra(self.doc)["state"], "attention")
        self.receive("TA", 400)
        self.receive("TA", 400, ic=222)
        self.resolve(code=400)
        self.review(self.receive("E", received=-4))
        self.assertEqual(self.extra(self.doc)["functional"], "E")
        self.sign(400)
        self.resolve()
        self.sign()

    def test_mismatched_envelope_group_reference_equipment_or_time(self):
        self.begin()
        self.dispatch()
        self.receive(code=400, env="T")
        self.receive(code=400, received=-5)
        for old, new in [
            ("ISA*00", "ISA*0"),
            ("AK1*SR*91", "AK1*SR*92"),
            ("404*0001", "404*0003"),
            ("GE*1*20", "GE*1*21"),
            ("SE*6", "SE*7"),
            ("IEA*1*", "IEA*2*"),
            ("*CN*APP*", "*CN*REMOTE*"),
            ("AK5*A", "AK5*R"),
            ("008050", "004010"),
            ("ST*997", "ST*999"),
        ]:
            self.receive(code=400, changes={old: new})
        for old, new in [
            ("TSTX123451", "TSTX123458"),
            ("WB1", "WB2"),
            ("*91*0001", "*91*0009"),
            ("REF*WY", "REF*EQ"),
            ("REF*WY", "TED*WY"),
        ]:
            self.receive("TA", 400, changes={old: new})
        self.review(self.receive("TA"))
        self.assertEqual(self.extra(self.doc)["state"], "sent")
        self.review(self.receive())
        self.assertEqual(self.extra(self.doc)["state"], "accepted")

    def test_refused_instruction_needs_a_new_control_and_verified_reply(self):
        self.begin()
        self.dispatch()
        self.review(self.receive("TR"))
        self.review(self.receive("R"))
        self.resolve(code=400)
        self.party(self.lead)
        self.act(self.note, "revoke", self.trace(-1), 400)
        self.act(self.mail, "retire", self.proof, 400)
        self.party()
        self.resolve("decline")
        self.sign(400)
        self.build(400)
        self.build(400, batch="94")
        self.build(400, interchange="000000123")
        self.doc = self.build(seq=2)
        self.review(self.doc)
        self.act(self.doc, "dispatch", dict(at=self.at(-1), reference="Transfer2", **self.proof))
        self.receive("A", 400, ic=211, received=0)
        self.assertEqual(self.extra(self.doc)["state"], "sent")

    def test_bnsf_billing_only_and_test_environment(self):
        self.begin(usage="T", bnsf=True)
        r = self.build()
        self.review(r)
        doc = RailInstruction.objects.get(pk=r["id"])
        self.assertEqual(doc.original[104:106], "~\x15")
        self.assertIn("M3*B*", doc.original)
        self.assertIn("*004010\x15", doc.original)
        self.assertIn("PI*CT*C104***BNSF*BNSF", doc.original)
        self.act(r, "dispatch", dict(at=self.at(-5), reference="Transfer", **self.proof))
        self.assertEqual(self.extra(self.note)["state"], "verified")
        self.sign()
        self.assertEqual(self.extra(r)["state"], "sent")

    def test_northbound_and_export_reference(self):
        self.begin(destination="CAVAN")
        self.build(400, seal="")
        self.build(400, export_ref="")
        self.build(400, broker_region="IL")
        self.build(400, hs="ABCD")
        d = RailInstruction.objects.get(pk=self.build()["id"])
        self.assertIn("N1*XQ*BROKERS", d.original)
        self.assertIn("BX*00*R*PP*WB1*CN*L*B*N~", d.original)
        self.assertIn("N9*ITN*TEST001", d.original)
        self.assertNotIn("X1*", d.original)

    def test_southbound_pro_forma_conditions_and_value(self):
        self.begin(origin="CATOR")
        self.build(400, same_importer=False)
        self.build(400, proforma=False)
        self.build(400, section="S")
        d = RailInstruction.objects.get(pk=self.build()["id"])
        self.assertIn("X1*******CA***12*14200.31**EA~XH*USD", d.original)
        self.assertIn("N1*XU*BROKERS", d.original)
        self.assertIn("BX*00*R*PP**CN*K*B*N***10*N*2~", d.original)

    def test_canada_domestic_and_manual_history_only(self):
        self.begin("CATOR", "CAVAN")
        self.dispatch()
        d = RailInstruction.objects.get(pk=self.doc["id"])
        self.assertNotIn("N9*HS", d.original)
        self.review(self.receive("A"))
        self.review(self.receive("TA"))
        self.sign()
        self.note = self.document(2)
        self.assertNotIn("start_city", self.proposed()["options"][0]["values"])
        self.doc = self.build(seq=2)
        self.review(self.doc)
        self.act(self.doc, "dispatch", dict(at=self.at(-5), reference="Transfer 2", **self.proof))
        self.review(self.receive("A", ic=401, changes={"*SR*91": "*SR*92"}))
        self.review(
            self.receive(
                "TA",
                ic=402,
                changes={"*91*0001": "*92*0001", "WB1": "WB2", "TSTX123451": "TSTX123452"},
            )
        )
        self.sign()
        self.note = self.document(3)
        suggested = self.proposed()["options"][0]["values"]
        self.assertEqual(suggested["start_city"], "Toronto")
        self.assertEqual(suggested["pack"], "PCS")
        self.assertNotIn("phone", suggested)
        self.assertNotIn("release", suggested)
        self.assertNotIn("net", suggested)

    def test_mailbox_independence_tenant_isolation_and_control_domain(self):
        from ops.models import Role

        self.profile(400, profile="bnsf4010")
        self.profile(400, sender="CN")
        self.begin()
        r = self.build()
        self.party(ws=self.remote)
        self.call("get", r["link"][1:], status=404)
        self.party(self.member(Role.WAREHOUSE))
        self.call("get", r["link"][1:], status=403)
        self.party()
        self.act(r, "withdraw", self.proof)
        self.party(self.lead)
        self.act(self.mail, "retire", self.proof)
        self.party()
        self.mail = self.profile()
        self.act(self.mail, "review", self.accept, 400)
        self.review(self.mail)
        self.build(400)
        r = self.build(seq=2)
        RailInstruction.objects.filter(pk=r["id"]).update(original="unverified")
        self.review(r, 400)
        self.review(r, decision="decline")
        self.assertEqual(self.extra(r)["state"], "rejected")
