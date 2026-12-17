# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import tag

from ops.billing.open_balances import open_items, operational_items
from ops.models import Charge, Membership

from .boundary import watch_operations
from .test_funds import FundsCase


class FollowCase(FundsCase):
    def setUp(self):
        super().setUp()
        self.staff = Membership.objects.get(user=self.peer)
        self.params = dict(party=self.party, currency="USD")

    def issue(self, ref="EX001", n=-8, **other):
        line = self.charge(**other)
        row = self.call(
            "post",
            f"charges/{line['charge']}/invoice",
            dict(invoice=ref, due_on=self.date(n), issue_on=self.date(min(n - 15, -20))),
            version=1,
        )
        return row["id"]

    def bank(self, pk, value, ref="WIRE1", n=0):
        fee = Charge.objects.get(pk=pk)
        return self.create(
            "remittances",
            dict(
                reference=ref,
                paid_on=self.date(n),
                amount=value,
                items=[dict(charge=pk, version=fee.version, amount=value)],
            ),
        )

    def back(self, pay):
        self.call(
            "post",
            f"remittances/{pay['id']}/reverse",
            dict(reason="Bank returned"),
            200,
            pay["version"],
        )

    def lookup(self):
        return self.call("get", "collections/account", self.params)

    def queue(self, view="todo", **params):
        return self.call("get", "collections/queue", dict(view=view, **params))

    def contact(self, kind="contact", **kw):
        return dict(
            dict(
                self.params,
                digest=self.lookup()["digest"],
                kind=kind,
                owner=self.staff.pk,
                channel="email",
                next_on=self.date(1),
                evidence="Reply #27",
                decision="Reviewed",
            ),
            **kw,
        )

    def promise(self, amount="90", n=2):
        return self.create(
            "collections",
            self.contact("promise", promised=amount, pay_by=self.date(n), next_on=self.date(n)),
        )


