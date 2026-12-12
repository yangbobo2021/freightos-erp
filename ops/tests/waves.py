# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Membership

from .outbound import OutboundCase
from .warehouse import ago


class WaveCase(OutboundCase):
    def setUp(self):
        super().setUp()
        self.pack = self.bin("P1", "pack")
        self.operator = Membership.objects.get(workspace=self.workspace, user=self.keeper)
        self.mine = Membership.objects.get(workspace=self.workspace, user=self.owner)

    def options(self, **kw):
        return self.add(
            "pick-waves",
            dict(contract=self.contract["id"], pack=self.pack["id"], **kw),
            200,
            "plan",
        )["preview"]["options"]

    def wave(self, **kw):
        d = self.options(**kw)[0]["values"]
        return self.add("pick-waves", dict(d, worker=self.mine.pk, **self.proof))

    def scan(self, wave, n=10, idx=0, code=200, **kw):
        item = self.extra(wave)["steps"][idx]
        data = dict(
            step=item["id"],
            quantity=n,
            at=ago(20),
            bin=item["bin"],
            target="P1",
            scan=item["sku"],
            tote="T" + str(item["order"]),
            **self.proof,
        )
        return self.act(wave, "scan", dict(data, **kw), code)

    def picked(self, n=10, **kw):
        self.opening(self.row(n))
        r = self.reserve(self.release(n, **kw))
        wave = self.wave()
        self.scan(wave, n)
        return r
