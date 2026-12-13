# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Period labels have business meaning independent of the day CI happens to run."""

from datetime import date

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from ops.questions.periods import parse


class ReportDates(SimpleTestCase):
    day = date(2026, 1, 1)

    def t(self, zh, en):
        return en

    def test_explicit_quarters_leap_months_and_relative_year_boundaries(self):
        for text, start, end in [
            ("Q1 2024", "2024-01-01", "2024-03-31"),
            ("2025年第3季度", "2025-07-01", "2025-09-30"),
            ("2025年第四季度", "2025-10-01", "2025-12-31"),
            ("2026Q2", "2026-04-01", "2026-06-30"),
            ("February 2024", "2024-02-01", "2024-02-29"),
            ("Feb 29, 2024 to 1 Mar 2024", "2024-02-29", "2024-03-01"),
            ("2024-11 to 2025-01", "2024-11-01", "2025-01-31"),
            ("2025年1月3日至2025年4月1日", "2025-01-03", "2025-04-01"),
            ("in 2024", "2024-01-01", "2024-12-31"),
            ("上季度", "2025-10-01", "2025-12-31"),
            ("本周", "2025-12-29", "2026-01-01"),
            ("last week", "2025-12-22", "2025-12-28"),
            ("上个月", "2025-12-01", "2025-12-31"),
            ("last 30 days", "2025-12-03", "2026-01-01"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse(self, text), dict(from_on=start, through=end))

    def test_a_route_connector_cannot_join_unrelated_dates_and_invalid_ranges_do_not_default(self):
        for text in (
            "Shipments on 2026-01-02 or 2026-01-03 from PVG to LAX",
            "2025-02-28 和 2025-03-01 上海到汉堡票量",
            "Q2",
            "Q4 2025 or Q3 2025",
            "2025年2月29日",
            "February 30, 2025",
            "last 0 days",
            "近367天",
            "过去两个月",
            "Q2 2024 vs this quarter",
            "上月和2025年",
            "last May",
            "2025-03-01 to 2025-01-01",
            "2025-02-304",
            "2024年第一季度和2024年第二季度",
        ):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                parse(self, text)
