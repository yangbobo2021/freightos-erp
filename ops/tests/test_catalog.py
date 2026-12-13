# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare each office measure with a fresh read through the report URL."""

from unittest.mock import patch

from ops.metrics.views import REPORTS
from ops.models import Role

from . import test_questions as questions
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
