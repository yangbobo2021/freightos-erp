# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.billing.models import AccountEntry, FeeBasis
from ops.models import Audit, Charge, Shipment, Stage

from .test_billflow import BillFlowCase


class FeeCase(BillFlowCase):
    def setUp(self):
        super().setUp()
        self.mark(0, -4)
        self.job = self.jobs[0]["id"]
        self.path = f"fee-checks/{self.job}"
        self.details = f"shipments/{self.job}"

    def read(self):
        return self.call("get", self.path)

    def apply(self, direction="AR", kind="waived", status=201, **params):
        default = dict(
            direction=direction,
            kind=kind,
            evidence="Waiver in agreement #33",
            reason="Included under contract",
        )
        return self.call(
            "post", self.path, dict(default, **params), status, version=self.read()["version"]
        )

    def review(self, claim, action="approve", status=200, reviewer=None):
        self.use(reviewer or self.peer, self.workspace)
        result = self.call(
            "post",
            self.path + "/review/" + str(claim["id"]),
            dict(action=action, reason="Verified against file"),
            status,
            version=claim["version"],
        )
        self.use(self.owner, self.workspace)
        return result

    def policy(self, policy, status=200, version=1):
        return self.call(
            "post",
            "team",
            dict(action="fee_policy", policy=policy, reason="Closing controls"),
            status,
            version,
        )

    def close(self, status):
        return self.call(
            "post",
            self.details + "/advance",
            dict(stage="closed", evidence="Signed", occurred_on=self.date()),
            status,
            version=self.read()["version"],
        )

    def candidates(self, side="AR", **kw):
        return self.call("get", self.path + "/anchors", dict(direction=side, **kw))["results"]

    def attach(self, candidate, side="AR", status=201):
        return self.apply(
            side, "combined", status, anchor=candidate["id"], stamp=candidate["stamp"]
        )


