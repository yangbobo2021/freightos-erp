# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Calendar interpretation uses the office date. A previous equal-length period is never a prior calendar month."""

import re
from calendar import monthrange
from datetime import date, timedelta

from rest_framework.exceptions import ValidationError


def month(day, step):
    index = day.year * 12 + day.month - 1 + step
    year, index = divmod(index, 12)
    return date(year, index + 1, 1)


def month_end(start):
    return start.replace(day=monthrange(start.year, start.month)[1])


def parse(q, text):
    today = q.day
    one = timedelta(days=1)
    ranges = []
    first = today.replace(day=1)
    week = today - timedelta(days=today.weekday())
    quarter = first.replace(month=(first.month - 1) // 3 * 3 + 1)
    year = first.replace(month=1)
    aliases = [
        (r"今天|今日|\btoday\b", today, today),
        (r"昨天|昨日|\byesterday\b", today - one, today - one),
        (r"本周|这周|\bthis week\b", week, today),
        (r"上周|上星期|\blast week\b", week - 7 * one, week - one),
        (r"本月|这个月|当月|\bthis month\b|\bmtd\b", first, today),
        (r"上个?月|\blast month\b|\bprevious month\b", month(first, -1), first - one),
        (r"本季|这个季度|\bthis quarter\b", quarter, today),
        (r"上季|上个季度|\blast quarter\b", month(quarter, -3), quarter - one),
        (r"本年|今年|\bthis year\b|\bytd\b", year, today),
        (r"去年|上年|\blast year\b", year.replace(year=year.year - 1), year - one),
    ]
    if re.search(
        r"同比|去年同期|同期|上上|下下|前年|明年|下个月|下月|下周|半年度?|Q[1-4]\b|year.over.year|\byoy\b|same period|next (?:year|month|week)|(?:\d+|[一二两三四五六七八九十几]+)\s*(?:个月|周|个?季度|months?|weeks?|years?)|[一二两三四五六七八九十几]+\s*天",
        text,
        re.I,
    ):
        raise ValidationError(q.t("请用起止日期明确期间。", "Specify start and end dates."))
    for phrase, a, b in aliases:
        if re.search(phrase, text, re.I):
            ranges.append((a, b))
    try:
        for n in re.findall(
            r"(?:近|过去|最近|last\s+|past\s+)\s*(\d{1,5})\s*(?:天|days?)", text, re.I
        ):
            ranges.append((today - (int(n) - 1) * one, today))
        calendar_dates = re.findall(r"(?<!\d)(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})(?!\d)", text)
        if calendar_dates:
            if len(calendar_dates) > 2:
                raise ValueError
            if len(calendar_dates) == 2 and not re.search(
                r"(?:至|到|~|—|–|\bto\b|\bthrough\b| - )", text, re.I
            ):
                raise ValueError
            days = [date(*map(int, parts)) for parts in calendar_dates]
            ranges.append((days[0], days[-1]))
        else:
            years = list(re.finditer(r"(?<!\d)(\d{4})年(?!\s*\d)", text))
            for year_match in years:
                y = int(year_match[1])
                ranges.append((date(y, 1, 1), date(y, 12, 31)))
            for y, m in re.findall(r"(?<!\d)(\d{4})(?:-|年)(\d{1,2})月?(?!\d)", text):
                left = date(int(y), int(m), 1)
                ranges.append((left, month_end(left)))
            if not re.search(r"\d{4}(?:-|年)\d", text):
                for m in re.findall(r"(?<!\d)(\d{1,2})月", text):
                    left = first.replace(month=int(m))
                    ranges.append((left, month_end(left)))
    except (OverflowError, ValueError) as exc:
        raise ValidationError(
            q.t("无法识别查询日期，请核实日历日期。", "Check the calendar dates in your query.")
        ) from exc
    if len(ranges) > 1:
        raise ValidationError(
            q.t("请先选一个期间，也可以分两次查询。", "Choose one date range at a time.")
        )
    if ranges:
        start, end = ranges[0]
        if end < start or (end - start).days > 365:
            raise ValidationError(
                q.t("请选择连续的 1 到 366 天。", "Select 1–366 consecutive days.")
            )
        return {"from_on": start.isoformat(), "through": end.isoformat()}
    if re.search(
        r"\d+\s*(?:年|个月|周|天|季度|months?|weeks?|years?)|(?<!\d)\d{4}(?!\d)|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b",
        text,
        re.I,
    ):
        raise ValidationError(q.t("请用起止日期明确期间。", "Specify start and end dates."))
    return {}
