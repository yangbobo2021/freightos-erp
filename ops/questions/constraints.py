# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read explicit business dimensions and reject partial lanes or unknown names."""

import re
from functools import lru_cache

from rest_framework.exceptions import ValidationError

from ..airports import airport_code
from ..boards.freight import INCOTERMS
from ..regions import COUNTRY_CODES, master_data

LANE = re.compile(
    r"(?<![a-z0-9])(?:from\s+)?([a-z]{3}|[a-z]{2}[a-z2-9]{3})\s*(?:到|至|—>|->|→|–|-|\bto\b)\s*([a-z]{3}|[a-z]{2}[a-z2-9]{3})(?![a-z0-9])",
    re.I,
)
MARKER = r"\s*(?:为|是|等于|=|:|\bis\b)?\s*"
COUNTRY = re.compile(
    r"(?:(?P<start>起运国(?:家)?|始发国(?:家)?|发货国(?:家)?|\b(?:origin country|country of origin)\b)|目的(?:地)?国(?:家)?|到达国(?:家)?|\b(?:destination country|country of destination)\b)"
    + MARKER,
    re.I,
)
POINT = re.compile(
    r"(?:(?P<start>起运地|起运港|起运机场|始发机场|始发港|始发地|\b(?:origin(?: airport| port)?|departure (?:port|airport))\b)|目的地|目的港|目的机场|到达机场|\bdestination(?: port| airport)?\b)"
    + MARKER
    + r"([a-z]{2}[a-z2-9]{3}|[a-z]{3})(?![a-z0-9])",
    re.I,
)
MINE = re.compile(
    r"我的|(?:由)?我(?:负责|经办|操作)|分派给我|分给我|\b(?:my (?:own )?(?:jobs?|shipments?|tasks?|accounts?|quotes?|imports?|exports?|(?:overdue )?(?:open |completed |unanswered )?(?:portal |service )?cases?)|(?:assigned to|handled by|owned by) me|mine only)\b",
    re.I,
)
TERMS = re.compile(r"(?<![a-z0-9])(?:" + "|".join(INCOTERMS) + r")(?![a-z0-9])", re.I)
PLAIN_CUSTOMER = re.compile(
    r"(?<![每个按各分家])客户\s*[:：]?\s*([a-z0-9][a-z0-9 \-.&()]{0,158})(?=的)",
    re.I,
)
AMBIGUOUS_NAME = re.compile(
    r"客户|供应商|承运人|航司|船公司|往来单位|往来方|收付方|团队|负责人|经办人|分支|办公室|"
    r"\b(?:customer|client|supplier|carrier|airline|party|owner|team|branch|office)\s+(?!with\b|from\b|for\b|by\b|in\b|this\b|last\b|that\b|and\b)[a-z0-9]|"
    r"[\u201c\u201d\u300c\u300d\"]",
    re.I,
)
ROUTE_LEFT = re.compile(
    r"起运地|起运港|始发|目的地|目的港|目的机场|起运机场|到达机场|发往|运往|发到|来自|→|->|"
    r"到(?!达|港|货|期|账|款|时|底|几|了|多少)|(?<!截)至(?!今|少|多)|"
    r"\b(?:from|destination|origin|bound for|heading to)\s+[a-z0-9]|\bto\s+(?!date\b|today\b|the\b|last\b|this\b|delivery\b|usd\b|cny\b|eur\b|jpy\b)[a-z]{3,}\b",
    re.I,
)


@lru_cache(maxsize=1)
def countries():
    choices = {"usa": "US", "uk": "GB", "u.s.": "US", "u.s.a.": "US"}
    for code, names in master_data()["countries"].items():
        for value in (names["zh"], names["en"], code):
            choices[value.casefold()] = code
    pattern = re.compile(
        "(?:"
        + "|".join(re.escape(n) for n in sorted(choices, key=len, reverse=True))
        + r")(?![a-z0-9])",
        re.I,
    )
    return pattern, choices


def check_location(q, code):
    if len(code) != 5 or code[:2] not in COUNTRY_CODES:
        raise ValidationError(
            q.t("请核对地点代码或机场代码。", "Check the location or airport code.")
        )
    return code


def locations(q, text):
    found = {}

    def set_value(key, value):
        if found.get(key, value) != value:
            raise ValidationError(q.t("请一次核对一条线路。", "Use one lane at a time."))
        found[key] = value

    def place(raw):
        code = raw.upper()
        if len(code) == 3:
            set_value("mode", "air")
            code = airport_code(code)
        return check_location(q, code)

    def lane(match):
        a, b = match.groups()
        set_value("lane", place(a) + "-" + place(b))
        return " "

    def point(match):
        key = "origin" if match["start"] else "destination"
        if "机场" in match[0] or "airport" in match[0].lower():
            set_value("mode", "air")
        set_value(key, place(match[2]))
        return " "

    if COUNTRY.search(text):
        pattern, names = countries()
        pieces = []
        end = 0
        for match in COUNTRY.finditer(text):
            name = pattern.match(text, match.end())
            if not name:
                raise ValidationError(
                    q.t(
                        "请在起运国或目的国后写出国家或地区名称或两位代码。",
                        "Give a country or region name or two-letter code after origin or destination country.",
                    )
                )
            pieces.extend((text[end : match.start()], " "))
            end = name.end()
            set_value("from_country" if match["start"] else "to_country", names[name[0].casefold()])
        text = "".join(pieces) + text[end:]
    text = LANE.sub(lane, text)
    text = POINT.sub(point, text)
    return text, found


def verify(q, conditions):
    lane = conditions.get("lane", "")
    ends = lane.split("-", 1) if lane and "-" in lane else ("", "")
    for code, end, country in zip(
        ends, ("origin", "destination"), ("from_country", "to_country"), strict=True
    ):
        point = conditions.get(end) or code
        region = conditions.get(country)
        if point and ((code and point != code) or (region and point[:2] != region)):
            raise ValidationError(
                q.t(
                    "地点、线路或国家条件冲突，请更正后再查。需要时可先清除筛选。",
                    "The location, lane and country filters conflict. Correct them or clear the filters.",
                )
            )


def remaining(q, text):
    """Check unconsumed business qualifiers after removing whole measure phrases."""
    if ROUTE_LEFT.search(text):
        raise ValidationError(
            q.t(
                "线路或地点不完整。请写明地点代码，例如 CNSHA 到 DEHAM 或目的机场 LAX。",
                "The lane is unclear. Use location codes such as CNSHA to DEHAM or destination airport LAX.",
            )
        )
    neutral = re.sub(
        r"^(?:请问|查一下|看看|查看)?\s*(?:全|我们|整个)?团队(?=\s*(?:处理|的任务|完成|平均))",
        "",
        text.strip(),
    )
    if re.search(r"船名|航次|(?<!actual )\b(?:vessel|voyage)s?\b", neutral, re.I):
        raise ValidationError(
            q.t(
                "请在船名或航次之后用双引号标出完整名称，也可以按船名或航次分组。",
                "Quote the full vessel or voyage name, or group by vessel or voyage.",
            )
        )
    if AMBIGUOUS_NAME.search(neutral):
        raise ValidationError(
            q.t(
                "单位或负责人没有明确识别。请用客户、承运人、往来方、负责人或团队加双引号内的完整名称。",
                "The named filter is unclear. Quote the full customer, carrier, party or team name, or the owner’s username.",
            )
        )
