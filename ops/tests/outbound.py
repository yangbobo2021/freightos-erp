# SPDX-FileCopyrightText: 2026 yangbobo2021
from .warehouse import WarehouseCase, ago


def outward(contract, product, quantity=10, **attrs):
    return dict(
        dict(
            contract=contract["id"],
            reference="SO-1",
            channel="Web",
            recipient="Reader",
            destination="FRPAR",
            address="Place des Vosges",
            carrier="Paris Road",
            service="2D",
            release_after=ago(50),
            due=ago(-2800),
            items=[dict(line="L1", product=product["id"], quantity=quantity)],
            evidence="SO instruction",
        ),
        **attrs,
    )


class OutboundCase(WarehouseCase):
    def demand(self, quantity=10, product=None, line="L1", **kw):
        return dict(line=line, product=(product or self.prod)["id"], quantity=quantity, **kw)

    def release(self, n=10, code=201, **kw):
        return self.add("outbound", outward(self.contract, self.prod, n, **kw), code)

    def plans(self, r):
        return self.act(r, "plan")["preview"]["options"]

    def reserve(self, r, choice=0, code=200):
        self.act(r, "reserve", dict(self.plans(r)[choice]["values"], **self.proof), code)
        return r
