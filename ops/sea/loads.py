# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile package counts and measured quantities per cargo line across units."""

import re
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from string import ascii_uppercase

from django.utils import timezone

from ..access import OPERATIONS, Conflict, record_event, revise
from ..boards.base import external, note, option, suggestions, table
from ..boards.forms import choice, count, instant, lines, number, proof, text
from ..boards.freight import amount_text as fmt
from ..boards.freight import digest, ensure, rounded
from ..commitments import reserved
from ..freight import verify_cargo
from ..models import Container, Role, Stage
from ..movement import REVIEWED
from .models import SeaEvent, SeaUnit, Stuffing
from .planning import Load, measure
from .service import changed

HANDLERS = (*OPERATIONS, Role.WAREHOUSE, Role.DISPATCH)
STATUS = {
    "advised": "预报待核|Advised",
    "open": "待装|Open",
    "sealed": "已封装|Sealed",
    "gated": "已进场|Gate in",
    "aboard": "已装船|On board",
    "landed": "已卸船|Discharged",
    "out": "已出场|Gate out",
    "stripped": "已拆箱|Unpacked",
    "returned": "已归还|Returned",
    "void": "已撤销|Cancelled",
}
EVENTS = {
    **STATUS,
    "origin": "上游交货|Origin handover",
    "custody": "转场接收|Custody receipt",
    "pack": "装入|Packed",
    "unpack": "撤销装入|Unpacked in origin",
    "reopen": "启封|Reopened",
    "review": "核实总重|Mass recorded",
    "correct": "撤回称量|Mass withdrawn",
    "accepted": "已获回执|Mass receipts",
    "approve": "总重复核|Mass review",
}
_DIGITS = dict(zip(ascii_uppercase, [n for n in range(10, 39) if n % 11], strict=True))


def check_digit(prefix):
    ensure(re.fullmatch("[A-Z]{3}U[0-9]{6}", prefix), "箱号应包含三位公司代码、U 和六位序列号。")
    values = [_DIGITS[x] if x in _DIGITS else int(x) for x in prefix]
    return str(sum(n * (2**i) for i, n in enumerate(values)) % 11 % 10)


def box_code(raw):
    value = re.sub("[ -]", "", raw.upper())
    ensure(
        len(value) == 11 and check_digit(value[:10]) == value[10],
        "集装箱编号或校验位不符，请核实实箱。",
    )
    return value


def live_units(booking):
    return booking.units.exclude(state="void")


def active(u):
    return u.contents.filter(voided="").select_related("part__shipment", "line").order_by("pk")


def load(u):
    return sum((measure(row) for row in active(u)), Load())


def max_payload(u):
    return min(u.booking.max_weight, u.gross_limit - u.tare)


def max_cube(u):
    return min(u.booking.max_volume, u.cube_limit)


def expected(u):
    return load(u).weight + u.tare + u.extras


def last(u, *stages):
    events = u.events.all()
    if stages:
        events = events.filter(stage__in=stages)
    return events.order_by("-at", "-pk").first()


def event(board, u, stage, at, proof, station="", **details):
    before = last(u)
    ensure(
        at <= timezone.now() and (not before or at >= before.at),
        "请按实际时间顺序登记已经发生的交接。",
    )
    v = board.add(
        SeaEvent,
        unit=u,
        stage=stage,
        at=at,
        evidence=proof,
        actor=board.req.member,
        station=station,
        detail=details,
    )
    record_event(board.req, v, stage, u.number, at=at, evidence=proof, detail=details)
    return v


def open_unit(board, r, d):
    ensure(not changed(r), "请先核对最新订舱回执。")
    ensure(live_units(r).count() < r.slots, "已经达到本次订舱约定的装载单元数。")
    single = r.service == "fcl"
    part = r.parts.select_related("shipment").get(pk=d["part"], active=True) if single else None
    box = None
    allocated = False
    code = d["code"]
    if r.service != "loose":
        code = box_code(code)
        from ..operator_hooks import empty as protect_empty

        protect_empty(board.ws, code)
        ensure(d["tare"] > 0, "集装箱需提供箱体自重。")
    else:
        ensure(not d["tare"], "非箱货请将箱体自重填零。")
    ensure(d["tare"] < d["gross_limit"], "额定总重应高于自重。")
    existing = Container.objects.filter(workspace=board.ws, returned=False, code=code).first()
    if single:
        j = part.shipment
        ensure(live_units(r).filter(part=part).count() < j.quantity, "单票箱量已满。")
        ensure(j.stage in (Stage.DRAFT, Stage.BOOKED), "本票已开始装运。")
        if existing:
            ensure(existing.shipment_id == j.pk, "箱号已在其他单票使用。")
            box = existing
        else:
            ensure(
                j.containers.filter(returned=False).count() < j.quantity,
                "单票已登记其他箱号，请使用现有集装箱。",
            )
            box = board.add(Container, shipment=j, code=code)
            allocated = True
            record_event(board.req, box, "assign", code, job=j.number, booking=r.number)
            revise(j)
    else:
        ensure(not existing, "该编号已用于单票整箱。")
    u = board.add(
        SeaUnit,
        "SU",
        booking=r,
        part=part,
        code=code,
        container=box,
        created_box=allocated,
        tare=d["tare"],
        gross_limit=d["gross_limit"],
        cube_limit=d["cube_limit"],
        receipt=d["evidence"],
    )
    event(board, u, "open", d["at"], d["evidence"], booking=r.number)
    return "sea-units", u


