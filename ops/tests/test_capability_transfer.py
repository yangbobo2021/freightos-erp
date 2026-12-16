# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise modules added without modifying the model or the agent dispatcher."""

from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from ops.billing.models import AccountEntry, FundsMovement, FundsOrder, PeriodReview
from ops.dialogue.models import WorkTurn
from ops.interfaces import capabilities
from ops.models import Charge, Membership, Payment, Remittance

from .air import AirCase
from .sea import SeaCase
from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import Questions, goal, proposed, review
from .test_correspondence import IntakeCase
from .test_crosspay import Foreign
from .test_funds import FundsCase

WHOLE = "cash.reverse"
LINE = "cash.unapply"
IMPACT = "这笔收款核销错了。我想先看影响，再决定是否冲销。"


def snapshot():
    return [
        list(model.objects.order_by("id").values())
        for model in (Charge, Payment, Remittance, AccountEntry)
    ]


@override_settings(**SETTINGS)
class ModuleMigration(Questions, Foreign, AgentCase):
    def make_payment(self, fx=False):
        customer = self.create("customers", {"name": "Market Street"})
        self.job = self.create(
            "shipments",
            dict(
                origin="CNTAO",
                destination="DEHAM",
                equipment="20GP",
                quantity=1,
                customer=customer["id"],
            ),
        )
        items = []
        for name, total, amount in [
            ("Delivery", "85.08", "35.08"),
            ("Inspection", "70.01", "70.01"),
        ]:
            c = self.create(
                "charges",
                dict(
                    shipment=self.job["id"],
                    direction="AR",
                    party="Market Street",
                    item=name,
                    currency="USD",
                    amount=total,
                ),
            )
            billed = self.call(
                "post",
                f"charges/{c['id']}/invoice",
                dict(invoice=c["number"] + "-B", due_on=str(self.day)),
                version=c["version"],
            )
            items.append(dict(charge=c["id"], version=billed["version"], amount=amount))
        values = dict(
            items=items, amount="105.09", paid_on=str(self.day), reference="Confidential wire"
        )
        if fx:
            return self.apply(
                dict(
                    **values,
                    bank_currency="CNY",
                    bank_amount="765.43",
                    currency="USD",
                    terms="Confirmed terms",
                    evidence="Bank slip",
                )
            )
        return self.create("remittances", values)

    def preview(self, group, *, key=WHOLE, subject="remittances", review_steps=False, text=IMPACT):
        self.http.return_value = proposed(dict(goal("inspect", key, part=2), limits=[1]))
        initial = snapshot()
        reply = self.query(text, selection=[group], subject=subject, review=review_steps)
        self.assertNotIn("interaction", reply)
        self.assertEqual(snapshot(), initial)
        return reply

    def test_finance_module_adds_a_verified_path_with_unchanged_instructions(self):
        group = self.make_payment()
        with patch.object(capabilities, "MODULES", (capabilities.procurement,)):
            before = self.preview(group)
            self.assertNotIn(WHOLE, self.context()["paths"])
            self.assertEqual(before["agent"]["pending"], 1)
            prompt = self.packets()[0].split("Verified system context")[0]
        self.http.side_effect = [
            proposed(dict(goal("inspect", WHOLE, part=2), limits=[1])),
            review((True, "请先核对所有分配。"), parts=[1, 2]),
        ]
        reply = self.preview(group, review_steps=True)
        self.assertEqual(self.packets(-2)[0].split("Verified system context")[0], prompt)
        self.assertNotIn(WHOLE, prompt)
        facts = self.context(-2)
        self.assertEqual(facts["screen"]["selected_kinds"], ["remittances"])
        self.assertEqual(facts["record_paths"]["remittances"], [WHOLE])
        self.assertEqual(facts["record_paths"]["charges"], ["cash.unapply"])
        self.assertNotIn(group["number"], str(facts))
        self.assertEqual(reply["agent"]["pending"], 0, reply["answer"])
        card = reply["agent"]["goals"][0]["cards"][0]
        self.assertEqual(card["command"], "remittances.reverse")
        self.assertEqual(card["to"], f"/remittances/{group['id']}")
        self.assertIn("冲销整笔流水", card["route"])
        self.assertEqual(
            [(x["before"], x["after"]) for x in card["impact"]],
            [("USD 50.00", "USD 85.08"), ("USD 0.00", "USD 70.01")],
        )
        self.assertIn("105.09", card["summary"])
        refs = WorkTurn.objects.order_by("id").last().references
        self.assertEqual(
            set(refs.filter(kind="charges").values_list("target", flat=True)),
            set(Charge.objects.values_list("pk", flat=True)),
        )
        for secret in (
            "Market Street",
            "Confidential wire",
            "105.09",
            "35.08",
            "70.01",
            "85.08",
            group["number"],
        ):
            self.assertNotIn(secret, str(self.packets(-2)))
            self.assertNotIn(secret, str(self.packets(-1)))
        self.assertEqual(self.reverse(group)["effective"], "0.00")
        for row in card["impact"]:
            after = self.call("get", row["to"].lstrip("/"))
            self.assertEqual("USD " + after["outstanding"], row["after"])

    def test_same_fact_in_guidance_and_impact_is_presented_once_after_reordering(self):
        group = self.make_payment()
        self.http.return_value = proposed(
            goal("inspect", WHOLE, part=2, text="先核对未结余额。"),
            dict(goal("how", WHOLE, part=1, text="审核后按凭据确认。"), after=[1]),
        )
        before = snapshot()
        answer = self.query(IMPACT, selection=[group], subject="remittances")
        self.assertEqual(answer["agent"]["pending"], 0)
        inspect, how = answer["agent"]["goals"]
        self.assertEqual([inspect["kind"], how["kind"]], ["inspect", "how"])
        self.assertEqual(len(inspect["cards"][0]["impact"]), 2)
        self.assertNotIn("impact", how["cards"][0])
        # The guidance is preserved in the verified route and effect. Even
        # plausible free prose cannot supply a reversal instruction.
        self.assertNotIn("审核后按凭据确认。", answer["answer"])
        self.assertIn("冲销原因和凭据", how["cards"][0]["route"])
        self.assertIn("只错一项时", how["cards"][0]["effect"])
        self.assertIn(how["cards"][0]["effect"], answer["answer"])
        self.assertEqual(answer["answer"].count("105.09"), 1)
        self.assertEqual(snapshot(), before)
        self.assertNotIn("interaction", answer)

    def test_single_allocation_preview_leaves_the_other_one_active(self):
        group = self.make_payment()
        first = Charge.objects.get(item="Delivery")
        other = Charge.objects.get(item="Inspection")
        original = Payment.objects.get(charge=other)
        reply = self.preview(
            {"id": first.id},
            key=LINE,
            subject="charges",
            text="其中一笔配错了。更正后这条余额会是多少？",
        )
        card = reply["agent"]["goals"][0]["cards"][0]
        self.assertEqual(card["record"], first.number)
        self.assertEqual(card["to"], f"/charges/{first.pk}")
        self.assertEqual(card["command"], "charges.reverse")
        self.assertEqual(len(card["impact"]), 1)
        self.assertEqual(card["impact"][0]["after"], "USD 85.08")
        self.assertEqual(card["impact"][0]["before"], "USD 50.00")
        self.assertNotIn(other.number, reply["answer"])
        before = Payment.objects.get(charge=first)
        actual = self.call(
            "post",
            f"charges/{first.pk}/reverse",
            dict(payment=before.pk, reason="Wrong allocation"),
            version=first.version,
        )
        self.assertEqual(actual["outstanding"], "85.08")
        other.refresh_from_db()
        self.assertEqual(other.state, "paid")
        active = Payment.objects.get(charge=other)
        self.assertEqual(active.version, original.version)
        self.assertEqual(active.reversed_reason, "")
        part = self.preview(group, subject="remittances")
        remaining = part["agent"]["goals"][0]["cards"][0]["impact"]
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["after"], "USD 70.01")
        self.assertIn(other.number, remaining[0]["label"])

    def test_reversing_second_allocation_keeps_the_first_only_partly_settled(self):
        group = self.make_payment()
        first = Charge.objects.get(item="Delivery")
        chosen = Charge.objects.get(item="Inspection")
        active = Payment.objects.get(charge=chosen)
        before = Payment.objects.filter(charge=first).values().get()
        self.assertLess(before["id"], active.pk)
        original = self.call("get", f"charges/{first.pk}")
        self.assertEqual((original["state"], original["outstanding"]), ("invoiced", "50.00"))

        reply = self.preview(
            {"id": chosen.pk},
            key=LINE,
            subject="charges",
            text="想取消第二笔。只看这项会恢复多少？",
        )
        card = reply["agent"]["goals"][0]["cards"][0]
        self.assertEqual(card["record"], chosen.number)
        self.assertEqual(card["to"], f"/charges/{chosen.pk}")
        self.assertEqual(card["command"], "charges.reverse")
        self.assertEqual(len(card["impact"]), 1)
        change = card["impact"][0]
        self.assertIn(chosen.number, change["label"])
        self.assertEqual(change["to"], f"/charges/{chosen.pk}")
        self.assertEqual((change["before"], change["after"]), ("USD 0.00", "USD 70.01"))
        self.assertNotIn(first.number, reply["answer"])
        actual = self.call(
            "post",
            f"charges/{chosen.pk}/reverse",
            dict(payment=active.pk, reason="Only the inspection was misallocated"),
            version=chosen.version,
        )
        self.assertEqual((actual["state"], actual["outstanding"]), ("invoiced", "70.01"))
        active.refresh_from_db()
        self.assertEqual(active.reversed_reason, "Only the inspection was misallocated")
        self.assertEqual(Payment.objects.filter(charge=first).values().get(), before)
        after = self.call("get", f"charges/{first.pk}")
        self.assertEqual(
            (after["state"], after["outstanding"], after["version"]),
            ("invoiced", "50.00", original["version"]),
        )
        remaining = self.preview(group)["agent"]["goals"][0]["cards"][0]["impact"]
        self.assertEqual(len(remaining), 1)
        self.assertIn(first.number, remaining[0]["label"])
        self.assertEqual(
            (remaining[0]["before"], remaining[0]["after"]), ("USD 50.00", "USD 85.08")
        )

    def test_ambiguous_allocation_requires_a_reference_without_guessing_an_amount(self):
        self.make_payment()
        charge = Charge.objects.get(item="Delivery")
        self.call(
            "post",
            f"charges/{charge.pk}/pay",
            dict(paid_on=str(self.day), reference="Second transfer", amount="4.00"),
            version=charge.version,
        )
        self.assertEqual(charge.payments.filter(reversed_reason="").count(), 2)
        reply = self.preview(
            {"id": charge.pk}, key=LINE, subject="charges", text="这项配错了。撤销一笔后还欠多少？"
        )
        row = reply["agent"]["goals"][0]
        self.assertEqual(row["status"], "blocked")
        self.assertIn("多笔有效核销", reply["answer"])
        self.assertIn("核对要更正的参考号", reply["answer"])
        self.assertNotIn("impact", row["cards"][0])
        self.assertNotIn("summary", row["cards"][0])
        self.assertNotIn("USD", reply["answer"])
        self.assertEqual(self.call("get", f"charges/{charge.pk}")["outstanding"], "46.00")

    def test_currency_conversion_and_closed_period_do_not_offer_false_corrections(self):
        group = self.make_payment(fx=True)
        one = self.preview(
            {"id": Charge.objects.first().pk},
            key=LINE,
            subject="charges",
            text="这条分配不对。能只撤这一条吗？",
        )["agent"]["goals"][0]
        self.assertEqual(one["status"], "blocked")
        self.assertIn("异币", one["cards"][0]["issue"])
        self.assertNotIn("impact", one["cards"][0])
        entire = self.preview(group)
        for amount in ("CNY 765.43", "USD 105.09"):
            self.assertIn(amount, entire["answer"])
        PeriodReview.objects.create(
            workspace=self.workspace,
            number="PC9120345",
            operation="close",
            state="approved",
            through=self.day,
            digest="a" * 64,
            summary={},
            applicant=self.me,
            reviewer=Membership.objects.get(user=self.member("manager")),
            reviewed_at=timezone.now(),
            reason="Approved close",
        )
        blocked = self.preview(group)["agent"]["goals"][0]
        self.assertEqual(blocked["status"], "blocked")
        self.assertNotIn("impact", blocked["cards"][0])
        self.assertIn("账期已锁定", blocked["cards"][0]["issue"])
        self.reverse(group, status=400)
        self.assertEqual(Payment.objects.filter(reversed_reason="").count(), 2)

    def test_unavailable_and_unauthorised_paths_never_appear_as_confirmed(self):
        group = self.make_payment()
        reversed_group = self.reverse(group)
        blocked = self.preview(reversed_group)["agent"]["goals"][0]
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("没有有效核销", blocked["cards"][0]["issue"])
        self.assertNotIn("impact", blocked["cards"][0])
        self.revoke_corrections()
        denied = self.preview(reversed_group)
        self.assertEqual(denied["agent"]["pending"], 1)
        self.assertNotIn(group["number"], denied["answer"])

    def revoke_corrections(self):
        Membership.objects.filter(pk=self.me.pk).update(role="finance", version=self.me.version + 1)
        self.grant = next(
            ws["chat_scope"]
            for ws in self.call("get", "session")["workspaces"]
            if ws["id"] == self.workspace.pk
        )

    def test_approval_revocation_blocks_inspection_even_with_active_allocations(self):
        group = self.make_payment()
        charge = Charge.objects.get(item="Delivery")
        original = self.preview(group)
        self.assertIn("105.09", original["answer"])
        self.assertEqual(Payment.objects.filter(reversed_reason="").count(), 2)
        self.revoke_corrections()
        unauthorised = self.preview(group)
        single = self.preview(
            {"id": charge.pk},
            key=LINE,
            subject="charges",
            text="有一笔分配不对。能看这一项的影响吗？",
        )
        for answer in (unauthorised, single):
            self.assertEqual(answer["agent"]["pending"], 1)
            self.assertEqual(answer["agent"]["goals"][0]["cards"], [])
            self.assertNotIn("105.09", answer["answer"])
            self.assertNotIn("85.08", answer["answer"])
            self.assertNotIn(charge.number, answer["answer"])
        self.assertNotIn(WHOLE, self.context()["paths"])
        self.assertNotIn(LINE, self.context()["paths"])
        self.assertNotIn("reverse", self.context()["actions"]["remittances"])
        self.assertNotIn(group["number"], unauthorised["answer"])

    def test_cross_module_question_follows_the_cited_controls_in_both_languages(self):
        plan = (
            "air.space",
            "air.confirm",
            "air.prealert",
            "ocean.submit",
            "ocean.confirm",
            "ocean.prealert",
            "papers.verify",
            "profit.report",
            "bills.approval",
        )
        self.http.return_value = proposed(
            *(goal("how", key, part=i) for i, key in enumerate(plan, 1))
        )
        text = "从哪儿向航空公司要位？哪儿记航司答复？空运进口预报呢？\n海上向船东要位呢？收到船东确认后要点哪？海外的海运预报怎么接？\n怎样对照装箱单核准？经营结果在哪核？业务账单怎么过审？"
        reply = self.query(text)
        self.assertEqual(reply["agent"]["pending"], 0, reply["answer"])
        cards = [g["cards"][0] for g in reply["agent"]["goals"]]
        self.assertEqual([c["key"] for c in cards], list(plan))
        for expected, card in zip(
            (
                "登记订舱",
                "承运确认",
                "接收代理预报",
                "登记订舱申请",
                "登记订舱回执",
                "接收海运预报",
                "确认复核",
                "实际业务毛利",
                "复核并入账",
            ),
            cards,
            strict=True,
        ):
            self.assertEqual(expected, card["route"][-1])
        self.assertEqual(cards[0]["to"], "/work/air-files")
        self.assertEqual(cards[1]["to"], "/work/air-bookings")
        self.assertEqual(cards[3]["to"], "/work/ocean-bookings")
        self.assertEqual(cards[7]["to"], "/analytics?report=profit")
        self.http.return_value = proposed(
            goal("how", "ocean.confirm"), goal("how", "papers.verify", part=2)
        )
        en = self.query(
            "Where is the line's decision recorded? How can I reconcile the original with the extracted data?",
            lang="en",
        )
        self.assertIn("Record carrier reply", en["answer"])
        self.assertIn("Confirm review", en["answer"])
        self.assertNotIn("interaction", en)
        self.assertEqual(
            [c["key"] for c in en["agent"]["choices"]], ["ocean.confirm", "papers.verify"]
        )

    def test_paths_and_next_steps_are_discoverable_without_permission_leaks(self):
        self.http.return_value = proposed(goal("define", "air.request"))
        result = self.query("航司的申请和确认是一个意思吗？")
        public = self.context()
        self.assertEqual(
            [c["key"] for c in result["agent"]["choices"]],
            ["air.space", "air.confirm", "air.prealert"],
        )
        for module in capabilities.MODULES:
            for path in module.PATHS:
                self.assertIn(path.key, public["paths"])
                self.assertTrue(path.to.startswith("/") and "//" not in path.to)
                self.assertFalse(any(not value for value in public["paths"][path.key]))
                for step in path.follows:
                    self.assertIn(step, public["paths"])
            for name, keys in module.SUGGESTIONS.items():
                self.assertIn(name, public["terms"])
                for key in keys:
                    self.assertIn(key, public["paths"])
        Membership.objects.filter(pk=self.me.pk).update(role="ops", version=self.me.version + 1)
        self.grant = next(
            ws["chat_scope"]
            for ws in self.call("get", "session")["workspaces"]
            if ws["id"] == self.workspace.pk
        )
        self.http.return_value = proposed(
            goal("how", "air.space"), goal("how", "profit.report", part=2)
        )
        output = self.query("去哪儿要航空舱位？毛利在哪看？")
        self.assertEqual(output["agent"]["pending"], 1)
        for forbidden in (
            "profit.report",
            "cash.reverse",
            "offer.approve",
            "rfq.rates",
            "bills.approval",
        ):
            self.assertNotIn(forbidden, self.context()["paths"])
        self.assertNotIn("/analytics", output["answer"])
        self.assertIn("智能选路", output["answer"])


