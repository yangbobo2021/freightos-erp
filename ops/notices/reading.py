# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Find labelled identifiers and time evidence without using new dates as lookup keys."""

import re
import unicodedata

from ..sea.sailing import FIELDS
from .timing import STAMP, read_match

# Avoid picking a bare code from unrelated prose. A cue or a route must occur on the same line.
FLIGHT = r"[A-Z0-9]{2,3}[\s-]?\d{1,5}[A-Z]?"
REF = r"[A-Z0-9][A-Z0-9._/-]{1,47}"
NUMBER = r"\s*(?:(?:number|no\.?|ref(?:erence)?\.?|编号|单号|号)\s*)?[:#=]?\s*"
PATTERNS = {
    "air": {
        "flight": (r"flight|flt|航班|班次", FLIGHT),
        "master": (r"m/?awb|master\s*awb|awb|航空主运单|主运单|主单", r"\d{3}[ -]?\d{8}|" + REF),
        "house": (r"h/?awb|分运单|分单", REF),
        "booking": (r"booking|订舱", REF),
    },
    "ocean": {
        "master": (r"m/?b/?l|master\s*b/?l|主提单|主单", REF),
        "house": (r"h/?b/?l|分提单|分单", REF),
        "unit": (r"container|cntr|集装箱|箱号", r"[A-Z]{4}[ -]?\d{6}[ -]?\d"),
        "voyage": (r"voy(?:age)?\.?|航次", REF),
        "booking": (r"booking|订舱", REF),
    },
}
INDEX = {
    mode: {
        key: re.compile(
            r"(?<![A-Z0-9])(?:"
            + label
            + r")(?![A-Za-z])"
            + NUMBER
            + r"(?P<code>"
            + value
            + r")(?![A-Z0-9])",
            re.I,
        )
        for key, (label, value) in values.items()
    }
    for mode, values in PATTERNS.items()
}
VSL = re.compile(
    r"^(?:(?:current|original|old)\s+|原|当前)?(?:vessel(?: name)?|船名)\s*[:=]\s*([^:;,|，；]{1,100}?)(?=\s*(?:/|\s+voy(?:age)?\b|航次|[,;，；|]|$))",
    re.I,
)
LANE = re.compile(r"(?<![A-Z])([A-Z]{3})\s*(?:to|→|➜|[-/]>?)\s*([A-Z]{3})(?![A-Z])", re.I)
LOOSE = re.compile(r"(?<![A-Z0-9-])(" + FLIGHT + r")(?![A-Z0-9/-])", re.I)
LABELS = {
    "cutoff": r"cut[\s-]?off(?:\s+time)?|LAT|(?:承运|交货|收货)截止(?:时间)?|截关(?:日期|时间)?|截货",
    "depart": r"ETD|STD|(?:estimated\s+)?departure(?:\s+time)?|(?:预计|计划)?(?:起飞|离港|开船)(?:日期|时间)?",
    "arrive": r"ETA|STA|(?:estimated\s+)?arrival(?:\s+time)?|(?:预计|计划)?(?:到达|抵港|到港|落地)(?:日期|时间)?",
}
LABEL = re.compile(
    r"(?<![A-Z])(?:" + "|".join(f"(?P<{k}>{v})" for k, v in LABELS.items()) + r")(?![A-Z])", re.I
)
ACTUAL = re.compile(r"(?:\bactual(?:\s+time\s+of|\s+vessel)?|实际)\s*$", re.I)
PAST = re.compile(
    r"(?:\b(?:old|original|previous|formerly|from|was)\b|原定|此前|变更前|原|从|由)[\s:=(]*$", re.I
)
REVISED = re.compile(
    r"(?:\b(?:revised|new|replacement|updated|now)\b|变更后|新|改配|调整后|改为)[\s:=(]*$", re.I
)
JOIN = re.compile(
    r"^\s*(?:[,)；;，]?\s*)(?:[=-]>|→|to|now|改为|调整(?:至|为)|变更(?:至|为)|推迟(?:至|到)|延至|提前至)\s*[:=]?\s*$",
    re.I,
)
UNCERTAIN = re.compile(
    r"\b(?:TBC|TBA|TBD|subject to|tentative|unconfirmed|option|if|either|or|awaiting|not confirmed|possible|may|might)\b|待定|未确认|待确认|拟议|可能|尚未|取消待|或者|预计将|未定|待复",
    re.I,
)
CANCEL = re.compile(r"\b(?:cancel(?:l?ed|lation)?|suspended|cxl)\b|停航|取消航班|航班取消", re.I)
REPLY = re.compile(
    r"^(?:-{2,}.*(?:original message|原始邮件|转发的邮件)|on .{1,170} wrote:|在.{1,120}写道:)", re.I
)
IGNORE = {
    "AT",
    "ON",
    "WAS",
    "NOW",
    "THE",
    "WITH",
    "OLD",
    "FOR",
    "UPDATE",
    "REVISED",
    "CHANGE",
    "NOTICE",
    "CANCELLED",
    "DELAY",
    "REPLACEMENT",
    "DELAYED",
    "ETA",
    "ETD",
    "NEW",
    "AND",
    "REF",
    "NO",
    "NUMBER",
    "TBA",
    "TBC",
    "TBD",
}
MAX_HITS = 150


