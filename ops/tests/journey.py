# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use one real local office, mail and job throughout each release scenario."""

from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.test import override_settings
from django.utils import timezone

from ops.models import Audit, Charge, Document, Payment, Quote, Shipment
from ops.ownership.inspection import inspect_office
from ops.ownership.models import DutySpan

from .boundary import watch_operations
from .test_actions import Act
from .test_provenance import item, response
from .test_triage import Intake, email, mark


class Forwarder(Act, Intake):
    def setUp(self):
        self.tables, self.operators = watch_operations(self)
        self.start = (timezone.now() - timedelta(days=20)).replace(
            hour=8, minute=0, second=0, microsecond=0
        )
        self.clock = self.enterContext(patch("django.utils.timezone.now", return_value=self.start))
        self.enterContext(override_settings(OPENAI_API_KEY="offline-contract-fixture"))
        self.provider = self.enterContext(
            patch("ops.assistant.httpx.post", side_effect=AssertionError("Unplanned external call"))
        )
        super().setUp()
        self.people = {
            role: self.member(role)
            for role in (
                "pricing",
                "ops",
                "warehouse",
                "dispatch",
                "customs",
                "manager",
                "finance",
                "accountant",
                "auditor",
            )
        }
        self.assertEqual((self.workspace.extensions, self.workspace.retained_extensions), ([], []))
        self.call("post", "team", {"action": "ai", "active": True})

    def as_role(self, role, days=None):
        if days is not None:
            self.now = self.start + timedelta(days=days)
            self.clock.return_value = self.now
        self.use(self.people[role], self.workspace)

    def day_on(self, n=0):
        return str(timezone.localdate(self.start + timedelta(days=n)))

    def job_record(self):
        return self.call("get", self.url)

    def check_responsibilities(self, *, closed=False):
        report = inspect_office(self.workspace)
        self.assertTrue(report["ok"], report["examples"])
        self.assertEqual(report["counts"]["active"], report["counts"]["open"])
        spans = DutySpan.objects.filter(workspace=self.workspace)
        enquiry = spans.filter(resource="enquiry", target=self.mail["id"])
        self.assertTrue(enquiry.exists())
        self.assertFalse(enquiry.filter(until=None).exists())
        shipment = spans.filter(resource="shipment", target=self.pk).order_by("pk")
        self.assertTrue(shipment.exists())
        self.assertEqual(shipment.filter(until=None).count(), int(not closed))
        if closed:
            self.assertEqual(shipment.last().end_reason, "completed")
            for bill in self.bills.values():
                trace = spans.filter(resource="freightbill", target=bill["id"])
                self.assertTrue(trace.filter(capacity="review").exists())
                self.assertFalse(trace.filter(until=None).exists())

    def register(self, customer, mode, direction):
        if direction == "import":
            self.workspace.refresh_from_db()
            self.call(
                "post",
                "offices",
                dict(
                    action="update",
                    name="Frachtkontor",
                    code="FRA",
                    country="DE",
                    time_zone="Europe/Berlin",
                    base_currency="EUR",
                ),
                version=self.workspace.version,
            )
            self.workspace.refresh_from_db()
            self.assertEqual(self.workspace.country, "DE")
        self.as_role("pricing", 0)
        air = mode == "air"
        self.route = dict(
            mode=mode,
            direction=direction,
            origin="CNPVG" if air else "CNSHA",
            destination="DEFRA" if air else "DEHAM",
        )
        self.unit_code = "USD" if direction == "export" else "EUR"
        self.owner_id = customer["id"]
        title, ports, unit, carrier = (
            ("Air", "PVG-FRA", "LOOSE", "Pine Air")
            if air
            else ("Ocean", "CNSHA to DEHAM", "LCL", "Test Line")
        )
        self.goods = "Books" if air else "Lamps"
        self.pieces = 12 if air else 5
        self.kg = "120" if air else "250"
        self.cbm = "1.2" if air else "5"
        self.arrival = 3 if air else 16
        prices = []
        for provider, buy in [
            (carrier, "2" if air else "100"),
            ("Pacific Cargo", "2.5" if air else "110"),
        ]:
            prices.append(
                self.create(
                    "rates",
                    dict(
                        **self.route,
                        equipment=unit,
                        carrier=provider,
                        basis="chargeable" if air else "wm",
                        increment="0.5" if air else "0.1",
                        category="general",
                        currency=self.unit_code,
                        buy=buy,
                        sell="3" if air else "160",
                        valid_from=self.day_on(),
                        valid_until=self.day_on(32),
                        transit_days=self.arrival - 1,
                    ),
                )
            )
        self.listing = f"Packages: {self.pieces}\nGross weight: {self.kg} kg\nVolume: {self.cbm} CBM\n".encode()
        self.original = email(
            f"RFQ {title} freight {direction} {ports}",
            f"Please quote this shipment\nGeneral cargo 1 x {unit}\nGoods: {self.goods}\nPackages: {self.pieces - 1}\nShipper: Ship\nConsignee: Luce\nIncoterm: DDP\nDeliver by {self.day_on(self.arrival)}",
            ("packing.txt", self.listing),
        )
        route = self.read(self.original)
        self.assertEqual(route["suggested"], "inbox")
        saved = self.send("inbox", self.original, code=201, **mark(route, "inbox"))
        self.mail = mail = self.call("get", f"inbox/{saved['id']}")
        self.assertEqual(mail["conflicts"], ["packages"], mail["fields"])
        self.assertEqual(mail["fields"]["weight"], self.kg)
        self.assertEqual(mail["attachments"][0]["checksum"], sha256(self.listing).hexdigest())
        self.assertEqual(self.get_file(f"inbox/{mail['id']}/original"), self.original)
        desk = f"rfqs/{mail['id']}"
        initial = self.call("get", desk)
        self.assertEqual(
            (initial["channel"], initial["stage"], initial["owner"]), ("mail", "review", None)
        )
        self.assertEqual((initial["mode"], initial["direction"]), (mode, direction))
        assignment = self.preview(
            "rfqs.assign",
            initial,
            dict(owner=initial["me"], basis=initial["basis"], evidence="Regional desk handover"),
            channel="human",
        )
        self.assertIsNone(self.call("get", desk)["owner"])
        self.confirm(assignment)
        self.assertEqual(self.call("get", desk)["owner"], initial["me"])
        args = dict(source=mail["id"], customer=self.owner_id, strategy="cost")
        # Test the actual extraction client with one wrong suggestion or a lost provider.
        read = dict(source=mail["id"], use_model=True)
        proposal = None
        if direction == "export":
            self.provider.side_effect = [
                response(dict(items=[item("packages", "99", f"Packages: {self.pieces - 1}")]))
            ]
            ai = self.call("post", "assist", dict(id=mail["id"], purpose="inbox", mode="openai"))
            self.assertNotEqual(ai["checks"]["packages"]["status"], "agrees")
            proposal = ai["proposal"]
        else:
            self.provider.side_effect = [httpx.ReadTimeout("unavailable")]
            self.call("post", "studio/read", read, 502)
        self.provider.side_effect = AssertionError("Unexpected retry")
        blocked = self.create("briefs", args)["brief"]
        self.assertEqual((blocked["block"], blocked["conflicts"]), ("conflict", ["packages"]))
        self.assertFalse(blocked["offers"] or blocked["actions"] or Quote.objects.exists())
        fields = dict(mail["fields"], packages=str(self.pieces))
        verify = dict(customer=self.owner_id, fields=fields, proposal=proposal)
        self.preview("inbox.review", mail, verify, status=400)
        fixed = self.preview(
            "inbox.review", mail, dict(verify, confirmed=["packages"]), channel="human"
        )
        reviewed = self.confirm(fixed)["result"]
        self.assertEqual(reviewed["fields"], fields)
        self.assertEqual(reviewed["state"], "reviewed")
        self.assertEqual(
            Audit.objects.get(resource="enquiry", target=mail["id"], action="review").changes[
                "confirmed"
            ],
            ["packages"],
        )
        if proposal:
            proof = Audit.objects.get(
                resource="enquiry", target=mail["id"], action="review"
            ).changes
            self.assertEqual(
                (proof["proposal"], proof["model_decisions"]["packages"]), (proposal, "corrected")
            )
        plan = self.create("briefs", args)
        report = plan["brief"]
        self.assertEqual(
            report["block"],
            "",
            {key: report.get(key) for key in ("missing", "facts", "block", "conflicts")},
        )
        self.assertEqual([x["rate_id"] for x in report["offers"]], [p["id"] for p in prices])
        first = report["offers"][0]
        self.sell, self.buy = ("600.00", "400.00") if air else ("800.00", "500.00")
        self.assertEqual(
            (first["carrier"], first["sell"], first["buy"]), (carrier, self.sell, self.buy)
        )
        self.assertFalse(Quote.objects.exists())
        key = str(uuid4())

        def book_offer():
            return self.call(
                "post",
                f"briefs/{plan['id']}/execute",
                dict(choice=first["key"]),
                version=plan["version"],
                HTTP_IDEMPOTENCY_KEY=key,
            )

        self.offer_plan = done = book_offer()
        self.assertEqual(book_offer(), done)
        self.assertEqual(done["enquiry"], mail["id"])
        pending = self.call("get", desk)
        self.assertEqual(
            (pending["stage"], pending["first_at"], pending["issued_at"]), ("approval", None, None)
        )
        self.assertEqual(pending["initial_due"], initial["initial_due"])
        q = self.call("get", f"quotes/{done['quote']}")
        approved = dict(decision="approved", note="Offer and instruction checked")
        self.preview("quotes.review", q, approved, status=403)
        self.as_role("manager")
        proposal = self.preview("quotes.review", q, approved, channel="human")
        self.assertEqual(Quote.objects.get().state, "draft")
        q = self.confirm(proposal)["result"]
        ready = self.call("get", desk)
        self.assertEqual((ready["stage"], ready["issued_at"]), ("release", None))
        self.as_role("pricing")
        released = self.call(
            "post",
            f"quotes/{q['id']}/issue",
            dict(
                channel="email",
                recipient="Buyer",
                event_on=self.day_on(),
                follow_on=self.day_on(1),
                digest=q["exchange"]["digest"],
                evidence="Copy on file",
            ),
            version=q["version"],
        )
        out = self.call("get", desk)
        self.assertEqual(
            (out["stage"], out["first_via"], out["shipment"]), ("feedback", "quote", None)
        )
        self.assertEqual(out["issued_at"], out["first_at"])
        choice = self.preview(
            "quotes.accept", released, dict(evidence="Signed customer order"), channel="workflow"
        )
        self.assertFalse(Shipment.objects.exists())
        created = self.confirm(choice)
        self.assertEqual(self.confirm(choice), created)
        self.pk = created["result"]["id"]
        won = self.call("get", desk)
        self.assertEqual(
            (won["stage"], won["shipment"]["id"], won["owner"]), ("won", self.pk, initial["me"])
        )
        self.assertEqual([offer["id"] for offer in won["offers"]], [q["id"]])
        self.url = f"shipments/{self.pk}"
        self.job_info = j = self.job_record()
        self.assertEqual(Shipment.objects.get().quote_id, done["quote"])
        self.check_responsibilities()
        self.assertEqual(
            (j["packages"], j["direction"], j["mode"], j["customer"]),
            (self.pieces, direction, mode, self.owner_id),
        )
        self.assertEqual((j["shipper"], j["consignee"], j["goods"]), ("Ship", "Luce", self.goods))
        self.assertEqual(j["incoterm"], "DDP")
        self.assertEqual(self.provider.call_count, 1)
        self.as_role("ops")
        handover = self.call("get", desk)
        self.assertEqual(handover["shipment"], won["shipment"])
        self.assertFalse({"offers", "events", "bids"} & handover.keys())
        doc = Document.objects.get(shipment_id=self.pk, checksum=sha256(self.listing).hexdigest())
        self.source_doc = self.call(
            "post",
            f"documents/{doc.pk}/review",
            dict(fields={}, note="Checked the packing list against customer order"),
            version=doc.version,
        )
        return self.job_record()

    def deliver(self):
        self.as_role("dispatch", self.arrival)
        service = "carrier-orders"
        options = self.add(service, {"shipment": self.pk}, 200, op="prepare")["preview"]["options"]
        assignment = next(x["values"] for x in options if "Final" in x["title"][1])

        def occurred(hrs):
            return (self.now + timedelta(hours=hrs)).isoformat()

        self.contract = order = self.add(
            service,
            dict(
                assignment,
                carrier="Last Mile GmbH",
                service="Final transfer",
                collect="FRA Station" if self.route["mode"] == "air" else "HAM Terminal",
                deliver="Luce Dock 2",
                contact="Jana Fink",
                ready_at=occurred(2),
                collect_by=occurred(8),
                due_at=occurred(16),
            ),
        )
        self.as_role("dispatch", self.arrival + 1)
        for step, at, who in (
            ("send", -23, dict(person="Delivery desk")),
            ("accept", -22, dict(tracking="LD-77")),
            ("collect", -19, dict(person="M. Koch")),
        ):
            self.act(order, step, dict(at=occurred(at), evidence="Handover log " + step, **who))
        receipt = "\n".join(
            [
                "凭单号：POD-77",
                "承运委托号：" + order["number"],
                f"实收件数：{self.pieces} 件",
                "签收人：Jana Fink",
                "签收时间：" + occurred(-15),
            ]
        )
        self.receipt_file = email(
            "Proof of delivery",
            "See attached signed proof of delivery",
            ("receipt.txt", receipt.encode()),
        )
        routed = self.read(self.receipt_file)
        self.assertEqual(routed["suggested"], "pod")
        saved = self.send(
            "carrier-notices", self.receipt_file, code=201, mode="pod", **mark(routed, "pod")
        )
        self.pod_path = path = f"carrier-notices/{saved['id']}"
        doc = self.call("get", path)
        self.assertEqual(
            len(doc["pod"]["rows"]), 1, [(r["values"], r["section"]) for r in doc["pod"]["rows"]]
        )
        (line,) = doc["pod"]["rows"]
        self.assertEqual(line["match"]["id"], order["id"])
        checked = dict(
            items=[dict(row=line["key"], order=order["id"], revision=line["match"]["version"])],
            evidence="Verified delivery order and signature",
            more=False,
        )
        proof = self.call("post", path + "/check-pod", checked, version=doc["version"])
        self.assertEqual(proof["proposal"]["entries"][0]["stage"], "delivered")
        self.assertNotEqual(self.job_record()["stage"], "delivered")
        key = str(uuid4())

        def confirm():
            return self.create(
                path + "/confirm-pod",
                dict(checked, checked=True, signature=proof["signature"]),
                version=doc["version"],
                HTTP_IDEMPOTENCY_KEY=key,
            )

        self.assertEqual(confirm(), confirm())
        self.assertEqual(self.get_file(path + "/original"), self.receipt_file)
        self.assertEqual(self.job_record()["stage"], "delivered")
        self.as_role("manager")
        self.before = self.call("get", f"briefs/{self.offer_plan['id']}/results")
        self.assertFalse(self.before["evidence"]["money"]["settled"])
        self.assertEqual(self.before["evidence"]["job"]["id"], self.pk)
        self.as_role("finance")
        self.bill_day = self.day_on(self.arrival + 1)

    def compare_bills(self):
        due = Charge.objects.get(shipment_id=self.pk, direction="AP")
        income = Charge.objects.get(shipment_id=self.pk, direction="AR")
        self.assertEqual((due.amount, income.amount), (Decimal(self.buy), Decimal(self.sell)))
        self.actual_cost = f"{due.amount + Decimal('45.00'):.2f}"
        self.invoice_file = (
            "供应商,发票号,开票日期,到期日,币种,总计,单票号,费用项,金额,税额\n"
            + f"{due.party},INV-77,{self.bill_day},{self.bill_day},{self.unit_code},{self.actual_cost},{self.job_info['number']},{due.item},{self.actual_cost},0\n"
        ).encode()
        packet = self.send("payables", self.invoice_file, "supplier.csv", 201)
        self.supplier = f"payables/{packet['id']}"
        result = self.call(
            "post",
            self.supplier + "/match",
            dict(document=packet["extracted"]),
            version=packet["version"],
        )
        (row,) = result["rows"]
        self.assertEqual((row["proposed"], row["reason"]), (due.pk, "variance"))
        self.assertEqual(row["options"][0]["variance"], "45.00")
        values = dict(
            document=result["document"],
            snapshot=result["snapshot"],
            evidence="Matched certified invoices",
            choices=[dict(charge=due.pk, version=due.version)],
        )
        self.preview("payables.submit", packet, values, status=400)
        values["choices"][0]["reason"] = "Terminal handling supplement 45 on INV-77"
        payable = self.preview("payables.submit", packet, values)
        self.assertEqual(Charge.objects.get(pk=due.pk).amount, Decimal(self.buy))
        supplier = self.confirm(payable)["result"]
        self.assertEqual(self.get_file(self.supplier + "/original"), self.invoice_file)
        ap = self.call("get", f"bills/{supplier['id']}")
        self.assertEqual(ap["source"], packet["id"])
        invoice = dict(
            lines=[dict(charge=income.pk, version=income.version, amount=self.sell)],
            submit=True,
            issue_on=self.bill_day,
            due_on=self.bill_day,
            reference="AR-77",
            evidence="Signed quote",
        )
        ar = self.confirm(self.preview("bills.create", None, invoice))["result"]
        self.bills = {}
        for bill, side, amount in [(ar, "AR", self.sell), (ap, "AP", self.actual_cost)]:
            self.assertEqual(
                (bill["state"], bill["direction"], bill["amount"]), ("review", side, amount)
            )
            self.preview("bills.approve", bill, status=403)
            self.as_role("accountant")
            approval = self.preview("bills.approve", bill, channel="human")
            issued = self.confirm(approval)["result"]
            self.assertEqual(issued["balance"], amount)
            self.bills[side] = issued
            self.as_role("finance")
        self.assertEqual(self.job_record()["stage"], "delivered")

    def post_cash(self, side, reference):
        bill = self.call("get", f"bills/{self.bills[side]['id']}")
        (line,) = bill["lines"]
        args = dict(
            amount=bill["balance"],
            paid_on=self.bill_day,
            reference=reference,
            items=[dict(charge=line["charge"], version=line["version"], amount=bill["balance"])],
        )
        transfer = self.preview("remittances.create", None, args, channel="api")
        receipt = self.confirm(transfer)
        self.assertEqual(self.confirm(transfer), receipt)
        self.assertEqual(self.call("get", f"bills/{bill['id']}")["balance"], "0.00")
        return receipt["result"]

    def settle(self):
        self.check_responsibilities()
        self.deliver()
        self.check_responsibilities()
        self.compare_bills()
        trial = self.post_cash("AR", "Customer wire pending return")
        self.post_cash("AP", "Supplier wire")
        reason = dict(reason="Bank returned customer funds")
        self.preview("remittances.reverse", trial, reason, status=403)
        self.as_role("manager")
        brief = f"briefs/{self.offer_plan['id']}"
        self.assertTrue(self.call("get", brief + "/results")["evidence"]["money"]["settled"])
        reverse = self.preview("remittances.reverse", trial, reason, channel="human")
        returned = self.confirm(reverse)
        self.assertEqual(self.confirm(reverse), returned)
        self.assertEqual(returned["result"]["effective"], "0.00")
        self.assertFalse(self.call("get", brief + "/results")["evidence"]["money"]["settled"])
        self.assertEqual(self.call("get", f"bills/{self.bills['AR']['id']}")["balance"], self.sell)
        self.assertEqual(self.call("get", f"bills/{self.bills['AP']['id']}")["balance"], "0.00")
        self.check_responsibilities()
        self.assertTrue(
            DutySpan.objects.filter(
                workspace=self.workspace,
                resource="freightbill",
                target=self.bills["AR"]["id"],
                until=None,
            ).exists()
        )
        problem = self.call("get", self.url + "/closeout")
        self.assertIn("charges", [i["key"] for i in problem["issues"]])
        close = dict(
            stage="closed",
            occurred_on=self.bill_day,
            evidence="Reconciled cash against signed delivery",
        )
        self.preview("shipments.advance", self.job_record(), close, status=400)
        self.as_role("finance")
        self.post_cash("AR", "Customer replacement wire")
        self.as_role("manager")
        ready = self.call("get", self.url + "/closeout")
        self.assertTrue(ready["ready"], ready["issues"])
        result = self.confirm(
            self.preview("shipments.advance", self.job_record(), close, channel="human")
        )
        self.assertEqual(result["result"]["stage"], "closed")
        self.check_responsibilities(closed=True)
        review = dict(
            verdict="partial",
            reason="cost",
            comment="Supplier invoice included extra handling",
            digest=self.before["digest"],
        )
        self.call("post", brief + "/assess", review, 409, self.before["version"])
        latest = self.call("get", brief + "/results")
        facts = latest["evidence"]
        self.assertEqual(
            (facts["source"]["id"], facts["quote"]["id"], facts["job"]["id"]),
            (self.mail["id"], self.offer_plan["quote"], self.pk),
        )
        self.assertTrue(facts["money"]["settled"])
        self.call(
            "post",
            brief + "/assess",
            dict(review, digest=latest["digest"]),
            version=latest["version"],
        )
        self.as_role("auditor")
        amounts = self.call("get", self.url + "/outcome")["financial"]["currencies"][self.unit_code]
        self.assertEqual(amounts["open_count"], 0)
        result = amounts["profit"]
        expected = "155.00" if self.route["mode"] == "air" else "255.00"
        self.assertEqual(
            (result["profit"], result["cost_delta"], result["billed_profit"]),
            (expected, "45.00", expected),
        )
        totals = self.call(
            "get",
            "performance",
            dict(
                report="profit",
                currency=self.unit_code,
                from_on=self.day_on(),
                through=self.bill_day,
            ),
        )
        self.assertEqual(totals["current"]["count"], 1)
        self.assertEqual(totals["current"]["measures"]["profit"]["value"], expected)
        self.assertEqual(result["actual_profit"], expected)
        self.assertEqual(totals["current"]["measures"]["actual_profit"]["value"], expected)
        self.assertEqual(totals["current"]["measures"]["actual_jobs"]["value"], "1")
        self.assertEqual(totals["results"][0]["number"], self.job_info["number"])
        advice = self.call(
            "get",
            "performance",
            dict(report="advice", from_on=self.day_on(), through=self.bill_day),
        )
        self.assertEqual(advice["current"]["measures"]["settled"]["value"], "100.00")
        self.assertIn(self.offer_plan["number"], [r["number"] for r in advice["results"]])
        replay = self.call("post", "assist", dict(question=self.job_info["number"] + " 本票毛利"))
        self.assertIn("实际业务毛利 " + expected, replay["answer"])
        self.assertEqual(self.provider.call_count, 1)
        self.retrace()
        self.assertIn("ops_shipment", self.tables)
        self.assertFalse(self.tables & self.operators)

    def retrace(self):
        self.as_role("manager")

        chain_path = "evidence/" + self.url + "/chain"
        page = self.call("get", chain_path)
        records = page["results"].copy()
        while len(records) < page["total"]:
            page = self.call("get", chain_path, dict(page=page["page"] + 1, stamp=page["stamp"]))
            self.assertTrue(page["results"])
            records.extend(page["results"])
        by_kind = {}
        for row in records:
            by_kind.setdefault(row["kind"], []).append(row["id"])
        self.assertEqual(len(records), sum(page["sections"].values()))
        self.assertEqual(by_kind["shipments"], [self.pk])
        self.assertEqual(by_kind["quotes"], [self.offer_plan["quote"]])
        self.assertEqual(by_kind["inbox"], [self.mail["id"]])
        self.assertEqual(by_kind["payables"], [int(self.supplier.split("/")[-1])])
        self.assertEqual(by_kind["carrier-notices"], [int(self.pod_path.split("/")[-1])])
        self.assertEqual(len(by_kind["payments"]), 3)
        self.assertEqual(len(by_kind["assessments"]), 1)
        self.assertTrue(
            all(row["revision"] for row in records),
            [r["kind"] for r in records if not r["revision"]],
        )
        mode = self.route["mode"]
        self.assertIn("air-incidents" if mode == "air" else "sea-claims", by_kind)
        self.assertIn(mode + "-bookings", by_kind)
        if self.route["direction"] == "import":
            self.assertIn(mode + "-advice", by_kind)

        def trail(path, **args):
            data = self.call("get", "evidence/" + path, args)
            self.assertTrue(data["versions"], path)
            self.assertTrue(all(v["verified"] for v in data["versions"]), path)
            self.assertNotEqual(data["continuity"], "gap", path)
            return data

        won = trail(self.url, at=1)
        self.assertEqual(won["selected"]["changed_since"]["stage"], ["draft", "closed"])
        self.assertEqual(won["selected"]["context"]["action"], "quotes.accept")
        self.assertEqual(won["selected"]["role"], "pricing")
        quote = trail(f"quotes/{self.offer_plan['quote']}")
        self.assertEqual(quote["current"]["enquiry"], self.mail["id"])
        path = f"inbox/{self.mail['id']}"
        checked = trail(path, at=2, compare=1)
        self.assertEqual(checked["selected"]["after"]["fields"]["packages"], str(self.pieces))
        self.assertEqual(checked["selected"]["before"]["fields"]["packages"], str(self.pieces - 1))
        self.assertEqual(checked["selected"]["context"]["action"], "inbox.review")
        for entity, raw in (
            (path, self.original),
            (f"attachments/{self.mail['attachments'][0]['id']}", self.listing),
            (f"documents/{self.source_doc['id']}", self.listing),
            (self.pod_path, self.receipt_file),
            (self.supplier, self.invoice_file),
        ):
            (entry,) = trail(entity)["originals"]
            self.assertEqual(entry["sha256"], sha256(raw).hexdigest())
            self.assertEqual(self.get_file(f"evidence/{entity}/originals/{entry['uid']}"), raw)
        for r in self.bills.values():
            issued = trail(f"bills/{r['id']}")
            self.assertEqual(issued["current"]["state"], "issued")
            self.assertNotEqual(issued["current"]["preparer"], issued["current"]["reviewer"])
        allocated = list(Payment.objects.filter(charge__shipment_id=self.pk))
        self.assertEqual(len(allocated), 3)
        self.assertEqual(sum(bool(v.reversed_reason) for v in allocated), 1)
        for v in allocated:
            history = trail(f"payments/{v.pk}")
            self.assertEqual(history["current"]["remittance"], v.remittance_id)
            self.assertEqual(history["current"]["reversed_reason"], v.reversed_reason)
        self.as_role("ops")
        self.call("get", "evidence/" + self.supplier, status=404)
        self.call("get", f"evidence/quotes/{self.offer_plan['quote']}", status=404)
        self.use(self.owner, self.remote)
        self.call("get", "evidence/" + self.url, status=404)
        self.call("get", "evidence/" + path, status=404)
