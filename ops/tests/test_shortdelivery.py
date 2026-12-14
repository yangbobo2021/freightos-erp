# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Final delivery of a reduced quantity after a transfer or ocean tally."""

from ops.carriage.models import CarrierOrder, DeliveryVariance
from ops.models import Role, Shipment, Task
from ops.sea.models import SeaClaim

from .containers import BoxCase
from .portal import ClientTools
from .test_carriage import CarriageCase
from .test_carriercost import CarrierCostCase
from .test_hubs import HubCase
from .test_impact import Impact
from .test_questions import Ask


class TransferFixture(ClientTools, HubCase, CarrierCostCase):
    def settle(self):
        c = self.payable()
        self.verify(self.order)
        CarrierCostCase.post(self, self.order)
        b = self.create(
            "bills",
            dict(
                issue_on=str(self.today),
                due_on=str(self.today),
                lines=[
                    dict(
                        charge=c["id"],
                        version=c["version"],
                        amount="28.05",
                        reason="Fuel adjustment",
                    )
                ],
                reference="SUP-1",
                evidence="Invoice",
                submit=True,
            ),
        )
        self.use(self.other, self.workspace)
        self.step(b, "approve")
        path = f"charges/{c['id']}"
        self.call(
            "post",
            path + "/pay",
            dict(reference="BANK-PAY", amount="28.05", paid_on=str(self.today)),
            version=self.call("get", path)["version"],
        )
        self.use(self.owner, self.workspace)
        return self.call("get", "bills/" + str(b["id"]))

    def short(self, prebook=False, release=True):
        j = self.job()
        self.j = j["id"]
        self.path = f"shipments/{self.j}"
        plan = self.plan(j)
        if prebook:
            self.order = self.setup_order("Final", instructions="Prior two-box instructions")
            self.settled = self.settle()
        self.depart(j)
        self.send(self.first, 1)
        self.close(self.first, self.receive(self.first, j, 2, n=1))
        self.manager = self.member(Role.MANAGER)
        self.use(self.manager, self.workspace)
        self.act(
            plan, "release", dict(released=self.at(2.5), forwarded=1, evidence="Transfer release")
        )
        self.assertFalse(DeliveryVariance.objects.exists())
        self.send(self.second, 3)
        self.close(self.second, self.receive(self.second, j, 5, n=1))
        self.advance(j, "arrived")
        if release:
            self.advance(j, "released")
        self.use(self.owner, self.workspace)
        v = self.call("get", self.path)["delivery_variance"]
        self.assertEqual(
            (v["state"], v["booked"], v["maximum"], v["released"]), ("open", 2, 1, None)
        )
        self.case = {"link": v["link"]}
        self.assertIn(v["link"], str(self.view(plan)))
        self.assertTrue(Task.objects.filter(work_link=v["link"], completed_at=None).exists())
        self.proof = dict(
            packages=1,
            goods="Carton A",
            weight="34.78",
            volume="0.98",
            agreed_at=self.at(6),
            customer="PRIVATE mandate",
            evidence="Scale 4 and claim 5",
        )
        self.verdict = dict(at=self.at(7), decision="approve", evidence="Release signed")
        return j

    def approve(self):
        self.act(self.case, "propose", self.proof)
        self.use(self.manager, self.workspace)
        self.act(self.case, "review", self.verdict)
        self.use(self.owner, self.workspace)