@override_settings(**SETTINGS)
class AdvanceImpact(Questions, FundsCase, AgentCase):
    def ledger(self):
        return snapshot() + [
            list(model.objects.order_by("id").values()) for model in (FundsOrder, FundsMovement)
        ]

    def check_preview(self, ref, whole, expected=None):
        before = self.ledger()
        key, kind = (WHOLE, "remittances") if whole else (LINE, "charges")
        self.http.side_effect = [
            proposed(goal("inspect", key, text="已冲回抵扣，见拟造凭证。")),
            review((True, "已恢复全部余额，见拟造凭证。")),
        ]
        reply = self.query(
            "这笔抵扣整笔冲回时预款和费用会怎样？" if whole else "只冲回这项抵扣会有哪些变化？",
            selection=[{"id": ref}],
            subject=kind,
            review=True,
        )
        self.assertEqual(self.ledger(), before)
        self.assertNotIn("interaction", reply)
        self.assertNotIn("拟造凭证", str(reply))
        self.assertEqual(len(reply["model_calls"]), 2)
        item = reply["agent"]["goals"][0]
        card = item["cards"][0]
        self.assertEqual(card["key"], key)
        self.assertEqual(card["to"], f"/{kind}/{ref}")
        self.assertTrue(item["reviewed"])
        for source in (
            "150.00",
            "165.78",
            "90.00",
            "105.78",
            "60.00",
            "50.00",
            "110.00",
            self.party,
            self.advance_order["number"],
        ):
            self.assertNotIn(source, str(self.packets()))
        if expected is None:
            self.assertEqual(item["status"], "blocked")
            self.assertIn("请先处理待办的预款退回申请", card["issue"])
            self.assertNotIn("impact", card)
            self.assertNotIn("summary", card)
            return
        self.assertEqual(item["status"], "grounded")
        self.assertEqual(len(card["impact"]), len(expected))
        changes = {line["to"]: (line["before"], line["after"]) for line in card["impact"]}
        self.assertEqual(changes, expected)
        refs = WorkTurn.objects.order_by("id").last().references
        original = FundsOrder.objects.get(pk=self.advance_order["id"])
        self.assertEqual(
            list(refs.filter(kind="funds").values_list("target", "observed")),
            [(original.pk, original.version)],
        )
        affected = {
            int(path.rsplit("/", 1)[1]) for path in expected if path.startswith("/charges/")
        }
        self.assertEqual(
            set(refs.filter(kind="charges").values_list("target", flat=True)), affected
        )
        funds = next(x for x in card["impact"] if x["to"] == self.funds_path)
        self.assertEqual(funds["label"], self.advance_order["number"] + " · 可用预款")
        self.assertIn(funds["label"], reply["answer"])
        self.assertNotIn("银行流水", card["summary"])
        return changes

    def setUp(self):
        super().setUp()
        self.advance_order = self.record(
            self.approve(self.advance(direction="AR")), day=self.date(-5)
        )
        self.funds_path = f"/funds/{self.advance_order['id']}"
        first, second = self.invoice(direction="AR"), self.invoice(direction="AR", ref="B")
        self.one, self.two = first["charge"], second["charge"]
        self.a, self.b = f"/charges/{self.one}", f"/charges/{self.two}"
        self.used = self.offset(
            self.advance_order, dict(first, amount="90"), dict(second, amount="60")
        )
        self.tx = self.remittance(self.used, 1)["id"]
        self.assertEqual(self.order(self.advance_order)["remaining"], "0.00")
        self.assertEqual(self.outstanding(self.a), "75.78")
        self.assertEqual(self.outstanding(self.b), "105.78")

    def outstanding(self, path):
        return self.call("get", path.lstrip("/"))["outstanding"]

    def test_whole_offset_restores_both_lines_and_the_original_advance(self):
        expected = {
            self.a: ("USD 75.78", "USD 165.78"),
            self.b: ("USD 105.78", "USD 165.78"),
            self.funds_path: ("USD 0.00", "USD 150.00"),
        }
        self.check_preview(self.tx, True, expected)
        self.call("post", f"remittances/{self.tx}/reverse", dict(reason="Wrong offset"), version=1)
        self.assertEqual(self.order(self.advance_order)["remaining"], "150.00")
        self.assertEqual(self.outstanding(self.a), "165.78")
        self.assertEqual(self.outstanding(self.b), "165.78")
        self.assertEqual(
            Payment.objects.filter(remittance_id=self.tx, reversed_reason="Wrong offset").count(), 2
        )

    def test_partial_offset_refund_blocks_then_releases_the_remaining_allocation(self):
        chosen = Payment.objects.get(charge_id=self.one)
        untouched = Payment.objects.filter(charge_id=self.two).values().get()
        before_charge = Charge.objects.filter(pk=self.two).values().get()
        self.check_preview(
            self.one,
            False,
            {
                self.a: ("USD 75.78", "USD 165.78"),
                self.funds_path: ("USD 0.00", "USD 90.00"),
            },
        )
        self.call(
            "post",
            f"charges/{self.one}/reverse",
            dict(payment=chosen.pk, reason="Wrong fee"),
            version=3,
        )
        self.assertEqual(self.outstanding(self.a), "165.78")
        self.assertEqual(self.outstanding(self.b), "105.78")
        self.assertEqual(self.order(self.advance_order)["remaining"], "90.00")
        self.assertEqual(Payment.objects.get(pk=chosen.pk).reversed_reason, "Wrong fee")
        self.assertEqual(Payment.objects.filter(charge_id=self.two).values().get(), untouched)
        self.assertEqual(Charge.objects.filter(pk=self.two).values().get(), before_charge)

        request = self.post(self.order(self.used), "refund", 201, **self.data("40"))
        for stage in ("review", "approved"):
            if stage == "approved":
                request = self.approve(request)
            self.assertEqual(request["state"], stage)
            self.check_preview(self.tx, True)
            self.check_preview(self.two, False)
            before = self.ledger()
            self.call("post", f"remittances/{self.tx}/reverse", dict(reason="Blocked"), 409, 2)
            self.call(
                "post",
                f"charges/{self.two}/reverse",
                dict(payment=untouched["id"], reason="Blocked"),
                409,
                3,
            )
            self.assertEqual(self.ledger(), before)
            self.assertEqual(self.order(self.advance_order)["remaining"], "90.00")
            self.assertEqual(Payment.objects.filter(charge_id=self.two).values().get(), untouched)
        self.record(request, reference="RETURN")
        self.assertEqual(self.order(self.advance_order)["remaining"], "50.00")
        expected = {
            self.b: ("USD 105.78", "USD 165.78"),
            self.funds_path: ("USD 50.00", "USD 110.00"),
        }
        self.check_preview(self.two, False, expected)
        self.check_preview(self.tx, True, expected)
        self.call("post", f"remittances/{self.tx}/reverse", dict(reason="Reverse"), version=2)
        self.assertEqual(self.order(self.advance_order)["remaining"], "110.00")
        self.assertEqual(self.outstanding(self.a), "165.78")
        self.assertEqual(self.outstanding(self.b), "165.78")
        self.assertEqual(Payment.objects.get(pk=chosen.pk).reversed_reason, "Wrong fee")
        self.assertEqual(Payment.objects.get(pk=untouched["id"]).reversed_reason, "Reverse")


