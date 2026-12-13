# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role
from ops.rail.models import RailCoverage, RailNote

from .rail import RailCase


class RailNotes(RailCase):
    def setUp(self):
        super().setUp()
        self.line()

    def test_draft_review_attachment_protection_receipt_and_replacement_history(self):
        j, r, t, w = self.planned()
        doc = self.create("documents", dict(shipment=j["id"], kind="other", text="Verified copy"))
        path = f"documents/{doc['id']}"
        data = self.paper(r, "cim")
        self.act(r, "prepare-local", data, 400)
        files = [
            dict(label="Supporting record", reference="F1", held_by="Carrier", document=doc["id"])
        ]
        self.prepare(r, data, "cim", attachments=files, status=400)
        doc = self.call(
            "post", path + "/review", dict(fields={}, note="Checked"), 200, doc["version"]
        )
        n = self.prepare(r, data, "cim", attachments=files)
        self.act(r, "unplan", self.proof, 400)
        self.act(r, "papers", dict(profile="cim"), 400)
        self.act(n, "review", self.accept, 400)
        self.call("post", path + "/archive", dict(reason="Bad"), 400, doc["version"])
        job_path = f"shipments/{j['id']}"
        self.call(
            "patch", job_path, dict(consignee="New"), 400, self.call("get", job_path)["version"]
        )
        self.signed(n)
        view = self.view(n)
        self.assertEqual(self.extra(n)["state"], "accepted")
        body = self.client.get(
            "/api" + n["link"] + "/download/copy/", dict(version=view["version"])
        ).json()
        self.assertEqual(body["receipt"]["original"], "Custodian vault")
        self.assertEqual(len(body["terms"]["attachments"][0]["checksum"]), 64)
        self.assertEqual(body["facts"]["wagons"][0]["vehicle"], "WJ1")
        self.assertTrue(view["content"]["prints"])
        self.party(self.member(Role.VIEWER))
        self.call("get", n["link"][1:], status=403)
        self.party()
        self.act(n, "revoke", self.trace(-111), 400)
        self.act(n, "revoke", self.trace(-100))
        self.call("post", path + "/archive", dict(reason="Replace"), 200, doc["version"])
        n2 = self.prepare(r, self.paper(r, "cim", replaces=n["id"]), "cim")
        self.assertEqual(self.extra(n2)["edition"], 2)
        self.review(n2, decision="decline")
        self.assertEqual(self.extra(n2)["state"], "rejected")
        self.act(r, "unplan", self.proof)

    def test_split_by_lot_versus_multiple_wagon_agreement(self):
        t = self.train()
        self.place(t, self.slot(self.wagon()), self.slot(self.wagon("X"), 2))
        j = self.job(quantity=2)
        r = self.booking(j, service="group")
        for i in range(2):
            self.lot(r, "G" + str(i), [self.portion(6, 12000, 6)])
        self.booked(r)
        self.allocate(r)
        a, b = self.extra(r)["lots"]
        data = self.paper(r, "cim")
        self.prepare(r, data, "cim", status=400)
        whole = self.prepare(r, data, "cim", group_authority="Agreement C")
        self.review(whole, decision="decline")
        n = self.prepare(r, self.paper(r, "cim", lots=[dict(lot=a["id"])]), "cim")
        self.signed(n)
        self.act(r, "papers", dict(profile="cim", lots=[dict(lot=a["id"])]), 400)
        self.signed(self.prepare(r, self.paper(r, "cim", lots=[dict(lot=b["id"])]), "cim", "WB2"))
        self.assertEqual(RailCoverage.objects.filter(active=True).count(), 2)

    def pair(self):
        through = self.wagon()
        first = self.train()
        last = self.train(self.b, self.d, start=13, reference="R2")
        self.place(first, self.slot(through))
        self.place(last, self.slot(through))
        job = self.job(destination="PLPOZ", direction="export")
        r = self.booking(job, destination=self.d["id"], transfers=1)
        self.lot(r)
        self.booked(r)
        self.allocate(r)
        return r

    def test_common_note_needs_intermediate_station_and_commodity_code(self):
        r = self.pair()
        self.act(r, "papers", dict(profile="joint"), 400)
        self.act(r, "papers", dict(profile="joint", boundary=self.c["id"]), 400)
        data = self.paper(r, "joint", boundary=self.b["id"])
        self.prepare(r, data, "joint", codes=[], status=400)
        self.prepare(r, data, "joint", participants="", status=400)
        n = self.signed(self.prepare(r, data, "joint"))
        self.assertEqual(RailNote.objects.get(pk=n["id"]).boundary_id, self.b["id"])
        self.assertEqual(RailCoverage.objects.filter(active=True).count(), 2)

    def test_reconsignment_chain_requires_predecessor_and_releases_downstream_first(self):
        r = self.pair()
        n = self.prepare(r, self.paper(r, "cim", last=1), "cim")
        self.act(r, "papers", dict(profile="smgs", prior=n["id"], first=2), 400)
        self.signed(n)
        self.act(r, "papers", dict(profile="smgs", first=2), 400)
        nxt = self.prepare(r, self.paper(r, "smgs", prior=n["id"], first=2), "smgs", "W2")
        self.signed(nxt, at=-95)
        self.act(n, "revoke", self.trace(-90), 400)
        self.act(nxt, "revoke", self.trace(-90))
        self.act(n, "revoke", self.trace(-87))
        self.act(r, "unplan", self.proof)

    def test_cn_local_and_na_inputs_enforce_scope_and_fields(self):
        j, r, t, w = self.planned()
        self.act(r, "papers", dict(profile="cn"), 400)
        self.act(r, "papers", dict(profile="na"), 400)
        for i, (profile, origin, dest) in enumerate(
            [("cn", "CNSHA", "CNBJS"), ("na", "USCHI", "USNYC")]
        ):
            self.a = self.station(f"O{i}", origin)
            self.b = self.station(f"D{i}", dest)
            a = self.train(reference=profile)
            self.place(a, self.slot(self.wagon(profile)))
            b = self.booking(self.job(profile, origin=origin, destination=dest), profile)
            self.lot(b)
            self.booked(b, "B-" + profile)
            self.allocate(b)
            d = self.paper(b, profile)
            if i == 0:
                self.prepare(b, d, profile, status=400, agent_contact="")
            else:
                self.prepare(
                    b,
                    d,
                    profile,
                    status=400,
                    codes=[dict(part=d["codes"][0]["part"], code="O123456")],
                )
            self.signed(self.prepare(b, d, profile, "N-" + profile))

    def test_accepted_address_recall_never_replays_contract_or_permit(self):
        j, r, t, w = self.planned()
        n = self.prepare(r, self.paper(r))
        j2, r2, t2, w2 = self.planned("J2")
        self.assertNotIn("consignor_address", self.paper(r2))
        self.signed(n)
        proposed = self.paper(r2)
        self.assertEqual(proposed["consignor_address"], "One Road")
        self.assertNotIn("scope_authority", proposed)
        self.assertNotIn("payment", proposed)
        self.assertNotIn("reference", proposed)
        self.act(n, "revoke", self.trace(-75))
        self.prepare(r2, proposed, ref="NEXT", status=400)
