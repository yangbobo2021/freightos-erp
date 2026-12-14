# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare each office measure with a fresh read through the report URL."""

from unittest.mock import patch

from ops.metrics.views import REPORTS
from ops.models import Role
from scripts.measure_catalog import roles

from . import test_questions as questions
from .air import GroundCase
from .test_collection import FollowCase


def choice(report, n=0, **overrides):
    return dict(
        dict(
            report=report.key,
            metric=report.measures[n % len(report.measures)].key,
            by=tuple(report.dates)[n % len(report.dates)],
            group=report.dimensions[n % len(report.dimensions)],
            period="ahead" if report.future else "rolling",
        ),
        **overrides,
    )


REPORT = {r.key: r for r in REPORTS}


class CatalogCase(questions.Ask, FollowCase):
    checked = questions.Reporting.checked

    def pick(self, selection, previous=None, status=200, **fields):
        payload = dict(selection=selection, purpose="metric", **fields)
        if previous:
            payload["context"] = previous["proof"]["context"]
        return self.call("post", "assist", payload, status)


class MetricChoice(CatalogCase):
    def test_office_dictionary_matches_every_reader_and_excludes_field_roles(self):
        for role in Role:
            with self.subTest(role=role):
                self.use(self.member(role, "catalog_" + role), self.workspace)
                available = [report for report in REPORTS if role in roles(report)]
                if not available:
                    self.call("get", "performance", dict(meta=1), status=403)
                    continue
                reply = self.call("get", "performance", dict(meta=1))
                self.assertEqual(reply["reports"], [r.metadata() for r in available])
                if role == Role.SERVICE:
                    self.assertIn(REPORT["cases"], available)
                    self.assertNotIn(REPORT["profit"], available)
                if role == Role.FINANCE:
                    self.assertIn(REPORT["profit"], available)

    @patch("ops.assistant.model_response")
    def test_choose_by_role_and_check_explicit_scope_before_running(self, provider):
        first = self.ask("本月票量")
        meta = self.call("get", "performance", dict(meta=1))["reports"]
        self.assertEqual(meta, [r.metadata() for r in REPORTS])
        data = choice(REPORT["postings"], metric="cash_AR")
        self.pick(data, mode="openai", status=403)
        self.pick(data, shipment=self.jobs[0]["id"], status=400)
        self.pick(data, question="本月应付", status=400)
        self.pick(data, self.ask(self.jobs[0]["number"] + "应收"), status=400)
        for item in (
            None,
            [],
            "",
            {},
            *[
                dict(data, **{k: v})
                for k, v in (
                    ("period", "keep"),
                    ("group", 1),
                    ("metric", "volume.jobs"),
                    ("metric", []),
                    ("group", "region"),
                    ("by", "etd"),
                    ("currency", "USD"),
                    ("period", "yesterday"),
                    ("from_on", self.date()),
                    ("period", "range"),
                )
            ],
        ):
            self.pick(item, status=400)
        self.use(self.member(Role.OPS), self.workspace)
        available = {r["key"] for r in self.call("get", "performance", dict(meta=1))["reports"]}
        self.assertIn("flights", available)
        self.assertFalse(available & {"profit", "postings", "aging", "advice"})
        self.pick(data, status=403)
        self.pick(choice(REPORT["volume"]), first, status=403)
        self.checked(self.pick(choice(REPORT["volume"])), "2")
        provider.assert_not_called()

    def test_keep_filters_while_changing_metric_or_date_and_repeat_with_new_data(self):
        first = self.ask("近30天客户“" + self.party + "”的海运票量")
        base = self.checked(first, "2")
        selected = choice(
            REPORT["volume"], metric="jobs", by="created", group="destination", period="keep"
        )
        answer = self.pick(selected, first)
        values = self.checked(answer, "2")
        for k in ("from_on", "through", "f_customer", "f_mode"):
            self.assertEqual(values[k], base[k])
        self.assertEqual(values["group"], "destination")
        self.pick(choice(REPORT["flights"]), answer, 400)
        self.checked(self.pick(choice(REPORT["flights"])))
        custom = dict(selected, period="range", from_on=self.date(-2), through=self.date(-1))
        past = self.pick(custom, answer)
        values = self.checked(past, "0")
        self.assertEqual(values["from_on"], self.date(-2))
        self.assertEqual(values["through"], self.date(-1))
        self.assertEqual(values["f_customer"], base["f_customer"])
        self.pick(dict(custom, through=self.date(-3)), status=400)
        self.pick(dict(custom, from_on="2026-02-31"), status=400)
        self.create(
            "shipments",
            dict(
                customer=self.customer["id"],
                origin="CNSHA",
                destination="DEHAM",
                mode="ocean",
                equipment="20GP",
                quantity=1,
            ),
        )
        newer = self.pick(selected, answer)
        self.checked(newer, "3")
        self.assertIn("来源已变化", newer["answer"])
        self.checked(self.ask("换成上月", newer), "0")

    def test_currency_clarification_survives_metric_and_date_changes(self):
        self.issue()
        self.issue(ref="EUR1", currency="EUR")
        selected = choice(REPORT["aging"], metric="balance", period="today")
        mixed = self.pick(selected)
        self.assertEqual(set(mixed["proof"]["options"]), {"USD", "EUR"})
        self.assertEqual(mixed["proof"]["preset"]["metric"], "balance")
        restricted = self.ask("USD", mixed)
        self.assertEqual(self.checked(restricted)["currency"], "USD")
        next_choice = choice(REPORT["postings"], metric="cash_AR", period="week")
        changed = self.pick(next_choice, restricted)
        self.assertEqual(self.checked(changed)["currency"], "USD")
        self.pick(choice(REPORT["volume"]), changed, status=400)
        self.pick(dict(selected, period="ahead"), status=400)


