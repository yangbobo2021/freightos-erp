# SPDX-FileCopyrightText: 2026 yangbobo2021
import re
from copy import deepcopy
from pathlib import Path

from rest_framework.exceptions import ValidationError

from ops.access import Conflict
from ops.borders.models import BorderProfile, Filing
from ops.entries.guards import guard_step
from ops.models import Role, Shipment, Stage, Task

from .borders import BorderCase


class MarketTests(BorderCase):
    def test_all_markets_support_both_direction_proposals_and_valid_forms(self):
        self.use(self.broker, self.workspace)
        # The office handbook is the independent oracle for publisher URLs.
        # Keep the market and field expectations independent of the live catalogue.
        handbook = Path(__file__).resolve().parents[2] / "docs/borders.md"
        links = {
            line[2:4]: re.findall(r"\]\((https://[^)]+)\)", line)
            for line in handbook.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\| [A-Z]{2} \|", line)
        }
        union = set(
            "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split()
        )
        prompts = {
            "CN": ("TRADE GATE PARTNER LEVY", "PLACE SPECS LEGAL_QTY LEGAL_UNIT TAX"),
            "GB": ("LRN DECL ADDITIONAL", "PROCEDURE EXTRA DOCS"),
            "EU": ("NATIONAL GATE LRN", "PROCEDURE EXTRA DOCS"),
            "US": ("ENTRY_TYPE PORT BOND", "MAKER PROGRAM PGA"),
            "CA": ("CONTROL RELEASE ACCOUNT", "TREATMENT PLACE"),
            "AU": ("PORT FORM", "STAT"),
            "SG": ("PERMIT RELEASE RECEIPT", "CA"),
            "NZ": ("SUPPLIER FORM", "STAT"),
            "JP": ("LOCATION VEHICLE PORT", "STAT"),
            "KR": ("FORM BL", "PURPOSE"),
            "IN": ("PORT GST", "ATTACH"),
            "BR": ("FISCAL FORM", "PRODUCT LPCO"),
            "MX": ("ADUANA COVE KEY", "NICO"),
            "ZA": ("LOCATION OFFICE", "PROCEDURE"),
            "AE": ("EXIT ZONE", "PROCEDURE"),
            "HK": ("MOVE VEHICLE", "UNIT"),
            "CH": ("GDR TRANSPORT", "STAT"),
            "TW": ("LOCATION PORT", "SPEC"),
            "ID": ("LOCATION GATE", "PROCEDURE"),
        }
        exports = {
            "US": ("SRN PORT ULTIMATE ROUTED", "ORIGIN EXPORT_CODE"),
            "CA": ("EXIT CARRIER FORM", "LICENSE"),
            "NZ": ("PORT FORM", "STAT"),
        }
        wording = {
            "CN": ("GATE", "进境关别", "出境关别"),
            "EU": ("GATE", "入境海关", "出境海关"),
            "AU": ("PORT", "卸货港", "装货港"),
            "JP": ("PORT", "卸货港", "装运港"),
        }
        channel = {
            "EU": ("National import", "national export"),
            "US": ("ACE", "AES"),
            "CA": ("CARM", "CERS"),
            "AU": ("N10", "Export"),
            "IN": ("Bill of Entry", "Shipping Bill"),
            "BR": ("Duimp", "DU-E"),
            "CH": ("e-dec Import", "Passar Export"),
            "ID": ("PIB", "PEB"),
        }
        self.assertEqual(set(links), set(prompts))
        markets = (set(prompts) - {"EU"}) | union
        self.assertEqual(len(markets), 45)
        created = set()
        for market in sorted(markets):
            region = "EU" if market in union else market
            for flow in ["import", "export"]:
                with self.subTest(market=market, flow=flow):
                    d = self.market(market, flow)
                    self.assertEqual(
                        (d["jurisdiction"], d["flow"], d["mode"]), (market, flow, "air")
                    )
                    self.assertTrue(links[region])
                    self.assertEqual(d["source"].split(), links[region])
                    head, item = (
                        exports.get(region, prompts[region])
                        if flow == "export"
                        else prompts[region]
                    )
                    scopes = {f["key"]: f["scope"] for f in d["fields"]}
                    for key in ["PARTY", "FILER", *head.split()]:
                        self.assertEqual(scopes.get(key), "header")
                    for key in item.split():
                        self.assertEqual(scopes.get(key), "item")
                    if region in wording:
                        key, inbound, outbound = wording[region]
                        self.assertEqual(
                            next(f["zh"] for f in d["fields"] if f["key"] == key),
                            inbound if flow == "import" else outbound,
                        )
                    if region in channel:
                        self.assertIn(channel[region][flow == "export"], d["authority"])
                    if region == "EU":
                        self.assertTrue(d["authority"].startswith(market + " "))
                    p = self.add(
                        "border-profiles",
                        dict(
                            d,
                            recipient="Local office",
                            valid_from=self.date,
                            valid_until=self.expiry,
                            code=market + flow,
                            edition="1",
                            **self.note,
                        ),
                    )
                    self.assertNotIn(p["id"], created)
                    created.add(p["id"])
                    self.assertEqual(self.extra(p)["state"], "draft")
                    saved = BorderProfile.objects.get(workspace=self.workspace, pk=p["id"])
                    self.assertEqual(
                        (saved.jurisdiction, saved.flow, saved.mode, saved.state),
                        (market, flow, "air", "draft"),
                    )
                    self.assertEqual(saved.source.split(), links[region])
                    self.assertEqual(saved.fields, d["fields"])
                    self.assertEqual(saved.authority, d["authority"])
        self.assertEqual(
            BorderProfile.objects.filter(
                workspace=self.workspace, state="draft", pk__in=created
            ).count(),
            90,
        )
        self.assertNotIn("source", self.market("NO"))
        local = self.profile(
            jurisdiction="NO", fields=[], authority="Agency", source="Local fixture"
        )
        self.assertTrue(
            BorderProfile.objects.filter(
                workspace=self.workspace,
                pk=local["id"],
                jurisdiction="NO",
                source="Local fixture",
                state="active",
            ).exists()
        )

    def test_edition_review_and_non_bypass_when_no_entry(self):
        p = self.add("border-profiles", self.settings(mandatory=True))
        self.act(p, "review", self.ok, 400)
        self.add("border-profiles", self.settings(), 400)
        self.review(p)
        job = Shipment.objects.get(pk=self.job0["id"])
        with self.assertRaises(Conflict):
            guard_step(job, Stage.CLEARED, self.today)
        with self.assertRaises(Conflict):
            guard_step(job, Stage.DELIVERED, self.today)
        guard_step(job, Stage.DEPARTED, self.today)
        job.mode = "ocean"
        guard_step(job, Stage.CLEARED, self.today)
        job.mode = "air"
        option = self.act(p, "copy", {"edition": "02"})["preview"]["options"][0]
        self.assertEqual(option["values"]["fields"], self.market()["fields"])
        newer = self.act(p, "edition", dict(option["values"], **self.note))
        self.review(newer)
        self.assertEqual(self.extra(p)["state"], "superseded")
        with self.assertRaises(Conflict):
            guard_step(job, Stage.CLEARED, self.today)
        self.act(newer, "withdraw", self.note)
        guard_step(job, Stage.CLEARED, self.today)

    def test_wrong_versions_scopes_and_malformed_field_definitions(self):
        fields = self.market()["fields"]
        for change in (
            dict(key="A.B"),
            dict(allowed="A,A"),
            dict(source="sku"),
            dict(condition="permit"),
        ):
            b = deepcopy(fields)
            b[0].update(change)
            self.add("border-profiles", self.settings(fields=b), 400)
        self.add("border-profiles", self.settings(fields=fields * 2), 400)
        e = self.approved()
        for i, changes in enumerate(
            [dict(mode="ocean"), dict(flow="export"), dict(jurisdiction="CA"), dict(code_digits=8)]
        ):
            bad = self.profile(code=str(i), **changes)
            self.prepare(e, bad, 400)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", "work/border-profiles", status=403)
        self.call("get", "work/filings", status=403)


