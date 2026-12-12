# SPDX-FileCopyrightText: 2026 yangbobo2021
from .entries import EntryCase


class BorderCase(EntryCase):
    def market(self, jurisdiction="GB", flow="import", mode="air"):
        options = self.add(
            "border-profiles", dict(jurisdiction=jurisdiction, flow=flow, mode=mode), 200, "plan"
        )["preview"]["options"]
        return options[0]["values"]

    def settings(self, **kw):
        return {
            **self.market(),
            **dict(
                code="LHR",
                edition="01",
                channel="broker",
                recipient="River Broker",
                valid_from=self.date,
                valid_until=self.expiry,
                evidence="Reviewed with local expert",
            ),
            **kw,
        }

    def profile(self, **kw):
        p = self.add("border-profiles", self.settings(**kw))
        self.review(p)
        return p

    def prepare(self, e, p, code=201):
        return self.add("filings", dict(profile=p["id"], entry=e["id"], **self.note), code)

    def parts(self, f):
        values = self.act(f, "prefill")["preview"]["options"][0]["values"]
        for x in values["goods"]:
            x.update(v_EXTRA="000", v_DOCS="N935 AA17")
        return dict(values, v_DECL="IM", v_ADDITIONAL="A", v_LOCATION="WAREHOUSE", **self.note)

    def approved_filing(self, e=None, p=None):
        e = e or self.approved()
        p = p or self.profile()
        f = self.prepare(e, p)
        self.act(f, "complete", self.parts(f))
        self.review(f)
        self.assertEqual(self.extra(f)["state"], "approved")
        return f