class CatalogGrid(CatalogCase):
    """A separate workspace scenario per batch preserves normal request limits."""


def check_batch(report, start, stop):
    def run(self):
        self.bank(self.issue(), "40.20")
        for n in range(start, stop):
            selection = choice(report, n)
            with self.subTest(**selection):
                result = self.pick(selection, lang="zh" if n % 2 else "en")
                self.assertEqual(result["mode"], "local")
                values = self.checked(result)
                for key in ("report", "metric", "by", "group"):
                    self.assertEqual(values[key], selection[key])
                self.assertEqual(values["from_on"], self.date(0 if report.future else -29))
                self.assertEqual(values["through"], self.date(29 if report.future else 0))

    return run


for report in REPORTS:
    length = max(len(report.measures), len(report.dimensions), len(report.dates))
    for offset in range(0, length, 20):
        setattr(
            CatalogGrid,
            f"test_{report.key}_{offset}",
            check_batch(report, offset, min(length, offset + 20)),
        )


class Names(CatalogCase):
    def test_ambiguous_names_need_a_choice_in_each_language(self):
        self.issue()
        duplicate = self.ask("指标“期末未核销”")
        self.assertEqual(
            duplicate["proof"]["options"], ["应收账龄 · 期末未核销", "应付账龄 · 期末未核销"]
        )
        self.assertNotIn("report", duplicate["proof"])
        self.checked(self.ask(duplicate["proof"]["options"][0], duplicate), "165.78")
        self.checked(self.ask(duplicate["proof"]["options"][1], duplicate), "0.00")
        first = self.ask("近30天票量")
        multiple = self.ask('Measure "On-time departures"', first, lang="en")
        views = {
            self.checked(self.ask(title, multiple))["report"]
            for title in multiple["proof"]["options"]
        }
        self.assertEqual(views, {"flights", "service"})
        prior = self.pick(choice(REPORT["advice"], group="owner"), lang="en")
        conflict = self.ask("By Decision", prior, lang="en")
        self.assertEqual(
            conflict["proof"]["options"], ["Group by Decision", "Date basis: Decision"]
        )
        for caption, field, key in [
            ("Group by Decision", "group", "selection"),
            ("Date basis: Decision", "by", "selected"),
        ]:
            self.assertEqual(self.checked(self.ask(caption, conflict))[field], key)
        self.ask("应付账龄 · 应收核销", status=400)
        self.use(self.member(Role.OPS), self.workspace)
        self.ask("指标“期末未核销”", status=400)
        self.ask("应付账龄 · 期末未核销", status=400)

    def test_bilingual_groups_in_answers_match_the_live_workbook_labels(self):
        from .test_saved import Workbooks

        self.issue(n=-30)
        self.issue("SECOND", -91)
        for lang, expected in (
            ("en", {"1–30 days", "Over 90 days"}),
            ("zh", {"1–30 天", "超过 90 天"}),
        ):
            answer = self.ask("应收账龄 · 期末未核销", lang=lang)
            result = self.ask("按账龄分档", answer, lang=lang)
            labels = {row["label"] for row in result["proof"]["rows"]}
            self.assertEqual(labels, expected)
            scope = self.checked(result)
            book = Workbooks.book(self, self.call("get", "performance", scope), lang)
            try:
                # The complete workbook also includes groups with prior rows only.
                groups = book["Groups" if lang == "en" else "分组"]
                labels_book = {
                    row[0] for row in groups.iter_rows(min_row=3, values_only=True) if row[-2]
                }
                self.assertEqual(labels, labels_book)
            finally:
                book.close()
        party = "Juno | Seatrade"
        self.issue("THIRD", -5, party=party)
        results = self.ask("按往来方", result)
        self.assertIn(party, {r["label"] for r in results["proof"]["rows"]})

    def test_same_report_keeps_the_client_for_group_and_date_captions(self):
        base = self.ask("本月客户“" + self.party + "”的票量")
        for message, column, expected in [
            ("按起运国家或地区", "group", "from_country"),
            ("By Destination country or region", "group", "to_country"),
            ("日期口径：实际离港日", "by", "depart"),
            ("By Latest ETA", "by", "eta"),
            ("按签收日", "by", "deliver"),
        ]:
            base = self.ask(message, base)
            values = self.checked(base)
            self.assertEqual(values["f_customer"], str(self.customer["id"]))
            self.assertEqual(values[column], expected)


