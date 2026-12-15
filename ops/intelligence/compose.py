# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve an entire read-only question against the authorized business vocabulary."""

import re
from copy import deepcopy

from rest_framework.exceptions import ValidationError

from ..explore import measures
from ..explore.expressions import invalid
from ..explore.graph import Node
from ..explore.library import guard
from ..explore.service import DEFAULTS, strip
from ..interaction.changes import unsupported
from ..regions import master_data
from ..semantics.catalogue import SUBJECTS
from . import freight, navigation

LEAD = r"(?:(?:请(?:帮我)?|帮我|please\s+)?(?:找出|查找|查询|列出|筛选出|生成|显示|展示|(?:show|find|list|create|query)\s+(?:me\s+)?)\s*)"
REFINE = r"(?:(?:请)?(?:再加(?:一个)?条件|追加条件|加上条件|在此基础上筛选|继续筛选|进一步筛选)|(?:add (?:a )?filter|refine by|narrow to)\b)\s*[:：,，]?\s*"
SPLIT = r"(?:[,，；;：:\n]|(?:\s+(?:where|with)\s+)|其中)"
LITERAL = re.compile(r'“([^”]*)”|「([^」]*)」|"([^"]*)"|‘([^’]*)’')
TEXT = r"(?:原文|全文|文字|(?:original )?text)\s*(?:中)?(?:包含|含有|含|contains)\s*"
TAIL = r"(?:显示列|只显示|显示字段|列出字段|添加列|增加列|隐藏列|移除列|汇总|统计|按.+(?:排序|降序|升序|分组)|(?:用|显示|切换为).+图|高亮异常|(?:sort by|group by|sum|summarize|show columns|add columns?|hide columns?|plot|highlight exceptions)\b)"
KEYS = {
    **freight.TOKENS,
    "ne": ("不等于", "不是", "is not", "not equal to", "!=", "≠"),
    "eq": ("为", "是", "等于", "=", "equals", "is"),
    "gte": (*freight.TOKENS["gte"], "大于等于", "≥"),
    "lte": (*freight.TOKENS["lte"], "小于等于", "至多", "≤"),
    "contains": ("含有", "包含", "contains"),
    "starts": ("开头为", "starts with"),
    "ends": ("结尾为", "ends with"),
}
OPS = {w: op for op, phrases in KEYS.items() for w in phrases}


def operation(word):
    return (r"\b" + word + r"\b") if word.isascii() and word[0].isalpha() else re.escape(word)


COMPARE = re.compile(
    r"(.+?)\s*(" + "|".join(operation(w) for w in sorted(OPS, key=len, reverse=True)) + r")\s*(.+)",
    re.I,
)
UNITS = {
    "kg": ("kg", "kgs", "公斤", "千克"),
    "m³": ("m³", "m3", "cbm", "立方米", "方"),
    "piece": ("件", "pieces", "piece", "pcs"),
    "package": ("件", "packages", "package", "pcs"),
    "slot": ("个", "slots", "slot"),
    "unit": ("个", "units", "unit"),
    "day": ("天", "日", "days", "day"),
    "°C": ("度", "℃", "°c"),
    "%": ("%", "％"),
}
PAPERS = {
    "签收单": "pod",
    "签收凭据": "pod",
    "签收凭证": "pod",
    "pod": "pod",
    "proof of delivery": "pod",
    "商业发票": "invoice",
    "commercial invoice": "invoice",
    "装箱单": "packing",
    "packing list": "packing",
    "分单": "hbl",
    "主单": "mbl",
    "订舱确认": "booking",
    "托书": "si",
}


def subject(title):
    title = re.sub(r"(?:视图|\s+view)$", "", title, flags=re.I).strip().casefold()
    if title in navigation.PAGES:
        fields, kind = {}, navigation.PAGES[title]
    else:
        fields, rest = navigation.modifiers(title)
        kind = navigation.PAGES.get(rest)
    if kind in SUBJECTS:
        return dict(kind=kind, filters=fields)


