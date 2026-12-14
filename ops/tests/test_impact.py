# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch
from uuid import uuid4

from ops.models import Audit, Brief, Quote, Role, Task

from .base import BusinessCase
from .test_brokerage import BrokerActions
from .test_carriage import CarriageCase
from .test_dispatches import DispatchCase
from .test_results import EvaluationSetup
from .test_station import StationCase
from .trade import TradeCase


class Impact:
    def check(self, p, status=200):
        return self.call("get", f"briefs/{p['id']}/changes", status=status)

    def follow(self, p, e, status=201, **kw):
        return self.call(
            "post",
            f"briefs/{p['id']}/follow",
            dict(token=e["token"], reason="Verified new information"),
            status,
            p["version"],
            **kw,
        )

    def saved(self, p):
        return self.call("get", f"briefs/{p['id']}")


class FollowCommercial(Impact, EvaluationSetup, BusinessCase):
    @patch("ops.assistant.model_response", side_effect=AssertionError("unexpected remote request"))
    def test_price_delta_review_lock_replay_and_no_automatic_business_action(self, _):
        p = self.request_plan()
        count = Audit.objects.count()
        self.assertEqual(self.check(p)["status"], "current")
        self.assertEqual(Audit.objects.count(), count)
        self.call("patch", f"rates/{self.slower['id']}", dict(sell="5.80"), 200, 1)
        first = self.check(p)
        self.assertEqual(first["operation"], "refresh")
        self.assertEqual(first["status"], "expired")
        change = next(r for r in first["rows"] if r["ref"] == self.slower["number"])
        self.assertNotEqual(change["before"], change["after"])
        self.call("patch", f"rates/{self.slower['id']}", dict(sell="5.81"), 200, 2)
        self.follow(p, first, 409)
        latest = self.check(p)
        self.use(self.member("manager"), self.workspace)
        self.follow(p, latest, 409)
        self.use(self.owner, self.workspace)
        key = str(uuid4())
        fresh = self.follow(p, latest, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(fresh, self.follow(p, latest, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(Brief.objects.count(), 2)
        self.assertEqual(fresh["previous"], p["id"])
        self.assertEqual(self.saved(p)["state"], "superseded")
        self.assertFalse(Quote.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertEqual(self.check(fresh)["status"], "current")
        self.use(self.owner, self.remote)
        self.check(fresh, 404)

    def test_converted_business_keeps_original_confirmation_and_single_successor(self):
        approved = self.execute(self.request_plan())
        self.assertIsNone(self.check(approved)["token"])
        job = self.win(self.quote(approved))
        check = self.check(approved)
        self.assertEqual(check["operation"], "continue")
        self.assertEqual(check["target"]["number"], job["number"])
        self.assertTrue(any(r["kind"] == "target" for r in check["rows"]))
        count = Task.objects.count()
        child = self.follow(approved, check)
        self.assertEqual(child["shipment"], job["id"])
        self.assertEqual(child["kind"], "job")
        self.assertEqual(child["state"], "review")
        self.assertEqual(child["previous"], approved["id"])
        self.assertEqual(Task.objects.count(), count)
        old = self.saved(approved)
        self.assertEqual(old["state"], "done")
        self.assertEqual(old["replacement_id"], child["id"])
        self.assertEqual(self.view(old)["evidence"]["decision"], "adopted")
        self.assertIsNone(self.check(old)["token"])
        self.follow(old, check, 409)
        self.assertEqual(self.check(child)["status"], "current")
        self.assertTrue(Audit.objects.filter(action="continue_plan").exists())

    def test_replacement_quote_does_not_move_the_original_to_a_job(self):
        first = self.execute(self.request_plan())
        self.reply(
            self.issue(self.act(self.quote(first), "review", dict(decision="approved"))), "change"
        )
        other = self.execute(self.create("briefs", dict(source=first["enquiry"])))
        self.win(self.quote(other))
        self.assertEqual(self.check(first)["status"], "inactive")
        self.assertEqual(self.check(other)["status"], "following")


class CarrierImpact(Impact, CarriageCase):
    def test_carrier_delay_has_one_managed_owner_and_blocks_stale_confirmation(self):
        prior = self.job("air", "import", True, mbl="MBL-141")
        left = self.add("carrier-orders", self.data("Final", carrier="Kingfisher"))
        self.move(left, "send", 1, person="Desk")
        self.move(left, "accept", 2, tracking="E-413")
        for stage in ("booked", "departed", "arrived", "cleared"):
            self.advance(stage)
        self.pickup(left)
        first = self.create("briefs", dict(shipment=prior["id"]))
        before = self.check(first)
        self.assertEqual(before["status"], "current")
        prior_task = Task.objects.values().get(work_link=left["link"], completed_at=None)
        self.assertEqual(prior_task["shipment_id"], prior["id"])
        self.assertEqual([d["id"] for d in before["duties"]], [prior_task["id"]])
        target = self.job("air", "import", True)
        r = self.setup_order("Final")
        for stage in ("booked", "departed", "arrived", "cleared"):
            self.advance(stage)
        self.pickup(r)
        p = self.create("briefs", dict(shipment=self.j))
        self.assertEqual(self.check(p)["status"], "current")
        self.assertIn(self.day.isoformat(), p["brief"]["draft"])
        self.move(r, "issue", 8, incident="delay")
        self.assertEqual(self.check(first), before)
        changed = self.check(p)
        delta = next(v for v in changed["rows"] if v["kind"] == "carrier")
        self.assertTrue(delta["alert"])
        self.assertIn("延误", delta["after"][0])
        self.assertEqual(delta["to"], r["link"])
        self.assertEqual(
            {v["purpose"] for v in changed["impacts"]}, {"timing", "handover", "notify"}
        )
        paused = self.create("briefs", dict(shipment=self.j))
        self.assertIn(target["number"], paused["brief"]["draft"])
        self.assertNotIn(prior["number"], paused["brief"]["draft"])
        message = paused["brief"]["draft"]
        obsolete = (
            rf"(?<!\d)(?:{self.day.year}[-/.年])?0?{self.day.month}[-/.月]0?{self.day.day}(?!\d)"
        )
        self.assertNotRegex(message, obsolete)
        self.assertRegex(
            message, r"(?:核实|确认中|待确认|待定|尚未确认|重新核对|正在核对|待核对|确认后)"
        )
        self.assertEqual([t["to"] for t in changed["duties"]], [r["link"]])
        key = p["brief"]["actions"][0]["key"]
        self.call("post", f"briefs/{p['id']}/execute", dict(choice=key), 409, 1)
        self.move(r, "recover", 9, forecast=self.at(12))
        self.follow(p, changed, 409)
        recovered = self.check(p)
        pending = Task.objects.values().get(work_link=r["link"], completed_at=None)
        self.assertEqual(pending["shipment_id"], target["id"])
        self.assertEqual([d["id"] for d in recovered["duties"]], [pending["id"]])
        count = Task.objects.count()
        fresh = self.follow(p, recovered)
        self.assertNotIn("_watch", fresh["brief"])
        self.assertEqual((fresh["previous"], fresh["shipment"]), (p["id"], target["id"]))
        self.assertEqual(Task.objects.count(), count)
        self.assertEqual(Task.objects.values().get(work_link=r["link"], completed_at=None), pending)
        self.assertEqual(self.check(fresh)["duties"], recovered["duties"])
        self.pod(r, 11)
        latest = self.check(fresh)
        self.assertEqual(latest["duties"], [])
        (event,) = [x for x in latest["rows"] if x["kind"] == "carrier"]
        self.assertEqual(event["to"], r["link"])
        self.assertIn("Handed over", event["after"][1])
        self.assertIn("E-414", event["after"][1])
        self.assertEqual(self.current()["stage"], "delivered")
        self.assertFalse(Task.objects.filter(work_link=r["link"], completed_at=None).exists())
        self.assertEqual(self.check(first), before)
        self.assertEqual(
            Task.objects.values().get(work_link=left["link"], completed_at=None), prior_task
        )


class BrokerImpact(Impact, BrokerActions, TradeCase):
    def test_invalidated_clearance_points_to_the_source_and_affected_document(self):
        j = self.job(consol=self.service["id"], booking="Ready", direction="export")
        self.advance(j, "booked")
        self.advance(j, "loaded")
        c = self.appoint(j)
        self.collect(j, c)
        self.filing(c)
        doc = self.document(j)
        self.receipt(c, original=doc["id"])
        self.verify_notice(c)
        p = self.create("briefs", dict(shipment=j["id"]))
        self.archive(doc)
        rows = self.check(p)["rows"]
        broker = next(r for r in rows if r["to"] == c["link"])
        self.assertIn("Release verified", broker["before"][1])
        self.assertIn("Accepted for processing", broker["after"][1])
        self.assertTrue(
            any(r["to"] == f"/documents/{doc['id']}" and "已归档" in r["after"][0] for r in rows)
        )


class NoticeImpact(Impact, DispatchCase):
    def test_notice_acknowledgements_are_hidden_from_pricing(self):
        j = self.booked()
        n = self.draft(self.plan(j, topic="confirm"), reply=True)
        self.review(n)
        user = self.member(Role.PRICING)
        self.use(user, self.workspace)
        p = self.create("briefs", dict(shipment=j["id"]))
        self.assertNotIn("_watch", p["brief"])
        self.login()
        self.sent(n)
        self.confirm(n)
        desk = self.check(p)
        self.assertTrue(any(r["kind"] == "notice" and r["to"] == n["link"] for r in desk["rows"]))
        self.use(user, self.workspace)
        restricted = self.check(p)
        self.assertFalse(any(r["kind"] == "notice" for r in restricted["rows"]))
        self.assertNotIn(n["link"], str(restricted))
        self.assertFalse(any(v["purpose"] == "notify" for v in restricted["impacts"]))
        self.assertNotIn(n["link"], str(self.saved(p)))


class AirImpact(Impact, StationCase):
    def test_approved_house_and_new_flight_evidence_only_show_allocated_pieces(self):
        self.inbound(pair=True)
        j = self.jobs[0]
        p = self.create("briefs", dict(shipment=j["id"]))
        self.assertEqual(self.check(p)["status"], "current")
        self.review()
        latest = self.check(p)
        self.assertEqual(latest["status"], "expired")
        record = next(r for r in latest["rows"] if r["kind"] == "air")
        self.assertIn("12 / 12", record["after"][0])
        self.assertNotIn("PA-771", str(latest))
        self.assertNotIn("24 / 24", str(latest))
        self.assertEqual(self.check(self.follow(p, latest))["status"], "current")
