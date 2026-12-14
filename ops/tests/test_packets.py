# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
from hashlib import sha256
from zipfile import ZipFile

from ops.dossiers.models import Certificate, CertificateVersion, Handover
from ops.models import Audit, Role, Task

from .trade import TradeCase


class DossierTests(TradeCase):
    def test_certificate_origin_lines_submission_correction_and_revocation(self):
        j = self.job()
        self.cargo(j, country="CN", weight=100, volume=3, packages=2)
        self.cargo(j, country="VN", weight=150, volume=2, packages=3)
        c = self.certificate(j)
        data = self.cert_items(c)
        self.assertEqual(len(data["items"]), 1)
        self.act(c, "prepare", data)
        self.assertEqual(self.extra(c)["items"][0]["goods"]["country"], "CN")
        self.act(c, "review", dict(decision="accept", evidence="Me"), 400)
        self.login(self.broker)
        self.act(c, "review", dict(decision="accept", evidence="Result"))
        self.act(c, "file", dict(at=self.when(-5), reference="RCPT", evidence="Sent"))
        self.act(
            c, "reply", dict(at=self.when(-4), decision="return", evidence="Missing attachment")
        )
        self.assertEqual(self.extra(c)["state"], "change")
        self.login()
        self.approve_cert(c)
        doc = self.document(j)
        self.issued(c, doc)
        self.act(c, "confirm", dict(evidence="Self"), 400)
        self.verify(c)
        self.assertEqual(self.extra(c)["revision"], 2)
        self.assertEqual(CertificateVersion.objects.last().outcome, "Missing attachment")
        self.assertEqual(self.extra(c)["state"], "verified")
        p = self.packet(j)
        suggestion = self.suggest(p, origin="origin")
        rows = {x["country"]: x for x in suggestion["items"] if x["kind"] == "origin"}
        self.assertEqual(set(rows), {"CN", "VN"})
        self.assertNotIn("certificate", rows["VN"])
        self.assertEqual(rows["CN"]["certificate"], c["id"])
        self.act(
            p,
            "list",
            dict(items=[dict(rows["VN"], certificate=c["id"])], evidence="Wrong scope"),
            400,
        )
        self.act(p, "list", dict(items=[rows["CN"]], evidence="Proof"))
        self.submit(p)
        self.act(c, "withdraw", dict(evidence="Chamber revoked"))
        self.assertEqual(self.extra(p)["state"], "change")
        self.bundle(p, 404)
        self.act(p, "send", dict(at=self.when(), tracking="Late", evidence="No"), 400)

    def test_special_air_import_checks_expiration_and_stale_sources(self):
        j = self.job(
            mode="air",
            origin="CNPVG",
            destination="DEFRA",
            direction="import",
            equipment="LOOSE",
            category="medical",
        )
        line = self.cargo(j, clearance_ref="Independent receipt")
        c = self.certificate(j, kind="condition")
        data = self.cert_items(c)
        self.call("patch", f"cargo/{line['id']}", dict(lot="B-1"), 200, line["version"])
        self.act(c, "prepare", data, 409)
        self.approve_cert(c)
        self.issued(c, self.document(j), expires=self.date(-1))
        self.verify(c)
        p = self.packet(j, purpose="customs", direction="in")
        plan = self.suggest(p)
        kinds = [i["kind"] for i in plan["items"]]
        self.assertIn("condition", kinds)
        self.assertNotIn("certificate", plan["items"][kinds.index("condition")])
        self.act(
            p,
            "list",
            dict(
                items=[dict(kind="condition", name="Medical", certificate=c["id"])],
                evidence="Stale",
            ),
            400,
        )
        self.document(j, "invoice")
        self.act(p, "list", dict(plan, evidence="Stale"), 409)

    def test_partial_returns_amend_only_unaccepted_goods_and_verify_archive(self):
        j = self.job(consol=self.service["id"], booking="Booked")
        docs = [self.document(j, k) for k in ("invoice", "packing", "hbl")]
        p = self.packet(j, gate="booked")
        self.act(p, "list", dict(self.suggest(p), evidence="Checked"))
        ids = [r["id"] for r in self.extra(p)["items"]]
        self.advance(j, "booked", 400)
        self.bundle(p, 404)
        self.submit(p)
        self.bundle(p, 409, 1)
        with ZipFile(io.BytesIO(self.bundle(p))) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(len(manifest["files"]), 3)
            for row in manifest["files"]:
                self.assertEqual(row["checksum"], sha256(z.read(row["path"])).hexdigest())
        self.assertEqual(Audit.objects.filter(action="export", resource="dossier").count(), 1)
        self.login(self.member(Role.VIEWER))
        self.bundle(p, 404)
        self.login()
        self.send(p, -3)
        self.answer(p, (ids[0], "accepted"), hours=-2)
        self.assertEqual(self.extra(p)["state"], "sent")
        self.answer(p, (ids[0], "accepted"), code=400)
        self.answer(p, (ids[1], "returned"), (ids[2], "accepted"), hours=-2)
        self.assertEqual(self.extra(p)["state"], "change")
        new = self.document(j, "packing")
        self.act(
            p, "supply", dict(items=[dict(item=ids[0], document=docs[0]["id"])], evidence="No"), 400
        )
        self.act(
            p, "supply", dict(items=[dict(item=ids[1], document=new["id"])], evidence="Corrected")
        )
        self.submit(p)
        with ZipFile(io.BytesIO(self.bundle(p))) as z:
            self.assertEqual(len(json.loads(z.read("manifest.json"))["files"]), 1)
        self.send(p)
        self.answer(p, (ids[1], "accepted"))
        self.assertEqual(self.extra(p)["state"], "complete")
        self.assertEqual(Handover.objects.last().receipts[1]["state"], "returned")
        self.advance(j, "booked")
        self.assertFalse(Task.objects.filter(completed_at=None).exists())
        self.call(
            "post", f"documents/{new['id']}/archive", dict(reason="Superseded"), 200, new["version"]
        )
        self.assertEqual(self.extra(p)["state"], "change")
        self.advance(j, "loaded", 400)

    def test_wrong_owner_ambiguous_sources_and_independent_review(self):
        j = self.job()
        other = self.document(self.job(), "invoice")
        pending = self.document(j, "packing", verified=False)
        first = self.document(j, "invoice")
        self.document(j, "invoice")
        p = self.packet(j, purpose="credit")
        recommended = self.suggest(p)
        self.assertNotIn("document", recommended["items"][0])
        self.assertIn("insurance", [x["kind"] for x in recommended["items"]])
        for doc in [pending, other]:
            self.act(
                p,
                "list",
                dict(
                    items=[dict(name="Credit", kind=doc["kind"], document=doc["id"])], evidence="No"
                ),
                400,
            )
        self.act(
            p,
            "list",
            dict(
                items=[
                    dict(
                        name="Invoice", kind="invoice", document=first["id"], originals=2, copies=3
                    )
                ],
                evidence="Yes",
            ),
        )
        self.act(p, "submit", dict(evidence="Confirmed"))
        self.act(p, "review", dict(decision="accept", evidence="Self"), 400)
        self.patch(j, goods="Changed product")
        self.login(self.manager)
        self.act(p, "review", dict(decision="accept", evidence="Stale"), 409)
        self.act(p, "review", dict(decision="change", evidence="Goods updated"))
        self.assertEqual(self.extra(p)["state"], "change")
        self.use(self.owner, self.remote)
        self.call("get", p["link"].lstrip("/"), status=404)