def start(words, view, request):
    if turn := re.match(REFINE, words, re.I):
        guard(request, view, live=True)
        if view.get("kind") not in SUBJECTS:
            raise unsupported()
        base = deepcopy(strip(view))
        if view.get("library"):
            base["library"] = view["library"]
        return base, words[turn.end() :]
    if not (ask := re.match(LEAD, words, re.I)):
        return
    rest = words[ask.end() :].strip()
    split = re.split(SPLIT, rest, maxsplit=1, flags=re.I)
    if len(split) == 2 and (base := subject(split[0])):
        return base, split[1]
    if len(split) == 1 and re.search(r"(?:视图| view)$", rest, re.I) and (base := subject(rest)):
        return base, ""
    if (
        re.search(freight.COST, rest, re.I)
        and re.search(freight.BASE, rest, re.I)
        or re.search(freight.MARGIN + r"\s*" + freight.OP, rest, re.I)
    ):
        return
    # Mandarin permits the conditions to come before the object.
    if hit := re.fullmatch(r"(.+)的\s*([^,，；;、]{1,24})(?:[,，；;]\s*(.+))?", rest, re.S):
        if base := subject(hit[2]):
            if not re.search(
                r"缺|为空|有|不为空|包含|含有|变更|[<>=]|超过|大于|低于|不低于|少于|等于|为|至少|不超过",
                hit[1],
            ):
                return
            return base, hit[1] + ("，" + hit[3] if hit[3] else "")
    if re.match(r"[^,，；;]{1,45}(?:视图| view)[,，；;]", rest, re.I):
        raise invalid(split[0])


def paper(key, exists):
    return dict(
        related="documents",
        exists=exists,
        where=dict(
            all=[
                dict(field="kind", op="eq", value=key),
                dict(field="archived_reason", op="missing"),
            ]
        ),
    )


class UnknownField(Exception):
    def __init__(self, node, phrase):
        super().__init__(phrase)
        self.node, self.phrase = node, phrase


def field(node, phrase):
    phrase = phrase.strip()
    if (
        phrase in node.fields
        or phrase in node.extra
        or re.fullmatch(r"[a-z_]+(?:\.[a-z_]+){1,3}", phrase)
    ):
        return node.field(phrase)
    try:
        names = navigation.names(node.subject.key, phrase)
    except ValidationError as exc:
        raise UnknownField(node, phrase) from exc
    if len(names) != 1:
        raise invalid(phrase)
    return node.field(names[0])


def option(node, meta, value):
    key = meta["key"]
    lower = value.casefold()
    if meta["type"] == "boolean":
        return {"是": "true", "否": "false", "yes": "true", "no": "false"}.get(lower, lower)
    if meta["unit"] == "ISO 3166-1 alpha-2":
        if lower not in freight.countries():
            raise invalid(value)
        return freight.countries()[lower]
    if key == "kind" and node.subject.key == "documents":
        return PAPERS.get(lower, lower)
    if key == "direction" and node.subject.key in ("charges", "bills", "remittances"):
        return {"应收": "AR", "应付": "AP", "receivable": "AR", "payable": "AP"}.get(
            lower, value.upper()
        )
    if key in node.fields and node.fields[key].choices:
        for code, title in node.fields[key].flatchoices:
            if lower in (str(code).casefold(), str(title).casefold()):
                return str(code)
    return value


def number(meta, value):
    if not (match := re.fullmatch(r"([A-Za-z]{3})?\s*(-?\d+(?:\.\d+)?)\s*([^\s\d]*(?:3)?)", value)):
        raise invalid(value)
    unit = meta["unit"]
    code, amount, suffix = match.groups()
    extra = []
    if columns := measures.keys(meta):
        if code and suffix and not suffix.startswith("/"):
            raise invalid(value)
        currency, *rest = ((code or "") + suffix).split("/")
        if len(rest) != len(columns) - 1 or currency.upper() not in master_data()["currencies"]:
            raise invalid(value)
        extra.append(dict(field=columns[0], op="eq", value=currency.upper()))
        if rest:
            extra.append(dict(field=columns[1], op="eq", value=rest[0].casefold()))
    elif (
        code
        or suffix
        and suffix.casefold() not in UNITS.get(unit, ())
        or unit == "%"
        and not suffix
    ):
        raise invalid(value)
    return amount, extra


def literal(value, literals):
    if value in literals:
        return literals[value]
    # Punctuation and spaces in free text must be quoted to distinguish them
    # from additional instructions. Never consume an unknown clause as data.
    if not re.fullmatch(r"[\w./@+\-]{1,180}", value):
        raise invalid(value)
    return value