class TransferDelivery(TransferFixture):
    def test_reduced_order_requires_amendment_and_actual_signed_quantity(self):
        j = self.short(True)
        o = self.order
        self.enter(self.customer, permissions=["track"])
        client = f"jobs/{self.j}"
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 1)
        checking = self.retrieve(client)
        self.assertIn("delivery_review", checking["alerts"])
        self.assertFalse(checking["handovers"])
        self.assertIsNone(checking["approved_pieces"])
        self.assertEqual(self.view(o)["content"]["prints"], [])
        self.pickup(o, 10, 400)
        self.advance(j, "delivered", 400)
        self.act(self.case, "propose", dict(self.proof, packages=2), 400)
        self.act(self.case, "propose", dict(self.proof, weight=0), 400)
        self.act(self.case, "propose", dict(self.proof, agreed_at=self.at(4.9)), 400)
        self.act(self.case, "propose", dict(self.proof, customer=""), 400)
        self.act(self.case, "propose", self.proof)
        self.act(self.case, "review", self.verdict, 400)
        self.use(self.manager, self.workspace)
        self.act(self.case, "review", dict(self.verdict, at=self.at(5.9)), 400)
        self.act(self.case, "withdraw", dict(evidence="Wrong person"), 400)
        self.act(
            self.case,
            "review",
            dict(self.verdict, decision="return", evidence="Replace certificate"),
        )
        self.use(self.owner, self.workspace)
        self.proof["customer"] = "PRIVATE amended mandate"
        self.approve()
        client_approved = self.retrieve(client)
        self.assertEqual(client_approved["approved_pieces"], 1)
        self.assertIsNone(client_approved["signed_pieces"])
        self.assertFalse(client_approved["handovers"])
        self.assertNotIn("PRIVATE", str(client_approved))
        self.assertEqual(self.extra(self.case)["edition"], 2)
        self.assertFalse(
            Task.objects.filter(work_link=self.case["link"], completed_at=None).exists()
        )
        self.assertIn("Replace certificate", str(self.view(self.case)))
        self.pickup(o, 10, 400)
        self.assertTrue(self.extra(o)["needs_scope"])
        amendment = dict(
            at=self.at(8), evidence="Rate unchanged, ref. 8", instructions="Deliver carton A"
        )
        self.act(o, "resize", amendment, 400)
        amendment["person"] = "Carrier amendment receipt 819"
        self.act(o, "resize", dict(amendment, at=self.at(6.9)), 400)
        self.act(o, "resize", amendment)
        record = CarrierOrder.objects.get()
        self.assertEqual(record.basis["previous"][0]["packages"], 2)
        self.assertEqual(record.basis["packages"], 1)
        self.assertEqual(record.basis["weight"], "34.780")
        self.assertEqual(record.shipment.packages, 2)
        copy = str(self.view(o)["content"]["prints"])
        self.assertIn("Deliver carton A", copy)
        self.assertNotIn("Prior two-box", copy)
        self.assertNotIn("PRIVATE", copy)
        self.assertNotIn("Rate unchanged", copy)
        self.pickup(o, 9)
        self.act(self.case, "reopen", dict(evidence="Too late"), 400)
        self.pod(o, 10, 400, pieces=2)
        self.pod(o, 10, pieces=1)
        job = self.call("get", self.path)
        self.assertEqual(job["stage"], "delivered")
        self.assertEqual(job["delivery_variance"]["released"], 1)
        self.assertEqual(job["delivery_variance"]["state"], "delivered")
        self.assertEqual(job["carrier_orders"][0]["received"], 1)
        bill = self.call("get", "bills/" + str(self.settled["id"]))
        self.assertEqual(bill["version"], self.settled["version"])
        self.assertEqual(bill["balance"], "0.00")
        self.assertEqual(bill["lines"][0]["payments"][0]["reference"], "BANK-PAY")
        self.assertEqual(bill["variance"], "0.85")
        self.assertEqual(self.extra(o)["price"]["booked"]["amount"], "27.20")
        receipt = self.retrieve(client)
        self.assertEqual((receipt["pieces"], receipt["signed_pieces"]), (2, 1))
        self.assertEqual(receipt["handovers"][0]["received"], 1)
        self.assertNotIn("Rate unchanged", str(receipt))
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 0)
        self.advance(j, "closed")

    def test_review_withdrawal_reapproval_and_stale_order_keep_second_check(self):
        self.short()
        self.assertEqual(self.choices(), [])
        self.act(self.case, "propose", self.proof)
        self.act(self.case, "withdraw", dict(evidence="Replace measure"))
        self.approve()
        order = self.setup_after_review()
        self.pickup(order, 6.5, 400)
        self.act(self.case, "reopen", dict(evidence="Client put handover on hold"))
        self.assertEqual(self.view(order)["content"]["prints"], [])
        self.pickup(order, 9, 400)
        self.approve()
        self.assertEqual(self.extra(self.case)["edition"], 3)
        self.assertTrue(self.extra(order)["needs_scope"])
        old = self.view(order)["version"]
        self.act(self.case, "reopen", dict(evidence="Stop collection"))
        self.approve()
        self.act(
            order,
            "resize",
            dict(at=self.at(8), person="Confirmed", instructions="OK", evidence="OK"),
            409,
            old,
        )
        self.act(order, "void", dict(at=self.at(9), evidence="Cancellation confirmation"))
        replacement = self.setup_after_review()
        self.pickup(replacement, 10)
        self.pod(replacement, 11, pieces=1)
        self.assertEqual(CarrierOrder.objects.get(state="done").basis["variance"]["edition"], 4)

    def setup_after_review(self):
        new = self.add("carrier-orders", self.data("Final"))
        self.assertEqual(self.extra(new)["packages"], 1)
        self.move(new, "send", 6, 400, person="Carrier")
        self.move(new, "send", 7, person="Carrier")
        self.move(new, "accept", 7.5, tracking="AM-1")
        return new

    def test_missing_original_count_cannot_bypass_an_existing_difference(self):
        j = self.short()
        self.approve()
        # Simulate an incomplete conversion from a legacy system after the review.
        Shipment.objects.filter(pk=j["id"]).update(packages=None)
        refusal = self.act(
            self.case,
            "sign",
            dict(
                at=self.at(10), person="Customer", reference="receipt", pieces=1, evidence="Receipt"
            ),
            400,
        )
        self.assertIn("核实原委托件数", str(refusal))
        self.assertEqual(DeliveryVariance.objects.get().state, "approved")
        self.assertFalse(
            Shipment.objects.get(pk=j["id"]).milestones.filter(stage="delivered").exists()
        )

    def test_direct_customer_receipt_does_not_bypass_release_or_disclose_evidence(self):
        j = self.short(release=False)
        self.add("delivery-variances", dict(shipment=self.j), 400)
        self.approve()
        d = dict(
            at=self.at(9),
            person="Agent",
            reference="POD-900",
            evidence="Signed at counter",
            pieces=1,
        )
        self.act(self.case, "sign", d, 400)
        self.advance(j, "released")
        self.advance(j, "delivered", 400)
        self.act(self.case, "sign", dict(d, pieces=2), 400)
        self.act(self.case, "sign", dict(d, at=self.at(6.9)), 400)
        self.use(self.member(Role.VIEWER), self.workspace)
        self.assertNotIn("PRIVATE", str(self.view(self.case)))
        self.assertNotIn("PRIVATE", str(self.call("get", self.path)))
        self.act(self.case, "sign", d, 403)
        self.use(self.owner, self.remote)
        self.call("get", self.case["link"].lstrip("/"), status=404)
        self.use(self.owner, self.workspace)
        self.act(self.case, "sign", d)
        self.assertEqual(self.extra(self.case)["state"], "delivered")
        self.assertIn("POD-900", str(self.view(self.case)))
        self.advance(j, "closed")