class Collections(FollowCase):
    def test_only_latest_collection_mandate_stays_open(self):
        self.issue()
        self.create("collections", self.contact())

        def duties():
            result = self.call("get", "responsibilities", dict(resource="collectionaction"))
            self.assertEqual(result["count"], 1)
            return result["results"][0]

        prev = duties()
        self.assertEqual(prev["member"], self.staff.pk)
        self.assertEqual(prev["capacity"], "handle")
        self.promise()
        current = duties()
        self.assertNotEqual(current["id"], prev["id"])
        self.assertTrue(self.call("get", prev["to"].lstrip("/"))["ended"])
        self.assertEqual(current["stage"], "promise")
        self.assertTrue(current["waiting"])

    def assert_open_items(self, side="AR", **filters):
        with self.assertNumQueries(1):
            projected = list(open_items(self.workspace, side, **filters))
        # Check against the independent item-by-item calculation without faking a product grant.
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        query = Charge.objects.filter(
            workspace=self.workspace, direction=side, state="invoiced", **filters
        ).order_by("due_on", "pk")
        self.assertEqual(projected, list(operational_items(self.workspace, query)))
        return projected

    @tag("operator")
    def test_existing_receipts_match_after_deactivating_road_operations(self):
        from .profiles import change_scope

        bill = self.issue("K11", currency="KWD", amount="146.521")
        self.bank(bill, "32.445", "PART 01")
        self.back(self.bank(bill, "1.091", "WRONG"))
        self.issue("PAY", currency="KWD", direction="AP", amount="39.855")

        def amounts():
            return [
                list(open_items(self.workspace, direction, currency="KWD"))
                for direction in ("AR", "AP")
            ]

        before = amounts()
        self.assertEqual([rows[0][1] for rows in before], [Decimal("114.076"), Decimal("39.855")])
        change_scope(self.workspace, "road", reason="Begin own operations")
        self.assertEqual(amounts(), before)
        change_scope(self.workspace, reason="Retire own fleet")
        self.assertEqual(self.workspace.retained_extensions, ["road"])
        touched, _ = watch_operations(self)
        self.assertEqual(amounts(), before)
        self.assertTrue({"ops_roadposting", "ops_energystatement"} <= touched)

    def test_open_balances_match_each_payment_and_exclude_reversals(self):
        touched, operators = watch_operations(self)
        pk = self.issue("K11", currency="KWD", amount="146.521")
        second = self.issue("K12", currency="KWD", amount="13.028")
        self.bank(pk, "32.445", "PART 01")
        self.bank(pk, "0.826", "PART 02")
        self.back(self.bank(pk, "1.091", "WRONG"))
        self.back(self.bank(second, "4.001", "RETURNED"))
        self.issue("PAY", currency="KWD", direction="AP", amount="39.855")
        self.issue("LATE", 2)
        rows = self.assert_open_items(due_on__lte=self.today)
        self.assertEqual(
            [(c.pk, v, h) for c, v, h in rows],
            [
                (pk, Decimal("113.250"), False),
                (second, Decimal("13.028"), False),
            ],
        )
        self.assertEqual(self.assert_open_items("AP")[0][1], Decimal("39.855"))
        self.assertEqual(self.assert_open_items(currency="USD")[0][0].invoice, "LATE")
        self.assertFalse(list(open_items(self.remote)))
        self.assertTrue({"ops_charge", "ops_payment"} <= touched)
        self.assertFalse(touched & operators, touched & operators)

    def test_drafts_and_queue_exclude_unbilled_paid_ap_disputed_and_current(self):
        self.issue("AP77", direction="AP")
        self.issue("JPN81", currency="JPY", amount="15")
        self.issue("LATER", 4)
        self.issue("TODAY", 0)
        self.charge()
        self.bank(self.issue("PAID"), "165.78")
        overdue = self.issue("OVERDUE")
        self.issue("OVERDUE", amount="30")
        draft = self.create(
            "bills",
            self.draft(
                self.charge(),
                issue_on=self.date(-15),
                due_on=self.date(-3),
                reference="IN-REVIEW",
                submit=True,
            ),
        )
        self.use(self.peer, self.workspace)
        bill = self.act(draft, "approve")
        self.act(
            bill,
            "contact",
            channel="email",
            party="Accounts",
            occurred_on=self.date(),
            evidence="Missing POD",
            event="disputed",
            reason="Need docs",
            owner=self.staff.pk,
            due_on=self.date(1),
        )
        projected = self.assert_open_items(currency="USD")
        self.assertEqual(
            [(c.bill.pk, c.bill.state) for c, _, h in projected if h], [(bill["id"], "held")]
        )
        card = self.lookup()
        self.assertEqual(
            (card["held"], card["overdue"], card["current"], card["collectible"]),
            ("165.78", "361.56", "331.56", "195.78"),
        )
        self.assertEqual(len(card["items"]), 5)
        for mail in card["draft"].values():
            self.assertIn("USD 195.78", mail)
            self.assertEqual(mail.count("OVERDUE"), 1)
            for ref in ("IN-REVIEW", "PAID", "AP77", "JPN81", "TODAY", "LATER"):
                self.assertNotIn(ref, mail)
        self.assertEqual(self.queue("held")["count"], 1)
        held = self.call("get", "aging", dict(self.params, view="held"))
        self.assertEqual(held["matched"]["count"], 1)
        self.assertTrue(held["lines"][0]["held"])
        self.assertEqual(held["lines"][0]["bill"], bill["id"])
        self.assertEqual(self.queue("all", q="Aster")["count"], 2)
        self.assertEqual(self.queue("all", currency="USD")["count"], 1)
        self.assertEqual(self.queue("all", q="unknown")["count"], 0)
        self.assertEqual(self.call("get", "collections")["count"], 0)
        contact = self.contact()
        self.bank(overdue, "30", "RECEIVED")
        self.call("post", "collections", contact, 409)
        self.assertEqual(self.lookup()["advice"]["action"], "contact")
        body = self.contact()
        key = str(uuid4())
        track = self.create("collections", body, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(track, self.create("collections", body, HTTP_IDEMPOTENCY_KEY=key))
        self.call("post", "collections", body, 409)
        self.assertEqual(track["snapshot"]["collectible"], "165.78")
        self.assertEqual(self.queue("mine")["count"], 1)
        self.assertIsNone(self.lookup()["draft"])
        self.assertEqual(self.lookup()["advice"]["action"], "wait")

    def test_promise_payment_window_excludes_earlier_later_and_reversed_cash(self):
        a = self.issue()
        self.bank(a, "10")
        self.promise("100")
        self.bank(a, "5", "BACKDATE", -1)
        b = self.issue("NEW")
        self.bank(b, "100", "OUTSIDE")
        card = self.lookup()
        self.assertEqual(card["promise"]["paid"], "0.00")
        self.assertEqual(card["advice"]["action"], "wait")
        self.assertEqual(self.queue("promise")["count"], 1)
        half = self.bank(a, "75", "PART")
        self.assertEqual(self.lookup()["promise"]["state"], "part")
        self.assertEqual(self.lookup()["promise"]["remaining"], "25.00")
        with patch("django.utils.timezone.localdate", return_value=self.today + timedelta(days=3)):
            self.assertEqual(self.queue("broken")["results"][0]["advice"]["action"], "escalate")
            self.bank(a, "30", "LATE", 3)
            promise = self.lookup()["promise"]
            self.assertEqual(
                (promise["state"], promise["paid"], promise["on_time"]), ("late", "100.00", "75.00")
            )
        self.back(half)
        observed = self.lookup()["promise"]
        self.assertEqual(observed["paid"], "30.00")
        self.assertTrue(observed["receipts"][0]["reversed"])

    def test_promise_cutoff_does_not_reuse_receipts(self):
        fee = self.issue()
        self.promise("55")
        self.call(
            "post", "collections", self.contact("promise", promised="20", pay_by=self.date(1)), 409
        )
        self.bank(fee, "20")
        self.create("collections", self.contact("release"))
        self.assertIsNone(self.lookup()["promise"])
        self.promise("25")
        self.assertEqual(self.lookup()["promise"]["paid"], "0.00")
        pay = self.bank(fee, "30", "SECOND")
        self.assertEqual(self.lookup()["promise"]["state"], "kept")
        self.assertEqual(self.lookup()["advice"]["action"], "contact")
        self.promise("50")
        self.bank(fee, "60", "THIRD")
        self.back(pay)
        case = self.lookup()
        self.assertEqual(
            [(p["state"], p["paid"]) for h in case["history"] if (p := h["promise"])],
            [("kept", "50.00"), ("reopened", "0.00"), ("released", "20.00")],
        )
        self.call("post", "collections", self.contact("release"), 400)
        self.call("post", "collections", self.contact("close"), 400)
        self.bank(fee, "85.78", "LAST")
        self.assertEqual(self.lookup()["advice"]["action"], "close")
        self.create("collections", self.contact("close", decision=""))
        self.assertEqual(self.queue()["count"], 0)
        self.assertEqual(self.queue("all")["results"][0]["advice"]["action"], "done")

    def test_offset_is_not_new_cash_and_requires_review(self):
        fee = self.issue()
        self.promise("150")
        advance = self.record(self.approve(self.advance(direction="AR")))
        self.offset(
            advance, dict(charge=fee, version=Charge.objects.get(pk=fee).version, amount="150")
        )
        case = self.lookup()
        self.assertEqual(case["promise"]["state"], "reconcile")
        self.assertEqual(case["promise"]["paid"], "0.00")
        self.assertEqual(case["balance"], "15.78")
        self.assertEqual(case["advice"]["action"], "reconcile")
        self.assertIsNone(case["draft"])

    def test_bounded_amount_owner_read_only_and_freshness(self):
        self.issue(n=-62)
        self.assertEqual(self.lookup()["advice"]["action"], "escalate")
        promise = self.contact("promise", promised="165", pay_by=self.date(2))
        other = Membership.objects.get(workspace=self.remote)
        for args in (
            dict(owner=other.pk),
            dict(pay_by=self.date(-1)),
            dict(next_on=self.date(3)),
            dict(promised="166"),
            dict(promised="1.222"),
            dict(channel=""),
            dict(evidence=""),
            dict(decision=""),
        ):
            self.call("post", "collections", dict(promise, **args), 400)
        self.create("collections", promise)
        self.staff.active = False
        self.staff.save()
        self.assertEqual(self.queue()["results"][0]["advice"]["action"], "assign")
        self.call("post", "collections", self.contact("assign"), 400)
        self.use(self.member("auditor"), self.workspace)
        self.assertEqual(self.lookup()["history_count"], 1)
        self.call("post", "collections", promise, 403)
        self.use(self.member("ops"), self.workspace)
        self.call("get", "collections/queue", status=403)
        self.call("get", "collections/account", self.params, 403)
        self.use(self.owner, self.remote)
        self.assertEqual(self.queue("all")["count"], 0)
        self.assertEqual(self.lookup()["history_count"], 0)
