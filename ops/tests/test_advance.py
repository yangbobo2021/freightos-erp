# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.advance.catalog import REPORTS, RULES
from ops.advance.guards import guard
from ops.advance.models import CargoReport
from ops.advance.reconciliation import COLUMNS
from ops.models import Role, Shipment, Task

from .air import AirCase
from .sea import SeaCase


class Flow:
    def setUp(self):
        super().setUp()
        self.peer = self.member(Role.MANAGER)
        self.today = timezone.localdate()
        self.n = 0

    def rule(self, **kw):
        route = dict(jurisdiction="DE", flow="import", mode="air")
        data = dict(
            route,
            code="EU-1",
            scheme="EU",
            edition="1",
            authority="Receiving office",
            source="Register 01",
            stage="load",
            zone="Europe/Berlin",
            lead=120,
            reporting="multiple",
            mandatory=True,
            valid_from=str(self.today - timedelta(days=30)),
            valid_until=str(self.today + timedelta(days=30)),
            evidence="Local briefing",
        )
        p = self.add(RULES, {**data, **kw})
        self.reviewed(p)
        return p

    def reviewed(self, r):
        d = {"decision": "accept", "evidence": "Checked and signed"}
        self.act(r, "review", d, 400)
        self.use(self.peer, self.workspace)
        self.act(r, "review", d)
        self.use(self.owner, self.workspace)

    def make(self, c, at, **kw):
        draft = self.add(REPORTS, dict(consol=c["id"], scheduled=at), 200, "plan")["preview"][
            "options"
        ][0]["values"]
        self.report = self.add(
            REPORTS,
            dict(
                {
                    **draft,
                    "filer": "Central",
                    "identifier": "IDCENT",
                    "office": "001",
                    "reference": "T1",
                    "evidence": "Timetable",
                },
                **kw,
            ),
        )
        return self.report

    def match(self, partner=""):
        v = self.act(self.report, "match", dict(partner=partner))["preview"]["options"][0]["values"]
        for i, x in enumerate(v["rows"], 1):
            x.update(
                link_key="L" + str(i),
                shipper_address="A-" + str(i),
                consignee_address="B-" + str(i),
            )
        return v

    def ready(self, values=None):
        r = self.report
        self.act(r, "details", values or self.match())
        self.act(r, "submit", {"evidence": "Master checked"})
        self.assertFalse(self.view(r)["downloads"])
        self.reviewed(r)
        return self.extra(r)["parts"]

    def event(self, part, kind, at=-24, code=200, **kw):
        self.n += 1
        data = dict(
            part=str(part["id"]),
            message="R" + str(self.n),
            kind=kind,
            at=self.t(at),
            reference=f"EX-{self.n}",
            evidence="Response 13",
            explanation="Time checked",
        )
        return self.act(self.report, "event", {**data, **kw}, code)

    def confirm(self, at=-20):
        d = dict(permitted_at=self.t(at), evidence="Permission checked")
        self.act(self.report, "confirm", d, 400)
        self.use(self.peer, self.workspace)
        self.act(self.report, "confirm", d)
        self.use(self.owner, self.workspace)


