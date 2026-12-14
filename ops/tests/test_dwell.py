# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import date
from decimal import Decimal

from ops.billing.open_balances import open_items
from ops.dwell.engine import daily, today
from ops.dwell.models import Assessment, DwellTariff, FeeDispute
from ops.models import Charge, Role

from .containers import BoxCase
from .contracts import calendar


class DwellCase(BoxCase):
    def setUp(self):
        super().setUp()
        self.cal = self.add("calendars", calendar("CNPORT", weekdays="12345"))

    def rate(self, **kw):
        return dict(
            dict(
                agreement="Terms " + self.serial(),
                rule="7-B",
                carrier="Test Line",
                location="CNSHA",
                calendar=self.cal["id"],
                equipment="20GP",
                flow="export",
                kind="detention",
                currency="USD",
                start=self.date(-180),
                end=self.date(1),
                free=0,
                steps=[dict(until=2, rate="13.01"), dict(until=0, rate="41.15")],
                evidence="Agreed",
            ),
            **kw,
        )

    def tariff(self, **kw):
        t = self.add("time-tariffs", self.rate(**kw))
        self.reviewer()
        self.act(t, "review", dict(decision="active", evidence="Checked"))
        self.author()
        return t

    def assess(self, u, t, status=201, **kw):
        return self.add(
            "container-fees",
            dict(
                dict(
                    unit=u["id"],
                    tariff=t["id"],
                    price_date=self.date(),
                    side="AP",
                    party=self.other["id"],
                    responsibility="Contract clauses 10 and 11",
                    authority="Checked scope",
                    regime="contract",
                ),
                **kw,
            ),
            status,
        )

    def proposal(self, a):
        return dict(self.act(a, "project")["preview"]["options"][0]["values"], evidence="Tally")

    def confirm(self, a):
        self.act(a, "submit", self.proposal(a))
        d = dict(decision="approved", evidence="Checked")
        self.act(a, "review", d, 400)
        self.reviewer()
        self.act(a, "review", d)
        self.author()

    def invoice(self, **kw):
        return dict(
            dict(
                invoice="B-015", issued=self.date(), due=self.date(30), evidence="Issued statement"
            ),
            **kw,
        )

    def changes(self, **kw):
        return dict(
            dict(
                start=self.date(-7),
                start_proof="Start EIR",
                end=self.date(-3),
                end_proof="End EIR",
                evidence="Amended contract",
            ),
            **kw,
        )

    def invoice_fields(self, a, **kw):
        x = self.extra(a)["calculation"]
        observations = dict(
            invoice="B-015",
            received=self.date(-1),
            issued=self.date(-2),
            due=self.date(10),
            party=x["party"],
            unit=x["unit"],
            bills=x["mbl"],
            currency=x["currency"],
            net=x["net"],
            agreement=x["agreement"],
            rule=x["rule"],
            liability="FOB agreement 3.3",
            free=x["free"],
            free_start=x["free_start"],
            free_end=x["free_end"],
            bands=[
                dict(first=row["date"], rate=row["rate"])
                for row in x["days"]
                if row["status"] == "charge"
            ],
            earliest=x["start"],
            date_source="Availability notification",
            evidence="Checked physical statement 1",
            contact="billing@example.org",
            procedure="https://example.org/rules",
            window=30,
            reply="30 calendar days",
            conformity="Issuer certification",
            contribution="Non-contribution statement",
        )
        if x["regime"] == "nvocc":
            observations.update(original=self.date(-32), upstream="D1")
        if x["flow"] == "import":
            observations.update(port=x["location"])
        if x["free"] == 0:
            observations.update(no_free="Nil free days per terms")
        return dict(observations, **kw)

    def enter(self, a, data):
        self.act(a, "inspect", data)
        return self.extra(a)["inspection"]

    def precheck(self, regime="nvocc", side="AP", start=-50, end=-42):

        self.lane["destination"] = "USLAX"
        self.service = self.sailing()
        j = self.job()
        u = self.ready_unit(self.confirmed(j))
        us = self.add("calendars", calendar("LAX", "US", "America/Los_Angeles"))
        a = self.assess(
            u,
            self.tariff(
                free=2,
                flow="import",
                kind="demurrage",
                start_event="available",
                stop_event="contract",
                location="USLAX",
                calendar=us["id"],
            ),
            regime=regime,
            side=side,
        )
        self.act(a, "anchors", self.changes(start=self.date(start), end=self.date(end)))
        self.confirm(a)
        return a


