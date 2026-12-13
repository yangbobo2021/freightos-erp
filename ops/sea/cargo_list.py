# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read agent manifest rows into one set of houses and an independent unit ledger."""

from collections import defaultdict
from dataclasses import dataclass, field

from rest_framework.exceptions import ValidationError

from .. import manifest, operator_hooks
from ..boards.forms import text, validate
from ..boards.freight import ensure
from ..boards.sheets import message
from ..localization import message as localized
from ..models import Container
from ..movement import CONTAINERS, WATER
from ..quantities import DIMENSIONS, WEIGHT_ONLY_FIELDS, Amount
from .loads import box_code
from .models import SeaUnit

UNIT_COLUMNS = {
    "unit": "箱号或批次",
    "type": "箱型或批次类型",
    "seal": "封志",
    "marks": "唛头",
    "sku": "SKU",
}
ALIASES = (
    {k: k for k in UNIT_COLUMNS}
    | {v: k for k, v in UNIT_COLUMNS.items()}
    | {
        "箱号": "unit",
        "柜号": "unit",
        "封号": "seal",
        "批次": "unit",
        "箱型": "type",
        "containertype": "type",
        "container": "unit",
        "containernumber": "unit",
        "型号": "type",
    }
)
TEMPLATE = tuple(
    (v, "hbl" if k == "hawb" else k)
    for k, v in (manifest.COLUMNS | UNIT_COLUMNS).items()
    if k != "equipment"
)
ROW = [
    text("unit", "箱号或批次|Container or lot", 32),
    text("type", "箱型或批次类型|Equipment or lot type", 8),
    text("seal", "封志|Seal", 40, False),
    text("marks", "唛头|Marks", 160, False),
    text("sku", "SKU", 80, False),
    *WEIGHT_ONLY_FIELDS,
]


@dataclass
class Content:
    position: int
    house: str
    amount: Amount
    marks: str
    sku: str
    cargo: object = None


@dataclass
class Unit:
    code: str
    equipment: str
    seal: str
    rows: list = field(default_factory=list)
    container: object = None

    @property
    def amount(self):
        return sum((r.amount for r in self.rows), Amount())

    @property
    def labels(self):
        return list(dict.fromkeys(r.house for r in self.rows))


def group(board, d):
    checksum, rows = manifest.source(d["manifest"], ALIASES, ("unit", "type"))
    jobs = {}
    units = {}
    per_house = defaultdict(list)
    errors = {}
    loose = d["service"] == "loose"
    fcl = d["service"] == "fcl"
    for n, raw in rows:
        try:
            detail = validate(ROW, board.req, None, {f.key: raw.get(f.key, "") for f in ROW})
            ensure(loose or detail["volume"] > 0, "整箱或拼箱装载体积应大于零。")
            code = detail["unit"].upper()
            equipment = detail["type"].upper()
            seal = detail["seal"]
            if loose:
                ensure(
                    equipment in WATER and equipment not in (*CONTAINERS, "LCL"),
                    "请填写实际非箱货批次类型。",
                )
            else:
                code = box_code(code)
                ensure(equipment in CONTAINERS, "请使用有效的实体箱型。")
                ensure(seal, "请核对清单上的实际封志。")
            unit = units.setdefault(code, Unit(code, equipment, seal))
            ensure(
                (equipment, seal) == (unit.equipment, unit.seal), "同一装载单元的箱型或封志不一致。"
            )
            key = raw["hawb"]
            label = key or d["mbl"]
            ensure(not fcl or not unit.rows or unit.labels == [label], "整箱不能共用不同单票。")
            values = {
                k: v for k, v in raw.items() if k not in UNIT_COLUMNS and k not in DIMENSIONS and v
            }
            entry = jobs.setdefault(key, (n, {"hawb": key, "customer": raw["customer"]}))
            for k, v in values.items():
                ensure(
                    k not in entry[1] or entry[1][k] == v, "同票静态资料不一致，请核实客户和分单。"
                )
                entry[1][k] = v
            row = Content(n, label, Amount.of(detail), detail["marks"], detail["sku"])
            unit.rows.append(row)
            per_house[key].append((unit, row))
        except ValidationError as exc:
            errors[f"第 {n} 行"] = message(exc.detail)
    if errors:
        raise ValidationError(errors)
    ensure(0 < len(jobs) <= 100, "每批支持 1 至 100 票。")
    for key, pairs in per_house.items():
        n, header = jobs[key]
        types = {u.equipment for u, r in pairs}
        if d["service"] != "lcl":
            ensure(len(types) == 1, localized("第 {0} 行所在单票混用箱型或批次类型，请核对。", n))
        mode = "LCL" if d["service"] == "lcl" else next(iter(types))
        count = len({u.code for u, r in pairs})
        ensure(
            header.get("equipment", mode).upper() == mode,
            localized("第 {0} 行单票装载单元不符。", n),
        )
        if fcl:
            ensure(
                header.get("quantity", str(count)) == str(count),
                localized("第 {0} 行整箱数量与清单不符。", n),
            )
            header["quantity"] = str(count)
        elif "quantity" not in header:
            header["_inferred_quantity"] = str(count if loose else 1)
        header["equipment"] = mode
        header.update(sum((r.amount for u, r in pairs), Amount()).payload())
    return checksum, list(jobs.values()), list(units.values())


