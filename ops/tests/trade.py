# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Role

from .sea import SeaCase


class TradeCase(SeaCase):
    def setUp(self):
        super().setUp()
        self.broker = self.member(Role.CUSTOMS)
        self.manager = self.member(Role.MANAGER)

    def login(self, member=None):
        self.use(member or self.owner, self.workspace)

    def document(self, j, kind="other", text=None, verified=True):
        doc = self.create(
            "documents",
            dict(
                shipment=j["id"], kind=kind, text=text or "Original " + kind + " " + self.serial()
            ),
        )
        if verified:
            doc = self.call(
                "post",
                f"documents/{doc['id']}/review",
                dict(fields={}, note="Checked"),
                200,
                doc["version"],
            )
        return doc

    def cargo(self, j, **kw):
        return self.create(
            "cargo",
            dict(
                {
                    "shipment": j["id"],
                    "goods": j["goods"],
                    "category": j["category"],
                    "country": "CN",
                    "weight": 250,
                    "packages": 5,
                    "volume": 5,
                    "package_type": "CTN",
                    "sku": "LT-2",
                    "hs_code": "123456",
                },
                **kw,
            ),
        )

    def certificate(self, j, **kw):
        return self.add(
            "certificates",
            dict(
                dict(
                    shipment=j["id"],
                    kind="origin",
                    country="CN",
                    jurisdiction="DE",
                    applicant="Supplier",
                    authority="Chamber",
                    scheme="Applicable instrument and version",
                    required_by=self.date(),
                ),
                **kw,
            ),
        )

    def cert_items(self, c):
        proposal = self.act(c, "plan")["preview"]["options"][0]["values"]
        for row in proposal["items"]:
            row.update(
                invoice="INV-1 / 1", criterion="Origin review on file", evidence="Supporting record"
            )
        return dict(proposal, evidence="Authority to file")

    def approve_cert(self, c):
        self.act(c, "prepare", self.cert_items(c))
        self.login(self.broker)
        self.act(c, "review", dict(decision="accept", evidence="Checked"))
        self.login()
        self.act(c, "file", dict(at=self.when(-3), reference=self.serial(), evidence="Filed"))

    def issued(self, c, doc, **kw):
        self.act(
            c,
            "reply",
            dict(
                dict(
                    at=self.when(-2),
                    decision="issue",
                    document=doc["id"],
                    reference="CERT-" + self.serial(),
                    issued=self.date(-1),
                    effective=self.date(-1),
                    expires=self.date(10),
                    signatory="Verified signer",
                    evidence="Issuance evidence",
                ),
                **kw,
            ),
        )

    def verify(self, c):
        self.login(self.broker)
        self.act(c, "confirm", dict(evidence="Verification receipt"))
        self.login()

    def packet(self, j, **kw):
        return self.add(
            "dossiers",
            dict(
                dict(
                    shipment=j["id"],
                    recipient="Counterparty",
                    due=self.date(),
                    instruction="Signed instructions",
                ),
                **kw,
            ),
        )

    def suggest(self, p, **kw):
        return self.act(p, "recommend", kw)["preview"]["options"][0]["values"]

    def submit(self, p):
        self.act(p, "submit", dict(evidence="Documents reconciled"))
        self.login(self.manager)
        self.act(p, "review", dict(decision="accept", evidence="All checked"))
        self.login()

    def send(self, p, hours=-1):
        self.act(
            p, "send", dict(at=self.when(hours), tracking="Track-" + self.serial(), evidence="Sent")
        )

    def answer(self, p, *answers, hours=0, code=200):
        self.act(
            p,
            "receive",
            dict(
                at=self.when(hours),
                items=[dict(item=k, state=v, receipt=v + " record") for k, v in answers],
            ),
            code,
        )

    def bundle(self, p, code=200, version=None):
        version = version or self.view(p)["version"]
        r = self.client.get("/api" + p["link"] + "/download/bundle/", {"version": version})
        self.assertEqual(r.status_code, code, getattr(r, "data", r.status_code))
        if code == 200:
            return b"".join(r.streaming_content)