class ReportsTest(Flow, AirCase):
    def test_regional_policies_and_access(self):
        cases = [
            ("DE", "air", "EU"),
            ("CA", "rail", "CA"),
            ("JP", "ocean", "JP"),
            ("US", "air", "US"),
            ("GB", "road", "GB"),
            ("NZ", "ocean", "NZ"),
            ("AU", "air", "AU"),
            ("CN", "air", "CN"),
            ("US", "road", "local"),
        ]
        for jurisdiction, mode, k in cases:
            plan = self.add(
                RULES, dict(jurisdiction=jurisdiction, mode=mode, flow="import"), 200, "plan"
            )
            self.assertEqual(plan["preview"]["options"][0]["values"]["scheme"], k)
        p = self.rule()
        self.rule(edition="2")
        self.assertEqual(self.extra(p)["state"], "superseded")
        self.use(self.member(Role.OPS), self.workspace)
        for s in (RULES, REPORTS):
            self.call("get", "work/" + s, status=403)
        self.use(self.owner, self.remote)
        self.call("get", p["link"][1:], status=404)

    def test_air_match_assignment_correction_and_version(self):
        self.setup_file(2)
        c = self.master_row
        self.rule()
        r = self.make(c, self.t(2))
        csv = (
            COLUMNS
            + "\n"
            + c["mbl"]
            + ",PF1B,,12,120,Sail,Luce\n"
            + c["mbl"]
            + ",PF1B,,12,121,Sail,Luce\nX,OTHER,,99,300,F,L\n"
        )
        v = self.match(csv)
        self.assertEqual(v["rows"][1]["row"], 1)
        self.act(r, "details", v, 400)
        v["correction"] = "Partner confirmed correct list"
        self.act(r, "details", dict(v, partner=csv + "X,Z,,1,20,X,Y\n"), 409)
        v["rows"][0]["row"] = 1
        self.act(r, "details", v, 400)
        v["rows"][0]["row"] = 0
        self.act(r, "details", v)
        data = CargoReport.objects.get(pk=r["id"])
        self.assertIn("duplicate", data.proposal["rows"][1]["flags"])
        self.assertTrue(data.proposal["unmatched"])
        self.act(r, "match", dict(partner="bad"), 400)
        self.act(r, "details", dict(v, rows=v["rows"][:1]), 400)
        self.act(
            r,
            "update",
            dict(
                scheduled=self.t(2),
                reference="T1",
                filer="Agent",
                identifier="AC1",
                office="01",
                packages=23,
                gross=240,
                evidence="amended",
            ),
        )
        self.act(r, "submit", dict(evidence="test"), 400)
        self.assertEqual(data.cutoff, self.base)

    def test_air_multi_filing_scope_event_history_and_correction(self):
        self.setup_file(2)
        self.rule()
        r = self.make(self.master_row, self.t(-14))
        v = self.match()
        v["rows"][1].update(identifier="B", filer="Buyer", party="Private Company")
        main, h1, h2 = self.ready(v)
        self.assertEqual(len(self.view(r)["downloads"]), 3)

        def packet(part):
            url = f"/api{r['link']}/download/p{part['id']}/?version={self.view(r)['version']}"
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            return response.json()

        self.assertNotIn("houses", packet(main))
        self.assertNotIn("Private Company", str(packet(h1)))
        self.assertEqual(packet(h2)["houses"][0]["party"], "Private Company")
        self.assertNotIn("reconciliation", packet(h2))
        self.event(h1, "accepted", code=400)
        self.event(h1, "sent", code=400, explanation="")
        for p in (main, h1, h2):
            self.event(p, "sent", message="Start")
            self.event(p, "registered", code=400, message="Start")
            self.event(p, "registered", at=-25, code=400)
            self.event(p, "accepted", at=-23)
        self.confirm()
        self.assertFalse(Task.objects.filter(source="advance", completed_at=None).exists())
        j = Shipment.objects.get(pk=self.jobs[0]["id"])
        guard(j, "load", self.base)
        self.event(h2, "held", at=-18)
        with self.assertRaises(ValidationError):
            guard(j, "load", self.base)
        self.event(h2, "answered", at=-17)
        self.event(h2, "accepted", at=-16)
        self.confirm(-13)
        self.event(h2, "refused", at=-12)
        self.assertEqual(self.extra(r)["state"], "refused")
        self.act(r, "amend", dict(evidence="External amendment approval"))
        self.ready()
        self.event(h1, "sent", code=400)
        rev = CargoReport.objects.get(pk=r["id"]).versions
        self.assertEqual(rev.first().edition, 2)
        self.assertEqual(len(rev.last().confirmation), 2)
        self.assertEqual(rev.last().state, "superseded")

    def test_air_loading_requires_complete_current_on_time_acknowledgement(self):
        self.setup_file()
        f = self.flight(at=-10, eta=-3)
        booking = self.book([f], recorded=True, confirmation="Carrier confirmation")
        self.act(self.file, "review", dict(house=self.allocations[0]["house"], evidence="AWB OK"))
        self.advance("booked")
        self.act(booking, "pack", {"receipt": "R1"})
        self.rule(scheme="local", reporting="closure")

        def receive(code):
            return self.act(booking, "receive", dict(at=self.t(-12), evidence="Acceptance"), code)

        receive(400)
        self.make(self.master_row, self.t(-13))
        main, h, close = self.ready()
        self.event(close, "sent", code=400)
        for p in (main, h, close):
            self.event(p, "sent")
            self.event(p, "accepted", at=-23)
        receive(400)
        self.confirm()
        j = Shipment.objects.get(pk=self.jobs[0]["id"])
        with self.assertRaises(ValidationError):
            guard(j, "load", self.base - timedelta(hours=21))
        receive(200)
        self.event(h, "held", at=-11)
        self.act(booking, "depart", dict(at=self.t(-10), evidence="Lifted"), 400)

    def test_direct_air_single_and_mandatory_hs(self):
        self.setup_file(direct=True)
        self.rule(require_hs=True)
        r = self.make(self.master_row, self.t(8))
        self.act(r, "details", self.match())
        self.act(r, "submit", {"evidence": "Check"}, 400)
        self.act(r, "void", dict(evidence="Confirmed withdrawal"))
        self.rule(edition="2")
        self.make(self.master_row, self.t(8))
        self.assertEqual([p["scope"] for p in self.ready()], ["combined"])


class OceanReportTests(Flow, SeaCase):
    def test_ocean_reporting_contact_and_consignment_changes(self):
        j = self.job(consol=self.service["id"])
        self.rule(
            mode="ocean",
            flow="export",
            jurisdiction="CN",
            scheme="CN",
            reporting="combined",
            stage="depart",
            zone="Asia/Shanghai",
        )
        r = self.make(self.service, self.when(5))
        v = self.match()
        v["rows"][0]["shipper_address"] = ""
        self.act(r, "details", v, 400)
        p = self.ready()[0]
        self.t = self.when
        self.event(p, "sent")
        self.event(p, "accepted", at=-23)
        self.confirm()
        guard(Shipment.objects.get(pk=j["id"]), "depart")
        self.patch(j, consignee="Revised party")
        with self.assertRaises(ValidationError):
            guard(Shipment.objects.get(pk=j["id"]), "depart")
