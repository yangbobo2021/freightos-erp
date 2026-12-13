# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS
from ..boards.base import Board, group, label, link
from ..boards.forms import Lookup, choice, code, count, day, instant, lines, proof
from ..boards.freight import CATEGORIES, amount_text, ensure, qty
from ..controls.registers import REVIEW
from ..models import Role
from ..regions import TIME_ZONES
from .models import RiverCraft, RiverSet, RiverTerminal

DISPATCH = (*LEADS, Role.DISPATCH)
OPS = (*DISPATCH, Role.OPS)
STAFF = (*OPS, Role.WAREHOUSE, Role.CUSTOMS, Role.SERVICE)
READ = (*STAFF, Role.AUDITOR)


class RiverBoard(Board):
    module = "river"
    write = OPS
    read = READ


TERMINALS = "river-terminals"
CRAFTS = "river-fleet"
SETS = "river-sets"
SLOTS = "river-windows"
RUNS = "river-voyages"
ORDERS = "river-orders"
MOTORS = ("push", "tow")
KINDS = {
    "self": "自航货船|Motor cargo vessel",
    "push": "顶推船|Pusher",
    "tow": "拖轮|Tug",
    "lighter": "非自航驳船|Lighter",
}
SCHEMES = {"eni": "欧洲内河船舶识别号 ENI|European ENI", "local": "当地船籍登记|Local registry"}
TENURES = {
    "own": "自有|Owned",
    "lease": "租用|Chartered",
    "pool": "联营|Pooled",
    "line": "承运方提供|Carrier provided",
}
CARRIAGE = {
    "box": "集装箱|Containers",
    "dry": "干散货|Dry bulk",
    "liquid": "液体散货|Liquid bulk",
    "break": "件杂货|Breakbulk",
    "ro": "滚装|Ro-ro",
    "heavy": "项目货|Project cargo",
}
SERVICES = {
    **CARRIAGE,
    "transfer": "水水中转|Transshipment",
    "ocean": "海运接驳|Deep sea",
    "road": "公路接驳|Road",
    "rail": "铁路接驳|Rail",
    "depot": "空箱堆场|Empty depot",
}
ZONE = choice("zone", "当地时区|Time zone", {z: z for z in TIME_ZONES})
REVIEW_INPUT = [choice("decision", "复核决定|Decision", REVIEW), proof("复核依据|Evidence")]
VERIFIERS = ("author__user", "reviewer__user")
TERMINAL = Lookup(
    RiverTerminal,
    ("code", "network", "number", "name", "place", "operator__name", "ris"),
    lambda r: f"{r.code} · {r.name} · {r.place}",
    {"state": "active", "operator__active": True},
)
CRAFT = Lookup(
    RiverCraft,
    ("name", "number", "serial", "owner__name", "authority"),
    lambda r: f"{r.serial} · {r.name}",
    {"state": "active", "held": False, "owner__active": True},
)
FORMATION = Lookup(
    RiverSet,
    ("number", "reference", "operator__name", "name", "lead__serial"),
    lambda r: f"{r.name} · {r.reference}",
    {"state": "active", "operator__active": True},
)
TERM = [
    day("start", "启用日|Effective"),
    day("end", "可用至|Through"),
    code("reference", "授权或合同编号|Authority or contract", 100),
]
LIMITS = [
    qty("payload", "货载总重上限 kg|Payload kg", 0, default="0"),
    qty("volume", "非箱货容积上限 m³|Loose volume m³", 0, default="0"),
    qty("teu", "可用箱位 TEU|Capacity TEU", 0, default="0"),
    count("plugs", "冷箱插座|Reefer plugs", 0, 100000, default=0),
]
MEASURES = ("payload", "volume", "teu", "plugs")
AT = instant("at", "实际时间|Actual time")
REF = code("reference", "回执编号|Response reference", 100)
RECEIPT = [AT, REF, proof()]


def terminal(r):
    return link(r, TERMINALS, "code", r.name)


def craft(r):
    return link(r, CRAFTS, "serial", r.name)


def formation(r):
    return link(r, SETS, "name", r.reference)


def voyage(r):
    return link(r, RUNS, "number", r.voyage)


def order(r):
    return link(r, ORDERS)


def local(site, when):
    return when.astimezone(ZoneInfo(site.zone))


def here(site, when):
    return local(site, when).strftime("%Y-%m-%d %H:%M %z") if when else ""


def valid_terminal(t, service=None, category=None):
    ensure(t.state == "active" and t.operator.active, f"{t.code} · 码头或经营人停用。")
    ensure(not service or service in t.services, f"{t.code} · 不支持所选业务。")
    ensure(not category or category in t.categories, f"{t.code} · 货类超出码头核准范围。")


def actual(at, previous=None):
    ensure(
        at <= timezone.now() and (not previous or previous <= at),
        "实际时间不能在将来或早于前项记录。",
    )


def scope_fields(terminal=False):
    options = SERVICES if terminal else CARRIAGE
    return [
        lines(
            "services",
            "办理业务|Services",
            [choice("service", "类别|Service", options)],
            lo=int(terminal),
            hi=len(options),
            default=[dict(service="box")] if terminal else [],
        ),
        lines(
            "categories",
            "适用货类|Cargo scope",
            [choice("category", "货类|Category", CATEGORIES)],
            lo=int(terminal),
            hi=len(CATEGORIES),
            default=[dict(category="general")] if terminal else [],
        ),
    ]


def scope(r):
    return group(
        "核准范围|Authorised scope",
        [
            *(("业务|Service", label(SERVICES[s])) for s in r.services),
            *(("货类|Cargo", label(CATEGORIES[k])) for k in r.categories),
        ],
    )


def limits(r):
    return group(
        "合同与可售上限|Contract and commercial limits",
        [
            ("凭证|Authority", r.reference),
            ("生效|Effective", r.start),
            ("截止|Through", r.end),
            *((f.label, amount_text(getattr(r, f.key))) for f in LIMITS),
        ],
    )


def picked(rows, key):
    values = [x[key] for x in rows]
    ensure(len(set(values)) == len(values), "列表中有重复选择。")
    return values


def accepted(r):
    return r.state == "active"


def pending(r):
    return r.state == "draft"
