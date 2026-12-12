# SPDX-FileCopyrightText: 2026 yangbobo2021
from .waves import WaveCase


class CartonCase(WaveCase):
    def box(self, code="C1", status=201, **kw):
        data = dict(
            contract=self.contract["id"],
            code=code,
            length=1000,
            width=500,
            height=1000,
            outer_length=1010,
            outer_width=510,
            outer_height=1010,
            tare="1",
            limit=6,
            **self.proof,
        )
        return self.add("box-types", dict(data, **kw), status)

    def rule(self, prod=None, status=201, **kw):
        data = dict(
            product=(prod or self.prod)["id"],
            length=500,
            width=400,
            height=500,
            stack=True,
            **self.proof,
        )
        return self.add("pack-rules", dict(data, **kw), status)

    def pack_options(self, r, **kw):
        return self.act(r, "cartonize", kw)["preview"]["options"]

    def accept_plan(self, r):
        plan = self.pack_options(r)[0]["values"]
        self.act(r, "approve-pack", dict(plan, **self.proof))
        return self.boxes(r)

    def boxes(self, r):
        return [
            dict(id=x["id"], link=f"/work/cartons/{x['id']}", number=x["cells"][0]["value"])
            for x in self.call("get", "work/cartons", dict(order=r["id"]))["rows"]
        ]
