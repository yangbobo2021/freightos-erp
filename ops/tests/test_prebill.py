# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A scoped suggestion may prepare, but never post, an ordinary AR bill."""

from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.billing.models import AccountEntry, FreightBill, ReceivableRun
from ops.billing.service import draft
from ops.directory.models import DirectorySite
from ops.directory.references import party
from ops.models import Audit, Brief, Charge, Customer, Membership

from .test_billflow import BillFlowCase
from .test_profit import values


class PreparationCase(BillFlowCase):
    def source(self, r=None, **kw):
        r = r or self.flow(**kw)
        return dict(scope={**r["scope"], **r["selection"]}, digest=r["digest"], lang="zh")

    def start(self, data=None, code=201, **kw):
        return self.call("post", "briefs/prebill", data or self.source(**kw), code)

    def post(self, p, operation, status=200, request_id=None, **body):
        return self.call(
            "post",
            f"briefs/{p['id']}/{operation}",
            body,
            status,
            p["version"],
            HTTP_IDEMPOTENCY_KEY=request_id or str(uuid4()),
        )

    def inspect(self, p, path="changes", code=200):
        return self.call("get", f"briefs/{p['id']}" + ("/" + path if path else ""), status=code)

    def form(self, p, choice="observed", hold=(), tax=None):
        tax = tax or {}
        return dict(
            choice=choice,
            deferred=list(hold),
            items=[
                dict(id=r["id"], tax=tax.get(r["id"], "0"))
                for r in p["brief"]["items"]
                if "account" in r and r["id"] not in hold
            ],
        )

    def prepare(self, p, **options):
        data = self.form(p, **options)
        d = self.post(p, "preparation", **data)
        return dict(
            **data, digest=d["digest"], reason="Verified references, tax and terms", checked=True
        ), d


