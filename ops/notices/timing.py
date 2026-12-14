# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Civil clocks are resolved at the relevant airport, never in the operator's browser."""

import re
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..airports import airports

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
DAY = (
    r"(?P<day>20\d{2}(?:[./年-]\d{1,2}[./月-]\d{1,2}日?|\d{4})"
    r"|\d{1,2}[ -]?(?:" + "|".join(MONTHS) + r")[ -]?20\d{2})"
)
CLOCK = (
    r"(?:(?:T|\s+|(?<=日))(?P<h>\d{1,2})(?:[:时](?P<m>\d{2})分?|(?P<mm>\d{2}))(?::(?P<s>\d{2}))?)?"
)
ZONE = r"(?:\s*(?P<zone>(?:UTC|GMT)?[+-]\d{2}:?\d{2}|UTC|GMT|Z|LT|LOCAL(?: TIME)?|当地时间|本地时间)(?![A-Z\d:+-]))?"
STAMP = re.compile(r"(?<!\d)" + DAY + CLOCK + ZONE + r"(?!\d)", re.I)
ISO = re.compile(r"20\d\d-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:?\d\d)?", re.I)
REGIONAL = re.compile(
    r"^\s*(?:\(?[a-z]{2,5}(?:\)|\b)|[+-]\d|北京时间|上海时间|加州时间|纽约时间)", re.I
)
WORDS = {
    "AT",
    "ON",
    "NEW",
    "TO",
    "AND",
    "ETA",
    "ETD",
    "STD",
    "STA",
    "LAT",
    "FROM",
    "WAS",
    "NOW",
    "OLD",
    "OR",
    "CUT",
    "TIME",
    "VIA",
    "FLIGHT",
    "REVISED",
}


def calendar(text):
    if match := re.fullmatch(r"(\d{1,2})[ -]?([A-Z]{3})[ -]?(20\d{2})", text.upper()):
        return date(int(match[3]), MONTHS.index(match[2]) + 1, int(match[1]))
    if text.isdecimal():
        return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    y, m, d = re.split(r"[./年月-]", text.rstrip("日"))
    return date(int(y), int(m), int(d))


def airport_zone(station):
    name = airports().get(station[-3:], {}).get("time_zone")
    return ZoneInfo(name) if name else None


def station_time(value, station):
    if not value:
        return ""
    return value.astimezone(airport_zone(station)).isoformat(timespec="seconds")


def resolve(civil, zone):
    """PEP 495 permits invalid datetime instances. Use an actual UTC round trip."""
    if civil.tzinfo is not None:
        return civil.astimezone(UTC), ""
    if not zone:
        return None, "zone"
    possible = set()
    for fold in (0, 1):
        candidate = civil.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if candidate.astimezone(zone).replace(tzinfo=None) == civil:
            possible.add(candidate)
    if len(possible) != 1:
        return None, "fold" if possible else "gap"
    return possible.pop(), ""


def manual(text, station):
    if not ISO.fullmatch(text):
        return None, "invalid"
    try:
        # fromisoformat alone accepts non-canonical offset minute values.
        if (off := re.search(r"[+-](\d\d):?(\d\d)$", text)) and (
            int(off[1]) > 14 or int(off[2]) > 59 or (off[1] == "14" and off[2] != "00")
        ):
            return None, "invalid"
        return resolve(datetime.fromisoformat(text.upper()), airport_zone(station))
    except ValueError:
        return None, "invalid"


def read_match(match, tail):
    data = dict(raw=match[0].strip(), day="", time="", zone="", problem="")
    try:
        day = calendar(match["day"])
    except ValueError:
        return dict(data, problem="invalid")
    data["day"] = str(day)
    if not match["h"]:
        return dict(data, problem="time")
    try:
        civil = datetime(
            day.year,
            day.month,
            day.day,
            int(match["h"]),
            int(match["m"] or match["mm"]),
            int(match["s"] or 0),
        )
    except ValueError:
        return dict(data, problem="invalid")
    zone = (match["zone"] or "").upper()
    if zone in ("Z", "GMT", "UTC"):
        civil = civil.replace(tzinfo=UTC)
    elif zone and zone.startswith(("+", "-", "UTC", "GMT")):
        offset = zone.removeprefix("UTC").removeprefix("GMT").replace(":", "")
        hours, minutes = int(offset[1:3]), int(offset[3:])
        if hours > 14 or minutes >= 60 or (hours == 14 and minutes):
            return dict(data, problem="invalid")
        delta = timedelta(hours=hours, minutes=minutes)
        civil = civil.replace(tzinfo=timezone(-delta if offset[0] == "-" else delta))
    elif not zone:
        issue = REGIONAL.match(tail)
        if (issue and issue[0].strip().upper() not in WORDS) or re.match(r"^[:.]\d", tail):
            return dict(data, problem="zone")
        if re.match(r"^\s*(?:am|pm)\b", tail, re.I):
            return dict(data, problem="time")
    data.update(time=civil.isoformat(timespec="seconds"), zone=zone)
    return data


def station(field, flight):
    return flight.destination if field == "arrive" else flight.origin


def as_air(fact, flight):
    if fact["problem"]:
        return fact
    civil = datetime.fromisoformat(fact["time"])
    place = station(fact["key"], flight)
    instant, issue = resolve(civil, airport_zone(place))
    return dict(fact, value=station_time(instant, place), station=place, problem=issue)
