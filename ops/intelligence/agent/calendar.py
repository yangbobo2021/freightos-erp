# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Calendar expressions are resolved locally against a single office-local date."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from unicodedata import normalize

from .context import WEEKDAYS

DAY = timedelta(days=1)
OFFSET = {
    "今天": 0,
    "今日": 0,
    "今儿": 0,
    "today": 0,
    "明天": 1,
    "明日": 1,
    "tomorrow": 1,
    "后天": 2,
    "大后天": 3,
    "昨天": -1,
    "昨日": -1,
    "yesterday": -1,
    "day after tomorrow": 2,
}
WEEK = {name.lower(): i for i, name in enumerate(WEEKDAYS)}
NUMBERS = "零一二三四五六七八九"
NUMBER = (
    r"(?:\d{1,4}|[一二两三四五六七八九十]{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)"
)
DURATION = re.compile(
    rf"(?:(?:从)?(?P<anchor>今天|今日|明天|明日)(?:起|开始|算起)?[，, ]*)?"
    rf"(?:(?:未来|接下来(?:的)?|往后|今后|之后|连续|最近的?|近|next |coming |upcoming |following )"
    rf"\s*(?P<count>{NUMBER})\s*(?:个)?(?P<unit>自然日|天|日|周|days?\b|weeks?\b))"
)
AFTER = re.compile(rf"(?:({NUMBER})\s*天(?:之)?后|in ({NUMBER}) days?\b)")
WEEKDAY = (
    r"(?:(?:本|今|这|下下?|上)?(?:个)?(?:周|星期|礼拜)[一二三四五六日天]|(?:(?:this|next|last) )?(?:"
    + "|".join(WEEK)
    + r")\b)"
)
ISO = r"(?<!\d)(?:\d{4}[-/.年])?\d{1,2}[-/.月]\d{1,2}(?:日|号)?(?!\d)"
POINT = re.compile(ISO + "|" + WEEKDAY + "|" + "|".join(sorted(OFFSET, key=len, reverse=True)))
PERIOD = re.compile(r"(?:[这本下上](?:个)?(?:星期|周|月)|(?:this|next|last) (?:week|month)\b)")
JOIN = re.compile(r"\s*(?:起?到|至|~|—|–|-|through|to|until)\s*")
AWAY = re.compile(
    r"请假|休假|调休|休息|不在岗|不在办公室|不上班|没空|不能上班|不能到岗|不在公司|出差|"
    r"\b(?:off|on leave|vacation|away|absent|unavailable|out of (?:the )?office)\b"
)
CLEAR = re.compile(
    r"(?:取消|撤销|清除|不考虑|去掉|移除|不再|不)(?:这次|之前的|原来|原定|周[一二三四五六日天]的?)?(?:请假|休假|假设|调休)|照常上班|正常上班|恢复原计划|"
    r"\b(?:cancel|remove|ignore|clear|drop) (?:my |the )?(?:absence|leave|day off|assumption)\b|back to (?:the )?original plan"
)
UNSUPPORTED = re.compile(
    r"工作日|节假日|法定假|营业日|每(?:天|周|月)|季度|今年|去年|明年|上半月|下半月|小时内|今晚|上午|下午|早上|晚上|"
    r"周末|月底|月初|明早|明晚|中午|凌晨|后半夜|上旬|中旬|下旬|分钟前|分钟内|"
    r"\b(?:working days?|business days?|holidays?|weekdays|weekends?|each week|every|quarter|year|morning|afternoon|tonight|evening)\b"
)
UNBOUND = re.compile(
    rf"{NUMBER}\s*(?:个)?(?:自然日|天|日|号|个月|月|周|星期|小时|分钟|点|时|年)|"
    r"\d{1,2}:\d{2}|未来几天|接下来几天|这几天|今天以前|以来|之前|之后|以外|"
    r"\b(?:few days|[0-9]+ (?:weeks?|days?|months?|minutes?|hours?)|"
    r"january|february|march|april|may \d|june|july|august|september|october|november|december)\b"
)


class Unclear(ValueError):
    """Do not discard an unsupported calendar condition or manufacture a working day."""


