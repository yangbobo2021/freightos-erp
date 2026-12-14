# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch
from uuid import uuid4

from ops.air.models import AirChargeCheck
from ops.billing.models import FreightBill
from ops.models import Audit, Charge

from .test_airservice import AirTargetCase


class AirAmounts(AirTargetCase):
    def launch(self, n=1, direct=False, quoted=True):
        master = self.master()
        self.original_mawb = master["mbl"]
        self.jobs = []
        for i in range(n):
            fields = dict(
                consol=master["id"],
                hbl="" if direct else "HOUSE-" + str(i),
                packages=12,
                direct=direct,
                consignee="Recipient " + str(i),
            )
            job = (
                self.update(self.quoted(deadline=48 + 24 * i, sell="4.1" if i else "3.4"), **fields)
                if quoted
                else self.job(master, "" if direct else str(i), **fields)
            )
            self.jobs.append(job)
        self.file = self.add("air-files", self.open_data(master, n))
        self.allocations = [
            dict(h["remaining"], house=str(h["id"])) for h in self.extra(self.file)["houses"]
        ]
        self.path = "air-charges/" + str(self.file["id"])
        return self.desk()

    def desk(self, scope="master", status=200, **kw):
        return self.call("get", self.path, dict(scope=scope, **kw), status)

    def see(self, desk, code=200, **data):
        terms = dict(
            currency="USD",
            kg="200",
            method="weight",
            rate="2.200",
            payment="prepaid",
            charges=[r["id"] for r in desk["basis"]["charges"]],
        )
        body = dict(
            scope=desk["scope"]["key"], signature=desk["signature"], terms={**terms, **data}
        )
        response = self.call("post", self.path + "/preview", body, code, desk["version"])
        if code == 200:
            response["body"] = dict(body, ticket=response["ticket"], evidence="By carrier 12A")
        return response

    def save(self, desk, preview, status=201, key=None, **other):
        return self.call(
            "post",
            self.path,
            dict(preview["body"], **other),
            status,
            desk["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def test_master_cost_and_each_house_sell_follow_distinct_quotes_and_do_not_add_rated_kg(self):
        master = self.launch(2)
        self.assertEqual([v["side"] for v in master["options"]], ["AP", "AR", "AR"])
        self.assertEqual(len(master["basis"]["charges"]), 2)
        p = self.see(master, kg="390")
        cmp = p["result"]
        self.assertIsNone(cmp["quoted_kg"])
        self.assertEqual(
            (cmp["quoted"], cmp["freight"], cmp["quoted_difference"]),
            ("880.00", "858.00", "-22.00"),
        )
        self.assertEqual(cmp["recorded_difference"], "-22.00")
        self.assertIn("consolidated", cmp["notes"])
        self.assertNotIn("weight", cmp["flags"])
        self.save(master, p, 400)
        key = str(uuid4())
        record = self.save(master, p, key=key, explanation="Combined load")
        self.assertEqual(record, self.save(master, p, key=key, explanation="Combined load"))
        self.assertEqual(AirChargeCheck.objects.count(), 1)
        self.assertFalse(FreightBill.objects.exists())
        self.assertEqual(Charge.objects.filter(state="estimated").count(), 4)

        def sale(index):
            job = self.jobs[index]
            amount, rate = [("680.00", "3.40"), ("820.00", "4.10")][index]
            label = f"HOUSE-{index}"
            section = self.desk(master["options"][index + 1]["key"])
            self.assertEqual((section["scope"]["side"], section["scope"]["label"]), ("AR", label))
            (origin,) = section["basis"]["jobs"]
            self.assertEqual(
                (origin["id"], origin["number"], origin["label"]), (job["id"], job["number"], label)
            )
            self.assertEqual((origin["quote"]["id"], origin["quote"]["rate"]), (job["quote"], rate))
            (line,) = section["basis"]["charges"]
            charge = Charge.objects.get(shipment_id=job["id"], direction="AR")
            self.assertEqual(
                (line["id"], line["job"], line["amount"]), (charge.pk, job["id"], amount)
            )
            self.assertNotIn(f"HOUSE-{1 - index}", str(section["basis"]))
            self.assertNotIn(f"Recipient {1 - index}", str(section["basis"]))
            return section

        self.assertNotEqual(self.jobs[0]["quote"], self.jobs[1]["quote"])
        first, second = sale(0), sale(1)
        self.assertIsNone(first["record"])
        self.assertIsNone(second["record"])
        good = self.see(first, rate="3.4")
        self.assertEqual(good["result"]["recorded"], "680.00")
        self.assertFalse(good["explain"])
        saved = self.save(first, good)
        self.assertEqual(self.desk()["total"], 1)
        self.see(master, 409)
        master = self.desk()
        first, second = sale(0), sale(1)
        self.assertEqual(first["record"]["id"], saved["id"])
        self.assertEqual(first["record"]["paper"]["code"], "HOUSE-0")
        self.assertIsNone(second["record"])
        other = self.see(second, rate="4.1")
        self.assertEqual(
            (other["result"]["recorded"], other["result"]["quoted"]), ("820.00", "820.00")
        )
        self.assertFalse(other["explain"])
        fee = first["basis"]["charges"][0]["id"]
        self.see(master, 400, charges=[fee])
        self.see(second, 400, charges=[fee])
        self.see(first, 400, charges=[fee, fee])
        self.see(first, 400, currency="EUR")
        self.desk("direct", 404)
        self.desk(first["scope"]["key"], 404, record=record["id"])
        other_saved = self.save(second, other)
        self.assertNotEqual(other_saved["id"], saved["id"])
        self.assertEqual(sale(0)["record"]["id"], saved["id"])
        reread = sale(1)["record"]
        self.assertEqual((reread["id"], reread["paper"]["code"]), (other_saved["id"], "HOUSE-1"))

    def test_direct_uses_no_house_copy_and_separates_collect_tax_valuation_and_other_charges(self):
        m = self.launch(direct=True)
        self.assertEqual(len(m["options"]), 2)
        d = self.desk("direct")
        self.assertEqual(self.original_mawb, "911-00000011")
        for scope, side in [(m, "AP"), (d, "AR")]:
            self.assertEqual(
                (scope["scope"]["label"], scope["scope"]["side"]), (self.original_mawb, side)
            )
            self.assertEqual(scope["mawb"], self.original_mawb)
            (line,) = scope["basis"]["charges"]
            self.assertEqual(
                line["id"], Charge.objects.get(shipment_id=self.jobs[0]["id"], direction=side).pk
            )
        self.assertEqual(self.see(m)["result"]["flags"], [])
        extras = [
            dict(item="Terminal", payee="carrier", amount="50.55"),
            dict(item="Origin", payee="agent", amount="20"),
        ]
        p = self.see(
            d,
            rate="3.40",
            minimum="702",
            payment="collect",
            valuation="7.50",
            tax="1.25",
            tax_payment="collect",
            others_payment="prepaid",
            others=extras,
        )
        self.assertTrue(p["result"]["floor"])
        self.assertEqual(p["result"]["split"]["collect"]["total"], "710.75")
        self.assertEqual(p["result"]["split"]["prepaid"]["total"], "70.55")
        self.assertEqual(p["result"]["total"], "781.30")
        self.assertEqual(p["result"]["quoted_difference"], "22.00")
        self.assertEqual(p["result"]["recorded_difference"], "101.30")
        self.save(d, p, explanation="Internal explain 69003")
        item = self.desk("direct")["record"]
        self.assertEqual(item["status"], "current")
        self.assertEqual(item["paper"], p["paper"])
        self.assertEqual(item["paper"]["code"], self.original_mawb)
        self.assertIn("Master air waybill", str(item["paper"]))
        self.assertIn("781.30", str(item["paper"]))
        for hidden in (
            "440.00",
            "680.00",
            "101.30",
            "Internal explain",
            "By carrier",
            "House air waybill",
        ):
            self.assertNotIn(hidden, str(item["paper"]))
        self.assertNotIn("781.30", str(self.view(self.file)))
        self.assertIsNone(self.desk()["record"])

    def test_precision_validation_minimum_flat_and_missing_agreement(self):
        m = self.launch(quoted=False)
        self.see(m, 400, tax="0.756", tax_payment="prepaid")
        self.see(m, 400, tax="0.01")
        self.see(m, 400, others=[dict(payee="carrier", item="x", amount=9)])
        self.see(m, 400, currency="JPY", minimum="30.51")
        self.see(
            m,
            400,
            currency="KWD",
            others_payment="collect",
            others=[dict(payee="carrier", item="x", amount="2.0019")],
        )
        self.see(m, 400, kg="0")
        self.see(m, 400, method="flat", flat=20)
        self.see(m, 400, method="weight", flat=20)
        self.see(m, 400, rate="0.001", kg="0.001")
        yen = self.see(m, currency="JPY", kg="120.5", rate="1")
        self.assertEqual(yen["result"]["freight"], "121")
        kd = self.see(
            m,
            currency="KWD",
            kg="12",
            rate="0",
            method="flat",
            flat="20.005",
            tax=".004",
            tax_payment="collect",
        )
        self.assertEqual(kd["result"]["total"], "20.009")
        self.assertEqual(set(kd["result"]["flags"]), {"missing", "light"})
        self.assertIsNone(kd["result"]["recorded"])
        self.assertIsNone(kd["result"]["quoted"])
        self.save(m, kd, 400)
        self.save(m, kd, explanation="Check agent slip")
        self.assertFalse(Charge.objects.exists())

    def test_booking_review_and_replacement_keep_the_previous_printable_evidence(self):
        first = self.launch()
        saved = self.save(first, self.see(first))
        self.assertEqual(self.desk()["record"]["status"], "current")
        flight = self.flight()
        order = self.book([flight])
        self.act(order, "accept", dict(evidence="BOOK A"))
        current = self.desk()
        copy = current["record"]
        self.assertEqual(copy["changes"], ["transport"])
        self.assertEqual(copy["status"], "changed")
        self.assertNotIn("PN001", str(copy["paper"]))
        self.assertIn("PN001", str(current["basis"]["transport"]))
        preview = self.see(current)
        self.save(current, preview, 400)
        event = dict(operation="reschedule", arrive=self.t(30), evidence="Weather")
        candidate = self.act(flight, "impact", event)["preview"]["options"][0]
        self.act(flight, "apply", candidate["values"])
        self.save(current, preview, 409, explanation="New confirmation")
        current = self.desk()
        review = self.see(current)
        self.assertIn("schedule", review["result"]["flags"])
        self.act(order, "check", dict(evidence="Accepted new schedule"))
        last = self.desk()
        updated = self.save(last, self.see(last), explanation="New confirmation")
        self.assertEqual(updated["edition"], 2)
        self.assertIn("PN001", str(self.desk()["record"]["paper"]))
        prior = self.desk(record=saved["id"])["record"]
        self.assertEqual(prior["status"], "replaced")
        self.assertEqual(prior["paper"], copy["paper"])
        self.assertEqual(prior["digest"], copy["digest"])
        self.assertEqual(Audit.objects.filter(action="check_air_charges").count(), 2)

    def test_bill_draft_and_booking_share_evidence_without_changing_the_payable(self):
        first = self.launch()
        old = self.see(first)
        c = first["basis"]["charges"][0]
        self.save(first, old)
        pending = self.desk()
        approved_amount = self.see(pending, rate="2.30")
        bill = self.create(
            "bills",
            dict(
                reference="V-TEST",
                issue_on=self.day(0),
                due_on=self.day(24 * 30),
                evidence="A-193 invoice",
                submit=True,
                lines=[dict(charge=c["id"], version=1, amount="460", reason="New charge", tax="9")],
            ),
        )
        self.save(pending, approved_amount, 409, explanation="New rate")
        after = self.desk()
        self.assertEqual(after["record"]["changes"], ["charges"])
        self.assertEqual(after["basis"]["charges"][0]["bill"]["reference"], "V-TEST")
        posted = self.see(after, rate="2.30")
        data = posted["result"]
        self.assertEqual(
            (data["recorded"], data["draft"], data["draft_difference"]),
            ("440.00", "460.00", "0.00"),
        )
        self.assertEqual(data["recorded_difference"], "20.00")
        self.assertEqual(self.see(after)["result"]["draft_difference"], "-20.00")
        self.use(self.member("accountant"), self.workspace)
        self.call("post", f"bills/{bill['id']}/approve", {}, 200, bill["version"])
        self.use(self.owner, self.workspace)
        self.save(after, posted, 409, explanation="Receipt 16")
        current = self.desk()
        actual = self.see(current, rate="2.30")
        self.assertEqual(actual["result"]["recorded_difference"], "0.00")
        self.assertIsNone(actual["result"]["draft"])
        self.assertEqual(actual["result"]["quoted_difference"], "20.00")
        self.save(current, actual, explanation="Reconciled changed rate")
        self.assertEqual(self.call("get", f"bills/{bill['id']}")["balance"], "460.00")
        payment = f"charges/{c['id']}"
        self.call(
            "post",
            payment + "/pay",
            dict(reference="Transfer 55", amount="460.00", paid_on=self.day(0)),
            version=self.call("get", payment)["version"],
        )
        self.assertEqual(self.call("get", f"bills/{bill['id']}")["balance"], "0.00")
        self.assertEqual(self.desk()["record"]["status"], "current")

    def test_confirmation_requires_review_from_the_same_member_and_scope(self):
        first = self.launch()
        quote = self.see(first)
        self.save(
            first,
            quote,
            409,
            terms=dict(quote["body"]["terms"], kg="125"),
            explanation="New quantity",
        )
        with patch("django.core.signing.time.time", return_value=10_000_000_000):
            self.save(first, quote, 409)
        self.use(self.member("finance"), self.workspace)
        self.save(first, quote, 409)
        saved = self.save(first, self.see(first))
        self.use(self.member("ops"), self.workspace)
        self.desk(status=403)
        self.see(first, 403)
        self.save(first, quote, 403)
        self.use(self.member("auditor"), self.workspace)
        self.assertFalse(self.desk()["editable"])
        self.see(first, 403)
        self.save(first, quote, 403)
        self.use(self.owner, self.remote)
        self.desk(status=404)
        self.desk(status=404, record=saved["id"])
        self.save(first, quote, 404)

    def test_withdraw_only_the_latest_and_retain_facts_after_file_cancellation(self):
        first = self.launch()
        old = self.save(first, self.see(first))
        next_state = self.desk()
        more = self.save(
            next_state, self.see(next_state), explanation="Confirmed by another office"
        )

        def withdraw(entry, status=200, reason="Reissued by agent"):
            return self.call(
                "post",
                self.path + "/" + str(entry["id"]) + "/withdraw",
                dict(scope="master", reason=reason),
                status,
                entry["version"],
            )

        withdraw(old, 409)
        self.use(self.member("sales"), self.workspace)
        withdraw(more, 403)
        self.use(self.member("manager"), self.workspace)
        withdraw(more, 400, "")
        withdraw(more)
        withdraw(more, 409)
        copy = self.desk()["record"]
        self.assertEqual(copy["withdrawal"], "Reissued by agent")
        self.assertEqual(copy["status"], "withdrawn")
        self.assertEqual(copy["withdrawn_by"], "member_manager")
        self.assertEqual(self.desk(record=old["id"])["record"]["status"], "replaced")
        current = self.desk()
        self.save(current, self.see(current), explanation="From updated MAWB")
        self.act(self.file, "cancel", dict(evidence="Client cancelled"))
        ended = self.desk()
        self.assertIsNone(ended["basis"])
        self.assertEqual(ended["record"]["status"], "cancelled")
        self.assertEqual(ended["total"], 3)
        self.assertFalse(ended["editable"])
