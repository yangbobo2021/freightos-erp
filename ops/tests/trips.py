# SPDX-FileCopyrightText: 2026 yangbobo2021
from .routing import PlanningCase


class TripCase(PlanningCase):
    def mount(self, **kw):
        self.duty, self.order, self.road, self.schedule, self.trip = self.stage(**kw)

    def do(self, action, minute, code=200, **kw):
        return self.act(self.trip, action, dict(at=self.t(minute), **self.proof, **kw), code)

    def point(self, action, index, minute, code=200, **kw):
        return self.do(
            action,
            minute,
            code,
            **dict(dict(sequence=index, site="B" if index == 2 else "A"), **kw),
        )

    def batch(self, index, n, ref="RECEIPT", pieces=5, code=200, **kw):
        return self.point(
            "handover",
            index,
            n,
            code,
            **dict(
                dict(
                    witness="Site foreman", reference=ref, pieces=pieces, order=self.order["number"]
                ),
                **kw,
            ),
        )

    def offer(self):
        self.accept(self.duty)
        self.do("offer", -186)

    def start_run(self):
        self.do("respond", -183, decision="accept")
        self.begin(self.duty)
        self.do("begin", -133, plate="WEST TR1", site="A", km=32000)

    def dispatched(self, **kw):
        self.mount(**kw)
        self.offer()
        self.start_run()

    def pick(self):
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -129)
        self.batch(1, -119)
        self.point("leave", 1, -117)

    def delivered(self):
        self.pick()
        self.point("arrive", 2, -101, km=32010)
        self.point("work", 2, -98)
        self.batch(2, -89)
        self.point("leave", 2, -87)
        self.point("arrive", 3, -75, km=32024)
