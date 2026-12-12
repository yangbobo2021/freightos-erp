# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind executable work orders to the exact available lots, revision and station."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..fulfilment.allocation import sort_key
from ..movement import Category
from ..supply.catalog import check_units
from . import common as c
from . import ledger
from .models import KitInput, KitOrder, MaterialBill, MaterialPart, StockPosition

BILLS = "material-bills"
SLUG = "kit-orders"
OPS = {"assemble": "组装|Assemble", "split": "拆解|Disassemble", "service": "增值加工|Process"}
KINDS = {
    "kit": "套装|Kit",
    "label": "贴标|Labelling",
    "repack": "换装|Repacking",
    "custom": "其他增值工序|Other service",
}
ACTIVE = ("reserved", "running", "check")


def components(r):
    return r.parts.select_related("product").order_by("pk")


def validate(product, kind, quantity, reversible, parts):
    check_units(product, quantity)
    seen = set()
    ensure(
        product.state == "active" and product.owner.active and product.category != Category.BONDED,
        "请选用在用且非监管的货主商品。",
    )
    for p, n in parts:
        check_units(p, n)
        ensure(
            p.pk not in seen
            and p.owner_id == product.owner_id
            and p.state == "active"
            and p.category != Category.BONDED,
            "每项物料须唯一、在用、同货主且非监管。",
        )
        seen.add(p.pk)
    if kind == "kit":
        ensure(product.pk not in seen, "套件不可使用自身作为零件。")
    else:
        ensure(not reversible, "仅套件可以授权拆解。")
        if product.pk in seen and kind == "label":
            ensure(dict(parts)[product] == quantity, "贴标前后的商品数量必须相同。")


def submit(board, d):
    parts = [(x["product"], x["quantity"]) for x in d.pop("parts")]
    validate(d["product"], d["kind"], d["quantity"], d["reversible"], parts)
    r = board.add(MaterialBill, "BOM", author=board.req.member, **d)
    for p, n in parts:
        board.add(MaterialPart, recipe=r, product=p, quantity=n)
    return r


def retire(board, r, state, reason):
    ensure(not r.orders.filter(state__in=ACTIVE).exists(), "在用工单须先完成或撤销。")
    revise(r, state=state, reason=reason)
    record_event(board.req, r, "retire_recipe", reason=reason)


def review(board, r, d):
    independent(board, r)
    accept = d["decision"] == "accept"
    if accept:
        prior = MaterialBill.objects.filter(product=r.product, code=r.code, state="active").first()
        if prior:
            retire(board, prior, "superseded", r.number)
        parts = [(x.product, x.quantity) for x in components(r)]
        validate(r.product, r.kind, r.quantity, r.reversible, parts)
        if r.kind == "kit":
            visited = set()
            next_ids = {p.pk for p, n in parts}
            while next_ids:
                ensure(r.product_id not in next_ids, "物料清单存在循环依赖。")
                visited.update(next_ids)
                next_ids = (
                    set(
                        MaterialPart.objects.filter(
                            recipe__product_id__in=next_ids,
                            recipe__kind="kit",
                            recipe__state="active",
                        ).values_list("product_id", flat=True)
                    )
                    - visited
                )
    revise(
        r,
        state="active" if accept else "rejected",
        decision=d["evidence"],
        reviewer=board.req.member,
    )


def flows(recipe, operation):
    materials = [(x.product, x.quantity) for x in components(recipe)]
    result = [(recipe.product, recipe.quantity)]
    if operation == "split":
        return result, materials
    return materials, result


def volume(rows):
    current = ledger.Load()
    for p, n in rows:
        current.add(p, n)
    return current


def station_load(b):
    # Reserve the larger of input/output load as each pending job progresses.
    current = ledger.load(b.positions)
    jobs = KitOrder.objects.filter(station=b, state__in=("reserved", "running")).select_related(
        "recipe__product"
    )
    for job in jobs:
        inputs, results = flows(job.recipe, job.operation)
        before, after = volume(inputs), volume(results)
        current.owners.update(before.owners | after.owners)
        current.skus.update(before.skus | after.skus)
        for field in ("weight", "volume"):
            peak = max(getattr(before, field), getattr(after, field))
            if job.state == "running":
                peak -= getattr(before, field)
            setattr(current, field, getattr(current, field) + peak * job.runs)
    return current


