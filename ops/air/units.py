# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Commercial ULD availability and freight assignment. No aircraft load calculation."""

import re

from ..access import Conflict, record_event, revise
from ..boards.base import (
    Board,
    command,
    group,
    label,
    link,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, code, lines, number, proof, ref, text
from .common import FIELDS, GROUND, Amount, demand
from .models import ULD, Packing
from .planner import FLIGHT_REF, hash_values

STATES = {
    "open": "装配中|Open",
    "sealed": "已封签|Sealed",
    "returned": "已交还|Returned",
    "void": "已撤销|Void",
}


def used(u):
    return Amount.total(p for p in u.packing.all() if p.active)


def free(unit):
    cargo = used(unit)
    return unit.gross_limit - unit.tare - cargo.weight, unit.cube_limit - cargo.volume


def available(hop):
    return {
        str(u.pk): u
        for u in hop.flight.units.filter(state="open").prefetch_related("packing").order_by("code")
    }


def open_loads(hop):
    return {
        str(load.pk): load
        for load in hop.booking.loads.filter(pieces__gt=0).select_related(
            "house__shipment", "house__credential"
        )
    }


def selection(hop):
    keys = {k: f"{v.house.label} · {Amount.of(v).show()}" for k, v in open_loads(hop).items()}
    return choice("load", "分单|House", keys)


def snapshot(hop, units):
    return hash_values(
        hop.pk, hop.version, [(k, u.version, [str(v) for v in free(u)]) for k, u in units.items()]
    )


def plan_packing(hop, allow_loose):
    units = available(hop)
    loads = open_loads(hop)
    capacity = {key: free(unit) for key, unit in units.items()}
    preview = []
    rows = []
    demand(len(units) <= 400, "可用集装器过多，请核对航班的集装器清单。")
    # Constrained houses first, then descending relative volume. Minimise residual capacity.
    order = sorted(
        loads.values(),
        key=lambda x: (x.house.shipment.equipment != "ULD", -x.volume, -x.weight, x.pk),
    )
    for item in order:
        amount = Amount.of(item)
        candidates = []
        for key, (w, v) in capacity.items():
            if amount.weight <= w and amount.volume <= v:
                score = (w - amount.weight) / w + (v - amount.volume) / v
                candidates.append((score, key))
        if not candidates and (not allow_loose or item.house.shipment.equipment == "ULD"):
            message = f"{item.house.label} 没有满足整份件重体积的集装器。请增加可用集装器或手动拆分。|No available ULD fits all of {item.house.label}. Add capacity or split manually."
            return suggestions("pack", [], message)
        selected = "loose"
        target = label("散装|Loose")
        if candidates:
            _, selected = min(candidates)
            w, v = capacity[selected]
            capacity[selected] = (w - amount.weight, v - amount.volume)
            target = link(units[selected], "air-units", "code")
        rows.append({"load": str(item.pk), "unit": selected, **amount.payload()})
        preview.append([item.house.label, target, amount.show()])
    parcel = option(
        "按分单分配|Allocate by house",
        "优先安排指定集装器的货物，按体积由大到小选择余量合适的容器。|Place ULD-only freight first, then use descending volume and best fit.",
        {"packing": rows, "snapshot": snapshot(hop, units)},
        [
            table(
                "商业舱位分配|Freight allocation",
                ["运单|House", "容器|ULD", "件重体积|Freight"],
                preview,
            )
        ],
    )
    return suggestions(
        "pack",
        [parcel],
        "依据已登记件重和容积生成候选方案。实际尺寸、适载及现场确认另行核实。|Proposal based on registered commercial allowances. Confirm actual fit and acceptance with the handler.",
    )


def packing_form(hop):
    options = {"loose": "散装|Loose"}
    for k, u in available(hop).items():
        w, v = free(u)
        options[k] = f"{u.code} · {w} kg · {v} m³"
    defaults = [
        {
            "load": k,
            "unit": "loose" if item.house.shipment.equipment != "ULD" else "",
            **Amount.of(item).payload(),
        }
        for k, item in open_loads(hop).items()
    ]
    return [
        lines(
            "packing",
            "分配明细|Allocations",
            [selection(hop), choice("unit", "集装器与剩余量|ULD and balance", options), *FIELDS],
            hi=500,
            default=defaults,
            hint="同一分单可拆到多个容器，合计须与该批次完全相符。|Split a house across units as long as all amounts reconcile.",
        ),
        text("snapshot", "仓位版本|Allocation version", 64, False, readonly=True),
        text("receipt", "配载记录号|Packing reference", 160),
    ]


def allocate(board, hop, d):
    units = available(hop)
    loads = open_loads(hop)
    if d["snapshot"] and d["snapshot"] != snapshot(hop, units):
        raise Conflict("集装器或可用余量已变动，请重算。")
    demand(not hop.packing.filter(active=True).exists(), "本段已有配载。")
    unallocated = {k: Amount.of(load) for k, load in loads.items()}
    spare = {k: free(u) for k, u in units.items()}
    seen = set()
    touched = set()
    for row in d["packing"]:
        key, unit = row["load"], row["unit"]
        demand((key, unit) not in seen, "请合并同一分单在同一容器的分配。")
        seen.add((key, unit))
        portion = Amount.of(row)
        unallocated[key] = unallocated[key].split(portion)
        if unit == "loose":
            demand(loads[key].house.shipment.equipment != "ULD", "指定集装器的分单不能散装。")
        else:
            w, v = spare[unit]
            demand(w >= portion.weight and v >= portion.volume, "集装器重量或体积超过登记余量。")
            spare[unit] = w - portion.weight, v - portion.volume
            touched.add(unit)
        board.add(
            Packing,
            hop=hop,
            load=loads[key],
            unit=units.get(unit),
            receipt=d["receipt"],
            **portion.data(),
        )
    demand(not any(s.pieces for s in unallocated.values()), "本次配载未覆盖全部分单件重体积。")
    for key in touched:
        u = units[key]
        revise(u)
        record_event(board.req, u, "pack", booking=hop.booking.number, receipt=d["receipt"])
    revise(hop)
    record_event(
        board.req, hop, "pack", hop.booking.number, rows=d["packing"], receipt=d["receipt"]
    )


def remove_packing(req, hop, evidence):
    demand(not hop.depart, "已实际启运。")
    packs = hop.packing.filter(active=True).select_related("unit")
    touched = {}
    for p in packs:
        if p.unit:
            demand(p.unit.state == "open", "有集装器已封签，请核实并办理解封。")
            touched[p.unit_id] = p.unit
        revise(p, active=False)
    for unit in touched.values():
        revise(unit)
        record_event(req, unit, "unpack", booking=hop.booking.number, evidence=evidence)
    revise(hop, state="planned", accepted=None, acceptance="")
    record_event(req, hop, "unpack", hop.booking.number, evidence=evidence)


@register
class Units(Board):
    module = "air"
    slug = "air-units"
    title = "集装器|ULD control"
    noun = "集装器|ULD"
    subtitle = "按航班管理分配、封签与交还|Assignment, seal and return by flight"
    model = ULD
    write = GROUND
    select = ("flight",)
    prefetch = ("packing",)
    search = ("number", "code", "owner", "flight__code", "seal")
    filters = {"flight": "flight_id"}
    states = STATES
    columns = (
        "集装器|ULD",
        "航班|Flight",
        "所有人|Owner",
        "已装件数|Pieces",
        "含自重 kg|Gross kg",
        "体积 m³|Volume",
        "状态|State",
    )

    def row(self, u):
        qty = used(u)
        return [
            link(u, self.slug, "code", u.number),
            link(u.flight, "flights", "code"),
            u.owner,
            qty.pieces,
            str(qty.weight + u.tare),
            str(qty.volume),
            state(u.state, STATES),
        ]

    def display(self, u):
        qty = used(u)
        w, v = free(u)
        return page(
            group(
                "集装器记录|Unit",
                [
                    ("集装器号|Code", u.code),
                    ("航班|Flight", link(u.flight, "flights", "code")),
                    ("所有人|Owner", u.owner),
                    ("自重 kg|Tare", str(u.tare)),
                    ("总重上限 kg|Limit", str(u.gross_limit)),
                    ("容积上限 m³|Cube", str(u.cube_limit)),
                    ("封签|Seal", u.seal),
                    ("交还|Return", u.return_receipt),
                ],
            ),
            table(
                "配载明细|Allocation",
                ["订舱|Order", "分单|House", "货量|Freight", "凭据|Receipt"],
                [
                    [
                        link(p.hop.booking, "air-bookings"),
                        p.load.house.label,
                        Amount.of(p).show(),
                        p.receipt,
                    ]
                    for p in u.packing.filter(active=True).select_related(
                        "hop__booking", "load__house"
                    )
                ],
            ),
            metrics=[
                ("已装件数|Pieces", qty.pieces),
                ("含自重 kg|Gross", str(qty.weight + u.tare)),
                ("剩余 kg|Free kg", str(w)),
                ("余容 m³|Free m³", str(v)),
            ],
            extra={"pieces": qty.pieces, "weight": str(w), "volume": str(v), "state": u.state},
        )

    @command(
        "new",
        "登记集装器|Assign ULD",
        [
            ref("flight", "航班|Flight", FLIGHT_REF),
            code("code", "集装器编号|Unit ID", 16),
            text("owner", "所有人|Owner", 100),
            number("tare", "自重 kg|Tare kg", 0),
            number("gross_limit", "登记总重上限 kg|Gross limit kg"),
            number("cube_limit", "登记容积上限 m³|Volume limit m³"),
        ],
        create=True,
        style="primary",
    )
    def create(self, r, d):
        demand(d["gross_limit"] > d["tare"], "自重不能达到或超过登记总重上限。")
        demand(re.fullmatch(r"[A-Z0-9-]{4,16}", d["code"]), "请填写有效集装器编号。")
        demand(
            not self.query()
            .filter(code=d["code"])
            .exclude(state__in=["returned", "void"])
            .exists(),
            "集装器已分配且尚未交还。",
        )
        return self.add(ULD, "UL", **d)

    @command(
        "seal",
        "登记封签|Seal ULD",
        [text("seal", "封签或交接编号|Seal or handover", 160)],
        when=lambda u: u.state == "open",
        style="primary",
    )
    def seal(self, u, d):
        demand(used(u).pieces and u.flight.state == "scheduled", "请先核对航班和配载记录。")
        revise(u, state="sealed", seal=d["seal"])
        record_event(self.req, u, "seal_record", seal=u.seal, allocated=used(u).payload())

    @command(
        "unseal",
        "撤销封签|Reopen ULD",
        [proof("撤销凭据|Authority")],
        when=lambda u: u.state == "sealed",
        style="danger",
    )
    def unseal(self, u, d):
        demand(
            not u.packing.filter(active=True, hop__depart__isnull=False).exists(),
            "已有实际出发记录。",
        )
        record_event(self.req, u, "seal_removed", seal=u.seal, evidence=d["evidence"])
        revise(u, state="open", seal="")

    @command(
        "return",
        "交还集装器|Return ULD",
        [proof("交还凭据|Return receipt")],
        when=lambda u: u.state == "sealed",
    )
    def give_back(self, u, d):
        demand(
            not u.packing.filter(active=True).exclude(hop__state="completed").exists(),
            "请完成所有相关航段的到货理货。",
        )
        revise(u, state="returned", return_receipt=d["evidence"])

    @command(
        "void",
        "取消分配|Void allocation",
        [proof()],
        when=lambda u: u.state == "open",
        style="danger",
    )
    def void(self, u, d):
        demand(not u.packing.filter(active=True).exists(), "请先撤回相应配载。")
        revise(u, state="void", return_receipt=d["evidence"])
