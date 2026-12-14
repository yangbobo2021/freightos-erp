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


NAMES = "January February March April May June July August September October November December".lower().split()
MONTHS = {k: i for i, n in enumerate(NAMES, 1) for k in (n, n[:3])}
MONTHS["sept"] = 9
MONTH = r"(?<![a-z])(" + "|".join(MONTHS) + r")\.?(?![a-z])"
QUARTER = {"一": 1, "二": 2, "三": 3, "四": 4}
JOIN = re.compile(r"\s*(?:至|到|~|—|–|to|through|until|[-])\s*", re.I)
UNPARSED = re.compile(
    r"同比|同期|上上|下下|前年|明年|下个?月|下周|下季|半年度?|中旬|上旬|下旬|年初|年末|月初|月末|月底|季度末|"
    r"(?<![a-z])Q[0-9]|year.over.year|\byoy\b|same period|next (?:year|month|week|quarter)|"
    r"(?:\d+|[一二两三四五六七八九十几]+)\s*(?:年|月|周|天|日|个月|个?季度|days?|months?|weeks?|years?)|"
    r"(?<!\d)\d{4}(?!\d)|(?<!\d)\d{1,2}[/.-]\d{1,2}(?!\d)|\b(?:" + "|".join(NAMES) + r")\b",
    re.I,
)


def calendar_month(y, m):
    start = date(int(y), int(m), 1)
    return start, month_end(start)


def calendar_quarter(y, n):
    if n in QUARTER:
        n = QUARTER[n]
    start = date(int(y), int(n) * 3 - 2, 1)
    return start, month_end(month(start, 2))


def on_day(y, m, d):
    value = date(int(y), int(m), int(d))
    return value, value


