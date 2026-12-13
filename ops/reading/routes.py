# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Route endpoints come from directional evidence, not the order of city mentions."""

import re
from dataclasses import dataclass

from ..airports import NAMES, airport_code
from ..ports import PORTS

PORT_NAMES = {s.lower(): code for code, r in PORTS.items() for s in (r["zh"], r["en"], code)}
AIR_NAMES = {name: iata for iata, name in NAMES.items()}
AIR_NAMES.update(
    {
        "仁川": "ICN",
        "成田": "NRT",
        "羽田": "HND",
        "浦东": "PVG",
        "虹桥": "SHA",
        "樟宜": "SIN",
        "希思罗": "LHR",
        "戴高乐": "CDG",
    }
)


def alternatives(names):
    return "|".join(
        r"(?<![A-Za-z0-9])" + re.escape(s) + r"(?![A-Za-z0-9])" if s.isascii() else re.escape(s)
        for s in sorted(names, key=len, reverse=True)
    )


SURFACE = re.compile(alternatives(PORT_NAMES), re.I)
AIR = re.compile(
    alternatives(AIR_NAMES) + r"|(?<![A-Za-z0-9])(?:[A-Z]{2})?[A-Z]{3}(?![A-Za-z0-9])", re.I
)
ORIGIN = r"POL|起运港|装运港|装货港|始发港|起运机场|始发机场|起飞机场|起运地|始发地|出发地|port of loading|origin(?: airport)?|airport of (?:origin|departure)|departure airport"
DESTINATION = r"POD|目的港|卸货港|卸船港|目的机场|到达机场|目的地|到达地|卸货地|port of discharge|(?:final )?destination(?: airport)?|airport of (?:destination|arrival)|arrival airport"
LABEL = re.compile(
    rf"(?<![A-Za-z])(?:(?P<origin>{ORIGIN})|(?P<destination>{DESTINATION}))\s*(?:改为|变更为|调整为|是|为|is|changed to)?\s*[:=#]?\s*$",
    re.I,
)
CONNECT = re.compile(r"\s*(?:→|➜|⇒|->|=>|至|到|运至|运到|发往|到达|运往|[-/–—]|to)\s*", re.I)
VIA = re.compile(r"\s*[,;(]?\s*(?:via|through|经由|中转|经|途经)\s*[:=]?\s*", re.I)
REFERENCE = re.compile(
    r"(?:[\w./-]*(?:awb|hbl|ref|id|order|invoice|quote|booking|reference|shipment|job)(?: no\.?| number)?|编号|单号)\s*[:=#]?\s*$",
    re.I,
)
NEGATED = re.compile(r"(?:非|不走|不用|取消|不是|not|except|exclude|avoid|without)\s*:?\s*$", re.I)


@dataclass(frozen=True)
class Place:
    start: int
    end: int
    code: str
    label: object


def places(line, air):
    pattern = AIR if air else SURFACE
    for hit in pattern.finditer(line.text):
        a, b = hit.span()
        prefix = line.text[max(0, a - 55) : a]
        label = LABEL.search(prefix)
        if air:
            raw = AIR_NAMES.get(hit[0], hit[0].upper())
            if not label and hit[0].isascii() and not hit[0].isupper() and raw not in NAMES:
                continue
            if line.text.startswith("机场", b):
                b += 2
            code = airport_code(raw[-3:])
            if len(code) != 5 or (len(raw) > 3 and raw != code):
                continue
        else:
            code = PORT_NAMES[hit[0].lower()]
        if label:
            if NEGATED.search(prefix[: label.start()]):
                continue
            line.emit(label.lastgroup, code, a - len(prefix) + label.start(), b)
        yield Place(a, b, code, label.lastgroup if label else "")


def join(text, left, right, pattern):
    if right.start - left.end > 32:
        return False
    return bool(pattern.fullmatch(text, left.end, right.start))


def read(line, air=False):
    stops = list(places(line, air))
    i = 0
    while i < len(stops) - 1:
        first = stops[i]
        last = i
        alternatives = []
        # Consume an entire connected chain. A via-only suffix names an
        # intermediate stop, never the consignee's endpoint.
        has_via = False
        while last + 1 < len(stops):
            a, b = stops[last : last + 2]
            if join(line.text, a, b, CONNECT):
                if last > i and line.text[a.end : b.start].strip() == "/":
                    alternatives.append(a)
                last += 1
            elif (
                last + 2 < len(stops)
                and join(line.text, a, b, VIA)
                and join(line.text, b, stops[last + 2], CONNECT)
            ):
                has_via = True
                last += 2
            else:
                break
        if last == i:
            i += 1
            continue
        end = stops[last]
        i = last + 1
        prefix = line.text[max(0, first.start - 58) : first.start]
        if (
            REFERENCE.search(prefix)
            or NEGATED.search(prefix)
            or first.label == "destination"
            or end.label == "origin"
            or (not has_via and re.search(r"(?:via|经由|途经|中转)\s*$", prefix, re.I))
        ):
            continue
        if first.code == end.code:
            continue
        line.emit("origin", first.code, first.start, first.end)
        for stop in [*alternatives, end]:
            line.emit("destination", stop.code, stop.start, stop.end)