class OceanDelivery(Ask, BoxCase):
    def resolve(self, c, recovered=0):
        item = {"link": f"/work/sea-claims/{c.pk}"}
        self.act(
            item,
            "resolve",
            dict(action="claim", at=self.when(), evidence="Claim and tally A", recovered=recovered),
        )
        return item

    def test_different_articles_cannot_offset_shortages_with_overages(self):
        j = self.job(n=10)
        for name in ("Shades", "Bases"):
            self.create(
                "cargo",
                dict(
                    shipment=j["id"],
                    category="general",
                    country="CN",
                    goods=name,
                    packages=5,
                    weight=250,
                    volume=5,
                    package_type="CTN",
                ),
            )
        unit = self.ready_unit(self.confirmed(j))
        self.sailed(unit, [j])
        self.arrived(unit, [j])
        first, second = self.extra(unit)["items"]
        self.act(
            unit,
            "receive",
            dict(
                at=self.when(),
                evidence="CFS tally",
                items=[
                    dict(row=first, received=4, damaged=1, discharge="One short, one damaged"),
                    dict(row=second, received=6, damaged=0, discharge="One surplus"),
                ],
            ),
        )
        self.resolve(SeaClaim.objects.get(item_id=first))
        self.assertFalse(DeliveryVariance.objects.exists())
        record = self.resolve(SeaClaim.objects.get(item_id=second))
        job = self.refresh(j)
        entry = {"link": job["delivery_variance"]["link"]}
        self.assertIn(entry["link"], str(self.view(record)))
        extra = self.extra(entry)
        self.assertEqual((extra["minimum"], extra["maximum"]), (8, 9))
        self.advance(j, "delivered", 400)
        d = dict(
            weight=420,
            volume="8.5",
            goods="Shades and bases",
            agreed_at=self.when(),
            customer="Accept damaged",
            evidence="Scale receipt",
        )
        self.act(entry, "propose", dict(d, packages=10), 400)
        self.act(entry, "propose", dict(d, packages=7), 400)
        self.act(entry, "propose", dict(d, packages=9))
        self.reviewer()
        self.act(
            entry, "review", dict(decision="approve", at=self.when(), evidence="Customer mandate")
        )
        self.act(
            entry,
            "sign",
            dict(at=self.when(), person="Representative", reference="RX", pieces=9, evidence="POD"),
        )
        self.assertEqual(self.refresh(j)["stage"], "delivered")
        self.move(unit, "return", 0)
        self.advance(j, "closed")

    def test_total_loss_cannot_be_signed_or_dispatched(self):
        j = self.job()
        unit = self.ready_unit(self.confirmed(j))
        self.sailed(unit, [j])
        self.arrived(unit, [j])
        self.tally(unit, received=0)
        self.resolve(SeaClaim.objects.get())
        entry = {"link": self.refresh(j)["delivery_variance"]["link"]}
        self.assertEqual(self.extra(entry)["maximum"], 0)
        self.assertEqual([c["code"] for c in self.view(entry)["commands"]], ["no-delivery"])
        self.advance(j, "delivered", 400)
        preview = self.add("carrier-orders", dict(shipment=j["id"]), 200, "prepare")["preview"]
        self.assertFalse(preview["options"])

    def arriving_container(self, partial=False):
        j = self.job(equipment="20GP")
        booking = self.confirmed(j, service="fcl")
        u = self.ready_unit(booking, part=self.extra(booking)["references"][0])
        self.sailed(u, [j])
        self.arrived(u, [j])
        preview = self.add("carrier-orders", dict(shipment=j["id"]), 200, "prepare")["preview"]
        plan = preview["options"][0]["values"]
        order = self.add(
            "carrier-orders",
            dict(
                plan,
                carrier="Pickup",
                service="Truck",
                deliver="Customer warehouse",
                contact="Receiving clerk",
                ready_at=self.when(-1),
                collect_by=self.when(),
                due_at=self.when(3),
            ),
        )
        self.act(order, "send", dict(person="Operator", at=self.when(-2), evidence="Sent"))
        self.act(order, "accept", dict(tracking="FCL-042", at=self.when(-1), evidence="Accepted"))
        self.act(order, "collect", dict(person="Driver", at=self.when(), evidence="Sealed unit"))
        if partial:
            self.act(
                order,
                "receive",
                dict(
                    at=self.when(),
                    receipt="Batch-A",
                    pieces=4,
                    person="Customer",
                    evidence="Prior receipt",
                ),
            )
        self.tally(u, received=4)
        signed = dict(
            at=self.when(),
            receipt="FCL-POD",
            pieces=5,
            person="Customer",
            evidence="Signed tally at consignee",
        )
        self.act(order, "receive", signed, 400)
        self.act(order, "receive", dict(signed, pieces=2), 400)
        self.resolve(SeaClaim.objects.get())
        entry = {"link": self.refresh(j)["delivery_variance"]["link"]}
        self.assertEqual(self.extra(entry)["maximum"], 4)
        self.assertEqual(self.view(order)["content"]["prints"], [])
        self.act(order, "receive", signed, 400)
        self.act(
            entry,
            "propose",
            dict(
                packages=4,
                weight="201",
                goods="Lamps",
                agreed_at=self.when(),
                customer="Accept 4",
                evidence="Claim and receipt",
            ),
        )
        self.reviewer()
        self.act(entry, "review", dict(decision="approve", at=self.when(), evidence="Reviewed"))
        if partial:
            pending = self.ask(j["number"] + " 实收多少件")
            self.assertIn("末端已登记实收 4 件", pending["answer"])
            self.assertIn("尚未按核准件数更正", pending["answer"])
            self.assertNotIn("待收 1 件", str(pending))
        self.act(
            order,
            "resize",
            dict(
                at=self.when(),
                person="Cargo records",
                instructions="Deliver four",
                evidence="Agreed after stripping",
            ),
        )
        return j, order, signed

    def test_sealed_container_picked_up_before_destuffing_retains_original_handover(self):
        j, order, signed = self.arriving_container()
        self.act(order, "receive", signed, 400)
        self.act(order, "receive", dict(signed, pieces=4))
        r = CarrierOrder.objects.get()
        self.assertEqual((r.received, r.basis["previous"][0]["packages"]), (4, 5))
        self.assertEqual(r.history.filter(action="collect").count(), 1)
        self.assertEqual(self.refresh(j)["stage"], "delivered")

    def test_amended_quantity_covered_by_existing_receipts_completes_without_duplicate(self):
        j, order, signed = self.arriving_container(partial=True)
        self.assertEqual(self.refresh(j)["stage"], "delivered")
        self.act(order, "receive", dict(signed, pieces=1), 400)
        r = CarrierOrder.objects.get()
        self.assertEqual(r.received, 4)
        self.assertEqual(r.history.get(action="receive").receipt, "BATCH-A")
        self.assertEqual(r.state, "done")