def check_titles(items):
    def run(self):
        for title, key, metric in items:
            with self.subTest(title=title):
                result = self.ask(title)
                self.assertEqual(result["mode"], "local")
                values = result["proof"]["report"]["scope"]
                self.assertEqual((values["report"], values["metric"]), (key, metric))

    return run


def titles():
    from ops.boards.forms import pair

    for r in REPORTS:
        for m in r.measures:
            for report, metric in zip(pair(r.title), pair(m.title), strict=True):
                yield report + " · " + metric, r.key, m.key


labels = list(titles())
for offset in range(0, len(labels), 25):
    setattr(
        CatalogGrid, f"test_bilingual_titles_{offset}", check_titles(labels[offset : offset + 25])
    )


class AirExamples(questions.Ask, GroundCase):
    checked = questions.Reporting.checked
    pick = CatalogCase.pick

    def setUp(self):
        super().setUp()
        self.setup_file()
        self.review()
        self.order = self.history([self.flight(at=-12, eta=-2)])
        self.finish(self.order, -11, -2)

    def test_aircraft_departure_sources_remain_air_records_with_booking_party_dimensions(self):
        self.use(self.member(Role.OPS), self.workspace)
        answer = self.pick(
            choice(REPORT["flights"], metric="dep_ontime", group="aircraft"), lang="en"
        )
        self.checked(answer)
        self.assertEqual(answer["proof"]["report"]["sample"], 1)
        self.assertIn("PN001", str(answer["proof"]["records"]))
        self.assertIn(self.order["link"], str(answer["proof"]["records"]))
        self.assertNotIn("Past replies", str(answer["proof"]["records"]))

    def test_booking_acceptance_and_zero_change_counts_have_their_own_evidence(self):
        for report, metric, group in [
            ("air", "confirmed", "booked_by"),
            ("flights", "change", "carrier"),
        ]:
            answer = self.pick(choice(REPORT[report], metric=metric, group=group))
            self.checked(answer)
            self.assertEqual(len(answer["proof"]["records"]), 1)
            self.assertNotIn("历史回执", str(answer["proof"]["records"]))
