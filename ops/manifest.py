# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate a one-master manifest against the forwarder's existing jobs, row by row."""

import copy
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .access import next_number, record_event
from .boards.forms import validate
from .boards.sheets import message, read
from .commitments import due, shipment_dates
from .freight import verify_cargo
from .localization import message as localized
from .models import Customer, Shipment, Stage
from .movement import REVIEWED, Category
from .quantities import FIELDS, WEIGHT_ONLY_FIELDS, Amount, demand

COLUMNS = {
    "shipment": "单票号",
    "hawb": "分单号",
    "kind": "运单类型",
    "customer": "客户",
    "shipper": "发货人",
    "consignee": "收货人",
    "goods": "品名",
    "pieces": "件数",
    "weight": "毛重",
    "volume": "体积",
    "category": "货类",
    "equipment": "装载单元",
    "quantity": "单元数量",
    "reference": "客户参考号",
}
ALIASES = (
    {k: k for k in COLUMNS}
    | {v: k for k, v in COLUMNS.items()}
    | {
        "house": "hawb",
        "hbl": "hawb",
        "houseawb": "hawb",
        "pcs": "pieces",
        "packages": "pieces",
        "kg": "weight",
        "grosskg": "weight",
        "grossweight": "weight",
        "weightkg": "weight",
        "毛重kg": "weight",
        "cbm": "volume",
        "m³": "volume",
        "体积m³": "volume",
        "收货方": "consignee",
        "发货方": "shipper",
    }
)
CATEGORIES = {v.label: v.value for v in Category}
REQUIRED = {"customer", "hawb", "pieces", "weight", "volume"}


@dataclass
class Line:
    position: int
    client: Customer
    job: Shipment | None
    values: dict
    amount: Amount
    waybill: str
    new: bool
    overlaps: tuple

    def identity(self):
        j = self.job
        return [
            self.position,
            self.waybill,
            self.client.pk,
            self.client.version,
            [
                j.pk,
                j.version,
                j.quote.version if j.quote_id else None,
                str(due(j) or ""),
                [[c.pk, c.version] for c in sorted(j.cargo_lines.all(), key=lambda row: row.pk)],
            ]
            if j
            else None,
            list(self.overlaps),
        ]


def key(value):
    return "".join(value.casefold().replace("_", " ").split())


def source(content, extra=None, required=()):
    aliases = ALIASES | (extra or {})
    checksum, names, lines = read(content, limit=300, width=24)
    headers = [aliases.get(key(s)) for s in names]
    demand(
        all(headers)
        and len(set(headers)) == len(headers)
        and REQUIRED.union(required).issubset(headers),
        "请使用清单列名，不得重复或包含未知列。至少包含客户、分单号、件数、毛重和体积。",
    )
    rows = []
    for n, values in lines:
        demand(len(values) <= len(headers), localized("第 {0} 行存在无列名的内容。", n))
        raw = {**dict.fromkeys(headers, ""), **dict(zip(headers, values, strict=False))}
        demand(
            not any(s.startswith("=") or s[:1] in ("+", "@") for s in values),
            localized("第 {0} 行包含疑似公式，请提供普通文本。", n),
        )
        for field in ("shipment", "hawb"):
            if field in raw:
                raw[field] = raw[field].upper()
        rows.append((n, raw))
    return checksum, rows


def parties(board, rows):
    tokens = {row["customer"] for _, row in rows}
    choices = Customer.objects.filter(workspace=board.ws, active=True).filter(
        Q(name__in=tokens) | Q(number__in={value.upper() for value in tokens})
    )
    result = defaultdict(dict)
    for party in choices:
        result[party.name][party.pk] = party
        result[party.number][party.pk] = party
    return result


def matches(board, records):
    numbers = {row.get("shipment") for _, row in records} - {None, ""}
    houses = {row["hawb"] for _, row in records} - {""}
    jobs = (
        Shipment.objects.filter(workspace=board.ws)
        .filter(Q(number__in=numbers) | Q(hbl__in=houses))
        .select_related("quote")
        .prefetch_related("cargo_lines", shipment_dates(board.ws))
    )
    by_number = {}
    by_house = {}
    for job in jobs:
        by_number[job.number] = job
        if job.hbl:
            by_house[job.hbl] = job
    return by_number, by_house