class Prebill(PreparationCase):
    def test_bill_scope_drill_and_posting_stay_separate(self):
        a = self.charge(amount="180.14")
        b = self.charge(1, amount="76")
        self.mark(0, -8)
        self.mark(1, -3)
        self.charge(amount="500", direction="AP")
        self.charge(1, amount="700", currency="JPY")
        p = self.start(group="wait_bucket", segment="d14", limit=1)
        self.assertEqual(p["kind"], "prebill")
        self.assertEqual(p["brief"]["eligible"], 1)
        self.assertEqual(p["brief"]["items"][0]["id"], a["charge"])
        self.assertEqual(self.inspect(p)["status"], "current")
        p = self.start(group="wait_bucket", limit=1)
        self.assertEqual(p["brief"]["eligible"], 2)
        self.assertEqual(p["brief"]["totals"], [dict(currency="USD", amount="256.14")])
        self.assertEqual(p["brief"]["accounts"][0]["history"]["tendency"], "insufficient")
        self.assertEqual([len(x["groups"]) for x in p["brief"]["actions"]], [2, 1])
        form, summary = self.prepare(p, choice="account", tax={a["charge"]: "8.34"})
        self.assertFalse(summary["submit"])
        self.assertEqual(summary["jobs"], 2)
        self.assertEqual(
            summary["totals"], [dict(currency="USD", amount="256.14", tax="8.34", net="247.80")]
        )
        self.assertFalse(FreightBill.objects.exists())
        self.assertFalse(ReceivableRun.objects.exists())
        self.post(p, "execute", 400, **dict(form, checked=False))
        self.post(p, "execute", 409, **dict(form, choice="observed"))
        token = str(uuid4())
        result = self.post(p, "execute", request_id=token, **form)
        self.assertEqual(self.post(p, "execute", request_id=token, **form), result)
        self.post(p, "execute", 409, **form)
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["action"], "account")
        self.assertEqual(ReceivableRun.objects.count(), 1)
        run = self.call("get", f"bill-runs/{result['run']}")
        self.assertEqual(run["proposal"], dict(id=p["id"], number=p["number"]))
        self.assertEqual(len(run["documents"]), 1)
        bill = self.call("get", f"bills/{run['documents'][0]['id']}")
        self.assertEqual(bill["state"], "draft")
        self.assertCountEqual([r["charge"] for r in bill["lines"]], [a["charge"], b["charge"]])
        self.assertEqual(bill["tax"], "8.34")
        self.assertFalse(AccountEntry.objects.exists())
        self.post(result, "withdraw", 400, reason="Do not retract an approved invoice")
        q = self.start()
        self.assertFalse(q["brief"]["actions"])
        self.assertEqual(q["state"], "reference")
        self.assertFalse(q["assignment"]["choices"])
        self.post(q, "execute", 409, choice="observed")
        self.assertEqual(
            self.call("get", "briefs", dict(state="review", q=q["number"]))["count"], 0
        )
        self.assertEqual(q["brief"]["linked"], 2)
        self.assertEqual(q["brief"]["items"][0]["bill"]["number"], bill["number"])
        self.assertEqual(Brief.objects.count(), 3)

    def test_handover_rechecks_the_office_role_and_recipient(self):
        a = self.charge()
        self.mark(0, -2)
        source = self.source()
        p = self.start(source)
        sales = self.member("sales")

        def send(person, code=200):
            return self.post(
                p,
                "refer",
                code,
                recipient=Membership.objects.get(user=person, workspace=self.workspace).pk,
                purpose="review",
                due_on=self.date(1),
                note="Match payer and tax",
            )

        send(sales, 400)
        sent = send(self.peer)
        self.post(sent, "preparation", 409, **self.form(p))
        self.use(self.peer, self.workspace)
        self.start(source, 409)
        self.assertEqual(self.inspect(sent)["status"], "current")
        data, preview = self.prepare(sent)
        done = self.post(sent, "execute", **data)
        self.assertEqual(done["reviewer"], self.peer.username)
        self.assertEqual(preview["documents"][0]["rows"][0]["id"], a["charge"])
        self.assertEqual(FreightBill.objects.get().preparer.user, self.peer)
        self.use(sales, self.workspace)
        self.start(source, 403)
        self.inspect(p, "", 404)
        self.assertIsNone(self.call("get", f"bill-runs/{done['run']}")["proposal"])
        self.use(self.member("auditor"), self.workspace)
        self.inspect(p, "")
        self.start(source, 403)
        self.use(self.owner, self.remote)
        self.inspect(p, "", 404)
        self.start(source, 409)

    def test_history_votes_once_per_bill_omitting_unrelated_addresses_currency_and_unreviewed(self):
        self.mark(0, -14)
        self.mark(1, -7)
        older = []
        for i in range(5):
            older.append(self.approve(self.charge(), self.charge(), self.charge(1)))
        self.approve(self.charge(currency="JPY", amount="995"))
        self.approve(self.charge(), address="Another account")
        x = self.approve(self.charge())
        FreightBill.objects.filter(pk=x["id"]).update(
            approved_at=timezone.now() - timedelta(days=181)
        )
        y = self.approve(self.charge())
        FreightBill.objects.filter(pk=y["id"]).update(reviewer=None)
        for i, day in enumerate([6, 7, 9, 11, 13]):
            FreightBill.objects.filter(pk=older[i]["id"]).update(
                approved_at=timezone.now() - timedelta(days=day)
            )
        a = self.charge()
        self.charge(1)
        p = self.start(f_billing_phase="unassigned")
        data = p["brief"]
        examples = data["accounts"][0]["history"]
        self.assertEqual(examples["count"], 5)
        self.assertEqual(examples["tendency"], "account")
        self.assertEqual(examples["consolidated"], 5)
        self.assertEqual(examples["timed"], 5)
        self.assertEqual(examples["median_days"], 5)
        self.assertEqual(examples["examples"][0]["id"], older[0]["id"])
        self.assertEqual(data["items"][0]["id"], a["charge"])
        self.assertEqual([r["delta"] for r in data["items"]], [9, 2])
        self.assertEqual([len(r["groups"]) for r in data["actions"]], [1, 2])
        self.assertEqual(data["actions"][1]["key"], "job")
        form, _ = self.prepare(p)
        # Prior evidence can change even if none of those bills contribute to the selected report.
        FreightBill.objects.filter(pk=older[-1]["id"]).update(state="held")
        self.post(p, "execute", 409, **form)
        stale = self.inspect(p)
        self.assertEqual(stale["status"], "expired")
        self.assertEqual(stale["operation"], "refresh")
        replaced = self.post(p, "follow", 201, token=stale["token"], reason="Current payer history")
        self.assertEqual(replaced["previous"], p["id"])
        self.assertEqual(replaced["brief"]["accounts"][0]["history"]["tendency"], "insufficient")
        self.assertEqual(len(replaced["brief"]["actions"][0]["groups"]), 2)
        self.assertEqual(self.inspect(p, "")["state"], "superseded")

    def test_fx_drill_down_does_not_mix_native_amounts_and_respects_site_and_file_exceptions(self):
        self.mark(0, -7)
        self.mark(1, -2)
        self.charge(amount="70")
        a = self.charge(amount="33")
        self.charge(1, amount="9.211", currency="KWD")
        self.charge(1, currency="JPY", amount="7")
        extra = self.charge(1, party="Unlisted")
        b = self.charge(1)
        held = self.create("bills", self.draft(b, submit=True))
        company = Customer.objects.get(pk=self.customer["id"])
        site = DirectorySite.objects.create(
            workspace=self.workspace,
            party=company,
            number="S77",
            uses=["invoice"],
            label="Branch",
            country="CN",
            time_zone="Asia/Shanghai",
            city="Ningbo",
            address="77 Warehouse Rd",
        )
        Charge.objects.filter(pk=a["charge"]).update(directory=dict(party=party(company, site)))
        fx = self.rate()
        p = self.start(currency="KWD", sheet=fx, group="mode", grain="day", include="positive")
        data = p["brief"]
        self.assertEqual(data["blocked"], 1)
        self.assertEqual(data["linked"], 1)
        self.assertSetEqual({r["blocked"] for r in data["items"] if "blocked" in r}, {"unlisted"})
        self.assertEqual([r["bill"]["id"] for r in data["items"] if "bill" in r], [held["id"]])
        self.assertEqual(
            data["ready"],
            [
                dict(currency="JPY", amount="7"),
                dict(currency="KWD", amount="9.211"),
                dict(currency="USD", amount="103.00"),
            ],
        )
        self.assertEqual(len(data["accounts"]), 4)
        self.assertEqual(len(data["actions"]), 1)
        self.assertEqual(len(data["actions"][0]["groups"]), 4)
        form, brief = self.prepare(p)
        self.assertEqual(
            sorted(set(d["address"] for d in brief["documents"])), ["", "77 Warehouse Rd Ningbo CN"]
        )
        self.post(p, "preparation", 409, **dict(form, deferred=[extra["charge"]]))
        self.post(p, "preparation", 400, **dict(form, deferred=[a["charge"]]))
        at = self.start(sheet=fx, currency="KWD", slice=self.date(-7), grain="day")
        self.assertEqual(at["brief"]["eligible"], 2)
        DirectorySite.objects.filter(pk=site.pk).update(uses=["pickup"])
        self.post(p, "execute", 409, **form)
        q = self.start()
        self.assertEqual(
            [r["blocked"] for r in q["brief"]["items"] if r["id"] == a["charge"]], ["purpose"]
        )
        self.assertFalse(ReceivableRun.objects.exists())

    def test_reservation_after_preview_rolls_back_and_rechecks_cross_day(self):
        self.mark(0, -5)
        self.mark(1, -2)
        self.charge()
        x = self.charge(1)
        source = self.source()
        p = self.start(source)
        form, _ = self.prepare(p)
        self.assertEqual(Brief.objects.count(), 1)
        self.post(p, "preparation", 409, **dict(form, items=form["items"][:1]))
        self.post(p, "preparation", 400, **self.form(p, tax={x["charge"]: "165.79"}))
        self.post(
            p, "execute", 409, **dict(form, items=self.form(p, tax={x["charge"]: "0.01"})["items"])
        )
        with patch("django.utils.timezone.localdate", return_value=self.today + timedelta(days=1)):
            self.post(p, "execute", 409, **form)
        counter = []

        def stop(req, *, run, payload):
            if counter:
                raise ValidationError("Second draft refused")
            counter.append(run.pk)
            return draft(req, run=run, payload=payload)

        with patch("ops.billing.runs.draft", side_effect=stop):
            self.post(p, "execute", 400, **form)
        self.assertFalse(ReceivableRun.objects.exists())
        self.assertFalse(FreightBill.objects.exists())
        manual = self.create("bills", self.draft(x))
        self.start(source, 409)
        self.post(p, "execute", 409, **form)
        self.assertEqual(FreightBill.objects.get().pk, manual["id"])
        self.assertEqual(self.inspect(p)["status"], "expired")
        self.assertEqual(self.inspect(p, "")["state"], "review")
        self.assertFalse(ReceivableRun.objects.exists())

    def test_report_window_has_no_first_page_shortcut(self):
        self.mark(0, -7)
        self.mark(1, -8)
        Charge.objects.bulk_create(
            [
                Charge(
                    workspace=self.workspace,
                    number=f"C{k:05}",
                    direction="AR",
                    party=self.party,
                    amount="0.01",
                    item="Cartage",
                    currency="USD",
                    shipment_id=self.jobs[k % 2]["id"],
                )
                for k in range(501)
            ]
        )
        msg = self.start(code=400, limit=1)
        self.assertIn("501", str(msg))
        self.assertFalse(Brief.objects.exists())
        p = self.start(f_wait_bucket="d7", limit=1)
        self.assertEqual(p["brief"]["eligible"], 251)
        self.assertEqual(p["brief"]["ready"][0]["amount"], "2.51")
        self.assertEqual([len(d) for d in p["brief"]["actions"][0]["groups"]], [100, 100, 51])
        data = self.source()
        data["scope"]["report"] = "postings"
        self.start(data, 400)
        self.start(code=400, by="issued")
        self.assertFalse(FreightBill.objects.exists())

    def test_assessment_only_counts_first_lines_actually_posted_on_the_original_bill(self):
        self.mark(0, -4)
        self.mark(1, -2)
        a, b, c = (
            self.charge(amount="600"),
            self.charge(1, amount="400"),
            self.charge(1, amount="300"),
        )
        p = self.start()
        form, preview = self.prepare(p, hold=[c["charge"]])
        self.assertEqual(preview["remaining"], 1)
        result = self.post(p, "execute", **form)
        before = self.inspect(result, "results")
        self.assertEqual(before["evidence"]["decision"], "override")
        event = Audit.objects.get(resource="brief", action="execute", target=result["id"])
        self.assertTrue(event.changes["override"])
        self.assertEqual(before["evidence"]["run"]["posted"], 0)
        self.assertEqual(before["evidence"]["run"]["deferred"], 1)
        docs = self.call("get", f"bill-runs/{result['run']}")["documents"]
        first, second = [self.call("get", f"bills/{d['id']}") for d in docs]
        first = self.act(
            first,
            "edit",
            **self.draft(dict(a, amount="655", reason="Confirmed surcharge"), c, submit=True),
        )
        self.act(first, "approve", 403)
        self.use(self.peer, self.workspace)
        first = self.act(first, "approve")
        self.use(self.owner, self.workspace)
        self.act(second, "cancel", reason="Customer requested a combined bill")
        moved = self.approve(b)
        self.post(
            result,
            "assess",
            409,
            digest=before["digest"],
            verdict="partial",
            reason="input",
            comment="Only one",
        )
        self.call(
            "post",
            f"charges/{a['charge']}/pay",
            dict(reference="Paid", paid_on=self.date(), amount="80"),
            version=2,
        )
        current = self.inspect(result, "results")
        run = current["evidence"]["run"]
        self.assertEqual(run["originals"], 2)
        self.assertEqual(run["posted"], 1)
        self.assertEqual(
            run["totals"],
            [
                dict(
                    currency="USD",
                    original="1000.00",
                    posted="655.00",
                    paid="80.00",
                    balance="575.00",
                )
            ],
        )
        self.assertEqual(run["lines"][1]["moved"]["number"], moved["number"])
        self.assertEqual(run["lines"][1]["state"], "moved")
        advice = values(self.report("advice"))
        self.assertEqual(advice["prepared_lines"], "2")
        self.assertEqual(advice["original_postings"], "1")
        self.assertEqual(advice["posted_share"], "50.00")
        self.assertEqual(advice["preparations"], "1")
        self.assertEqual(self.ask("最近7天建议制单入账率")["proof"]["report"]["value"], "50.00")
        reviewed = self.post(
            result,
            "assess",
            digest=current["digest"],
            verdict="partial",
            reason="payment",
            comment="One fee remains",
        )
        self.assertFalse(reviewed["reviews"][0]["changed"])
        first = self.call("get", f"bills/{first['id']}")
        self.adjust(first, kind="reduce", items=[dict(charge=a["charge"], amount="55")])
        changed = self.inspect(result, "results")
        self.assertEqual(changed["evidence"]["run"]["totals"][0]["balance"], "520.00")
        self.assertTrue(changed["reviews"][0]["changed"])
        self.assertEqual(changed["reviews"][0]["evidence"]["run"]["totals"][0]["balance"], "575.00")

    def test_retired_and_reissued_fees_are_not_an_outcome_of_the_first_plan(self):
        self.mark(0, -10)
        self.charge(amount="15")
        self.charge(amount="20")
        p = self.start()
        result = self.post(p, "execute", **self.prepare(p)[0])
        bill = FreightBill.objects.get(run_id=result["run"])
        first = self.call("get", f"bills/{bill.pk}")
        self.assertEqual(first["state"], "draft")
        first = self.act(first, "submit")
        self.use(self.peer, self.workspace)
        first = self.act(first, "approve")
        self.use(self.owner, self.workspace)
        self.assertEqual(values(self.report("advice"))["posted_share"], "100.00")
        self.adjust(first, kind="replace")
        after = self.inspect(result, "results")["evidence"]["run"]
        self.assertTrue(all(x["state"] == "replaced" and x["replacement"] for x in after["lines"]))
        self.assertEqual(after["posted"], 0)
        self.assertEqual(values(self.report("advice"))["posted_share"], "0.00")
        offer = self.inspect(result)
        self.assertEqual(offer["operation"], "continue")
        refresh = self.post(
            result, "follow", 201, token=offer["token"], reason="Review reissued lines"
        )
        self.assertEqual(refresh["previous"], result["id"])
        self.assertEqual(refresh["brief"]["eligible"], 2)
        self.assertEqual(self.inspect(result, "")["state"], "done")
        self.assertCountEqual(
            [r["replacement"]["id"] for r in after["lines"]],
            [r["id"] for r in refresh["brief"]["items"]],
        )
        outcome = self.post(refresh, "decline", reason="Awaiting customer decision")
        self.assertEqual(outcome["state"], "declined")
        self.assertEqual(ReceivableRun.objects.count(), 1)

    def test_removed_line_replaced_after_revision_and_new_approval_has_no_credit(self):
        self.mark(0, -1)
        old = self.charge()
        p = self.start()
        first = self.post(p, "execute", **self.prepare(p)[0])
        new = self.charge(amount="50")
        bill = self.call("get", f"bills/{FreightBill.objects.get().pk}")
        review = self.act(bill, "edit", **self.draft(new, submit=True))
        self.use(self.peer, self.workspace)
        self.act(review, "approve")
        self.use(self.owner, self.workspace)
        lines = self.inspect(first, "results")["evidence"]["run"]["lines"]
        self.assertEqual(lines[0]["charge"], old["charge"])
        self.assertEqual(lines[0]["state"], "removed")
        self.assertEqual(values(self.report("advice"))["original_postings"], "0")
        self.assertEqual(values(self.flow())["unbilled"], "165.78")