class DwellTests(DwellCase):
    def test_tiers_working_days_and_arrival_rules(self):
        self.add("time-tariffs", self.rate(steps=[dict(until=2, rate=40)]), 400)
        self.add("time-tariffs", self.rate(currency="JPY"), 400)
        self.add("time-tariffs", self.rate(start_event="available"), 400)
        self.add("time-tariffs", self.rate(location="USHOU"), 400)
        t = self.add(
            "time-tariffs",
            self.rate(
                free=2,
                free_days="working",
                charge_days="calendar",
                include_start=False,
                include_end=False,
            ),
        )
        self.act(t, "review", dict(decision="active", evidence="Self"), 400)
        self.act(
            self.cal,
            "exceptions",
            dict(items=[dict(day="2025-01-06", working=False, reason="Closure")]),
        )
        tariff = DwellTariff.objects.get(pk=t["id"])
        data = daily(
            tariff,
            date(2025, 1, 2),
            date(2025, 1, 13),
            [dict(start="2025-01-09", end="2025-01-09", reason="Gate blocked")],
        )
        self.assertEqual(
            [x["status"] for x in data["days"]],
            [
                "outside",
                "free",
                "closed",
                "closed",
                "closed",
                "free",
                "charge",
                "exempt",
                "charge",
                "charge",
                "charge",
                "outside",
            ],
        )
        self.assertEqual(data["total"], "108.32")
        self.assertEqual(data["next_charge"], "2025-01-08")
        self.assertEqual(data["last_charge"], "2025-01-12")
        self.assertEqual(data["free_end"], "2025-01-07")
        self.assertEqual(daily(tariff, date(2025, 1, 3), date(2025, 1, 3), [])["charge_days"], 0)

    def test_eligibility_overlap_projection_and_live_events(self):
        j = self.job()
        u = self.box(self.confirmed(j))
        self.fill(u)
        t = self.tariff()
        self.assess(u, t, 400)
        self.seal(u)
        self.assess(u, t, 400, regime="nvocc")
        self.assess(u, t, 400, price_date=self.date(-181))
        self.assess(u, self.tariff(party=self.owner_org["id"]), 400)
        self.assess(u, self.tariff(carrier="River"), 400)
        a = self.assess(u, t)
        self.assess(u, t, 400)
        combined = self.tariff(kind="combined")
        self.assess(u, combined, 400)
        self.assess(u, combined, side="AR")
        self.assertFalse(self.extra(a)["calculation"]["actual"])
        project = self.act(a, "project", dict(delay=3))["preview"]
        self.assertFalse(project["next"])
        rows = project["options"][0]["sections"][0]["rows"]
        self.assertEqual(len(rows), 4)
        self.assertGreater(Decimal(rows[2][2].split()[0]), Decimal(rows[0][2].split()[0]))
        self.act(a, "submit", dict(snapshot="x", evidence="No"), 400)
        self.act(u, "reopen", dict(at=self.when(-18), evidence="Permission"), 400)
        self.weigh(u, 2250)
        self.acknowledgments(u)
        self.move(u, "gate", -16)
        actual = self.extra(a)["calculation"]
        self.assertTrue(actual["actual"])
        self.assertEqual(actual["events"]["end"]["evidence"], "gate receipt")
        self.assertEqual(self.call("get", "work/container-fees")["count"], 2)
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", "work/container-fees", status=403)
        self.use(self.owner, self.remote)
        self.call("get", a["link"][1:], status=404)

    def test_reprice_when_calendar_changes_and_zero_charge_close(self):
        j = self.job()
        u = self.ready_unit(self.confirmed(j))
        self.sailed(u, [j])
        self.arrived(u, [j])
        self.tally(u)
        self.advance(j, "delivered")
        self.move(u, "return", 0)
        de = self.add("calendars", calendar("DE", "DE", "Europe/Berlin"))
        a = self.assess(u, self.tariff(location="DEHAM", calendar=de["id"], flow="import", free=4))
        self.advance(j, "closed", 400)
        p = self.proposal(a)
        change = dict(items=[dict(day=self.date(), working=True, reason="Open")])
        self.act(de, "exceptions", change)
        self.act(a, "submit", p, 409)
        self.act(a, "submit", self.proposal(a))
        self.act(de, "exceptions", change)
        self.reviewer()
        self.act(a, "review", dict(decision="approved", evidence="Old"), 409)
        self.act(a, "review", dict(decision="returned", evidence="New calendar"))
        self.author()
        self.confirm(a)
        self.act(de, "exceptions", change)
        self.act(a, "post", dict(evidence="No dues"), 409)
        self.act(a, "reopen", dict(evidence="Recalculate"))
        self.confirm(a)
        self.act(a, "post", dict(evidence="No dues"))
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(self.extra(a)["revision"], 3)
        self.advance(j, "closed")
        self.act(a, "void", dict(evidence="Invalid"), 400)

    def test_split_reversal_dispute_and_reissue(self):
        one, two = self.job(), self.job()
        u = self.ready_unit(self.confirmed(one, two))
        a = self.assess(u, self.tariff(start_event="contract", stop_event="contract"))
        self.act(a, "anchors", self.changes(start_proof=""), 400)
        self.act(a, "anchors", self.changes(start=self.date(1)), 400)
        pause = dict(start=self.date(-6), end=self.date(-6), reason="Authorized")
        self.act(a, "anchors", self.changes(spans=[pause, pause]), 400)
        self.act(a, "anchors", self.changes(spans=[pause]))
        self.confirm(a)
        self.act(a, "post", self.invoice())
        self.act(a, "post", self.invoice(), 400)
        x = self.extra(a)["calculation"]
        self.assertEqual(x["net"], "108.32")
        self.assertEqual(
            list(Charge.objects.values_list("amount", flat=True)), [Decimal("54.16")] * 2
        )
        c = Charge.objects.order_by("-id").first()
        self.call("post", f"charges/{c.pk}/void", dict(reason="Manual"), 400, c.version)
        payment = dict(reference="Transaction1", amount=10, paid_on=self.date())
        self.call("post", f"charges/{c.pk}/pay", payment, 200, c.version)
        claim = dict(
            reference="C1",
            amount="16.50",
            raised=self.date(),
            subject="Unavailable",
            evidence="Record",
        )
        self.act(a, "dispute", claim)
        c.refresh_from_db()
        self.assertTrue(self.call("get", f"charges/{c.pk}")["origin"]["held"])
        holds = {
            row.pk: (value, held) for row, value, held in open_items(self.workspace, c.direction)
        }
        self.assertEqual(holds[c.pk], (Decimal("44.16"), True))
        self.assertEqual(len(holds), 2)
        self.call("post", f"charges/{c.pk}/pay", dict(payment, reference="Txn2"), 400, c.version)
        answer = dict(answered=self.date(), reduction="8.01", evidence="Credit 99")
        self.act(a, "resolve", answer, 400)
        self.reviewer()
        self.act(a, "resolve", answer, 400)
        self.assertFalse(Charge.objects.filter(state="void").exists())
        self.call(
            "post",
            f"charges/{c.pk}/reverse",
            dict(payment=c.payments.get().pk, reason="Corrected"),
            200,
            c.version,
        )
        self.act(a, "extend", dict(through=self.date(42), evidence="Written agreement"))
        self.assertTrue(FeeDispute.objects.get().extensions)
        self.act(a, "resolve", answer)
        self.author()
        self.assertEqual(Charge.objects.filter(state="void").count(), 2)
        self.confirm(a)
        self.act(a, "post", self.invoice(invoice="B-016"))
        self.assertEqual(self.extra(a)["calculation"]["net"], "100.31")
        self.assertEqual(
            list(
                Charge.objects.filter(state="invoiced")
                .order_by("shipment")
                .values_list("amount", flat=True)
            ),
            [Decimal("50.16"), Decimal("50.15")],
        )
        self.assertEqual(len(self.view(a)["downloads"]), 2)
        self.assertEqual(Assessment.objects.get().shares.count(), 4)
        self.act(a, "dispute", claim, 400)
        self.assertEqual(len(self.view(a)["content"]["prints"]), 1)

    def test_us_import_invoice_review_and_filing_window(self):
        a = self.precheck()
        data = self.invoice_fields(a)
        self.act(a, "post", data, 400)
        for key, changes in [
            ("contribution", dict(contribution="")),
            ("issue_by", dict(party_correction="Incorrect party")),
            ("issue_by", dict(original=self.date(-33))),
            ("window", dict(window=29)),
            ("earliest", dict(earliest=self.date(-51))),
        ]:
            with self.subTest(key=key):
                review = self.enter(a, dict(data, **changes))
                self.assertIn(key, review["issues"])
                self.assertTrue(review["held"])
                self.assertFalse(Charge.objects.exists())
        clean = self.enter(a, data)
        self.assertFalse(clean["issues"])
        self.assertEqual(clean["edition"], 6)
        decision = dict(inspection=clean["signature"], evidence="Checked originals")
        self.act(a, "post", decision, 400)
        self.reviewer()
        self.act(a, "post", decision)
        self.author()
        bill = self.extra(a)["invoice"]
        self.assertEqual(bill["dispute_by"], self.date(28))
        self.assertEqual(bill["issue_by"], self.date(-2))
        self.act(a, "extend-window", dict(through=self.date(58), evidence="Notice"))
        self.act(
            a,
            "dispute",
            dict(
                reference="Dispute",
                raised=self.date(-1),
                amount=12,
                subject="Queue",
                evidence="Filed",
            ),
        )
        self.reviewer()
        self.act(
            a,
            "resolve",
            dict(
                answered=str(today(Assessment.objects.get())),
                reduction=0,
                evidence="Denied by provider",
            ),
        )
        self.assertEqual(self.extra(a)["state"], "posted")
