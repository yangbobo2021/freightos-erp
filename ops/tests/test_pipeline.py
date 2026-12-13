# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Charge, Membership, Quote, Role, Shipment
from ops.sales.models import Opportunity

from .base import BusinessCase
from .contracts import ContractCase


def lead(org, **kw):
    return (
        dict(
            customer=org["id"],
            source="Customer referral",
            title="North Europe weekly booking",
            requirement="Warehouse to Hamburg, one load",
            next_on=str(timezone.localdate()),
            next_step="Confirm sailing and rate",
        )
        | kw
    )


def link(item):
    return f"pipeline/{item['id']}"


def offers(*quotes):
    return [dict(id=q["id"], version=q["version"]) for q in quotes]


class Pipeline(BusinessCase):
    def setUp(self):
        super().setUp()
        self.c = self.create("customers", dict(name="West Paper"))
        self.d = self.create("customers", dict(name="Paper Mill"))
        self.day = timezone.localdate()
        self.price = dict(
            category="general",
            mode="ocean",
            equipment="LCL",
            origin="CNSHA",
            destination="DEHAM",
            direction="export",
            buy="85",
            sell="125",
            currency="USD",
            carrier="Express",
            valid_until=str(self.day + timedelta(days=5)),
        )
        self.bid = dict(self.price, customer=self.c["id"], quantity=2, goods="Paper stock")
        self.follow = dict(
            kind="qualify",
            next_step="Check tariff",
            next_on=str(self.day),
            commitment="Free delivery slot",
            evidence="Workshop with buying team",
        )

    def open(self, **kw):
        return self.create("pipeline", lead(self.c, **kw))

    def fresh(self, item):
        return self.call("get", link(item))

    def attach(self, item, **kw):
        return self.create(
            "quotes",
            self.bid | {"opportunity": item["id"], "opportunity_version": item["version"]} | kw,
        )

    def action(self, item, cmd, data, status=200):
        return self.call("post", link(item) + "/" + cmd, data, status, item["version"])

    def test_owner_followup_turnover_and_commercial_visibility(self):
        item = self.open()
        self.assertEqual(item["phase"], "lead")
        self.assertEqual(
            self.call("get", "search", dict(q=item["number"]))[0]["path"], "/" + link(item)
        )
        self.assertEqual(
            self.call("get", "decisions", dict(scope="mine", q=item["number"]))["count"], 1
        )
        sales = self.member(Role.SALES)
        holder = Membership.objects.get(user=sales)
        newer = self.action(item, "follow", dict(self.follow, owner=holder.pk))
        self.action(item, "follow", self.follow, 409)
        self.assertEqual(newer["phase"], "qualified")
        self.assertEqual(
            self.call("get", "decisions", dict(scope="mine", q=item["number"]))["count"], 0
        )
        self.use(sales, self.workspace)
        self.assertEqual(self.call("get", "pipeline", dict(mine=1))["count"], 1)
        holder.role = Role.OPS
        holder.save()
        self.call("get", link(item), status=403)
        self.call("get", "pipeline", status=403)
        self.assertFalse(self.call("get", "search", dict(q=item["number"])))
        self.assertEqual(self.call("get", "decisions", dict(q=item["number"]))["count"], 0)
        self.use(self.owner, self.workspace)
        self.assertFalse(
            self.call("get", "pipeline", dict(phase="orphaned"))["results"][0]["can_follow"]
        )
        self.assertEqual(
            self.call("get", "decisions", dict(scope="review", q=item["number"]))["count"], 1
        )
        self.action(newer, "follow", dict(self.follow, kind="handover", owner=item["owner"]))
        history = self.fresh(item)["events"]
        self.assertEqual([e["kind"] for e in history], ["handover", "qualify", "open"])
        self.assertEqual(history[0]["before"]["owner"], holder.pk)
        self.assertEqual(history[0]["after"]["owner"], item["owner"])
        self.use(self.owner, self.remote)
        self.call("get", link(item), status=404)
        self.call("post", "pipeline", lead(self.c), 400)

    def test_alternatives_are_mutually_exclusive_with_one_operating_job(self):
        item = self.open(commitment="Warehouse window at 9am")
        a = self.attach(item)
        self.call(
            "post", "quotes", dict(self.bid, opportunity=item["id"], opportunity_version=1), 409
        )
        self.assertEqual(Quote.objects.count(), 1)
        b = self.attach(self.fresh(item), carrier="Slow", sell="99")
        self.assertEqual(self.fresh(item)["offers_open"], 2)
        self.call("patch", f"quotes/{a['id']}", dict(customer=self.d["id"]), 400, 1)
        path = f"quotes/{b['id']}"
        approved = self.call("post", path + "/review", dict(decision="approved"), version=1)
        version = approved["opportunity"]["version"]
        self.action(self.fresh(item), "follow", dict(self.follow, kind="message"))
        self.call(
            "post",
            path + "/accept",
            dict(evidence="Client accepted", opportunity_version=version),
            409,
            2,
        )
        self.assertFalse(Shipment.objects.exists())
        version = self.fresh(item)["version"]
        job = self.create(
            path + "/accept",
            dict(evidence="Client accepted", opportunity_version=version),
            version=2,
        )
        closed = self.fresh(item)
        self.assertEqual(closed["phase"], "won")
        self.assertEqual(closed["outcome"]["commitment"], "Free delivery slot")
        self.assertEqual(closed["outcome"]["quote"]["totals"]["USD"]["margin"], "28.00")
        self.assertEqual(closed["shipment"], job["id"])
        self.assertEqual([q["state"] for q in closed["offers"]], ["void", "won"])
        self.assertEqual(len(closed["events"][0]["facts"]["ended"]), 1)
        self.assertEqual(Charge.objects.count(), 2)
        self.action(closed, "loss", dict(alternatives=[], reason="timing", evidence="x"), 400)
        self.assertEqual(self.call("get", "decisions", dict(q=item["number"]))["count"], 0)

    def test_loss_compares_displaced_prices_and_reopens_without_reviving_offers(self):
        item = self.open()
        a = self.create("quotes", self.bid)
        self.action(item, "attach", dict(quote=a["id"], quote_version=4), 409)
        b = self.create("quotes", dict(self.bid, customer=self.d["id"]))
        self.action(item, "attach", dict(quote=b["id"], quote_version=1), 400)
        item = self.action(item, "attach", dict(quote=a["id"], quote_version=1))
        loss = dict(alternatives=offers(a), reason="price", evidence="Rate out of budget")
        updated = self.call("patch", f"quotes/{a['id']}", dict(sell="105.50"), version=1)
        self.action(item, "loss", loss, 409)
        item = self.fresh(item)
        self.action(item, "loss", loss, 409)
        loss["alternatives"] = offers(updated)
        self.action(item, "loss", dict(loss, evidence=" "), 400)
        lost = self.action(item, "loss", loss)
        self.assertEqual(self.fresh(lost)["offers"][0]["state"], "void")
        self.assertEqual(self.call("get", "pipeline", dict(phase="lost"))["stats"]["win_rate"], 0)
        self.use(self.member(Role.PRICING), self.workspace)
        self.action(lost, "follow", dict(self.follow, kind="reopen"), 403)
        self.use(self.owner, self.workspace)
        self.action(lost, "follow", dict(self.follow, kind="reopen"))
        current = self.fresh(item)
        self.assertEqual(current["events"][1]["facts"]["outcome"]["reason"], "price")
        self.assertEqual(current["offers"][0]["state"], "void")
        self.assertEqual(current["offers_open"], 0)
        self.assertEqual(self.call("get", "quotes/" + str(b["id"]))["state"], "draft")

    def test_pipeline_cohort_uses_customer_owner_and_actual_decisions(self):
        early = self.open()
        later = self.open()
        Opportunity.objects.filter(pk=early["id"]).update(next_on=self.day - timedelta(days=1))
        self.create("pipeline", lead(self.d))
        params = dict(
            customer=self.c["id"], mine=1, since=str(self.day), until=str(self.day), phase="late"
        )
        view = self.call("get", "pipeline", params)
        self.assertEqual(view["stats"]["all"], 2)
        self.assertEqual(view["count"], 1)
        self.assertEqual(view["results"][0]["id"], early["id"])
        self.assertIsNone(view["stats"]["win_rate"])
        self.action(
            early, "loss", dict(reason="postponed", evidence="Next season", alternatives=[])
        )
        q = self.attach(later)
        path = f"quotes/{q['id']}"
        approved = self.call("post", path + "/review", dict(decision="approved"), version=1)
        self.create(
            path + "/accept",
            dict(evidence="OK", opportunity_version=approved["opportunity"]["version"]),
            version=2,
        )
        stats = self.call("get", "pipeline", params)["stats"]
        self.assertEqual(
            (stats["open"], stats["won"], stats["lost"], stats["win_rate"]), (0, 1, 1, 50)
        )
        self.call("get", "pipeline", dict(since="2026-01-02", until="2025-01-01"), 400)

    def test_reviewed_source_and_ai_offer_share_one_opportunity(self):
        self.create("rates", dict(self.price, transit_days=24, valid_from=str(self.day)))
        mail = self.create("inbox", dict(subject="DAP shipment", body="West Paper via LCL"))
        path = f"inbox/{mail['id']}"
        self.call("post", "pipeline", lead(self.c, enquiry=mail["id"], enquiry_version=1), 400)
        data = dict(
            customer=self.c["id"],
            fields={
                k: self.bid[k]
                for k in (
                    "mode",
                    "direction",
                    "category",
                    "equipment",
                    "origin",
                    "destination",
                    "quantity",
                    "goods",
                )
            },
        )
        self.call("post", path + "/review", data, version=1)
        stale = lead(self.c, enquiry=mail["id"], enquiry_version=1)
        self.call("post", "pipeline", stale, 409)
        current = dict(stale, enquiry_version=2)
        item = self.create("pipeline", current)
        self.call("post", "pipeline", current, 409)
        self.call("post", path + "/review", dict(data, customer=self.d["id"]), 400, 2)
        self.call("post", path + "/archive", dict(reason="Completed"), 400, 2)
        self.call(
            "post", "quotes", dict(self.bid, opportunity=item["id"], opportunity_version=1), 400
        )
        proposal = self.create("briefs", dict(source=mail["id"]))
        choice = next(a for a in proposal["brief"]["actions"] if a["type"] == "quote")
        result = self.call(
            "post", f"briefs/{proposal['id']}/execute", dict(choice=choice["key"]), version=1
        )
        self.assertEqual(self.fresh(item)["offers"][0]["id"], result["quote"])
        self.assertEqual(self.call("get", path)["opportunity"]["id"], item["id"])
        self.call(
            "post",
            f"briefs/{proposal['id']}/withdraw",
            dict(reason="New customer brief"),
            version=result["version"],
        )
        self.assertEqual(self.fresh(item)["phase"], "qualified")
        self.use(self.member(Role.SERVICE), self.workspace)
        self.assertIsNone(self.call("get", path)["opportunity"])


