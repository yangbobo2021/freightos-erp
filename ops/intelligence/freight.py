# SPDX-FileCopyrightText: 2026 yangbobo2021
"""High confidence, composable lane and profitability queries in either working language."""

import re
from functools import cache

from ..interaction.changes import unsupported
from ..movement import Direction, Mode
from ..questions.intents import QUOTED
from ..regions import master_data

MARGIN = r"(?:实际)?(?:毛利率|(?:gross\s+)?margin(?:\s+rate)?)"
COST = r"(?:目的(?:港|地)(?:费用|成本|应付)|destination\s+(?:charges|costs|fees))"
BASE = r"(?:原(?:始)?(?:预估|预估价|估计|估算|预算)(?:费用|成本|值)?|(?:the\s+)?(?:original|initial)\s+estimate(?:s)?)"
PERCENT = r"(-?\d{1,4}(?:\.\d{1,8})?)\s*[%％]"
CREDIT = r"(?:客户账期|客户信用期|customer\s+(?:credit\s+)?terms?)"
OP = r"(超过|高于|大于|低于|少于|小于|不高于|不低于|至少|不超过|等于|above|below|under|over|less than|more than|at least|at most|>=|<=|>|<|=)"
TOKENS = {
    "gt": ("超过", "高于", "大于", "above", "over", "more than", ">"),
    "lt": ("低于", "少于", "小于", "below", "under", "less than", "<"),
    "gte": ("不低于", "至少", "at least", ">="),
    "lte": ("不高于", "不超过", "at most", "<="),
    "eq": ("等于", "="),
}
BASE_COLUMNS = ["number", "customer_name", "origin", "destination", "incoterm", "opened_on"]
FINANCE = ["margin_pct", "actual_profit", "actual_revenue", "actual_cost"]
DEST = ["destination_overrun_pct", "destination_cost", "destination_estimate"]
TYPE = r"(?:业务|单票|票|运单|货物|shipments?|jobs?|files?|freight)"
TERMS = r"(?:exw|fca|fas|fob|cfr|cif|cpt|cip|dap|dpu|ddp)"


@cache
def countries():
    names = {
        "usa": "US",
        "the us": "US",
        "the united states": "US",
        "美国本土": "US",
        "中国大陆": "CN",
        "英国": "GB",
        "uk": "GB",
    }
    for code, info in master_data()["countries"].items():
        for name in (code, info["zh"], info["en"]):
            names[name.casefold()] = code
    return names


def clause(key, op, value):
    return dict(field=key, op=op, value=value)


def compare(key, m):
    return clause(key, next(k for k, v in TOKENS.items() if m[1] in v), m[2])


def named(req, text):
    if not isinstance(text, str) or len(text) > 1500:
        return
    from ..explore import concepts
    from ..explore.publication import readable

    words = concepts.key(text).rstrip("。.!！？?")
    quoted = re.search(r"[《「“]([^》」”]+)[》」”]", words)
    lead = re.match(
        r"^(?:请(?:帮我)?|帮我)?(?:找出|筛选出?|查询|查找|列出|统计|展示|显示|查看|查一下|(?:please )?(?:show|list|query|find) (?:me )?)\s*",
        words,
    )
    if not quoted and not lead:
        return
    # Smart quotes also delimit customers, carriers, voyages and document
    # references. Those operands belong to the existing report language.
    if quoted and not quoted[0].startswith("《"):
        prefix = words[: quoted.start()].strip()
        explicit = bool(re.search(r"(?:企业口径|业务口径|企业定义|business definition)$", prefix))
        if not explicit and (
            QUOTED.search(words)
            or (prefix and (not lead or words[lead.end() : quoted.start()].strip()))
        ):
            return
    title = quoted[1].strip() if quoted else words[lead.end() :].strip()
    if not 2 <= len(title) <= 320:
        if quoted:
            raise unsupported()
        return
    term = concepts.available(req).filter(name_key=title).first()
    if not term or not readable(req, term):
        if quoted:
            raise unsupported()
        return
    base = concepts.initial(term)
    if not quoted:
        return base
    extra = words[: quoted.start()] + " " + words[quoted.end() :]
    extra = re.sub(
        r"(?:按照?|使用|应用)?(?:企业口径|企业定义|业务口径|business definition)", " ", extra
    )
    extra = extra.strip()
    if not extra or re.fullmatch(
        r"(?:查找|查询|列出|展示|统计|应用|查看|显示|show|list|find|apply)", extra
    ):
        return base
    if base["kind"] != "shipments":
        raise unsupported()
    return question(extra, base=base)