class DeliveryEvidence(Ask, Impact, TransferFixture):
    def test_plan_reuses_review_duty_and_rechecks_changed_source(self):
        j = self.short(prebook=True)
        p = self.create("briefs", dict(shipment=self.j))
        draft = p["brief"]["draft"]
        self.assertIn("实际可交件数正在核实", draft)
        self.assertNotIn("SUP-1", draft)
        actions = p["brief"]["actions"]
        existing = next(r for r in actions if r["code"] == "short-delivery")
        task = Task.objects.get(pk=existing["task"])
        self.assertEqual(task.work_link, self.case["link"])
        self.assertNotIn("pod", [r["code"] for r in actions])
        self.call("post", f"briefs/{p['id']}/execute", dict(choice=existing["key"]), 400, 1)
        question = self.ask(j["number"] + " 实收多少件")
        self.assertIn("实际可交件数正在核实", question["answer"])
        self.assertIn(self.case["link"], str(question))
        self.approve()
        change = self.check(p)
        self.assertEqual(change["status"], "expired")
        row = next(r for r in change["rows"] if r["kind"] == "delivery")
        self.assertEqual(row["to"], self.case["link"])
        self.assertIn("待更正委托", row["after"][0])
        self.assertIn("handover", [r["purpose"] for r in change["impacts"]])
        updated = self.follow(p, change)
        candidate = next(x for x in updated["brief"]["actions"] if x["code"] == "short-delivery")
        self.assertEqual(Task.objects.get(pk=candidate["task"]).work_link, self.order["link"])
        self.assertIn("核准交付 1 件", updated["brief"]["draft"])
        self.assertNotIn("PRIVATE", str(updated["brief"]))
        after = self.ask("实际签收了几件？", question)
        self.assertIn("尚未完成签收", after["answer"])
        self.assertIn("尚未按核准件数更正", after["answer"])
        self.assertTrue(after["proof"]["changed"])
        self.act(
            self.order,
            "resize",
            dict(
                at=self.at(8), person="Operator", instructions="Scope agreed", evidence="Confirmed"
            ),
        )
        self.pickup(self.order, 10)
        self.pod(self.order, 11, pieces=1)
        final = self.ask("实际签收了几件？", after)
        self.assertIn("实际签收 1 件", final["answer"])
        message = self.ask("草拟客户进度邮件", final)
        self.assertIn("原委托 2 件", message["answer"])
        self.assertNotIn("PRIVATE", message["answer"])
        self.assertNotIn("SUP-1", str(message))
        self.assertIn(
            "receipt confirms 1 piece.",
            self.ask(j["number"] + " signed quantity", lang="en")["answer"],
        )

    def test_reporting_counts_only_signed_receipts_and_separates_unquantified_end_events(self):
        j = self.short()

        def report(by="created", metric="shortfall"):
            return self.call(
                "get", "performance", dict(report="service", group="mode", by=by, metric=metric)
            )

        pending = report()["current"]["measures"]
        self.assertEqual(pending["delivery_review"]["value"], "1")
        self.assertEqual(pending["shortfall"]["value"], "0")
        self.assertIsNone(pending["signed_pieces"]["value"])
        self.assertEqual(self.ask("近30天交付件数待核票数")["proof"]["report"]["value"], "1")
        self.approve()
        approved = report()["current"]["measures"]
        self.assertEqual(approved["shortfall"]["value"], "1")
        self.assertIsNone(approved["signed_pieces"]["value"])
        self.act(
            self.case,
            "sign",
            dict(
                at=self.at(10), person="Customer", reference="receipt", pieces=1, evidence="Signed"
            ),
        )
        # A generic delivery event without a counted receipt is not a quantity.
        other = CarriageCase.job(self, "road", "domestic", True)
        for step in ("booked", "loaded", "departed", "arrived", "delivered"):
            self.advance(other, step)
        self.use(self.clerk, self.workspace)
        r = report("deliver", "signed_pieces")
        self.assertNotIn("PRIVATE", str(r))
        self.assertIn(self.case["link"], str(r))
        m = r["current"]["measures"]
        self.assertEqual(m["delivered"]["value"], "2")
        self.assertEqual(m["delivery_review"]["value"], "0")
        self.assertEqual(m["unquantified"]["value"], "1")
        self.assertEqual(m["signed_pieces"], dict(n=1, value="1"))
        self.assertEqual(m["reduced"]["value"], "1")
        self.assertIn("还没有可核实", self.ask(other["number"] + " 实收多少件")["answer"])
        for title, key in [
            ("近30天核准减量件数按运输方式", "shortfall"),
            ("近30天实际签收件数", "signed_pieces"),
            ("近30天缺签收件数票数", "unquantified"),
            ("Signed pieces in the last 30 days", "signed_pieces"),
        ]:
            answer = self.ask(title)["proof"]
            self.assertEqual(answer["report"]["metric"], key)
            self.assertEqual(answer["report"]["value"], "1")
            if key != "unquantified":
                self.assertIn(self.case["link"], str(answer))
                self.assertNotIn(other["number"], str(answer))
        self.assertNotIn("PRIVATE", str(self.ask(j["number"] + " 查进度")))


class FinalReceipts(Ask, CarriageCase):
    def test_partial_receipts_visible_but_not_counted_twice_on_completion(self):
        j = self.job("air", "import", True)
        order = self.setup_order("Final")
        for step in ("booked", "departed", "arrived", "cleared"):
            self.advance(step)
        self.pickup(order)
        self.pod(order, 7, pieces=1)
        interim = self.ask(j["number"] + " 实收多少件")
        self.assertIn("末端已登记实收 1 件", interim["answer"])
        self.assertIn(order["link"], str(interim))
        self.assertIsNone(self.ask("近30天实际签收件数")["proof"]["report"]["value"])
        self.pod(order, 8, pieces=6, receipt="pod-2")
        self.advance("closed")
        self.assertIn("末端已登记实收 7 件", self.ask("签收了几件？", interim)["answer"])
        total = self.ask("近30天实际签收件数")
        self.assertEqual(total["proof"]["report"]["value"], "7")
        self.assertIn(order["link"], str(total))