def recognize(q, text, *, forward=False):
    """Return a single bounded range and text with its date phrases removed.

    Match longer forms first. A second date only forms a range if the text
    *between those two dates* is a connector. The "to" of a lane never counts.
    """
    today = q.day
    one = timedelta(days=1)
    ranges = []
    first = today.replace(day=1)
    week = today - timedelta(days=today.weekday())
    quarter = first.replace(month=(first.month - 1) // 3 * 3 + 1)
    year = first.replace(month=1)
    masked = re.sub(
        r"(本月|本周|本季度?|今年|本年|这个月)(?:至今|到今天|至今日|到今日|至今天)", r"\1", text
    )
    masked = re.sub(r"\b(month|week|year|quarter) to date\b", r"this \1", masked, flags=re.I)
    text = masked

    def take(pattern, compute, kind="period"):
        nonlocal masked

        def mark(hit):
            start, end = compute(*hit.groups())
            ranges.append((hit.start(), hit.end(), start, end, kind))
            return " " * len(hit[0])

        masked = re.sub(pattern, mark, masked, flags=re.I)

    aliases = [
        (r"今天|今日|\btoday\b", today, today),
        (r"昨天|昨日|\byesterday\b", today - one, today - one),
        (r"本周|这周|本星期|这个星期|本礼拜|\bthis week\b|\bwtd\b", week, today),
        (r"上个?周|上个?星期|\b(?:last|previous) week\b", week - 7 * one, week - one),
        (r"本月|这个?月|当月|\bthis month\b|\bmtd\b", first, today),
        (r"上个?月|\blast month\b|\bprevious month\b", month(first, -1), first - one),
        (r"本季度?|这个?季度?|\bthis quarter\b|\bqtd\b", quarter, today),
        (r"上个?季度?|\b(?:last|previous) quarter\b", month(quarter, -3), quarter - one),
        (r"本年|今年|\bthis year\b|\bytd\b", year, today),
        (r"去年|上年|\b(?:last|previous) year\b", year.replace(year=year.year - 1), year - one),
    ]

    if forward:
        tomorrow = today + one
        later = today + 2 * one
        aliases.extend(
            [
                (r"明天|明日|\btomorrow\b", tomorrow, tomorrow),
                (r"后天|后日", later, later),
                (
                    r"下个?(?:周|星期)(?![一二三四五六日天1-7末])|\bnext week\b",
                    week + 7 * one,
                    week + 13 * one,
                ),
                (
                    r"下个?月(?![初末底中上下一二三四五六七八九十\d])|\bnext month\b",
                    month(first, 1),
                    month(first, 2) - one,
                ),
            ]
        )

    try:
        if re.search(r"上上|下下|同比|同期|year.over.year|same period", text, re.I):
            raise ValueError
        if forward:
            take(
                r"(?:未来|接下来|(?:the )?next\s+)\s*(\d{1,5})\s*(?:天|days?\b)",
                lambda n: (today, today + (int(n) - 1) * one),
            )
            take(r"\b(?:the )?day after tomorrow\b", lambda: (later, later))
        for pattern, a, b in aliases:
            take(pattern, lambda a=a, b=b: (a, b))
        take(
            r"(?:最近|近|过去|last\s+|past\s+)\s*(\d{1,5})\s*(?:天|days?)",
            lambda n: (today - (int(n) - 1) * one, today),
        )
        take(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", on_day, "day")
        take(r"(?<!\d)(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})(?:日|号)?(?!\d)", on_day, "day")
        take(
            MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)",
            lambda n, d, y: on_day(y, MONTHS[n.lower()], d),
            "day",
        )
        take(
            r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+" + MONTH + r",?\s+(\d{4})(?!\d)",
            lambda d, n, y: on_day(y, MONTHS[n.lower()], d),
            "day",
        )
        take(
            r"(?<![\da-z])Q([1-4])(?:\s+of\s+|[-\s]*)(\d{4})(?!\d)",
            lambda n, y: calendar_quarter(y, n),
        )
        take(r"(?<!\d)(\d{4})(?:年|[-\s]*)Q([1-4])(?!\d)", calendar_quarter)
        take(r"(?<!\d)(\d{4})年\s*第?([1-4一二三四])季度?", calendar_quarter)
        take(
            MONTH + r"\s+(?:of\s+)?(\d{4})(?!\d)",
            lambda n, y: calendar_month(y, MONTHS[n.lower()]),
            "month",
        )
        take(
            r"(?<!\d)(\d{4})\s+" + MONTH, lambda y, n: calendar_month(y, MONTHS[n.lower()]), "month"
        )
        take(r"(?<!\d)(\d{4})年\s*(\d{1,2})月(?!\d)", calendar_month, "month")
        take(r"(?<!\d)(\d{4})-(\d{1,2})(?![\d/-])", calendar_month, "month")
        take(
            r"(?<!\d)(\d{4})年(?!\s*\d)|\b(?:in|year|for)\s+(\d{4})(?![\d/-])",
            lambda a, b: (date(int(a or b), 1, 1), date(int(a or b), 12, 31)),
        )
        take(r"(?<!\d)(\d{1,2})月(\d{1,2})(?:日|号)", lambda m, d: on_day(today.year, m, d), "day")
        take(r"(?<!\d)(\d{1,2})月(?!\s*\d)", lambda m: calendar_month(today.year, m), "month")
    except (OverflowError, ValueError) as exc:
        raise ValidationError(
            q.t("无法识别查询日期，请核实日历日期。", "Check the calendar dates in your query.")
        ) from exc
    if UNPARSED.search(masked) or re.search(
        r"下个?(?:星期|周)|未来|明日|明天|后天|后日|明早|明晚|\b(?:tomorrow|next (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
        masked,
        re.I,
    ):
        raise ValidationError(q.t("请用起止日期明确期间。", "Specify start and end dates."))
    if not ranges:
        return {}, text
    ranges.sort()
    a, b, start, end, kind = ranges[0]
    if len(ranges) > 1:
        c, d, _, final, other = ranges[1]
        if (
            len(ranges) != 2
            or kind not in ("day", "month")
            or other != kind
            or not JOIN.fullmatch(text[b:c])
        ):
            raise ValidationError(
                q.t("请先选一个期间，也可以分两次查询。", "Choose one date range at a time.")
            )
        end = final
        masked = masked[:a] + " " * (d - a) + masked[d:]
    if end < start or (end - start).days > 365 or start.year <= 1 or end.year >= 9999:
        raise ValidationError(q.t("请选择连续的 1 到 366 天。", "Select 1–366 consecutive days."))
    return {"from_on": start.isoformat(), "through": end.isoformat()}, masked.strip()


def parse(q, text, *, forward=False):
    return recognize(q, text, forward=forward)[0]
