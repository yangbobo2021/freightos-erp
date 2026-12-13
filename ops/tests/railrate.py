# SPDX-FileCopyrightText: 2026 yangbobo2021
from .railstay import StationCase


class RailRates(StationCase):
    def tariff(self, status=201, **kw):
        data = dict(
            station=self.b["id"],
            operator=self.carrier["id"],
            party=self.carrier["id"],
            agreement="Schedule 21",
            direction="AP",
            purpose="unload",
            equipment="wagon",
            service="demurrage",
            start=self.date(-70),
            end=self.date(4),
            currency="EUR",
            method="elapsed",
            step=60,
            free=3,
            tiers=[dict(through=5, rate="10.239"), dict(rate=12)],
            **self.proof,
        )
        return self.add("rail-tariffs", data | kw, status)

    def rate(self, **kw):
        t = self.tariff(**kw)
        self.review(t)
        return t

    def estimate(self, t, r, code=200, **kw):
        reply = self.act(t, "estimate", dict(stay=r["id"], **kw), code)
        if code == 200:
            return reply["preview"]["options"][0]["values"]
        return reply

    def pause(self, t, r, start, end, ref="W1", code=200):
        return self.act(
            t,
            "exclude",
            dict(
                stay=r["id"],
                start=self.at(start),
                end=self.at(end),
                cause="carrier",
                reference=ref,
                **self.proof,
            ),
            code,
        )

    def empty_rate(self, **kw):
        return self.rate(**(dict(purpose="empty", station=self.a["id"], service="holding") | kw))
