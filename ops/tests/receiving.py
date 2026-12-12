# SPDX-FileCopyrightText: 2026 yangbobo2021
from .warehouse import WarehouseCase, ago


def inbound_data(contract, product, **kw):
    return dict(
        dict(
            contract=contract["id"],
            reference="ASN-X",
            vendor="Printer",
            carrier="Shuttle",
            expected=ago(45),
            until=ago(-60),
            items=[dict(product=product["id"], quantity=10, line="1")],
            evidence="Packing list",
        ),
        **kw,
    )


class ReceivingCase(WarehouseCase):
    def setUp(self):
        super().setUp()
        self.dock = self.bin("D1", "receive")
        self.isolation = self.bin("Q1", "hold")

    def notice(self, product=None, contract=None, **kw):
        n = self.add("inbound", inbound_data(contract or self.contract, product or self.prod, **kw))
        self.act(n, "arrive", dict(at=ago(42), vehicle="VAN 1", **self.proof))
        return n

    def receive(self, n, quantity=10, code=200, **kw):
        line = self.extra(n)["lines"][0]["pk"]
        return self.act(
            n,
            "receive",
            dict(
                dict(
                    line=line,
                    reference="R1",
                    at=ago(40),
                    scan="REF",
                    bin=self.dock["id"],
                    quantity=quantity,
                    **self.proof,
                ),
                **kw,
            ),
            code,
        )

    def inspect(self, item, n, code=200, **kw):
        return self.act(
            item, "inspect", dict(dict(accepted=n, at=ago(20), **self.proof), **kw), code
        )

    def proposal(self, item, code=200):
        out = self.act(item, "plan", code=code)
        if code == 200:
            return out["preview"]["options"][0]["values"]

    def put(self, item, data=None, code=200, **kw):
        return self.act(
            item,
            "putaway",
            dict(dict(data or self.proposal(item), at=ago(10), **self.proof), **kw),
            code,
        )
