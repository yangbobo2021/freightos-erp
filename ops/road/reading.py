# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Extract candidate values with their origin. Match locations in one workspace only."""

import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from ..boards.freight import amount_text as num
from ..extraction import extract
from .models import RoadAlias, RoadPlace

ALIASES = {
    "reference": "客户委托号|委托号|订单号|客户参考|客户单号|运输单号|reference|ref|order reference|order id|order no|order|booking ref",
    "pickup_ref": "提货预约号|pickup reference|pickup appointment",
    "delivery_ref": "送货预约号|交付预约号|delivery reference|delivery appointment",
    "loading": "装货地点|提货地址|提货点|提货地|装货点|提货|取货|pickup address|pickup site|collection address|pick up|pickup|origin|collect at|collect from",
    "unloading": "送货地址|交货地址|卸货地点|卸货点|交付点|送货地|交货地|送货|交付|delivery site|delivery address|destination|deliver to|delivery|drop off|dropoff",
    "pickup_window": "装货时间|提货时段|提货窗口|提货时间|pickup time|pickup window|collection window",
    "delivery_window": "交货时间|送货窗口|送货时间|交付时间|交付时段|交付窗口|delivery window|delivery time|dropoff window",
    "ready": "可提时间|提货开始|ready|pickup from|pickup start",
    "collect_by": "最晚提货|提货截止|collect by|pickup by|pickup end",
    "due_from": "交付开始|最早交付|delivery from|deliver from|delivery start",
    "due": "最晚交付|交付截止|送货截止|due|deliver by|delivery by|delivery end",
    "goods": "货品|品名|货物|货物名称|description of goods|description|commodity|contents|goods",
    "packages": "件数|总件数|packages|pkgs|ctns|cartons|pieces",
    "pallets": "托盘数|托盘位|托盘|pallets|pallet count",
    "weight": "重量|毛重|总重|weight|gross weight|gross wt|kg",
    "volume": "体积|方数|volume|cubic metres|cbm",
    "kind": "业务类型|运输要求|运输类型|车型要求|service|service type|movement|transport",
    "purpose": "业务阶段|阶段|phase|leg type|purpose",
    "category": "货类|category|cargo type",
    "container": "箱号|柜号|container|container number|container no",
}
MULTIPLE = {"weight", "volume", "packages", "pallets"}
KEYS = ("category", "weight", "volume", "goods", "packages")
STEPS = {
    "first": "头程|集货|提货段|集货段|first mile",
    "main": "干线|linehaul|line haul",
    "last": "末端|末端派送|派送|交付段|final mile|last mile",
    "empty": "调配|设备调配|repositioning",
}
KINDS = {
    "ltl": "零担|less than truckload",
    "ftl": "整车|full truckload",
    "local": "市内|同城",
    "parcel": "包裹|快递",
    "import": "进口拖箱|import drayage",
    "export": "出口拖箱|export drayage",
    "prepull": "提前提箱|预提箱|pre-pull",
    "rail": "铁路接驳|rail connection",
    "barge": "驳船接驳|barge connection",
    "shuttle": "短驳",
    "empty": "空箱|empty container",
    "chassis": "底盘转移|chassis move",
    "landbridge": "陆桥|land bridge",
}
UTTERANCES = {
    "weight": r"(?<![.\d,-])(\d{1,9}(?:\.\d{1,3})?)\s*(?:公斤|千克|kgs?\b)",
    "volume": r"(?<![.\d,-])(\d{1,9}(?:\.\d{1,3})?)\s*(?:立方米|cbm\b|m3\b)",
    "pallets": r"(?<![.\d,-])(\d{1,4})\s*(?:托盘|托\b|pallets?\b)",
    "packages": r"(?<![.\d,-])(\d{1,8})\s*(?:件|箱|cartons?\b|ctns?\b|pkgs?\b|pieces?\b)",
}


def normal(v):
    return unicodedata.normalize("NFKC", v).casefold().strip()


def fold(v):
    return " ".join(normal(v).split())


def compact(v):
    return "".join(re.findall(r"[\w]+", normal(v), re.UNICODE))


def choices(items):
    return {fold(s): k for k, v in items.items() for s in (k, *v.split("|"))}


def digits(value):
    return tuple(re.findall(r"\d+", value))


def tokens(value):
    value = "^" + value + "$"
    return {value[i : i + n] for n in (2, 3) for i in range(len(value) - n + 1)}