def reconcile_lines(line, pieces):
    j = line.job
    cargo = [c for c in j.cargo_lines.all() if not c.void_reason] if j else []
    left = {c.pk: Amount(c.packages, c.weight, c.volume) for c in cargo}
    for row in pieces:
        if not cargo:
            ensure(not row.sku, localized("第 {0} 行 SKU 缺少已登记的货物明细。", row.position))
            continue
        items = [c for c in cargo if not row.sku or c.sku == row.sku]
        ensure(
            len(items) == 1, localized("第 {0} 行无法唯一对应货物明细，请核实 SKU。", row.position)
        )
        row.cargo = c = items[0]
        ensure(
            row.amount.fits(left[c.pk]), localized("第 {0} 行超过该货物的剩余数量。", row.position)
        )
        left[c.pk] = left[c.pk] - row.amount
    ensure(
        not any(v != Amount() for v in left.values()),
        localized("{0} 逐项件重体积未核对完。", line.waybill),
    )


def check(board, d, route):
    checksum, rows, units = group(board, d)
    lines = manifest.reconcile_rows(board, d, route, d["mbl"], rows)
    by_house = {r.waybill: r for r in lines}
    codes = {u.code for u in units}
    taken = SeaUnit.objects.filter(workspace=board.ws, code__in=codes).exclude(
        state__in=["returned", "void"]
    )
    ensure(not taken.exists(), "清单中有箱号或批次正在使用，请核对原记录。")
    existing = {
        b.code: b
        for b in Container.objects.filter(workspace=board.ws, returned=False, code__in=codes)
    }
    contents = defaultdict(list)
    for u in units:
        for row in u.rows:
            contents[row.house].append(row)
        if d["service"] != "loose":
            operator_hooks.empty(board.ws, u.code)
        if box := existing.get(u.code):
            job = by_house[u.rows[0].house].job
            ensure(
                d["service"] == "fcl" and job and box.shipment_id == job.pk,
                localized("{0} 已分配给其他业务。", u.code),
            )
            ensure(
                not box.seal or box.seal == u.seal, localized("{0} 和已分配的封志不符。", u.code)
            )
            operator_hooks.container(board.ws, box)
            u.container = box
    for line in lines:
        reconcile_lines(line, contents[line.waybill])
        if line.job:
            ensure(
                not line.job.containers.filter(returned=False).exclude(code__in=codes).exists(),
                localized("{0} 有未列入清单的箱号。", line.job.number),
            )
    return checksum, lines, units