class MixedEvidence(TradeCase):
    def issue_for(self, job, kind, country="", lines=None):
        c = self.certificate(job, kind=kind, country=country)
        d = self.cert_items(c)
        if lines is not None:
            wanted = {str(line["id"]) for line in lines}
            d["items"] = [row for row in d["items"] if row["line"] in wanted]
            self.assertCountEqual([row["line"] for row in d["items"]], wanted)
        self.act(c, "prepare", d)
        self.login(self.broker)
        self.act(c, "review", dict(decision="accept", evidence="Checked"))
        self.login()
        self.act(c, "file", dict(at=self.when(-3), reference=self.serial(), evidence="Filed"))
        self.issued(c, self.document(job))
        self.verify(c)
        return c

    def test_mixed_articles_require_distinct_evidence_without_cancelled_lines(self):
        j = self.job()
        old = self.cargo(j, category="live", clearance_ref="Superseded", sku="OLD")
        self.call(
            "post", f"cargo/{old['id']}/void", dict(reason="Changed mix"), version=old["version"]
        )
        lines = {}
        for n, category in enumerate(["food", "cold", "medical", "general", "food"]):
            optional = dict(temp_min="4", temp_max="14") if category == "cold" else {}
            lines[category] = self.cargo(
                j,
                sku="ITEM-" + str(n),
                weight=50,
                packages=1,
                volume=1,
                category=category,
                clearance_ref="Review",
                **optional,
            )

        def conditions(option):
            return [x for x in option["values"]["items"] if x["kind"] == "condition"]

        def details(option):
            rows = [
                r
                for r in option["sections"][-1]["rows"]
                if r[0]["value"][1] == "Special handling evidence"
            ]
            self.assertCountEqual([r[1] for r in rows], ["ITEM-1", "ITEM-2"])
            return {r[1]: (r[4], r[-1]["value"][1]) for r in rows}

        def reference(c):
            saved = Certificate.objects.get(pk=c["id"])
            return f"{c['number']} / {saved.reference}"

        def matches(result, sku, c):
            cell, state = result[sku]
            self.assertEqual(
                (cell["to"], cell["value"], state), (c["link"], reference(c), "Covered")
            )

        a = self.issue_for(j, "condition", lines=[lines["cold"]])
        p = self.packet(j)
        preview = self.act(p, "recommend", {})["preview"]
        self.assertIn("未覆盖全部货项", str(preview))
        self.assertIn("ITEM-4", str(preview))
        self.assertNotIn("OLD", str(preview))
        first = preview["options"][0]["values"]
        self.assertEqual(
            [x["kind"] for x in first["items"]],
            ["invoice", "packing", "hbl", "condition", "inspection"],
        )
        part = preview["options"][0]
        self.assertTrue(all("certificate" not in x for x in conditions(part)))
        actual = details(part)
        matches(actual, "ITEM-1", a)
        self.assertEqual(actual["ITEM-2"], ("—", "Missing"))
        b = self.issue_for(j, "condition", lines=[lines["medical"]])
        self.act(p, "list", dict(first, evidence="Old suggestion"), 409)
        full = self.act(p, "recommend", {})["preview"]["options"][0]
        clear = full["values"]
        choices = conditions(full)
        actual = details(full)
        matches(actual, "ITEM-1", a)
        matches(actual, "ITEM-2", b)
        self.assertCountEqual([x["certificate"] for x in choices], [a["id"], b["id"]])
        self.assertEqual(len({x["name"] for x in choices}), 2)
        union = self.issue_for(j, "condition", lines=[lines["cold"], lines["medical"]])
        overlap = self.act(p, "recommend", {})["preview"]
        self.assertIn("范围重叠", str(overlap))
        conflict = overlap["options"][0]
        self.assertTrue(conditions(conflict))
        self.assertTrue(all("certificate" not in x for x in conditions(conflict)))
        actual = details(conflict)
        for sku, source in (("ITEM-1", a), ("ITEM-2", b)):
            refs, state = actual[sku]
            self.assertEqual(state, "Check overlap")
            self.assertCountEqual(refs.split(" · "), [reference(source), reference(union)])
        self.act(p, "list", dict(clear, evidence="Old suggestion"), 409)

    def test_country_bound_to_request_survives_resupply_signoff_and_zip(self):
        j = self.job()
        self.cargo(j, country="CN", weight=100, volume=3, packages=2)
        self.cargo(j, country="VN", weight=150, volume=2, packages=3)
        a = self.issue_for(j, "origin", "CN")
        b = self.issue_for(j, "origin", "VN")
        p = self.packet(j)
        self.client.credentials(HTTP_X_WORKSPACE=str(self.workspace.pk), HTTP_ACCEPT_LANGUAGE="en")
        result = self.suggest(p, origin="origin")
        self.assertIn("Non-preferential origin · CN", str(result))
        by_country = {r["country"]: r for r in result["items"] if r["kind"] == "origin"}
        self.assertEqual(
            {k: r["certificate"] for k, r in by_country.items()}, {"CN": a["id"], "VN": b["id"]}
        )
        self.act(
            p,
            "list",
            dict(items=[dict(kind="invoice", country="CN", name="Invoice")], evidence="Wrong type"),
            400,
        )
        del by_country["VN"]["certificate"]
        self.act(p, "list", dict(result, items=list(by_country.values()), evidence="Two origins"))
        records = self.extra(p)["items"]
        target = next(x["id"] for x in records if x["country"] == "VN")

        def supply(c, status):
            self.act(
                p,
                "supply",
                dict(items=[dict(item=target, certificate=c["id"])], evidence="Received original"),
                status,
            )

        supply(a, 400)
        supply(b, 200)
        self.submit(p)
        with ZipFile(io.BytesIO(self.bundle(p))) as z:
            files = json.loads(z.read("manifest.json"))["files"]
            self.assertEqual(
                {x["country"]: x["certificate"] for x in files},
                {"CN": self.extra(a)["reference"], "VN": self.extra(b)["reference"]},
            )
        self.send(p)
        h = Handover.objects.get()
        self.assertEqual({x["country"] for x in h.snapshot["contents"]["items"]}, {"CN", "VN"})
        self.act(a, "withdraw", dict(evidence="Issuer recalled one original"))
        states = {i["country"]: i["state"] for i in self.extra(p)["items"]}
        self.assertEqual(states, {"CN": "returned", "VN": "ready"})
        self.bundle(p, 404)