class Sites:
    """Exact ID, a confirmed alias or weighted character n-gram retrieval."""

    def __init__(self, customer):
        self.customer = customer
        self.ids = {}
        self.named = defaultdict(set)
        self.entries = {}
        self.by_id = {}
        self.frequency = Counter()
        self.memory = {}
        self.cache = {}
        rows = (
            RoadPlace.objects.filter(workspace_id=customer.workspace_id, state="active")
            .select_related("warehouse")
            .order_by("pk")
        )
        for p in rows.iterator():
            if p.warehouse_id and p.warehouse.state != "open":
                continue
            self.ids[fold(p.code)] = p
            self.by_id[p.pk] = p
            for text in {compact(p.address), compact(p.name)}:
                if text:
                    self.named[text].add(p.pk)
                    if len(text) >= 4:
                        vocab = tokens(text)
                        self.entries[(p.pk, text)] = vocab
                        self.frequency.update(vocab)
        for a in RoadAlias.objects.filter(customer=customer, state="active").exclude(
            order__state="void"
        ):
            if a.place_id in self.by_id:
                self.memory[a.direction, a.normalized] = (a.place_id, a.number)

    def resolve(self, key, value, *, similar=True):
        signature = key, fold(value), similar
        if signature not in self.cache:
            self.cache[signature] = self.match(*signature)
        return self.cache[signature]

    def match(self, key, value, similar):
        if value in self.ids:
            return self.ids[value], "code", 100
        q = compact(value)
        if not q:
            return None, "unknown", 0
        exact = self.named[q]
        prior = self.memory.get((key, value))
        if prior:
            pk, ref = prior
            if exact and pk not in exact:
                return None, "conflict", 0
            return self.by_id[pk], ref, 100
        if exact:
            if len(exact) > 1:
                return None, "ambiguous", 0
            return self.by_id[next(iter(exact))], "exact", 100
        if not similar or len(q) < 5:
            return None, "unknown", 0
        vocab = tokens(q)
        weights = {
            k: 1 + math.log((1 + len(self.entries)) / (1 + self.frequency[k])) for k in vocab
        }
        length = sum(w * w for w in weights.values())
        results = {}
        for (pk, text), terms in self.entries.items():
            if digits(q) != digits(text) or min(len(q), len(text)) < max(len(q), len(text)) * 0.65:
                continue
            overlap = vocab & terms
            if len(overlap) < min(len(vocab), len(terms)) * 0.6:
                continue
            score = sum(weights[k] ** 2 for k in overlap) / math.sqrt(
                length
                * sum(
                    (1 + math.log((1 + len(self.entries)) / (1 + self.frequency[k]))) ** 2
                    for k in terms
                )
            )
            results[pk] = max(results.get(pk, 0), score)
        ranked = sorted(results.items(), key=lambda kv: -kv[1])
        if not ranked or ranked[0][1] < 0.74:
            return None, "unknown", 0
        if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 0.12:
            return None, "ambiguous", 0
        return self.by_id[ranked[0][0]], "similar", round(100 * ranked[0][1])


def clock(value, place):
    if len(value) > 40 or not re.fullmatch(
        r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?", value
    ):
        return ""
    try:
        stamp = datetime.fromisoformat(value)
        if not 1900 <= stamp.year <= 9998:
            return ""
        if stamp.tzinfo is None:
            if not place:
                return ""
            zone = ZoneInfo(place.zone)
            first = stamp.replace(tzinfo=zone)
            if first.utcoffset() != first.replace(fold=1).utcoffset():
                return ""
            stamp = first
        return stamp.astimezone(UTC).isoformat()
    except (ValueError, OverflowError):
        return ""


def span(text):
    value = text.strip()
    for delimiter in (" to ", " 至 ", "至", "–", "—", "~", " - ", "/"):
        if delimiter in value:
            start, end = (x.strip() for x in value.split(delimiter, 1))
            if len(start) >= 16 and re.fullmatch(r"\d\d:\d\d", end):
                tail = start[16:]
                end = start[:11] + end + (tail if re.fullmatch(r"Z|[+-]\d\d:\d\d", tail) else "")
            return start, end
    match = re.fullmatch(r"(\d{4}-\d\d-\d\d[ T]\d\d:\d\d)-(\d\d:\d\d)", value)
    return (match[1], match[1][:11] + match[2]) if match else ("", "")


def amount(value, key):
    units = {
        "weight": "kg|kgs|公斤|千克",
        "volume": "m3|cbm|方|立方米",
        "packages": "件|箱|packages|pieces|ctns|pkgs|cartons",
        "pallets": "托盘|托|pallets",
    }
    match = re.fullmatch(
        r"(\d{1,10}(?:\.\d{1,3})?|\d{1,3}(?:,\d{3})+(?:\.\d{1,3})?)\s*(?:" + units[key] + ")?",
        fold(value),
    )
    if not match:
        return ""
    try:
        n = Decimal(match[1].replace(",", ""))
        if key in ("packages", "pallets") and n % 1:
            return ""
        return num(n)
    except InvalidOperation:
        return ""


FIELD_NAMES = choices(ALIASES)
RECORD = re.compile(
    r"^("
    + "|".join(re.escape(k) for k in sorted(FIELD_NAMES, key=len, reverse=True))
    + r")\s*(?::|=|\t|  )\s*(.+)$",
    re.I,
)


def scan(body, rejected=None):
    from ..boards.freight import CATEGORIES

    raw = unicodedata.normalize("NFKC", body)
    result = defaultdict(list)
    for text in re.split(r"[\r\n;|]", raw):
        m = RECORD.match(text.strip())
        if not m:
            continue
        key = FIELD_NAMES[fold(m[1])]
        data = m[2].strip()
        if key in ("pickup_window", "delivery_window"):
            begin, last = span(data)
            a, b = ("ready", "collect_by") if key == "pickup_window" else ("due_from", "due")
            result[a].append(begin)
            result[b].append(last)
            if not (begin and last) and rejected is not None:
                rejected.append((a, data))
        elif key in MULTIPLE:
            result[key].append(amount(data, key))
        elif key in ("kind", "purpose", "category"):
            options = {"kind": KINDS, "purpose": STEPS, "category": CATEGORIES}[key]
            result[key].append(choices(options).get(fold(data), ""))
        else:
            result[key].append(data[:500])
        if rejected is not None and key in result and not result[key][-1]:
            rejected.append((key, data))
    for k, pattern in UTTERANCES.items():
        if k not in result:
            for number in re.findall(pattern, raw, re.I)[:12]:
                result[k].append(number)
    if "kind" not in result:
        for candidate in re.findall(
            r"\bFTL\b|\bLTL\b|零担|整车|进口拖箱|出口拖箱|铁路接驳|提前提箱|预提箱", raw, re.I
        )[:10]:
            result["kind"].append(choices(KINDS)[fold(candidate)])
    facts = extract(raw, KEYS)
    for k, v in facts.items():
        if k not in result:
            result[k].append(v)
    return {k: list(dict.fromkeys(v))[:12] for k, v in result.items()}
