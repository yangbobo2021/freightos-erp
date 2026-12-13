# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal

from ops.contracts.models import Draw
from ops.models import Quote, Role
from ops.portal.models import ClientRate

from .contracts import ContractCase, price
from .portal import ClientTools


class PriceAccess(ClientTools, ContractCase):
    def setUp(self):
        super().setUp()
        self.p = self.pool()
        self.q = self.quota(self.p, self.client_org, reserved=3)
        self.enter(self.client_org, permissions=["quotes"])

    def share(self, code=200, **kw):
        return self.act(
            self.q,
            "share",
            dict(
                dict(
                    contact=self.access["id"],
                    until=self.date(12),
                    terms="FCA, excludes insurance",
                    evidence="Authorized to share with procurement",
                ),
                **kw,
            ),
            code,
        )

    def test_customer_gets_only_public_terms_until_revocation_or_replacement(self):
        self.act(
            self.q,
            "tariff",
            price(
                self.date(),
                self.date(60),
                extras=[
                    dict(item="Origin docs", party="Confidential", buy=1, sell=4),
                    dict(item="Internal", party="Supplier", buy=6, sell=0),
                ],
            ),
        )
        self.share(400)
        self.use(self.reviewer, self.workspace)
        self.act(self.q, "review", dict(decision="approve", evidence="Checked"))
        self.use(self.owner, self.workspace)
        foreign = self.invite(self.other, permissions=["quotes"])
        self.claim(foreign, visitor=self.visitor)
        foreign = self.grant(foreign, "activate")
        self.share(400, contact=foreign["id"])
        self.share(400, until=self.date(70))
        self.assertEqual(self.retrieve("prices")["count"], 0)
        self.share()
        self.share(400)
        info = self.retrieve("prices?mode=ocean&direction=export&q=HAM")
        self.assertEqual(info["count"], 1)
        row = info["results"][0]
        self.assertEqual(Decimal(row["price"]), 99)
        self.assertEqual(row["terms"], "FCA, excludes insurance")
        self.assertEqual(len(row["extras"]), 1)
        for k in (
            "buy",
            "party",
            "Confidential",
            "Internal",
            "Supplier",
            "remaining",
            "Authorized",
            "Allocation 34",
            "ceiling",
        ):
            self.assertNotIn(k, str(row))
        path = f"prices/{row['id']}"
        self.retrieve(path, 404, access=foreign)
        self.assertEqual(self.retrieve("prices", access=foreign)["count"], 0)
        self.act(self.q, "unshare", dict(grant=row["id"], evidence="Cancelled"))
        self.retrieve(path, 404)
        self.share()
        self.tariff(self.q, sell=120, extras=[])
        self.assertEqual(self.retrieve("prices")["count"], 0)
        self.share()
        self.assertEqual(self.retrieve("prices")["results"][0]["seq"], 2)
        ClientRate.objects.update(until=self.day - timedelta(days=1))
        self.assertEqual(self.retrieve("prices")["count"], 0)
        self.assertEqual(ClientRate.objects.count(), 3)

    def test_estimate_uses_higher_breaks_minima_and_does_not_draw_or_quote(self):
        self.tariff(
            self.q,
            basis="kg",
            sell=2,
            buy=1,
            minimum_sell=100,
            breaks=[dict(threshold=100, sell="1.5", buy="1.3", higher=True)],
            extras=[dict(item="Issue fee", sell=5, buy=0)],
        )
        self.share()
        row = self.retrieve("prices")["results"][0]
        self.assertEqual(set(row["breaks"][0]), {"higher", "threshold", "price"})
        path = f"prices/{row['id']}/estimate"
        data = dict(ready=self.date(2), deadline=self.date(28), quantity=1, weight=99)
        answer = self.post(path, data, 200)
        self.assertTrue(answer["possible"])
        self.assertEqual(Decimal(answer["totals"]["USD"]), 155)
        self.assertEqual(Decimal(answer["lines"][0]["units"]), 100)
        small = self.post(path, dict(data, weight=1), 200)
        self.assertTrue(small["lines"][0]["minimum"])
        self.assertEqual(Decimal(small["totals"]["USD"]), 105)
        late = self.post(path, dict(data, deadline=self.date(3)), 200)
        self.assertFalse(late["on_time"])
        over = self.post(path, dict(data, quantity=11), 200)
        self.assertFalse(over["possible"])
        self.assertNotIn("remaining", str(over))
        self.assertNotIn("buy", str(answer))
        self.post(path, dict(data, weight=-1), 400)
        self.assertFalse(Draw.objects.exists())
        self.assertFalse(Quote.objects.exists())

    def test_read_role_cannot_open_or_view_after_reduced_authority(self):
        self.tariff(self.q)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.share(403)
        self.use(self.owner, self.workspace)
        self.share()
        i = self.retrieve("prices")["results"][0]["id"]
        self.access = self.grant(
            self.access, "change", scope="account", permissions=["track"], until=self.date(10)
        )
        self.retrieve(f"prices/{i}", 403)
        self.post(f"prices/{i}/estimate", dict(ready=self.date(), quantity=3), 403)