@dataclass(frozen=True)
class Dates:
    start: date | None = None
    end: date | None = None
    away: date | None = None
    clear: bool = False

    def terms(self):
        return dict(from_on=str(self.start), through=str(self.end)) if self.start else {}


def words(text):
    return normalize("NFKC", text).lower().strip()


def number(text):
    if text.isdecimal():
        return int(text)
    if text.isascii():
        return "zero one two three four five six seven eight nine ten".split().index(text)
    text = text.replace("两", "二")
    if len(text) == 1 and text in NUMBERS:
        return NUMBERS.index(text)
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", text):
        tens, units = text.split("十")
        return 10 * NUMBERS.index(tens or "一") + NUMBERS.index(units or "零")
    raise Unclear()


def point(token, today):
    if token in OFFSET:
        return today + OFFSET[token] * DAY
    if token[0].isdigit():
        parts = [int(p) for p in re.findall(r"\d+", token)]
        if len(parts) == 2:
            parts.insert(0, today.year)
        try:
            return date(*parts)
        except ValueError as error:
            raise Unclear() from error
    weekday = (
        WEEK[token.split()[-1]]
        if token.isascii()
        else "一二三四五六日".index(token[-1].replace("天", "日"))
    )
    diff = weekday - today.weekday()
    if token.startswith(("下下",)):
        diff += 14
    elif token.startswith(("下", "next ")):
        diff += 7
    elif token.startswith(("上", "last ")):
        diff -= 7
    elif not token.startswith(("本", "这", "今", "this ")):
        diff %= 7
    return today + diff * DAY


def period(token, today):
    offset = (
        1 if token.startswith(("下", "next")) else -1 if token.startswith(("上", "last")) else 0
    )
    if token.endswith(("月", "month")):
        y, m = divmod(today.year * 12 + today.month - 1 + offset, 12)
        return date(y, m + 1, 1), date(y, m + 1, calendar.monthrange(y, m + 1)[1])
    monday = today + (7 * offset - today.weekday()) * DAY
    return monday, monday + 6 * DAY


def resolve(text, today):
    text = words(text)
    if UNSUPPORTED.search(text):
        raise Unclear()
    clear = bool(CLEAR.search(text))
    if clear:
        text = CLEAR.sub(" ", text)
        if AWAY.search(text):
            raise Unclear()
    away = None
    start = end = None
    # Consume durations before single days so "从明天开始未来三天" has one anchor.
    if hit := DURATION.search(text):
        days = number(hit["count"]) * (7 if hit["unit"].startswith(("周", "week")) else 1)
        if days < 1 or days > 90 or hit[0].startswith(("近", "最近")):
            raise Unclear()
        start = today + OFFSET.get(hit["anchor"], 0) * DAY
        rest = text[: hit.start()] + " " + text[hit.end() :]
        if DURATION.search(rest):
            raise Unclear()
        anchor = re.search(r"(?:starting |from )(today|tomorrow)", rest)
        if anchor:
            start = today + OFFSET[anchor[1]] * DAY
            rest = rest[: anchor.start()] + rest[anchor.end() :]
        end = start + (days - 1) * DAY
        text = rest
    if hit := AFTER.search(text):
        if start:
            raise Unclear()
        start = end = today + number(hit[1] or hit[2]) * DAY
        text = text[: hit.start()] + " " + text[hit.end() :]
    points = list(POINT.finditer(text))
    if AWAY.search(text) and not clear:
        if len(points) != 1:
            raise Unclear()
        away = point(points.pop()[0], today)
        if away < today:
            raise Unclear()
    if points:
        if start or len(points) > 2:
            raise Unclear()
        start = end = point(points[0][0], today)
        if len(points) == 2:
            join = text[points[0].end() : points[1].start()].strip()
            end = point(points[1][0], today)
            if not JOIN.fullmatch(join) and not (
                join in ("和", "及", "and") and end - start == DAY
            ):
                raise Unclear()
    remaining = POINT.sub(" ", text)
    other = PERIOD.findall(remaining)
    if other:
        if start or len(other) != 1:
            raise Unclear()
        start, end = period(other[0], today)
    if UNBOUND.search(PERIOD.sub(" ", remaining)):
        raise Unclear()
    if start and not 0 <= (end - start).days < 90:
        raise Unclear()
    return Dates(start, end, away, clear)
