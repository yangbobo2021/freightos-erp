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