def remaining(line, used):
    return Load(
        0,
        line.packages - used.pieces,
        line.weight - used.weight,
        (line.volume or Decimal(0)) - used.volume,
    )


@dataclass
class Item:
    key: str
    name: str
    part: object
    line: object
    left: Load


def sources(u):
    parts = u.booking.parts.filter(active=True)
    if u.part_id:
        parts = parts.filter(pk=u.part_id)
    rows = []
    parts = (
        parts.select_related("shipment")
        .prefetch_related("shipment__cargo_lines", "loads")
        .order_by("id")
    )
    for p in parts:
        j = p.shipment
        packed = {}
        for e in p.loads.all():
            if not e.voided:
                packed[e.line_id] = packed.get(e.line_id, Load()) + measure(e)
        cargos = [c for c in j.cargo_lines.all() if not c.void_reason]
        for c in cargos or [None]:
            key = c.pk if c else None
            reference = f"{p.pk}-{key or 0}"
            left = remaining(c or j, packed.get(key, Load()))
            name = (c.sku + " · " + c.goods) if c else j.goods
            rows.append(Item(reference, f"{j.number} · {name} · {left.pieces} pcs", p, c, left))
    return rows


def balance_token(u, rows):
    return digest(
        u.pk, u.booking.version, [(r.key, r.part.shipment.version, r.left.payload()) for r in rows]
    )


def pack_fields(u):
    choices = {s.key: s.name for s in sources(u) if s.left.pieces > 0}
    return [
        instant("at", "实装时间|Loaded at"),
        lines(
            "items",
            "装入明细|Contents",
            [
                choice("source", "单票与货物|Shipment and line", choices),
                count("packages", "包装件数|Packages", 1, 2147483647),
                number("weight", "实装重量 kg|Gross cargo kg"),
                number("volume", "实装体积 m³|Cube m³", 0),
                text("marks", "唛头或批次|Marks or lot", 160, False),
            ],
        ),
        text("snapshot", "余额版本|Balance version", 64, False, readonly=True),
        proof("实装记录|Loading receipt"),
    ]