def proposed(board, route, raw, n, client, j, master, direct):
    from .transport import ShipmentSerializer

    amount = Amount.of(
        validate(
            WEIGHT_ONLY_FIELDS if route["mode"] == "ocean" else FIELDS,
            board.req,
            None,
            {k: raw[k] for k in ("pieces", "weight", "volume")},
        )
    )
    hbl = raw["hawb"]
    demand(
        (not direct and hbl and hbl != master) or (direct and not hbl), "请核实分单号。直单应留空。"
    )
    if j:
        demand(j.stage == Stage.DRAFT and not j.consol_id, "原单票已订舱或关联集运。")
        demand(
            j.customer_id == client.pk and all(getattr(j, k) == v for k, v in route.items()),
            "原单票与本次客户、方向或起讫地不符。",
        )
        demand(not j.direct or direct, "原单票为直单。")
    attrs = dict(
        hbl=hbl,
        direct=direct,
        packages=amount.pieces,
        weight=str(amount.weight),
        volume=str(amount.volume),
    )
    for field in (
        "goods",
        "shipper",
        "consignee",
        "category",
        "equipment",
        "quantity",
        "reference",
    ):
        if value := raw.get(field):
            if field == "category":
                value = CATEGORIES.get(value, value.casefold())
            if field == "equipment":
                value = value.upper()
            attrs[field] = value
    if not j:
        if raw.get("_inferred_quantity"):
            attrs.setdefault("quantity", raw["_inferred_quantity"])
        demand(
            all(
                attrs.get(k)
                for k in ("goods", "shipper", "consignee", "category", "equipment", "quantity")
            ),
            "新单票须填写发收货人、品名、货类、装载单元和单元数量。",
        )
        demand(attrs["category"] not in REVIEWED, "此类货物须先在单票复核明细并在清单引用单票号。")
        attrs.update(route, customer=client.pk)
    form = ShipmentSerializer(j, data=attrs, partial=bool(j), context={"request": board.req})
    form.is_valid(raise_exception=True)
    conflicts = []
    if j:
        draft = copy.copy(j)
        for k in attrs:
            value = form.validated_data[k]
            current = getattr(j, k)
            if k != "direct" and current not in ("", None) and current != value:
                conflicts.append(k)
            setattr(draft, k, value)
        demand(not conflicts, localized("与原单票不符 {0}", ", ".join(conflicts)))
        demand(draft.goods and draft.shipper and draft.consignee, "请核实品名、发货人与收货人。")
        verify_cargo(draft)
    overlap = ()
    if not j:
        similar = Shipment.objects.filter(
            workspace=board.ws, customer=client, **route, stage=Stage.DRAFT, consol=None
        ).filter(
            Q(weight=amount.weight, volume=amount.volume)
            | (Q(reference=attrs["reference"]) if attrs.get("reference") else Q(pk__isnull=True))
        )
        overlap = tuple(similar.order_by("-pk").values_list("number", flat=True)[:6])
    return Line(n, client, j, attrs, amount, hbl or master, not j, overlap)


def reconcile(board, d, route, master):
    checksum, rows = source(d["manifest"])
    return checksum, reconcile_rows(board, d, route, master, rows)


def reconcile_rows(board, d, route, master, rows):
    clients = parties(board, rows)
    numbers, houses = matches(board, rows)
    result = []
    errors = {}
    seen = set()
    labels = set()
    for n, row in rows:
        try:
            name = row["customer"]
            found = clients.get(name, {}) | {
                k: v for k, v in clients.get(name.upper(), {}).items() if v.number == name.upper()
            }
            demand(name and len(found) == 1, "请使用唯一且在用的客户编号或准确名称。")
            client = next(iter(found.values()))
            kind = row.get("kind", "").casefold()
            demand(
                kind in ("", "house", "hawb", "hbl", "分单", "direct", "直单"),
                "请将运单类型填写为分单或直单。",
            )
            direct = kind in ("direct", "直单")
            demand(not direct or len(rows) == 1, "直单不能与其他票混用主单。")
            by_name = numbers.get(row.get("shipment"))
            by_house = houses.get(row["hawb"])
            demand(not row.get("shipment") or by_name, "无法找到指定单票号。")
            demand(
                not by_name or not by_house or by_house == by_name, "分单号与单票号指向不同的单票。"
            )
            j = by_name or by_house
            demand(not j or j.pk not in seen, "单票已在其他行使用。")
            line = proposed(board, route, row, n, client, j, master, direct)
            demand(line.waybill not in labels, "此运单号重复。")
            if j:
                seen.add(j.pk)
            labels.add(line.waybill)
            result.append(line)
        except ValidationError as exc:
            errors[f"第 {n} 行"] = message(exc.detail)
    if errors:
        raise ValidationError(errors)
    total = sum((r.amount for r in result), Amount())
    demand(total == Amount.of(d), localized("预报清单为 {0}，与主单不符。", total.show()))
    return result


def create_master(board, data, *, evidence=""):
    from .transport import ConsolSerializer

    form = ConsolSerializer(data=data, context={"request": board.req})
    form.is_valid(raise_exception=True)
    c = form.save(workspace=board.ws, number=next_number(board.ws, "M"))
    record_event(board.req, c, "create", source=board.slug, evidence=evidence)
    return c


def join(board, job, attrs, evidence, *, new=False):
    from .transport import ShipmentSerializer

    form = ShipmentSerializer(job, data=attrs, partial=not new, context={"request": board.req})
    form.is_valid(raise_exception=True)
    result = (
        form.save(workspace=board.ws, number=next_number(board.ws, "S"), owner=board.req.member)
        if new
        else form.save(version=job.version + 1)
    )
    record_event(
        board.req,
        result,
        board.module + "_assembly",
        source=board.slug,
        evidence=evidence,
        created=new,
        consol=result.consol.number,
        hbl=result.hbl,
        pieces=result.packages,
        direct=result.direct,
    )
    if new:
        from .workflow import trigger

        trigger(board.req, result, timezone.localdate())
    return result
