# SPDX-FileCopyrightText: 2026 yangbobo2021
from .liner import LinerCase


class PortCase(LinerCase):
    def visits(self, v):
        return [dict(link=f"/work/port-calls/{n}", id=n) for n in self.extra(v)["calls"]]

    def progress(self, c, n, status=200):
        return self.act(
            c, "progress", dict(at=self.when(n), source="Terminal", evidence="Event"), status
        )

    def alongside(self, c, n):
        self.progress(c, n)
        self.progress(c, n + 1)

    def cruise(self, c, n, duration=10):
        self.alongside(c, n)
        self.progress(c, n + 2)
        self.progress(c, n + duration - 1)
        self.progress(c, n + duration)

    def identify(self, r, items="CSQU3054383", status=200, **kw):
        self.act(
            r,
            "mark",
            dict(dict(bill="BL" + self.serial(), codes=items, evidence="Load IDs"), **kw),
            status,
        )

    def draft_manifest(self, c, flow="departure"):
        p = self.act(c, "prepare", dict(flow=flow))["preview"]["options"][0]["values"]
        return self.act(
            c, "draft", dict(p, authority="Terminal authority", evidence="Tally checked")
        )

    def approve_manifest(self, m, status=200, decision="approved"):
        self.reviewer()
        self.act(m, "review", dict(decision=decision, evidence="Port approval"), status)
        self.author()

    def received_manifest(self, c, flow="departure", n=-193):
        m = self.draft_manifest(c, flow)
        self.approve_manifest(m)
        self.act(m, "file", self.proof(n))
        self.act(m, "answer", self.proof(n + 1, decision="accepted"))
        return m

    def count_at(self, r, stage, n, status=200, **kw):
        return self.act(
            r,
            stage,
            dict(
                dict(at=self.when(n), counted=1, receiver="Stevedore", evidence="Tally sheet"), **kw
            ),
            status,
        )