def suggest(u, d):
    left = sources(u)
    rows = [s for s in left if s.left.pieces > 0]
    current = load(u)
    kg = max_payload(u) - current.weight
    cbm = max_cube(u) - current.volume
    output = []
    for by_size in (True, False):
        used = Load()
        lines = []
        report = []
        for s in sorted(
            rows,
            key=lambda i: max(i.left.weight / max_payload(u), i.left.volume / max_cube(u)),
            reverse=by_size,
        ):
            item = s.left
            w, v = kg - used.weight, cbm - used.volume
            if w <= 0 or (item.volume and v <= 0):
                continue
            ratio = min(Decimal(1), w / item.weight, v / item.volume if item.volume else Decimal(1))
            pieces = int((item.pieces * ratio).to_integral_value(rounding=ROUND_FLOOR))
            if pieces <= 0 or (pieces < item.pieces and not d["split"]):
                continue
            weight = rounded(item.weight * pieces / item.pieces)
            volume = rounded(item.volume * pieces / item.pieces)
            if not weight or weight > w or volume > v or (item.volume and not volume):
                continue
            if pieces < item.pieces and (
                weight >= item.weight or item.volume and volume >= item.volume
            ):
                continue
            used += Load(0, pieces, weight, volume)
            lines.append(
                dict(source=s.key, packages=pieces, weight=fmt(weight), volume=fmt(volume))
            )
            report.append(
                [
                    external(s.part.shipment, "shipments"),
                    s.line.goods if s.line else s.part.shipment.goods,
                    item.pieces,
                    pieces,
                    fmt(weight),
                    fmt(volume),
                ]
            )
            if len(lines) >= 100:
                break
        if not lines or any(
            sorted((x["source"], x["packages"]) for x in lines)
            == sorted((x["source"], x["packages"]) for x in o["values"]["items"])
            for o in output
        ):
            continue
        output.append(
            option(
                "先装大批|Largest lines first" if by_size else "先装小批|Smallest lines first",
                f"{used.pieces} pcs · {fmt(used.weight)} kg · {fmt(used.volume)} m³",
                dict(items=lines, snapshot=balance_token(u, left)),
                [
                    table(
                        "按行分配|Line allocation",
                        [
                            "单票|Shipment",
                            "品名|Item",
                            "余件|Open",
                            "本次|Pack",
                            "重量 kg|Weight",
                            "体积 m³|Volume",
                        ],
                        report,
                    )
                ],
                [
                    f"剩余 {fmt(kg - used.weight)} kg / {fmt(cbm - used.volume)} m³",
                    f"Free {fmt(kg - used.weight)} kg / {fmt(cbm - used.volume)} m³",
                ],
            )
        )
    return suggestions(
        "pack",
        output,
        "按货量、件数和体积估算。拆行默认按件数等比例分摊，请对照现场实测结果、配装限制与作业批准逐项核实。|Quantity estimate only. Split rows use proportional weight and volume. Verify actuals and handling approvals.",
        []
        if output
        else [note("没有符合余量条件的货物。|Nothing fits the remaining quantities.", "warning")],
    )


def pack(board, u, d):
    ensure(u.booking.state == "confirmed" and not changed(u.booking), "需已确认的订舱资料。")
    rows = sources(u)
    if d["snapshot"] and d["snapshot"] != balance_token(u, rows):
        raise Conflict("装载余额已经改变，请重新分配。")
    choices = {s.key: s for s in rows if s.left.pieces > 0}
    used = load(u)
    checked = set()
    for x in d["items"]:
        s = choices.pop(x["source"], None)
        ensure(s, "行号重复或已无余量。")
        part = s.part
        j = part.shipment
        ensure(j.stage in (Stage.DRAFT, Stage.BOOKED), "该票已锁定装载。")
        ensure(
            not reserved(board.ws, j),
            "请先完成订单发运批次的实装复核。",
        )
        from ..carriage.guards import first_handover

        first_handover(j, d["at"])
        verify_cargo(j)
        if j.pk not in checked:
            from ..dossiers.declaration import checkpoint

            checkpoint(j, d["at"])
            checked.add(j.pk)
        if s.line and s.line.category in REVIEWED:
            ensure(s.line.clearance_ref, "特殊货物缺少专项复核凭证。")
        if s.line:
            ensure(s.line.category == j.category, "请按实际货类分别复核装运。")
        p = Load(0, x["packages"], x["weight"], x["volume"])
        free = s.left
        ensure(
            p.pieces <= free.pieces and p.weight <= free.weight and p.volume <= free.volume,
            "实际装入超过来源明细余量。",
        )
        if p.pieces == free.pieces:
            ensure(p == free, "本行装完时，件重体积应与来源明细完全一致。")
        else:
            ensure(
                p.weight < free.weight and (not free.volume or 0 < p.volume < free.volume),
                "部分装入时应给其他包装留出对应货量。",
            )
        used += p
        ensure(
            used.weight <= max_payload(u) and used.volume <= max_cube(u),
            "超过本装载单元的货重或体积上限。",
        )
        board.add(
            Stuffing,
            unit=u,
            part=part,
            line=s.line,
            packages=p.pieces,
            weight=p.weight,
            volume=p.volume,
            marks=x["marks"],
            at=d["at"],
            actor=board.req.member,
            receipt=d["evidence"],
        )
    event(board, u, "pack", d["at"], d["evidence"], total=used.payload())
    revise(u.booking)


def validate_total(job):
    active_part = job.sea_parts.filter(active=True).first()
    ensure(active_part, "请选择有效订舱。")
    packed = sum((measure(row) for row in active_part.loads.filter(voided="")), Load())
    ensure(
        packed == Load(0, job.packages, job.weight, job.volume or Decimal(0)),
        "请逐项核对实装与本票件重体积。",
    )
    units = SeaUnit.objects.filter(contents__part=active_part, contents__voided="").distinct()
    if active_part.booking.service == "fcl":
        ensure(units.count() == job.quantity, "请核对本票所有整箱的实装记录与计划箱量。")
    return units
