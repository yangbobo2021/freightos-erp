# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise modules added without modifying the model or the agent dispatcher."""

from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from ops.billing.models import AccountEntry, PeriodReview
from ops.dialogue.models import WorkTurn
from ops.interfaces import capabilities
from ops.models import Charge, Membership, Payment, Remittance

from .test_agent import AgentCase
from .test_bigmodel import SETTINGS
from .test_capability_dialogue import Questions, goal, proposed, review
from .test_crosspay import Foreign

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
            review((True, "请先核对所有分配。")),
        ]
        reply = self.preview(group, review_steps=True)
        self.assertEqual(self.packets(-2)[0].split("Verified system context")[0], prompt)
        self.assertNotIn(WHOLE, prompt)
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
        Membership.objects.filter(pk=self.me.pk).update(role="finance", version=self.me.version + 1)
        self.grant = next(
            ws["chat_scope"]
            for ws in self.call("get", "session")["workspaces"]
            if ws["id"] == self.workspace.pk
        )
        unauthorised = self.preview(reversed_group)
        self.assertEqual(unauthorised["agent"]["pending"], 1)
        self.assertNotIn(WHOLE, self.context()["paths"])
        self.assertNotIn(LINE, self.context()["paths"])
        self.assertNotIn("reverse", self.context()["actions"]["remittances"])
        self.assertNotIn(group["number"], unauthorised["answer"])
