# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import F

from ops.billing.models import AccountEntry, BillCredit, FreightBill
from ops.models import Charge
from ops.payables.models import SupplierCorrection

from .test_journal import assert_voucher
from .test_profit import EarningsCase, values


class Credits(EarningsCase):
    def billed(self, index=0, number="EXT01", gross="110", tax="10", **kw):
        return self.approve(
            dict(self.charge(index=index, direction="AP", amount=gross, **kw), tax=tax),
            evidence="Source",
            reference=number,
            issue_on=self.date(-10),
        )

    def source(self, amount="-22", tax="-2", ref="CN-1", original="EXT01"):
        text = "\n".join(
            [
                "供应商：" + self.party,
                "贷项通知单号：" + ref,
                "原发票号：" + original,
                "贷项日期：" + self.date(),
                "币种：USD",
                self.jobs[0]["number"] + " | Cartage | " + amount + " | " + tax,
                "冲减合计：" + amount,
                "税额合计：" + tax,
            ]
        )
        return self.create("payables", dict(text=text))

    def batch(self):
        a = self.billed()
        b = self.billed(1, "EXT02", "37.15", "1.40")
        csv = "\n".join(
            [
                "Supplier," + self.party,
                "Credit Note No.,VCN-55",
                "Issue Date," + self.date(),
                "Currency,USD",
                "Total,-59.15",
                "Original Invoice No,Shipment,Item,Amount,Tax",
                "EXT01," + self.jobs[0]["number"] + ",Cartage,-22,-2",
                "EXT02," + self.jobs[1]["number"] + ",Cartage,-37.15,-1.40",
            ]
        )
        reply = self.client.post(
            "/api/payables/",
            dict(file=SimpleUploadedFile("correction.csv", csv.encode())),
            format="multipart",
        )
        self.assertEqual(reply.status_code, 201, reply.data)
        return a, b, reply.json()

    def step(self, p, op, status=200, key=None, **kw):
        return self.call(
            "post",
            f"payables/{p['id']}/{op}",
            kw,
            status,
            p["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def packet(self, p):
        return self.call("get", "payables/" + str(p["id"]))

    def match(self, p, status=200, **kw):
        return self.step(p, "match", status, document=dict(p["extracted"], **kw))

    def send(self, p, preview=None, status=200, choices=None, key=None):
        proposal = preview or self.match(p)
        if choices is None:
            choices = [
                dict(charge=o["id"], version=o["version"])
                for r in proposal["rows"]
                for o in r["options"]
                if o["id"] == r["proposed"]
            ]
        return self.step(
            p,
            "submit",
            status,
            key=key,
            snapshot=proposal["snapshot"],
            choices=choices,
            document=proposal["document"],
            evidence="Confirmed against credit memo",
        )

    def vote(self, p, vote="approve", status=200, key=None):
        return self.step(
            p, "decide", status, key=key, decision=vote, reason="Checked all originals"
        )

    def test_negative_note_against_partial_payment_has_tax_and_independent_review(self):
        prior = self.billed(index=1, number="EXT00", gross="77", tax="7")
        other = self.call("get", f"bills/{prior['id']}")
        job = self.jobs[0]["id"]
        bill = self.billed()
        charge = bill["lines"][0]["charge"]
        self.bank(charge, "50")
        packet = self.source("(22.00)", "(2.00)")
        self.assertEqual(packet["kind"], "credit")
        self.assertEqual(packet["warnings"], ["credit_sign"])
        self.assertEqual(packet["extracted"]["lines"][0]["original"], "EXT01")
        choice = self.match(packet)
        winner = choice["rows"][0]
        self.assertEqual(winner["proposed"], charge)
        self.assertEqual(winner["options"][0]["available"], "60.00")
        self.assertIn("original", winner["options"][0]["factors"])
        self.assertEqual(choice["amended"], [])
        self.send(packet, choice)
        self.assertEqual(values(self.report(f_job=job))["cost"], "100.00")
        pending = self.packet(packet)
        self.assertTrue(pending["linked"])
        self.assertEqual(pending["corrections"][0]["parts"][0]["changes"][0]["after"], "88.00")
        self.vote(pending, status=403)
        self.step(pending, "archive", 400, reason="Wrong note")
        self.use(self.peer, self.workspace)
        self.vote(pending)
        self.assertEqual(values(self.report(f_job=job))["cost"], "80.00")
        costs = values(self.report("costs", f_job=job))
        self.assertEqual((costs["unpaid_AP"], costs["ap_tax"]), ("38.00", "8.00"))
        self.assertEqual(AccountEntry.objects.get(event="credit").tax_delta, -2)
        self.assertEqual(self.packet(packet)["corrections"][0]["state"], "approved")
        unchanged = self.call("get", f"bills/{prior['id']}")
        # The independent reviewer may see the holder, not the holder's workbench.
        self.assertTrue(other["responsibility"]["to"])
        self.assertEqual(unchanged["responsibility"]["to"], "")
        other["responsibility"]["to"] = ""
        self.assertEqual(unchanged, other)
        result = self.call("get", f"bills/{bill['id']}")
        self.assertEqual(result["credits"][0]["source"], packet["id"])
        (line,) = result["lines"]
        self.assertEqual(
            (
                line["charge"],
                line["amount"],
                line["current"],
                line["credit"],
                line["paid"],
                line["balance"],
            ),
            (charge, "110.00", "88.00", "22.00", "50.00", "38.00"),
        )
        self.assertEqual(Charge.objects.get(pk=charge).amount, Decimal("88.00"))
        ledger = self.call("get", "periods/current", dict(through=self.date()))
        self.assertEqual(
            [r["charge"] for r in ledger["results"] if r["event"] == "credit"], [charge]
        )
        assert_voucher(
            self,
            ledger,
            "credit",
            dict(cost="-20", cost_tax="-2", payable="22"),
            direction="AP",
            currency="USD",
            shipment=job,
            bill=bill["id"],
            charge=charge,
            reference="CN-1",
            correction=result["credits"][0]["number"],
        )

    def test_two_originals_commit_once_and_cannot_split_or_reuse_reference(self):
        a, b, p = self.batch()
        self.assertEqual(p["warnings"], ["credit_sign"])
        self.assertEqual([line["original"] for line in p["extracted"]["lines"]], ["EXT01", "EXT02"])
        plan = self.match(p)
        self.assertEqual(len(plan["originals"]), 2)
        key = str(uuid4())
        result = self.send(p, plan, key=key)
        self.assertEqual(result, self.send(p, plan, key=key))
        pending = self.packet(p)
        self.assertEqual(len(pending["corrections"][0]["parts"]), 2)
        self.assertEqual(BillCredit.objects.filter(state="pending").count(), 2)
        self.assertEqual(self.call("get", "payables", dict(state="review"))["count"], 0)
        self.use(self.peer, self.workspace)
        self.assertEqual(self.call("get", "payables", dict(state="review"))["count"], 1)
        (entry,) = self.call("get", "decisions", {"scope": "review", "group": "money"})["results"]
        self.assertEqual(entry["kind"], "supplier_credit")
        self.assertEqual(entry["path"], "/payables/" + str(p["id"]))
        self.assertTrue({a["number"], b["number"]} <= set(entry["refs"]))
        first = self.call("get", "bills/" + str(a["id"]))
        self.assertEqual(first["credits"][0]["source"], p["id"])
        self.act(first, "decide", 400, decision="approve", reason="Partial attempt")
        vote = str(uuid4())
        result = self.vote(pending, key=vote)
        self.assertEqual(result, self.vote(pending, key=vote))
        self.vote(pending, status=409)
        self.assertEqual(FreightBill.objects.get(pk=b["id"]).state, "void")
        self.assertEqual(FreightBill.objects.get(pk=a["id"]).state, "issued")
        self.assertEqual(AccountEntry.objects.filter(event="credit").count(), 2)
        self.assertEqual(sum(x.delta for x in AccountEntry.objects.all()), Decimal("88"))
        ledger = self.call("get", "periods/current", dict(through=self.date()))
        for i, (bill, gross, tax, net, remaining) in enumerate(
            [
                (a, "22.00", "-2.00", "-20.00", "88.00"),
                (b, "37.15", "-1.40", "-35.75", "0.00"),
            ]
        ):
            detail = self.call("get", f"bills/{bill['id']}")
            (credit,) = detail["credits"]
            self.assertEqual(credit["source"], p["id"])
            (line,) = detail["lines"]
            self.assertEqual(
                (line["charge"], line["credit"], line["current"], line["balance"]),
                (bill["lines"][0]["charge"], gross, remaining, remaining),
            )
            assert_voucher(
                self,
                ledger,
                "credit",
                dict(cost=net, cost_tax=tax, payable=gross),
                direction="AP",
                currency="USD",
                shipment=self.jobs[i]["id"],
                bill=bill["id"],
                charge=line["charge"],
                reference="VCN-55",
                correction=credit["number"],
            )
        repeat = self.source(ref="vcn-55")
        self.match(repeat, 409)
        self.assertEqual(values(self.report("payable_age"))["balance"], "88.00")

    def test_failure_on_second_original_rolls_back_first_and_rejection_allows_recheck(self):
        a, b, p = self.batch()
        self.send(p)
        pending = self.packet(p)
        self.use(self.peer, self.workspace)
        Charge.objects.filter(pk=b["lines"][0]["charge"]).update(version=F("version") + 1)
        before = list(AccountEntry.objects.order_by("pk").values())
        self.vote(pending, status=409)
        self.assertEqual(list(AccountEntry.objects.order_by("pk").values()), before)
        self.assertCountEqual(
            Charge.objects.values_list("pk", "state", "amount"),
            [
                (a["lines"][0]["charge"], "invoiced", Decimal("110")),
                (b["lines"][0]["charge"], "invoiced", Decimal("37.15")),
            ],
        )
        self.assertFalse(AccountEntry.objects.filter(event="credit").exists())
        self.assertEqual(FreightBill.objects.filter(state="adjusting").count(), 2)
        self.assertEqual(BillCredit.objects.filter(state="pending").count(), 2)
        rejected = self.vote(pending, "reject")
        self.assertFalse(rejected["linked"])
        self.assertEqual(FreightBill.objects.filter(state="issued").count(), 2)
        self.send(rejected)
        p = self.packet(p)
        self.vote(p, "withdraw")
        self.assertEqual(
            set(SupplierCorrection.objects.values_list("state", flat=True)),
            {"rejected", "withdrawn"},
        )
        self.assertEqual(self.call("get", "payables", dict(state="pending"))["count"], 1)

    def test_rechecked_amount_and_live_payment_order_guard(self):
        b = self.billed()
        p = self.source()
        q = self.match(p)
        c = b["lines"][0]["charge"]
        self.bank(c, "50")
        self.send(p, q, status=409)
        self.match(self.source("-65", "-2", ref="EXCESS"), 400)
        self.match(self.source("-25", "-15", ref="TAX"), 400)
        self.match(self.source("-20", "2", ref="MIXED"), 400)
        self.match(p, 400, tax_total="2.01")
        fresh = self.match(p)
        fee = Charge.objects.get(pk=c)
        order = self.payout(dict(charge=fee.pk, version=fee.version))
        self.create("funds", order)
        self.send(p, fresh, status=400)
        self.assertFalse(BillCredit.objects.exists())

    def test_credit_is_restricted_to_matching_original_and_never_used_as_invoice(self):
        self.billed()
        p = self.source()
        self.match(p, 400, currency="EUR")
        self.match(p, 400, vendor="Different")
        self.match(p, 400, issue_on=self.date(-20))
        self.match(self.source(original="Missing", ref="OTHER"), 400)
        self.use(self.owner, self.remote)
        self.match(p, 404)
        self.use(self.member("sales"), self.workspace)
        self.call("get", "payables/" + str(p["id"]), status=403)
        self.match(p, 403)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.packet(p)["reference"], "CN-1")
        self.match(p, 403)

    def test_multiple_credit_rows_for_one_charge_require_evidence_and_combine(self):
        b = self.billed()
        p = self.source()
        row = p["extracted"]["lines"][0]
        half = dict(row, amount="11", tax="1")
        q = self.match(p, lines=[half, half])
        self.assertEqual([x["proposed"] for x in q["rows"]], [None, None])
        c = b["lines"][0]
        assignments = [dict(charge=c["charge"], version=c["version"])] * 2
        self.send(p, q, 400, assignments)
        self.send(p, q, choices=[dict(x, reason="One trip") for x in assignments])
        self.assertEqual(len(BillCredit.objects.get().lines["items"]), 1)

    def test_explicit_credit_tag_for_a_scanned_original_and_english_text(self):
        self.billed()
        text = "\n".join(
            [
                "Credit Memo: EX-2",
                "Invoice No: EXT01",
                "Supplier: " + self.party,
                "Date: " + self.date(),
                "Currency: USD",
                "Total: 11",
                "AP88 | Cartage | 11 | 1",
            ]
        )
        p = self.create("payables", dict(text=text))
        self.assertEqual(p["kind"], "credit")
        self.assertEqual(p["extracted"]["original"], "EXT01")
        self.assertEqual(p["extracted"]["reference"], "EX-2")
        self.assertEqual(self.match(p)["rows"][0]["proposed"], None)
        raw = self.create("payables", dict(kind="credit", text="Image cover sheet " + str(uuid4())))
        self.assertEqual(raw["kind"], "credit")
        self.match(raw, status=400)

    def test_source_can_be_reclassified_before_submission_but_explicit_credit_stays_credit(self):
        source = self.create("payables", dict(text="Unlabelled voucher 001"))
        c = self.step(source, "classify", reason="Supplier correction")
        self.assertEqual(c["kind"], "credit")
        self.assertEqual(c["checksum"], source["checksum"])
        self.step(source, "classify", 409, reason="Stale")
        self.assertEqual(self.step(c, "classify", reason="Original proof")["kind"], "invoice")
        labelled = self.source()
        self.step(labelled, "classify", 400, reason="Not a credit")
        self.billed()
        self.send(labelled)
        self.use(self.peer, self.workspace)
        self.vote(self.packet(labelled), "reject")
        self.step(self.packet(labelled), "classify", 400, reason="Old histories")
