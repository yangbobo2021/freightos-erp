# SPDX-FileCopyrightText: 2026 yangbobo2021
from .entries import EntryCase


class DutyCase(EntryCase):
    def setUp(self):
        super().setUp()
        self.entry0 = self.approved()
        self.rules = [
            dict(key="C", kind="duty", order=1, prefix="*", percent="20", basis="General"),
            dict(
                key="C",
                kind="duty",
                order=1,
                prefix="490199",
                origin="CN",
                procedure="TEST",
                percent="10",
                priority=2,
                basis="Specific provision",
            ),
            dict(
                key="E",
                kind="excise",
                order=2,
                prefix="*",
                percent="0",
                specific="0.5",
                unit="PCS",
                weight="quantity",
                basis="Synthetic excise",
            ),
            dict(
                key="V",
                kind="vat",
                order=3,
                prefix="*",
                percent="20",
                base="vat",
                recoverable="50",
                basis="Synthetic tax",
            ),
        ]
        self.scheme = dict(
            code="BASE",
            jurisdiction="GB",
            flow="import",
            currency="GBP",
            name="Training costs",
            edition="A",
            start=self.date,
            end=self.expiry,
            source="Local sample",
            evidence="Checked",
            measures=self.rules,
        )
        self.costs = [
            dict(reference="AP-1", scope="both", currency="USD", amount="3", reason="Freight"),
            dict(
                reference="AP-2", scope="destination", currency="GBP", amount="2", reason="Inland"
            ),
            dict(
                reference="TEL",
                scope="deduction",
                currency="GBP",
                amount="1",
                reason="Separately stated",
            ),
        ]

    def rates(self):
        sheet = self.add(
            "exchange-rates",
            dict(
                series="GB-1",
                kind="customs",
                jurisdiction="GB",
                base="GBP",
                edition="A",
                start=self.date,
                end=self.expiry,
                source="Training",
                evidence="Check",
                rows=[dict(currency="USD", rate="1.2")],
            ),
        )
        self.review(sheet)
        return sheet

    def scheme0(self, **changes):
        s = self.add("duty-plans", dict(self.scheme, **changes))
        self.review(s)
        return s

    def estimate(self, s, code=200, **kw):
        r = self.add(
            "valuations", dict(dict(entry=self.entry0["id"], plan=s["id"]), **kw), code, "estimate"
        )
        if code == 200:
            return dict(r["preview"]["options"][0]["values"], **self.note)
        return r

    def valuation(self):
        s = self.scheme0()
        sheet = self.rates()
        r = self.add("valuations", self.estimate(s, exchange=sheet["id"], costs=self.costs))
        self.review(r)
        return r


class NoticeCase(DutyCase):
    def setUp(self):
        super().setUp()
        self.run0 = self.valuation()
        self.text = "item,tax,amount,credit\n1,C,10.00,0\n1,E,2,0\n1,V,22.80,11.4"
        self.notice_template = dict(
            authority="Port administration",
            reference="ASSESS-61",
            entry_ref="REGISTER-61",
            issued=self.date,
            due=self.expiry,
            method="advance",
            total="34.80",
            **self.note,
        )
        self.payment = dict(invoice="RC-61", recover_by=self.expiry, **self.note)

    def proposal(self, notice_doc=None, run=None, **kw):
        paper = notice_doc or self.doc(kind="other", raw=self.text)
        d = self.add(
            "duty-notices", dict(run=(run or self.run0)["id"], document=paper["id"]), 200, "match"
        )
        return {**d["preview"]["options"][0]["values"], **self.notice_template, **kw}

    def notice(self, **kw):
        n = self.add("duty-notices", self.proposal(**kw))
        self.review(n)
        return n

    def action(self, ch, op, data, code=200):
        path = f"charges/{ch}"
        curr = self.call("get", path)
        return self.call("post", path + "/" + op, data, code, curr["version"])

    def pay(self, ch, amount="34.8", code=200):
        return self.action(
            ch, "pay", dict(amount=amount, paid_on=self.date, reference="Pay-" + str(ch)), code
        )