class Proof(FeeCase):
    def test_missing_costs_receive_explanations_without_fake_revenue_or_modified_shipments(self):
        self.assertEqual(self.read()["missing"], ["AR", "AP"])
        info = self.details + "/closeout"
        self.assertTrue(self.call("get", info)["ready"])
        self.policy("both")
        self.policy("ar", 409)
        self.policy("other", 400, 2)
        self.assertEqual(self.read()["required"], ["AR", "AP"])
        self.close(400)
        self.apply(kind="internal", status=400)
        self.apply("AP", "waived", 400)
        self.apply(status=400, evidence="  ")
        self.apply(status=400, anchor=12)
        first = self.apply()
        self.apply(status=409)
        self.review(first, status=403, reviewer=self.owner)
        self.review(first, "withdraw", 403)
        self.assertEqual(self.read()["sides"]["AR"]["state"], "review")
        self.assertEqual(self.call("get", info)["issues"][0]["key"], "feecheck")
        self.close(400)
        ok = self.review(first)
        self.review(first, status=409)
        self.assertEqual(self.read()["missing"], ["AP"])
        self.assertEqual(self.read()["sides"]["AR"]["state"], "waived")
        self.close(400)
        internal = self.review(self.apply("AP", "internal"))
        self.assertTrue(self.call("get", info)["ready"])
        self.review(internal, "revoke", 403)
        self.review(internal, "revoke", reviewer=self.owner)
        self.close(400)
        self.policy("ar", version=2)
        self.close(200)
        self.assertEqual(self.read()["stage"], Stage.CLOSED)
        self.review(self.apply("AP", "direct"))
        self.assertEqual(self.read()["missing"], [])
        self.assertEqual(self.read()["history"]["count"], 3)
        self.assertEqual(ok["reviewer"], self.peer.username)
        self.assertEqual((Charge.objects.count(), AccountEntry.objects.count()), (0, 0))
        self.assertEqual(Audit.objects.filter(resource="feebasis").count(), 7)

    def test_pending_snapshot_disallows_changes_and_voided_fees_do_not_restore_an_old_basis(self):
        item = self.apply()
        Shipment.objects.filter(pk=self.job).update(reference="Order B")
        self.review(item, status=409)
        self.assertEqual(self.read()["sides"]["AR"]["state"], "stale")
        self.review(item, "return")
        item = self.review(self.apply())
        fee = self.charge()
        self.assertEqual(self.read()["sides"]["AR"]["state"], "estimated")
        self.assertEqual(self.read()["missing"], ["AP"])
        self.apply(status=409)
        self.call("post", f"charges/{fee['charge']}/void", dict(reason="Wrong party"), version=1)
        self.assertEqual(self.read()["sides"]["AR"]["state"], "stale")
        self.assertIn("AR", self.read()["missing"])
        self.review(item, "revoke", reviewer=self.owner)
        self.review(self.apply(), "withdraw", reviewer=self.owner)
        self.assertEqual(self.read()["history"]["count"], 3)

    def test_combined_requires_reviewed_live_charge_on_a_different_related_shipment(self):
        line = self.charge(1)
        self.assertFalse(self.candidates())
        bill = self.approve(line)
        self.assertFalse(self.candidates("AP"))
        self.assertFalse(self.candidates(q="absent"))
        (source,) = self.candidates(q=bill["number"])
        self.apply(kind="combined", anchor=source["id"], stamp="old", status=409)
        self.attach(source, "AP", 404)
        claim = self.attach(source)
        self.assertEqual(claim["source"]["job"], self.jobs[1]["number"])
        approved = self.review(claim)
        self.assertEqual(self.read()["sides"]["AR"]["state"], "combined")
        self.bank(line["charge"], "30")
        self.assertEqual(self.read()["missing"], ["AP"])
        bill = self.call("get", f"bills/{bill['id']}")
        self.adjust(bill, kind="reduce", items=[dict(charge=line["charge"], amount="15", tax="0")])
        self.assertEqual(self.read()["sides"]["AR"]["state"], "stale")
        self.review(approved, "revoke", reviewer=self.owner)
        self.attach(source, status=409)
        other = self.create("customers", dict(name="Other Incorporated"))
        Shipment.objects.filter(pk=self.job).update(customer_id=other["id"])
        self.assertFalse(self.candidates())
        self.attach(source, status=404)

    def test_held_source_stays_unavailable_and_cancelled_bill_cannot_be_adopted(self):
        bill = self.approve(self.charge(1))
        claim = self.attach(self.candidates()[0])
        from ops.billing.models import FreightBill

        FreightBill.objects.filter(pk=bill["id"]).update(state="held")
        self.assertFalse(self.candidates())
        self.review(claim, status=409)
        FreightBill.objects.filter(pk=bill["id"]).update(state="issued")
        self.adjust(bill, kind="replace")
        self.review(claim, status=409)
        self.assertFalse(self.candidates())

    def test_permissions_replays_and_cross_office_access(self):
        path = self.path
        version = self.read()["version"]
        key = str(uuid4())
        data = dict(direction="AR", kind="waived", reason="Sample", evidence="Agreement")

        def post(status):
            return self.call("post", path, data, status, version, HTTP_IDEMPOTENCY_KEY=key)

        self.assertEqual(post(201), post(201))
        data["reason"] = "Other"
        post(409)
        self.use(self.peer, self.workspace)
        self.policy("both", 403)
        self.use(self.member("auditor"), self.workspace)
        self.assertFalse(self.read()["active"][0]["mine"])
        post(403)
        self.use(self.member("sales"), self.workspace)
        self.call("get", path, status=403)
        self.call("get", path + "/anchors", dict(direction="AR"), 403)
        post(403)
        self.use(self.owner, self.remote)
        self.call("get", path, status=404)
        post(404)
        self.use(self.owner, self.workspace)
        self.call("get", "fee-checks/" + str(self.jobs[1]["id"]), status=400)
        self.assertEqual(FeeBasis.objects.count(), 1)

    def test_live_review_queue_replaces_missing_side_and_checks_another_colleague(self):
        def queue():
            return self.call("get", "decisions", dict(group="money"))["results"]

        self.assertEqual([x["kind"] for x in queue()], ["feecheck"])
        self.charge(direction="AP")
        row = next(x for x in queue() if x["kind"] == "feecheck")
        self.assertEqual(row["responsibility"]["resource"], "fees")
        self.assertEqual(row["responsibility"]["capacity"], "dispatch")
        ref = f"responsibilities/fees/{self.job}"
        self.assertEqual(self.call("get", ref)["item"]["id"], row["responsibility"]["id"])
        x = self.apply()
        self.assertTrue(self.call("get", ref)["ended"])
        self.assertFalse(any(s["kind"] in ["feecheck", "basis-review"] for s in queue()))
        from ops.models import Membership

        owner = Membership.objects.get(user=self.owner, workspace=self.workspace)
        entry = next(
            s for s in self.call("get", f"duties/{owner.pk}")["results"] if s["kind"] == "feecheck"
        )
        self.assertEqual(entry["reviewers"], 1)
        self.assertEqual(entry["to"], f"/{self.details}?tab=charges")
        self.use(self.peer, self.workspace)
        choices = [s for s in queue() if s["kind"] == "basis-review"]
        self.assertEqual(choices[0]["number"], x["number"])
        self.review(x)
        self.assertFalse(any(s["kind"] in ["feecheck", "basis-review"] for s in queue()))
        self.use(self.member("ops"), self.workspace)
        self.assertFalse(queue())

    def test_pass_through_and_void_do_not_count_or_remove_the_original_evidence(self):
        row = self.charge()
        Charge.objects.filter(pk=row["charge"]).update(pass_through=True)
        self.assertEqual(self.read()["missing"], ["AR", "AP"])
        self.apply()
        self.charge(direction="AP")
        self.approve(self.charge(0, direction="AP"), reference="SUP-36", evidence="Original INV-36")
        r = self.read()["sides"]["AP"]
        self.assertEqual((r["state"], r["count"], r["estimates"]), ("mixed", 2, 1))
        self.assertTrue(self.read()["sides"]["AR"]["pending"])