def references(mode, line):
    seen = set()

    def emit(key, value, original, context):
        value = value.upper().rstrip(".")
        if key in {"flight", "unit"}:
            value = re.sub(r"[ -]", "", value)
        if mode == "air" and key == "master" and re.fullmatch(r"\d{3}[ -]?\d{8}", value):
            value = value[:3] + "-" + value[-8:]
        if (
            not value
            or value in IGNORE
            or (
                key == "flight"
                and (value.isdigit() or value[:3] in ("ETD", "ETA", "STD", "STA", "UTC"))
            )
        ):
            return
        if (key, value) in seen:
            return
        seen.add((key, value))
        return dict(key=key, value=value, raw=original, replacement=bool(REVISED.search(context)))

    for key, pattern in INDEX[mode].items():
        for hit in pattern.finditer(line):
            if match := emit(key, hit["code"], hit[0], line[: hit.start()]):
                yield match
    if mode == "ocean" and (vessel := VSL.search(line)):
        if hit := emit("vessel", vessel[1].strip(), vessel[0], ""):
            yield hit
    if mode == "air":
        route = LANE.search(line)
        if route:
            yield dict(
                key="route",
                value=route[1].upper() + "-" + route[2].upper(),
                raw=route[0],
                replacement=False,
            )
        if route:
            for hit in LOOSE.finditer(line[: route.start()]):
                if match := emit("flight", hit[1], hit[0], line[: hit.start()]):
                    yield match


def tentative(line):
    # May in a dated receipt is a month, not a conditional verb.
    return UNCERTAIN.search(STAMP.sub("", line) if "may" in line.lower() else line)


def changes(mode, line):
    uncertain = bool(tentative(line))
    if mode == "ocean":
        for key, (_, _, pattern) in FIELDS.items():
            if m := re.match(r"^\s*" + pattern + r"\s*[:=]\s*(.+)$", line, re.I):
                yield dict(
                    key=key,
                    raw=m[1],
                    value=m[1],
                    old=False,
                    problem="uncertain" if uncertain else "",
                )
    labels = list(LABEL.finditer(line))
    for i, label in enumerate(labels):
        if ACTUAL.search(line[: label.start()]):
            continue
        key = label.lastgroup
        if mode == "ocean":
            key = {"depart": "etd", "arrive": "eta"}.get(key, key)
        end = labels[i + 1].start() if i + 1 < len(labels) else len(line)
        text = line[label.end() : min(end, label.end() + 144)]
        items = list(STAMP.finditer(text))
        before_label = line[: label.start()]
        if not items:
            if re.search(r"\d|TBC|TBD|待定", text, re.I):
                yield dict(
                    key=key,
                    raw=text.strip(),
                    old=bool(PAST.search(before_label)),
                    problem="incomplete",
                    day="",
                )
            continue
        shift = len(items) == 2 and JOIN.fullmatch(text[items[0].end() : items[1].start()])
        for j, item in enumerate(items):
            candidate = read_match(item, text[item.end() :])
            old = bool(
                (PAST.search(before_label) and not shift)
                or (j == 0 and shift)
                or PAST.search(text[: item.start()])
            )
            if mode == "ocean" and candidate["day"]:
                candidate.update(value=candidate["day"], problem="")
            if uncertain and not old:
                candidate.update(problem="uncertain")
            yield dict(key=key, old=old, **candidate)


def current_lines(sections, warnings):
    """Keep evidence positions and quotation rules consistent across carrier operations."""
    for i, part in enumerate(sections):
        if part["kind"] == "unread":
            warnings.add("unread")
            continue
        if part.get("truncated"):
            warnings.add("truncated")
        if part.get("engine"):
            warnings.add("scan")
        reply = False
        for n, text in enumerate(part["text"].splitlines(), 1):
            line = unicodedata.normalize("NFKC", text).strip()
            if not line:
                continue
            if REPLY.search(line):
                reply = True
            if reply or line.startswith(">"):
                warnings.add("quoted")
                continue
            if len(line) > 640:
                warnings.add("long")
                continue
            yield line, dict(section=i, line=n, quote=text[:800])


def inspect(sections, mode):
    refs, fields, warnings, alerts = [], [], set(), []
    for line, where in current_lines(sections, warnings):
        for fact in references(mode, line):
            refs.append(dict(**fact, **where))
        for fact in changes(mode, line):
            fields.append(dict(**fact, **where))
        if CANCEL.search(line):
            warnings.add("cancel")
            alerts.append(where)
        if tentative(line):
            warnings.add("uncertain")
        if len(refs) + len(fields) + len(alerts) > MAX_HITS:
            return dict(refs=[], fields=[], alerts=[], warnings=["many"])
    for n, f in enumerate(fields):
        f["index"] = n
    return dict(refs=refs, fields=fields, alerts=alerts, warnings=sorted(warnings))