@override_settings(**SETTINGS)
class AirPaths(Questions, AirCase, AgentCase):
    def test_confirmation_is_available_only_while_the_actual_booking_is_pending(self):
        self.setup_file()
        order = self.book([self.flight()])
        self.http.return_value = proposed(goal("inspect", "air.confirm"))
        before = self.query("能录航司回执了吗？", selection=[order], subject="air-bookings")
        line = before["agent"]["goals"][0]
        self.assertEqual(line["status"], "grounded", before["answer"])
        self.assertEqual(line["cards"][0]["to"], order["link"])
        self.assertIn("承运确认", str(self.view(order)["commands"]))
        self.act(order, "accept", {"evidence": "Accepted space"})
        after = self.query("现在呢？", before, selection=[order], subject="air-bookings")
        row = after["agent"]["goals"][0]
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["cards"][0]["changed"], "version")
        self.assertNotIn("承运确认", str(self.view(order)["commands"]))


@override_settings(**SETTINGS)
class OceanPaths(Questions, SeaCase, AgentCase):
    def test_ocean_carrier_reply_and_application_match_visible_steps(self):
        booking = self.booking()
        self.attach(booking, self.job())
        self.http.return_value = proposed(
            goal("inspect", "ocean.submit"), goal("inspect", "ocean.confirm", part=2)
        )
        question = "可以报送了吗？可以登记回执了吗？"
        check = dict(selection=[booking], subject="ocean-bookings")
        first = self.query(question, **check)
        self.assertEqual([g["status"] for g in first["agent"]["goals"]], ["grounded", "blocked"])
        self.assertIn("登记订舱申请", str(self.view(booking)["commands"]))
        self.request(booking)
        sent = self.query(question, first, **check)
        self.assertEqual([g["status"] for g in sent["agent"]["goals"]], ["blocked", "grounded"])
        self.assertIn("登记订舱回执", str(self.view(booking)["commands"]))
        self.response(booking)
        self.assertNotIn("登记订舱回执", str(self.view(booking)["commands"]))