def condition(node, phrase, literals):
    if node.subject.key == "shipments" and (
        doc := re.fullmatch(
            r"(缺少?|没有|未附|无|有|已有|已附|no |missing |without |with |has )\s*(.+)",
            phrase,
            re.I,
        )
    ):
        kind = PAPERS.get(doc[2].casefold())
        if kind:
            return paper(kind, doc[1].strip().casefold() in ("有", "已有", "已附", "with", "has"))
    if text := re.fullmatch(TEXT + r"(.+)", phrase, re.I):
        return dict(text=literal(text[1].strip(), literals))
    if edit := re.fullmatch(
        r"(.+?)(?:曾经?|已经?)?(?:变更过?|修改过?|\s+(?:has )?changed)", phrase, re.I
    ):
        return dict(changed=dict(field=field(node, edit[1])["key"]))
    if unary := re.fullmatch(
        r"(.+?)\s*(?:是|为|\bis\s+)?(不为空|为空|未填|已填|缺失|空白|空|本月|今年|今天|missing|present|empty|not empty|this month|this year|today)",
        phrase,
        re.I,
    ):
        op = {
            "本月": "this_month",
            "this month": "this_month",
            "今年": "this_year",
            "this year": "this_year",
            "今天": "today",
            "today": "today",
            "已填": "present",
            "不为空": "present",
            "present": "present",
            "not empty": "present",
        }.get(unary[2].casefold(), "missing")
        return dict(field=field(node, unary[1])["key"], op=op)
    if not (test := COMPARE.fullmatch(phrase)):
        raise invalid(phrase)
    meta = field(node, test[1])
    op = OPS[test[2].casefold()]
    value = test[3].strip()
    extra = []
    if meta["type"] in ("decimal", "integer"):
        value, extra = number(meta, value)
    else:
        value = literal(value, literals)
        if op in ("eq", "ne"):
            value = option(node, meta, value)
    clause = dict(field=meta["key"], op=op, value=value)
    return dict(all=[*extra, clause]) if extra else clause


def parts(raw):
    for piece in re.split(r"\s*(?:[,，;；\n]|然后|\bthen\b)\s*", raw, flags=re.I):
        if not piece:
            raise unsupported()
        if re.match(TAIL, piece, re.I):
            yield True, piece
        else:
            for term in re.split(r"\s*(?:、|并且|且|以及|\band\b)\s*", piece, flags=re.I):
                if not term:
                    raise invalid(piece)
                yield False, term


def terms(node, item, literals):
    words = re.split(r"\s*(?:或者|或|\bor\b)\s*", item, flags=re.I)
    if any(not word for word in words):
        raise invalid(item)
    clauses = [condition(node, word, literals) for word in words]
    return clauses[0] if len(clauses) == 1 else dict(any=clauses)


def display(part, kind, seen):
    try:
        actions = navigation.part(part, kind)
    except ValidationError as exc:
        raise invalid(part) from exc
    for op in actions:
        if (
            op["op"]
            not in ("columns", "add", "remove", "sort", "group", "metrics", "chart", "mark")
            or op["op"] in seen
        ):
            raise invalid(part)
        seen.add(op["op"])
    return actions


def presentation(text):
    """Split trailing commands only outside quoted operands."""
    if not isinstance(text, str) or len(text) > 1500:
        return text, ""
    clean = LITERAL.sub(lambda m: "·" * len(m[0]), text)
    mark = re.search(r"[,，;；]\s*(?=" + TAIL + r")", clean, re.I)
    if not mark:
        return text, ""
    return text[: mark.start()].strip(), text[mark.end() :].strip().rstrip("。.!！？?")


def trailing(raw, kind):
    seen = set()
    for command, part in parts(raw):
        if not command:
            raise invalid(part)
        yield from display(part, kind, seen)


def plan(request, text, view):
    if not isinstance(text, str) or not 2 <= len(text) <= 1500:
        return
    words = text.strip().rstrip("。.!！？?")
    if not re.match(LEAD + "|" + REFINE, words, re.I):
        return
    literals = {}

    def mask(hit):
        idx = f"\ue300{len(literals)}\ue300"
        literals[idx] = next(value for value in hit.groups() if value is not None)
        return idx

    if "\ue300" in words:
        raise unsupported()
    words = LITERAL.sub(mask, words)
    pair = start(words, view, request)
    if not pair:
        return
    base, raw = pair
    node = Node(request, base["kind"])
    previous = base.get("definition", {})
    current = previous.get("where")
    conditions = list(current.get("all", [current])) if current else []
    layout = []
    seen = set()
    raw = raw.strip()
    if not raw and re.match(REFINE, words, re.I):
        raise unsupported()
    if raw:
        for command, part in parts(raw):
            if command:
                layout.extend(display(part, base["kind"], seen))
            else:
                expr = terms(node, part, literals)
                conditions.extend(expr.get("all", [expr]))
    if conditions:
        base["definition"] = {**previous, "where": {"all": conditions}}
    if not base.get("columns"):
        base["columns"] = list(dict.fromkeys([*DEFAULTS[base["kind"]].split(), *node.meta]))
    return [dict(op="query", value=base), *layout]