class BillingCoverage(FeeCase):
    def test_two_currencies_two_delivery_events_one_missing_shipment_and_evidence(self):
        from . import test_saved as reports
        from .test_profit import values

        self.mark(0, -9)
        self.mark(1, -3)
        self.charge(1)
        self.charge(1, currency="JPY", amount="1725")
        self.charge(1, direction="AP", currency="EUR")
        data = self.report("feecheck")
        m = values(data)
        self.assertEqual(
            (m["jobs"], m["gaps"], m["both_missing"], m["ready_pct"], m["estimates"]),
            ("2", "1", "1", "50.00", "1"),
        )
        self.assertEqual((m["wait_days"], m["over_week"]), ("9.00", "1"))
        self.assertEqual((m["blocked"], m["closed_gap"]), ("0", "0"))
        self.policy("both")
        self.assertEqual(values(self.report("feecheck"))["blocked"], "1")
        result = self.report(
            "feecheck", metric="missing_ar", include="positive", f_ap_basis="missing"
        )
        self.assertEqual(result["results"][0]["href"], "/" + self.details + "?tab=charges")
        book = reports.Workbooks.book(self, result, "en")
        self.addCleanup(book.close)
        self.assertIn("Both to check", [x.value for x in book["Groups"]["A"]])
        self.report("feecheck", 400, currency="USD")
        claim = self.apply()
        self.assertEqual(values(self.report("feecheck", group="ar_basis"))["review"], "1")
        self.review(claim)
        self.assertEqual(values(self.report("feecheck"))["explained"], "1")
        self.assertEqual(values(self.report("feecheck", q=claim["number"]))["missing_ar"], "0")
        self.policy("warn", version=2)
        self.close(200)
        self.assertEqual(values(self.report("feecheck"))["closed_gap"], "1")
        self.review(self.apply("AP", "internal"))
        self.assertIsNone(values(self.report("feecheck"))["wait_days"])
        self.assertEqual(values(self.report("feecheck"))["ready_pct"], "100.00")
        self.assertEqual(values(self.report("feecheck", by="created"))["explained"], "1")

    def test_bilingual_fee_questions_distinguish_missing_charges_from_unbilled_fees(self):
        self.mark(1, -5)
        self.charge(direction="AP", amount="50")
        self.charge(1, amount="260")
        for words, lang, metric, count in [
            ("最近7天有多少票已签收但还没录应收费用", "zh", "missing_ar", "1"),
            ("最近7天签收缺应付票数按客户", "zh", "missing_ap", "1"),
            ("最近7天签收后漏录费用按应收依据", "zh", "gaps", "2"),
            ("最近7天有成本缺应收票数", "zh", "expenses_only", "1"),
            ("最近7天双侧留痕率", "zh", "ready_pct", "0.00"),
            (
                "how many delivered shipments are missing AR charges in the last 7 days",
                "en",
                "missing_ar",
                "1",
            ),
            (
                "which delivered jobs lack payables by customer in the last 7 days",
                "en",
                "missing_ap",
                "1",
            ),
            ("jobs with billing gaps by AR basis in the last 7 days", "en", "gaps", "2"),
            ("最近7天有多少票已签收但还没开账", "zh", "unbilled_jobs", "1"),
        ]:
            with self.subTest(words=words):
                proof = self.ask(words, lang=lang)["proof"]
                self.assertIn("report", proof, str(proof)[:250])
                r = proof["report"]
                self.assertEqual((r["metric"], r["value"]), (metric, count))
                if metric == "missing_ar":
                    self.assertEqual(len(proof["records"]), 1)
                    self.assertIn("AR", proof["records"][0]["note"])
                    self.assertEqual(proof["records"][0]["to"], "/" + self.details + "?tab=charges")
        self.ask("签收缺应收金额", status=400)
        self.ask("How much are delivered jobs missing AR charges worth?", lang="en", status=400)
        for role in ("sales", "ops", "viewer"):
            self.use(self.member(role), self.workspace)
            self.ask("签收缺应收票数", status=403)
            self.report("feecheck", 400)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.report("feecheck")["current"]["count"], 2)
        self.use(self.owner, self.remote)
        self.assertEqual(self.report("feecheck")["current"]["count"], 0)