def question(text, *, base=None):
    if not isinstance(text, str) or len(text) > 1500:
        return
    words = text.strip().rstrip("。.!！？?").casefold()
    intent = QUOTED.sub("", words)
    if not base and not (
        re.search(MARGIN + r"\s*" + OP, intent)
        or re.search(COST, intent)
        and re.search(BASE, intent)
    ):
        return
    where = []
    columns = BASE_COLUMNS.copy()
    pairs = {}

    def equal(key, val):
        if key in pairs and pairs[key] != val:
            raise unsupported()
        pairs[key] = val
        return " "

    def capture(key, cols):
        def item(m):
            where.append(compare(key, m))
            columns.extend(cols)
            return " "

        return item

    words = re.sub(MARGIN + r"\s*" + OP + r"\s*" + PERCENT, capture("margin_pct", FINANCE), words)
    words = re.sub(
        CREDIT + r"\s*" + OP + r"\s*(\d{1,5})\s*(?:天|days?)",
        capture("customer.terms_days", ["customer.terms_days"]),
        words,
    )
    for pattern in (
        COST + r"\s*" + OP + r"\s*" + BASE + r"\s*(?:的|by\s+)?\s*" + PERCENT,
        COST + r"\s*(?:比|较)\s*" + BASE + r"\s*" + OP + r"\s*" + PERCENT,
        COST + r"\s*" + OP + r"\s*" + PERCENT + r"\s*(?:above|over)\s*" + BASE,
    ):
        words = re.sub(pattern, capture("destination_overrun_pct", DEST), words)
    if not where and not base:
        raise unsupported()

    # Parse tokens deliberately. Every remaining term is accounted for or the query stops.
    words = re.sub(
        r"^(?:请(?:帮我)?|帮我)?(?:找出|筛选出?|查询|查找|列出|统计|展示|显示|查一下|有哪些|please\s+)?(?:find|show|list|which|query)?(?:\s+me)?\s*",
        "",
        words,
    )
    if re.search(r"今年|本年(?:度)?|\bthis year\b", words):
        words = re.sub(r"今年|本年(?:度)?|\bthis year\b", " ", words)
        where.append(dict(field="opened_on", op="this_year"))
    words = re.sub(
        r"(?:贸易(?:条款|术语)(?:为|是)?|incoterms?\s*)?\s*(" + TERMS + r")",
        lambda m: equal("incoterm", m[1].upper()),
        words,
    )
    for key, items in (("mode", Mode.choices), ("direction", Direction.choices)):
        for value, label in items:
            pat = (
                re.escape(str(label))
                + r"|\b"
                + re.escape(value)
                + (r"s?" if key == "direction" else "")
                + r"\b"
            )

            def record(m, field=key, v=value):
                return equal(field, str(v))

            if key == "direction":
                # Keep the direction word between the countries while matching the lane.
                continue
            words = re.sub(pat, record, words)
    words = re.sub(TYPE, " ", words)
    words = re.sub(
        r"[、,，;；。\s]+|的|且|并且|以及|同时|\b(?:and|where|with|all|for|that|are|were|have|which|from)\b",
        " ",
        words,
    )
    words = " ".join(words.split())
    hit = re.fullmatch(
        r"(.*?)\s*(出口|进口|\bexports?\b|\bimports?\b)\s*(?:到|至|往|to\b)?\s*(.*)", words
    )
    if hit:
        is_export = hit[2] in ("出口", "export", "exports")
        equal("direction", "export" if is_export else "import")
        a, b = hit[1], hit[3]
        if a or b:
            # English may put the lane after the direction, e.g. exports from China to the US.
            if not a and " to " in b:
                a, b = b.split(" to ", 1)
            if a not in countries() or b not in countries():
                raise unsupported()
            equal("from_country", countries()[a])
            equal("to_country", countries()[b])
    elif words:
        raise unsupported()
    if base:
        if where:
            base["definition"]["where"] = dict(all=where)
        if pairs:
            base["filters"] = pairs
        return base
    where.append(clause("stage", "ne", "cancelled"))
    sort = "-destination_overrun_pct" if "destination_cost" in columns else "margin_pct"
    return dict(
        kind="shipments",
        route="/explore",
        columns=list(
            dict.fromkeys(
                [
                    "number",
                    *[
                        k
                        for k in ("margin_pct", "destination_overrun_pct", "actual_profit")
                        if k in columns
                    ],
                    *columns,
                ]
            )
        ),
        sort=[sort],
        layout="table",
        filters=pairs,
        definition=dict(
            where=dict(all=where),
            metrics=[
                "count",
                "distinct:customer",
                *(["sum:actual_profit"] if "actual_profit" in columns else []),
            ],
        ),
    )
