# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from .customs import CustomsCase


class EntryCase(CustomsCase):
    def setUp(self):
        super().setUp()
        self.tariff()
        self.cls = self.classify()
        self.job0 = self.job()
        self.cargo0 = self.cargo(self.job0)
        self.bind(self.cls, self.cargo0)
        self.defaults = dict(
            shipment=self.job0["id"],
            jurisdiction="GB",
            flow="import",
            procedure="TEST",
            office="HQ",
            representation="direct",
            declarant="River Broker",
            declarant_id_code="FIRM-42",
            party=self.job0["consignee"],
            party_id_code="PARTY-25",
            incoterm="FCA",
            named_place="Shanghai",
            transport="TRAIN-314",
            applicable_on=self.date,
            due=self.expiry,
            evidence="Signed authority",
        )
        self.note = {"evidence": "Verified"}
        self.raw = f"Invoice No. AA17\nInvoice date: {self.date}\nCurrency: GBP\nLine,SKU,Description,Qty,Unit,Amount,Net kg,Gross kg,Packages\n5,REF,Printed reference books,4,PCS,98.50,9.55,10,1\nTotal: GBP 98.50"

    def when(self, minutes=0):
        return (timezone.now() + timedelta(minutes=minutes)).isoformat()

    def doc(self, job=None, raw=None, kind="invoice", review=True):
        doc = self.create(
            "documents", dict(shipment=(job or self.job0)["id"], kind=kind, text=raw or self.raw)
        )
        if review:
            doc = self.redo(doc)
        return doc

    def redo(self, doc):
        return self.call(
            "post",
            f"documents/{doc['id']}/review",
            dict(fields={}, note="Original verified"),
            200,
            doc["version"],
        )

    def entry(self, job=None, code=201, **kw):
        data = self.defaults.copy()
        if job:
            data["shipment"] = job["id"]
        return self.add("entries", {**data, **kw}, code)

    def align(self, e, doc, **kw):
        return self.act(e, "align", dict(document=doc["id"], **kw))["preview"]["options"][0][
            "values"
        ]

    def invoice(self, e, doc=None, **kw):
        return self.act(
            e,
            "invoice",
            dict(self.align(e, doc or self.doc(), replaced=kw.get("replaced")), **self.note, **kw),
        )

    def approval(self, e):
        self.act(e, "submit", self.note)
        self.review(e)
        self.assertEqual(self.extra(e)["state"], "approved")

    def approved(self, **kw):
        e = self.entry(**kw)
        self.invoice(e)
        self.approval(e)
        return e