class AgreementResult(ContractCase):
    def test_dedicated_agreement_signature_cannot_count_as_two_wins_or_booked_revenue(self):
        first = self.quota(self.pool(), self.client_org)
        self.tariff(first)
        result = self.create("pipeline", lead(self.client_org, mode="ocean"))
        path = link(result)
        term = self.call("get", path + "/agreements")[0]
        other = self.create("pipeline", lead(self.other))
        self.assertFalse(self.call("get", link(other) + "/agreements"))
        data = dict(
            contract=term["id"],
            contract_version=term["version"],
            quota_version=term["quota_version"],
            rate_version=term["rate_version"],
            alternatives=[],
            evidence="Signed schedule 3",
        )
        self.call("post", path + "/sign", data, 400, 1)
        follow = dict(kind="qualify", evidence="Confirmed", next_step="Sign", next_on=self.date())
        self.call("post", path + "/follow", follow, version=1)
        self.call("post", path + "/sign", dict(data, rate_version=7), 409, 2)
        closed = self.call("post", path + "/sign", data, version=2)
        self.assertEqual(closed["phase"], "won")
        self.assertEqual(closed["contract"], term["id"])
        self.assertFalse(Charge.objects.exists() or Shipment.objects.exists())
        again = self.create("pipeline", lead(self.client_org))
        self.call("post", link(again) + "/follow", follow, version=1)
        self.call("post", link(again) + "/sign", data, 409, 2)