def fit(b, inputs, outputs, requested):
    current = station_load(b)
    n = requested
    for group in [inputs, outputs]:
        load = volume(group)
        for p, _ in group:
            ledger.capacity(b, p, 0, current)
        ensure(len(load.skus | current.skus) <= b.max_skus, "加工位可容纳的 SKU 种类不足。")
        if load.weight:
            n = min(n, int((b.weight - current.weight) // load.weight))
        if load.volume:
            n = min(n, int((b.volume - current.volume) // load.volume))
    return max(n, 0)


def calculate(d):
    contract, recipe, b = d["contract"], d["recipe"], d["station"]
    operation, runs, due = d["operation"], d["runs"], d["due"]
    now = timezone.now()
    c.applicable(contract, now)
    ensure(
        c.today(contract.warehouse, now) <= due and (not contract.end or due <= contract.end),
        "请核对排产交期与合同有效期。",
    )
    ensure(
        b.warehouse_id == contract.warehouse_id
        and b.usage == "value"
        and b.warehouse.kind != "bonded",
        "请在合同仓的普通加工位作业。",
    )
    ensure(
        recipe.state == "active" and recipe.product.owner_id == contract.owner_id,
        "请选择已生效的同货主清单。",
    )
    ensure(
        (recipe.kind == "kit") == (operation != "service")
        and (operation != "split" or recipe.reversible),
        "加工类型或拆解授权与清单不一致。",
    )
    inputs, outputs = flows(recipe, operation)
    ensure(all(p.state == "active" for p, n in inputs + outputs), "清单含已停用商品。")
    qty = fit(b, inputs, outputs, runs)
    capacity = qty
    stocks = StockPosition.objects.filter(
        lot__contract=contract,
        lot__product_id__in=[p.pk for p, n in inputs],
        state="active",
        condition="free",
    ).select_related(*c.ACTIVE)
    candidates = defaultdict(list)
    for x in stocks:
        if c.usable(x, now) and (
            not x.lot.expiry or (x.lot.expiry - due).days >= contract.min_days
        ):
            candidates[x.lot.product_id].append(x)
    rows = []
    for p, n in inputs:
        available = sum((x.available for x in candidates[p.pk]), Decimal(0))
        qty = min(qty, int(available // n))
        rows.append(
            [p.sku, p.uom, num(n), num(runs * n), num(available), num(max(0, n * runs - available))]
        )
    selected = []
    for p, n in inputs:
        remaining = qty * n
        for pos in sorted(candidates[p.pk], key=lambda x: sort_key(x, contract.policy)):
            if not remaining:
                break
            take = min(remaining, pos.available)
            selected.append((pos, take))
            remaining -= take
    values = dict(
        contract=contract.pk,
        station=b.pk,
        recipe=recipe.pk,
        operation=operation,
        runs=qty,
        due=str(due),
    )
    records = [(p.pk, p.version, p.lot.version, p.bin.version, num(n)) for p, n in selected]
    values["snapshot"] = canonical_digest(
        values,
        contract.version,
        recipe.version,
        b.version,
        records,
        [(p.pk, p.version, num(n)) for p, n in inputs + outputs],
    )
    return (
        qty,
        selected,
        values,
        dict(
            shortages=rows,
            requested=runs,
            station_limit=capacity,
            policy=contract.policy,
            outputs=[[p.sku, p.uom, num(qty * n)] for p, n in outputs],
        ),
    )


def material_table(data):
    return table(
        "物料与缺口|Material constraints",
        [
            "SKU",
            "单位|Unit",
            "单批|Per run",
            "原需求|Requested",
            "可领用|Eligible",
            "缺口|Shortfall",
        ],
        data["shortages"],
    )


def expected(data):
    return table("预计产出|Planned output", ["SKU", "单位|Unit", "数量|Quantity"], data["outputs"])


def preview(d):
    n, lines, values, data = calculate(d)
    if not n:
        why = " · ".join(f"{r[0]} −{r[5]} {r[1]}" for r in data["shortages"] if r[5] != "0")
        return suggestions(
            "new",
            [],
            notes=[
                note(
                    f"缺料或加工位已满，无法安排一批。{why}|No feasible run due to stock or capacity. {why}",
                    "warning",
                )
            ],
        )
    ensure(len(lines) <= 300, "领料批次超过 300 行，请分批排产。")
    partial = n < d["runs"]
    header = f"安排 {n} 批|Schedule {n} runs"
    cap = data["station_limit"]
    rule = data["policy"].upper()
    sections = [
        material_table(data),
        expected(data),
        table(
            "按货主轮转策略领料|Stock selection",
            ["SKU", "货位|Bin", "库存|Position", "批次|Lot", "有效至|Expiry", "数量|Units"],
            [
                [
                    p.lot.product.sku,
                    p.bin.code,
                    p.number,
                    p.lot.batch or p.lot.serial,
                    p.lot.expiry,
                    num(n),
                ]
                for p, n in lines
            ],
        ),
    ]
    return suggestions(
        "new",
        [
            option(
                header,
                f"{rule} · 工位可排 {cap} 批，已剔除冻结、占用和效期不足的库存。|{rule} · Station fits {cap} requested runs. Held, committed or short-dated stock excluded.",
                values,
                sections,
            )
        ],
        notes=[
            note(
                "已减少批数，缺口尚未安排。|Reduced quantity. Shortfall remains unscheduled.",
                "warning",
            )
        ]
        if partial
        else [],
    )


def reserve(board, d):
    n, materials, values, data = calculate(d)
    if n != d["runs"] or d.pop("snapshot") != values["snapshot"] or len(materials) > 300:
        raise Conflict("物料、清单或排程有变化，请重新测算。")
    r = board.add(
        KitOrder,
        "KIT",
        author=board.req.member,
        state="reserved",
        inputs={**data, "snapshot": values["snapshot"]},
        **d,
    )
    event = ledger.begin(board, r.contract, "allocate", timezone.now(), r.evidence, SLUG, r)
    for pos, quantity in materials:
        board.add(KitInput, order=r, position=pos, quantity=quantity)
        ledger.commit(board, event, pos, quantity)
    return r
