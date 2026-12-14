# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Audit, Enquiry, EnquiryReuse, Quote

from .base import BusinessCase


class RecallTests(BusinessCase):
    sender = "dispatch@example.org"

    def setUp(self):
        super().setUp()
        self.customer = self.create("customers", {"name": "Plant One", "email": self.sender})
        self.template = {
            "origin": "CNSHA",
            "destination": "NLRTM",
            "goods": "LED lamps",
            "equipment": "40HQ",
            "incoterm": "FOB",
            "shipper": "Plant One",
            "quantity": "3",
            "volume": "77",
            "packages": "413",
            "ready_on": "2027-01-05",
            "hbl": "HBL123",
        }
        self.reviewed = self.seed(2)

    def incoming(self, number, **values):
        spec = {
            "subject": f"青枫灯具周度出口委托 第{number}批",
            "body": f"本周请按常规安排订舱，使用原来指定的收货方资料，发货批次 {number}，请确认最新船期。",
            "sender": self.sender,
            **values,
        }
        return self.create("inbox", spec)

    def inspect(self, row):
        return self.call("get", f"inbox/{row['id']}")

    def review(self, row, payload, expected=200):
        return self.call("post", f"inbox/{row['id']}/review", payload, expected, row["version"])

    def seed(self, n):
        original = self.incoming(n)
        return self.review(original, {"customer": self.customer["id"], "fields": self.template})

    def test_learn_only_from_independent_matches_and_audit_edits(self):
        next_mail = self.incoming(4)
        self.assertIsNone(self.inspect(next_mail)["recall"])
        other = self.seed(3)
        result = self.inspect(next_mail)
        memory = result["recall"]
        keys = memory["suggestions"]
        self.assertEqual(
            set(keys), {"origin", "destination", "equipment", "incoterm", "goods", "shipper"}
        )
        self.assertEqual(
            {item["number"] for item in keys["goods"]["examples"]},
            {other["number"], self.reviewed["number"]},
        )
        self.assertEqual(result["fields"], next_mail["fields"])
        self.assertIsNone(result["reviewed_at"])
        payload = {
            "fields": {"goods": "Desk lamp", "shipper": "Plant One"},
            "customer": self.customer["id"],
            "recall": {"signature": memory["signature"], "keys": ["shipper", "goods"]},
        }
        self.review(next_mail, payload)
        event = Audit.objects.get(action="review", resource="enquiry", target=next_mail["id"])
        self.assertEqual(event.changes["recall"]["accepted"], ["shipper"])
        self.assertEqual(event.changes["recall"]["adjusted"], ["goods"])
        more = self.inspect(self.incoming(5))["recall"]["suggestions"]
        self.assertNotIn("goods", more)
        self.assertEqual(len(more["shipper"]["examples"]), 2)
        self.assertIsNone(self.inspect(next_mail)["recall"])

    def test_source_scope_or_explicit_values_block_guesses(self):
        self.seed(3)
        self.assertIsNone(self.inspect(self.incoming(4, sender="other@example.org"))["recall"])
        self.assertIsNone(
            self.inspect(
                self.incoming(
                    5,
                    subject="付款账期",
                    body="Please check outstanding invoices before remittance.",
                )
            )["recall"]
        )
        self.assertIsNone(
            self.inspect(
                self.incoming(
                    6,
                    body="请按常规安排订舱，使用原来指定的收货方资料，发货批次6，请确认最新船期。\nPOD: Hamburg",
                )
            )["recall"]
        )
        explicit = self.incoming(
            7, body="本周请按常规安排订舱，使用原来指定的收货方资料，请确认最新船期。\nGoods: Chair"
        )
        self.assertNotIn("goods", self.inspect(explicit)["recall"]["suggestions"])
        self.create("customers", {"name": "Plant Two", "email": self.sender})
        self.assertIsNone(self.inspect(explicit)["recall"])
        self.use(self.owner, self.remote)
        self.create("customers", {"name": "Plant One", "email": self.sender})
        self.assertIsNone(self.inspect(self.incoming(9))["recall"])

    def test_recheck_evidence_before_accepting_a_suggestion(self):
        history = self.seed(3)
        latest = self.incoming(4)
        signature = self.inspect(latest)["recall"]["signature"]
        payload = {
            "customer": self.customer["id"],
            "fields": {"goods": "LED lamps"},
            "recall": {"signature": signature, "keys": ["goods"]},
        }
        self.review(latest, dict(payload, customer=None), 400)
        self.call(
            "post",
            f"inbox/{history['id']}/archive",
            {"reason": "Withdrawn"},
            version=history["version"],
        )
        self.review(latest, payload, 409)
        self.assertIsNone(Enquiry.objects.get(pk=latest["id"]).reviewed_by_id)

    def configure(self, source, disabled, revision=0, status=200, reason="One-time arrangements"):
        return self.call(
            "post",
            f"inbox/{source['id']}/history-fields",
            dict(revision=revision, disabled=disabled, reason=reason),
            status,
            source["version"],
        )

    def example(self, n, **fields):
        return self.review(
            self.incoming(n),
            {"customer": self.customer["id"], "fields": {**self.template, **fields}},
        )

    def learn(self, n=4):
        self.template.update(
            mode="ocean", direction="export", category="general", consignee="Harbor One"
        )
        self.reviewed = self.review(
            self.reviewed, {"customer": self.customer["id"], "fields": self.template}
        )
        self.seed(3)
        self.create(
            "rates",
            dict(
                origin="CNSHA",
                destination="NLRTM",
                equipment="40HQ",
                carrier="Ocean Wave",
                currency="USD",
                buy=600,
                sell=850,
                transit_days=27,
                valid_from=str(timezone.localdate()),
                valid_until=str(timezone.localdate() + timedelta(days=60)),
            ),
        )
        return self.incoming(n)

    def test_older_conflict_beyond_five_visible_examples_prevents_false_consensus(self):
        for i in range(3, 10):
            self.example(i, goods="Pendant lamps")
        enquiry = self.incoming(10)
        latest = self.inspect(enquiry)
        scope = latest["history_scope"]
        self.assertEqual((scope["sampled"], scope["comparable"]), (8, 8))
        self.assertIn("goods", scope["conflicts"])
        memory = latest["recall"]
        self.assertNotIn("goods", memory["suggestions"])
        history = memory["suggestions"]["shipper"]
        self.assertEqual(history["support"], 8)
        self.assertEqual(len(history["examples"]), 5)
        self.assertNotIn(self.reviewed["id"], [x["id"] for x in history["examples"]])
        self.configure(self.reviewed, ["goods"])
        new = self.inspect(enquiry)
        self.assertEqual(new["history_scope"]["disabled"], {"goods": 1})
        self.assertEqual(new["recall"]["suggestions"]["goods"]["value"], "Pendant lamps")
        self.assertEqual(new["recall"]["suggestions"]["goods"]["support"], 7)
        self.review(
            enquiry,
            dict(
                customer=self.customer["id"],
                fields={"shipper": "Plant One"},
                recall=dict(signature=memory["signature"], keys=["shipper"]),
            ),
            409,
        )
        self.assertFalse(self.inspect(enquiry)["reviewed_at"])

    def test_future_reuse_has_independent_permissions_versions_and_audit(self):
        self.seed(3)
        next_mail = self.incoming(4)
        first = self.inspect(next_mail)["recall"]
        user = self.member("ops")
        self.use(user, self.workspace)
        read = self.inspect(self.reviewed)
        self.assertFalse(read["history_setting"]["editable"])
        self.configure(self.reviewed, ["goods"], status=403)
        owned = self.example(6)
        self.configure(owned, ["goods"])
        self.use(self.owner, self.workspace)
        for invalid in ([], ["quantity"], ["weight"], ["goods", "goods"], [{}], True):
            self.configure(self.reviewed, invalid, status=400)
        self.configure(self.reviewed, ["origin"], reason="", status=400)
        rule = self.configure(self.reviewed, ["goods"])
        self.assertEqual(rule["revision"], 1)
        original = self.inspect(self.reviewed)
        self.assertEqual(original["version"], self.reviewed["version"])
        self.assertEqual(original["fields"], self.reviewed["fields"])
        next_offer = self.inspect(next_mail)
        self.assertNotIn("goods", next_offer["recall"]["suggestions"])
        self.assertIn("goods", next_offer["history_scope"]["insufficient"])
        self.assertEqual(next_offer["history_scope"]["disabled"]["goods"], 2)
        self.use(user, self.workspace)
        self.assertFalse(self.inspect(self.reviewed)["history_setting"]["reason"])
        self.use(self.member("manager"), self.workspace)
        self.configure(self.reviewed, [], status=409)
        restored = self.configure(self.reviewed, [], revision=1, reason="Confirmed with client")
        self.assertEqual(restored["revision"], 2)
        self.assertEqual(
            len(self.inspect(next_mail)["recall"]["suggestions"]["goods"]["examples"]), 2
        )
        self.assertNotEqual(first["signature"], self.inspect(next_mail)["recall"]["signature"])
        history = Audit.objects.filter(
            action="history_fields", target=self.reviewed["id"]
        ).order_by("pk")
        self.assertEqual([a.changes["after"] for a in history], [["goods"], []])
        self.assertEqual(history.last().changes["reason"], "Confirmed with client")
        self.use(self.member("viewer"), self.workspace)
        self.assertIsNone(self.inspect(next_mail)["recall"])
        self.assertIsNone(self.inspect(self.reviewed)["history_setting"])
        self.configure(self.reviewed, ["goods"], status=403)
        self.use(self.owner, self.remote)
        self.configure(self.reviewed, ["goods"], status=404)
        self.assertFalse(EnquiryReuse.objects.filter(workspace=self.remote).exists())

    def test_copied_value_with_spacing_or_case_edits_never_reinforces_itself(self):
        seed = self.seed(3)
        item = self.incoming(4)
        memory = self.inspect(item)["recall"]
        approved = self.review(
            item,
            dict(
                customer=self.customer["id"],
                fields=dict(goods="LED  LAMPS", shipper="Plant One"),
                recall=dict(keys=["goods"], signature=memory["signature"]),
            ),
        )
        self.assertEqual(approved["history_setting"]["copied"], ["goods"])
        newer = self.review(approved, dict(fields=dict(goods="led lamps", shipper="Plant One")))
        self.assertEqual(newer["history_setting"]["copied"], ["goods"])
        self.configure(seed, ["goods"])
        latest = self.inspect(self.incoming(5))
        self.assertNotIn("goods", latest["recall"]["suggestions"])
        self.assertEqual(latest["recall"]["suggestions"]["shipper"]["support"], 3)
        self.assertEqual(latest["history_scope"]["copied"]["goods"], 1)

    def test_route_edit_invalidates_unrelated_inherited_party(self):
        source = self.learn()
        latest = self.inspect(source)
        request = dict(
            customer=self.customer["id"],
            fields={"consignee": "Harbor One", "destination": "USLAX"},
            recall={"signature": latest["recall"]["signature"], "keys": ["consignee"]},
        )
        self.review(source, request, 409)
        self.assertFalse(self.inspect(source)["reviewed_at"])
        self.review(
            source, {**request, "fields": dict(destination="USLAX", consignee="Actual customer")}
        )
        event = Audit.objects.get(action="review", target=source["id"], resource="enquiry")
        self.assertEqual(event.changes["recall"]["adjusted"], ["consignee"])
        self.assertEqual(event.changes["recall"]["accepted"], [])

    def test_plan_rechecks_disabled_clue_and_preserves_independent_user_facts(self):
        item = self.learn()
        payload = dict(source=item["id"], customer=self.customer["id"], fields={"quantity": "2"})
        plan = self.create("briefs", payload)
        brief = plan["brief"]
        self.assertEqual(brief["missing"], [])
        self.assertEqual(brief["sources"]["consignee"], "memory")
        self.assertEqual(brief["history_scope"]["comparable"], 2)
        self.assertEqual(brief["offers"][0]["carrier"], "Ocean Wave")
        self.configure(self.reviewed, ["goods", "consignee"])
        self.call(
            "post",
            f"briefs/{plan['id']}/execute",
            dict(choice=brief["actions"][0]["key"]),
            409,
            plan["version"],
        )
        self.assertFalse(Quote.objects.exists())
        retry = self.create("briefs", payload)
        self.assertIn("goods", retry["brief"]["missing"])
        self.assertNotIn("consignee", retry["brief"]["facts"])
        off = self.create("briefs", {**payload, "use_history": False})
        self.assertIsNone(off["brief"]["memory"])
        self.assertNotIn("history_scope", off["brief"])
        fixed = self.create(
            "briefs",
            {**payload, "fields": dict(quantity="2", goods="New lamps", shipper="Plant Ten")},
        )
        self.assertEqual(fixed["brief"]["sources"]["shipper"], "user")
        self.assertEqual(fixed["brief"]["facts"]["goods"], "New lamps")
        done = self.call(
            "post",
            f"briefs/{fixed['id']}/execute",
            dict(choice=fixed["brief"]["actions"][0]["key"]),
            version=fixed["version"],
        )
        self.assertEqual(Quote.objects.get(pk=done["quote"]).goods, "New lamps")
        event = Audit.objects.get(action="review", target=item["id"], resource="enquiry")
        self.assertEqual(event.changes["recall"]["adjusted"], ["shipper"])
        self.assertIn("origin", event.changes["recall"]["accepted"])
        self.assertNotIn("goods", event.changes["recall"]["accepted"])

    def test_plan_uses_compatible_sources_even_when_recent_five_have_other_lanes(self):
        item = self.learn(12)
        for n in range(5, 11):
            self.example(n, destination="USLAX", consignee="Station Pacific")
        payload = dict(
            source=item["id"],
            customer=self.customer["id"],
            fields=dict(quantity="1", destination="NLRTM"),
        )
        sales = self.create("briefs", payload)
        self.assertEqual(sales["brief"]["facts"]["consignee"], "Harbor One")
        self.assertEqual(sales["brief"]["history_scope"]["comparable"], 2)
        revised = self.call(
            "post",
            f"briefs/{sales['id']}/replan",
            {**payload, "fields": {"quantity": "1", "destination": "USLAX"}},
            201,
            sales["version"],
        )
        self.assertEqual(revised["brief"]["facts"]["consignee"], "Station Pacific")
        self.assertEqual(revised["brief"]["history_scope"]["comparable"], 6)
        self.assertEqual(revised["brief"]["memory"]["suggestions"]["consignee"]["support"], 6)

    def test_review_shows_evidence_change_even_when_the_stable_fact_is_unchanged(self):
        next_mail = self.learn(8)
        third = self.seed(5)
        plan = self.create(
            "briefs",
            dict(source=next_mail["id"], customer=self.customer["id"], fields=dict(quantity="1")),
        )
        url = f"briefs/{plan['id']}"
        self.assertEqual(self.call("get", url + "/changes")["status"], "current")
        self.configure(third, ["consignee"])
        result = self.call("get", url + "/changes")
        self.assertEqual(result["status"], "expired")
        fields = [x for x in result["rows"] if x["kind"] == "history_field"]
        self.assertEqual([x["ref"] for x in fields], ["consignee"])
        self.assertIn("3 份一致", fields[0]["before"][0])
        self.assertIn("2 matches", fields[0]["after"][1])
        self.assertFalse(any(x["kind"] == "field" for x in result["rows"]))
        new = self.call(
            "post",
            url + "/follow",
            dict(token=result["token"], reason="Review references"),
            201,
            plan["version"],
        )
        self.assertEqual(new["brief"]["facts"]["consignee"], "Harbor One")
        self.assertEqual(new["brief"]["memory"]["suggestions"]["consignee"]["support"], 2)
        self.assertFalse(Quote.objects.exists())

    def test_impact_preserves_goods_separators_in_both_languages(self):
        self.template["goods"] = "Lamps | 装饰照明"
        latest = self.learn()
        plan = self.create(
            "briefs",
            dict(source=latest["id"], customer=self.customer["id"], fields=dict(quantity="1")),
        )
        self.configure(self.reviewed, ["goods"])
        changes = self.call("get", f"briefs/{plan['id']}/changes")
        fact = next(
            row for row in changes["rows"] if row["kind"] == "field" and row["ref"] == "goods"
        )
        self.assertEqual(fact["before"], [self.template["goods"]] * 2)
        self.assertIsNone(fact["after"])