@override_settings(**SETTINGS)
class TradePaths(Questions, IntakeCase, AgentCase):
    def test_advice_changes_on_quote_approval_and_document_archive(self):
        _, item = self.data()
        quote = self.quote(item)
        self.http.return_value = proposed(
            goal("inspect", "offer.approve"), goal("inspect", "offer.issue", part=2)
        )
        text = "这版可批准吗？能登记出具了吗？"
        scope = dict(selection=[quote], subject="quotes")
        before = self.query(text, **scope)
        self.assertEqual([g["status"] for g in before["agent"]["goals"]], ["grounded", "blocked"])
        self.call(
            "post",
            f"quotes/{quote['id']}/review",
            dict(decision="approved"),
            version=quote["version"],
        )
        after = self.query(text, before, **scope)
        self.assertEqual([g["status"] for g in after["agent"]["goals"]], ["blocked", "grounded"])
        job = self.create(
            "shipments",
            dict(
                origin="CNSHA",
                destination="DEHAM",
                equipment="20GP",
                quantity=1,
                customer=self.client_org["id"],
            ),
        )
        paper = self.create(
            "documents", dict(shipment=job["id"], kind="packing", text="Packages: 9")
        )
        self.http.return_value = proposed(goal("inspect", "papers.verify"))
        scope = dict(selection=[paper], subject="documents")
        first = self.query("Can I check this packing list?", lang="en", **scope)
        self.assertEqual(first["agent"]["goals"][0]["status"], "grounded")
        self.assertNotIn("Packages: 9", str(self.packets()))
        self.call(
            "post",
            f"documents/{paper['id']}/archive",
            dict(reason="Superseded"),
            version=paper["version"],
        )
        newer = self.query("这个还能复核吗？", first, **scope)
        self.assertEqual(newer["agent"]["goals"][0]["status"], "blocked")
        self.assertIn("归档", newer["answer"])


class LiveIsolation(AgentCase):
    def test_sample_writers_require_the_real_connection_to_a_new_training_database(self):
        import tempfile
        from types import SimpleNamespace

        from django.db import connection

        from scripts.agent_sample import isolated_db, populate
        from scripts.check_glm import ROOT, CheckFailed

        existing = connection.settings_dict["NAME"]
        before = snapshot()
        with tempfile.TemporaryDirectory(prefix="agent-training-", dir=ROOT / ".local") as location:
            temporary = SimpleNamespace(name=location)
            with self.assertRaises(CheckFailed):
                populate(self.owner, self.workspace, temporary, live=True)
            with self.assertRaises(CheckFailed):
                isolated_db(connection, temporary)
            if connection.vendor == "sqlite":
                # Even a settings override must not hide an already-open connection.
                with patch.dict(
                    connection.settings_dict, {"NAME": str(location) + "/synthetic.sqlite3"}
                ):
                    with self.assertRaises(CheckFailed):
                        isolated_db(connection, temporary)
        self.assertEqual(connection.settings_dict["NAME"], existing)
        self.assertEqual(before, snapshot())
        self.http.assert_not_called()