class FilingTests(BorderCase):
    def test_approved_fields_tied_to_frozen_goods_and_open_tasks(self):
        e = self.approved()
        p = self.profile(code_digits=10, documents=[dict(kind="packing")])
        candidates = self.add("filings", dict(entry=e["id"]), 200, "find")["preview"]["options"]
        self.assertEqual(candidates[0]["values"]["profile"], p["id"])
        f = self.prepare(e, p)
        self.prepare(e, p, 400)
        self.act(e, "recall", self.note, 400)
        d = self.parts(f)
        self.assertEqual(d["v_PARTY"], "PARTY-25")
        self.assertEqual(d["goods"][0]["v_PROCEDURE"], "TEST")
        self.act(f, "complete", d, 400)
        doc = self.doc(kind="packing", raw="Original packing record")
        self.act(f, "complete", d, 409)
        d = self.parts(f)
        self.assertEqual(d["documents"][0]["document"], doc["id"])
        self.act(f, "complete", dict(d, goods=[]), 400)
        self.act(f, "complete", dict(d, goods=[dict(d["goods"][0], line="10000")]), 400)
        self.act(f, "complete", dict(d, v_DECL="IMP"), 400)
        self.act(f, "complete", dict(d, v_FILER="override"), 400)
        self.act(f, "complete", dict(d, v_FILER="override", correction="Updated reference"))
        self.assertEqual(self.extra(f)["proposal"]["changed"], ["v_FILER"])
        self.act(f, "review", self.ok, 400)
        self.review(f)
        self.assertTrue(
            Task.objects.filter(work_link=f["link"], completed_at__isnull=True).exists()
        )
        self.assertEqual(Filing.objects.get().sources.count(), 2)
        self.assertIn(f["number"], str(self.view(e)))
        self.act(f, "abandon", self.note)
        self.assertTrue(
            Task.objects.filter(work_link=e["link"], completed_at__isnull=True).exists()
        )
        self.act(e, "recall", self.note)
        self.assertEqual(self.extra(e)["state"], "correction")

    def test_gates_on_changed_local_document_or_withdrawn_profile(self):
        doc = self.doc(kind="packing", raw="Packing")
        p = self.profile(documents=[dict(kind="packing")])
        e = self.approved()
        f = self.prepare(e, p)
        self.act(f, "complete", self.parts(f))
        self.redo(doc)
        self.review(f, 409)
        self.review(f, result="decline")
        self.assertEqual(self.extra(f)["state"], "returned")
        next_file = self.prepare(e, p)
        self.act(next_file, "complete", self.parts(next_file))
        self.act(p, "withdraw", self.note)
        self.review(next_file, 400)
        self.act(next_file, "abandon", self.note)
        with self.assertRaises(ValidationError):
            guard_step(Shipment.objects.get(pk=self.job0["id"]), Stage.CLEARED, self.today)

    def test_review_restricts_code_lists_and_documents_to_declared_shipment(self):
        e = self.approved()
        data = self.market()
        fields = data["fields"]
        fields[3]["allowed"] = "IM,EX"
        fields[4]["kind"] = "digits"
        p = self.profile(fields=fields)
        f = self.prepare(e, p)
        d = self.parts(f)
        self.act(f, "complete", d, 400)
        d["v_ADDITIONAL"] = "8"
        elsewhere = self.doc(self.job(), kind="packing")
        self.act(
            f, "complete", dict(d, documents=[dict(document=elsewhere["id"], purpose="Extra")]), 400
        )
        self.act(f, "complete", dict(d, v_DECL="XX"), 400)
        self.act(f, "complete", d)
        self.review(f)
        self.use(self.owner, self.remote)
        self.call("get", f["link"][1:], status=404)
