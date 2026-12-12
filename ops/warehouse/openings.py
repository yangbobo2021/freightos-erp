# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Contract-scoped inventory conversion. Validate the entire file and re-read on review."""

import csv
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import LEADS, revise
from ..boards.base import (
    command,
    group,
    label,
    link,
    option,
    page,
    register,
    route,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.duties import request_action, resolve_action
from ..boards.forms import Lookup, choice, code, csvfile, instant, lines, proof, ref, text, validate
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure, qty
from ..bonded.models import BondLot
from ..controls.registers import CODES, REVIEW, independent
from ..dossiers.common import chronological
from ..supply.catalog import PRODUCTS
from ..supply.models import Product
from . import common as c
from . import ledger as journal
from .models import StockLot, StockOpening, StockPosition, StockPosting

BOND = Lookup(
    BondLot,
    ("reference", "number", "product__sku"),
    lambda x: f"{x.number} · {x.reference} · {x.product.sku}",
    lambda q, req, obj: q.filter(state="active", hold=False).select_related("product"),
)
INPUT = [
    ref("contract", "货主协议|Storage contract", c.CONTRACTS),
    code("reference", "盘存凭据号|Opening reference", 120),
    instant("at", "期初时点|As of"),
]
VALUES = [qty(), choice("condition", "品质|Condition", c.HOLDS, default="free"), *c.TRACK, c.PLATE]
COLUMNS = {
    "sku": "货号",
    "bin": "货位",
    "quantity": "数量",
    "condition": "品质",
    "plate": "容器",
    "batch": "批号",
    "serial": "序列号",
    "manufactured": "生产日期",
    "expiry": "有效至",
    "bond": "监管批次",
}
CSV = csvfile(
    "data",
    "期初 CSV|Opening CSV",
    2_000_000,
    hint="sku,bin,quantity,condition,plate,batch,serial,manufactured,expiry,bond",
)
FILE_FIELDS = [
    code("sku", "SKU", 80),
    code("bin", "货位|Bin", 60),
    code("bond", "监管批次|Supervised lot", 22, False),
    *VALUES,
]
FORM = [
    ref("product", "货主商品|Product", PRODUCTS),
    ref("bin", "货位|Bin", c.bins()),
    ref("bond", "监管批次|Supervised lot", BOND, False),
    *VALUES,
]
CODE = {"合格": "free", "待检": "qa", "隔离": "hold", "残损": "damage"}


def indexed(sources, field, ids):
    keys = list(set(ids))
    records = {}
    for i in range(0, len(keys), 450):
        records.update(
            (getattr(x, field), x) for x in sources.filter(**{field + "__in": keys[i : i + 450]})
        )
    return records


def read_file(board, contract, raw):
    columns = {val: key for key, val in COLUMNS.items()}
    data = []
    try:
        rows = csv.reader(io.StringIO(raw.lstrip("\ufeff"), newline=""), strict=True)
        names = [columns.get(k.strip(), k.strip().lower()) for k in next(rows, [])]
        ensure(
            len(names) == len(set(names))
            and set(names) <= set(COLUMNS)
            and {"sku", "bin", "quantity"} <= set(names),
            "请使用期初模板并提供 SKU、货位、数量。",
        )
        for i, row in enumerate(rows, 2):
            if not row:
                continue
            ensure(
                len(data) < 5000 and len(row) == len(names), f"第 {i} 行列数不符或超过 5000 行。"
            )
            item = dict(zip(names, (x.strip() for x in row), strict=True))
            item["condition"] = CODE.get(item.get("condition"), item.get("condition") or "free")
            try:
                data.append(validate(FILE_FIELDS, board.req, None, item))
            except ValidationError as error:
                raise ValidationError({str(i): error.detail}) from error
    except csv.Error as e:
        raise ValidationError("请检查 CSV 格式。") from e
    ensure(data, "请提供库存行。")
    products = indexed(
        Product.objects.filter(workspace=board.ws, owner=contract.owner),
        "sku",
        [x["sku"] for x in data],
    )
    places = indexed(contract.warehouse.bins, "code", [x["bin"] for x in data])
    bonds = indexed(
        BondLot.objects.filter(workspace=board.ws), "number", [x["bond"] for x in data if x["bond"]]
    )
    for i, x in enumerate(data, 1):
        ensure(
            x["sku"] in products and x["bin"] in places and (not x["bond"] or x["bond"] in bonds),
            f"第 {i} 项的货主商品、货位或监管批次不存在。",
        )
        x["product"] = products[x.pop("sku")]
        x["bin"] = places[x["bin"]]
        x["bond"] = bonds.get(x["bond"])
    return data


def plain(x):
    return dict(
        sku=x["product"].sku,
        product=x["product"].pk,
        bin=x["bin"].pk,
        place=x["bin"].code,
        condition=x["condition"],
        plate=x["plate"],
        quantity=num(x["quantity"]),
        batch=x["batch"],
        serial=x["serial"],
        manufactured=str(x["manufactured"] or ""),
        expiry=str(x["expiry"] or ""),
        bond=x["bond"].pk if x["bond"] else None,
        supervised=x["bond"].number if x["bond"] else "",
    )


def restore(r):
    products = indexed(
        Product.objects.filter(workspace=r.workspace, owner=r.contract.owner),
        "pk",
        [x["product"] for x in r.items],
    )
    bins = indexed(r.contract.warehouse.bins, "pk", [x["bin"] for x in r.items])
    bonds = indexed(
        BondLot.objects.filter(workspace=r.workspace),
        "pk",
        [x["bond"] for x in r.items if x["bond"]],
    )
    for x in r.items:
        ensure(
            x["product"] in products and x["bin"] in bins and (not x["bond"] or x["bond"] in bonds),
            "期初记录对应的基础资料已变动。",
        )
        yield dict(
            x,
            quantity=Decimal(x["quantity"]),
            product=products[x["product"]],
            bin=bins[x["bin"]],
            bond=bonds.get(x["bond"]),
            **{k: date.fromisoformat(x[k]) if x[k] else None for k in ("manufactured", "expiry")},
        )


def validate_rows(contract, at, items):
    chronological(at)
    c.applicable(contract, at)
    live = StockPosition.objects.filter(workspace=contract.workspace, state="active")
    house = contract.warehouse
    rooms = journal.loads(live.filter(bin__warehouse=house))
    current = (
        journal.load(live.filter(lot__contract=contract))
        if contract.weight or contract.volume
        else journal.Load()
    )
    plates = {
        key: (b, owner)
        for key, b, owner in live.exclude(plate="").values_list(
            "plate", "bin_id", "lot__contract_id"
        )
    }
    from .models import HandlingJob, RelayPiece

    for key in (
        HandlingJob.objects.filter(workspace=contract.workspace, active=True)
        .exclude(plate="")
        .values_list("plate", flat=True)
    ):
        plates[key] = (None, None)
    from .relay import ACTIVE as LIVE_PIECES

    for tag, group_tag in RelayPiece.objects.filter(
        workspace=contract.workspace, state__in=LIVE_PIECES
    ).values_list("tag", "group"):
        plates[tag] = (None, None)
        if group_tag:
            plates[group_tag] = (None, None)
    serials = set(
        StockLot.objects.filter(contract__owner=contract.owner)
        .exclude(serial="")
        .exclude(state="empty")
        .values_list("product_id", "serial")
    )
    bonded = defaultdict(Decimal)
    for i, row in enumerate(items, 1):
        p, b, n, condition, plate, bond = [
            row[k] for k in ("product", "bin", "quantity", "condition", "plate", "bond")
        ]
        try:
            ensure(
                p.state == "active"
                and p.owner_id == contract.owner_id
                and b.warehouse_id == house.pk,
                "请核对在用商品、库位和货主。",
            )
            ensure(
                condition in c.HOLDS
                and (
                    b.usage in ("reserve", "pick", "cross")
                    if condition == "free"
                    else b.usage in ("hold", "returns", "receive", "check")
                ),
                "合格库存进入储存或拣选区，其余进入隔离或待检位。",
            )
            journal.trace(p, n, row, at, house, allow_expired=condition != "free", serials=serials)
            if row["serial"]:
                serials.add((p.pk, row["serial"]))
            journal.check_plate(plate)
            if plate:
                ensure(
                    plates.setdefault(plate, (b.pk, contract.pk)) == (b.pk, contract.pk),
                    "同一标签只能在一个货主和货位下使用。",
                )
            if bond:
                bonded[bond.pk] += n
            journal.check_bond(contract, p, bond, bonded[bond.pk] if bond else n, at)
            journal.capacity(b, p, n, rooms[b.pk])
            journal.quota(contract, p, n, current)
            rooms[b.pk].add(p, n)
            current.add(p, n)
        except ValidationError as e:
            raise ValidationError({f"第 {i} 项": e.detail}) from e


def compact(rows):
    return table(
        "前 100 项|First 100 lines",
        [
            "SKU",
            "货位|Bin",
            "数量|Quantity",
            "性质|Condition",
            "标签|Plate",
            "批号|Batch",
            "序列|Serial",
            "生产|Manufactured",
            "有效至|Expiry",
            "监管批次|Supervised lot",
        ],
        [
            (
                x["sku"],
                x["place"],
                x["quantity"],
                label(c.HOLDS[x["condition"]]),
                x["plate"],
                x["batch"],
                x["serial"],
                x["manufactured"],
                x["expiry"],
                x["supervised"],
            )
            for x in rows[:100]
        ],
    )


def post_opening(board, r, items):
    """One physical event with independent positions, reserved numbers and balanced postings."""
    ws = board.ws
    event = journal.begin(board, r.contract, "opening", r.at, r.evidence, c.OPENINGS, r)
    start = ws.sequence + 1
    ws.sequence += len(items) * 2
    ws.save(update_fields=["sequence"])
    year = timezone.localdate().strftime("%y")
    lots = [
        StockLot(
            workspace=ws,
            number=f"WL{year}{start + i:05d}",
            contract=r.contract,
            product=x["product"],
            bond=x["bond"],
            received=r.at,
            last_at=r.at,
            original=x["quantity"],
            on_hand=x["quantity"],
            **{k: x[k] for k in journal.TRACE},
        )
        for i, x in enumerate(items)
    ]
    StockLot.objects.bulk_create(lots, batch_size=300)
    start += len(lots)
    positions = [
        StockPosition(
            workspace=ws,
            number=f"WP{year}{start + i:05d}",
            bin=x["bin"],
            lot=lots[i],
            quantity=x["quantity"],
            condition=x["condition"],
            plate=x["plate"],
            last_at=r.at,
        )
        for i, x in enumerate(items)
    ]
    StockPosition.objects.bulk_create(positions, batch_size=300)
    StockPosting.objects.bulk_create(
        [
            StockPosting(
                workspace=ws,
                event=event,
                position=p,
                quantity=p.quantity,
                reservation=0,
                after=p.quantity,
                committed=0,
            )
            for p in positions
        ],
        batch_size=300,
    )
    from .holds import screen

    screen(lots)
    board.face_bins = {x["bin"].pk for x in items if x["bin"].usage == "pick"}
    return event


def prepare(board, d, data):
    contract = d["contract"]
    validate_rows(contract, d["at"], data)
    item = board.add(
        StockOpening, "WOB", **d, author=board.req.member, items=[plain(x) for x in data]
    )
    request_action(
        board.req, route(c.OPENINGS, item.pk), "opening", item.number + " · 核对期初库存"
    )
    return item


def csv_plan(board, d):
    contract = d["contract"]
    data = read_file(board, contract, d["data"])
    validate_rows(contract, d["at"], data)
    rows = [plain(x) for x in data]
    return rows, canonical_digest(contract.pk, d["reference"], d["at"], rows)


@register
class Opening(c.StockBoard):
    model = StockOpening
    slug = c.OPENINGS
    title = "期初库存|Opening balances"
    subtitle = "录入或导入库存底稿，独立复核所有明细后整批入账。|Review and post validated starting balances as a unit."
    noun = "期初单|Opening"
    states = {**CODES, "active": "已入账|Posted"}
    select = ("contract__owner", "contract__warehouse", "author__user", "reviewer__user", "event")
    columns = [
        "单号|Number",
        "仓库|Warehouse",
        "货主|Owner",
        "凭据号|Reference",
        "时点|As of",
        "行数|Lines",
        "状态|State",
    ]
    filters = {
        "warehouse": "contract__warehouse_id",
        "customer": "contract__owner_id",
        "contract": "contract_id",
    }
    search = ("number", "reference", "contract__warehouse__code", "contract__owner__name")

    def row(self, r):
        return [
            link(r, self.slug),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            r.reference,
            stamp(r.at),
            len(r.items),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "期初库存|Opening balances",
                [
                    ("协议|Contract", link(r.contract, c.TERMS)),
                    ("货主|Owner", c.owner(r.contract)),
                    ("仓库|Warehouse", c.at_site(r.contract.warehouse)),
                    ("凭证|Reference", r.reference),
                    ("时点|Time", stamp(r.at)),
                    ("经办|Author", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("复核|Review", r.reviewer.user.username if r.reviewer_id else ""),
                    ("复核依据|Decision", r.decision),
                    ("流水|Posting", link(r.event, c.EVENTS) if r.event_id else ""),
                ],
            ),
            compact(r.items),
            metrics=[
                ("行数|Lines", len(r.items)),
                ("SKU", len({x["product"] for x in r.items})),
                ("货位|Bins", len({x["bin"] for x in r.items})),
            ],
            extra={"lines": len(r.items), "event": r.event_id, "state": r.state},
        )

    def downloads(self, r):
        return {"items": ("核对全部明细|Review all lines", r.number + "-rows.json")}

    def download(self, r, key):
        import json

        return json.dumps(
            {
                "agreement": r.contract.reference,
                "reference": r.reference,
                "at": r.at.isoformat(),
                "rows": r.items,
            },
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    @command(
        "new",
        "录入期初|Enter opening",
        [
            *INPUT,
            lines("items", "期初明细|Opening lines", FORM),
            proof("盘点与期初依据|Opening evidence"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return prepare(self, d, d.pop("items"))

    @command(
        "check",
        "核对 CSV|Preview CSV",
        [*INPUT, CSV],
        create=True,
        preview=True,
        help="最多 5000 行。必填 sku、bin、quantity，货主来自协议。品质可填 free、qa、hold 或 damage。|Up to 5,000 lines. Include sku, bin and quantity. Use free, qa, hold or damage for condition.",
    )
    def check(self, r, d):
        rows, digest = csv_plan(self, d)
        return suggestions(
            "import",
            [
                option(
                    [f"{len(rows)} 行可送审", f"{len(rows)} lines ready for review"],
                    d["contract"].reference,
                    {
                        **d,
                        "contract": d["contract"].pk,
                        "at": d["at"].isoformat(),
                        "snapshot": digest,
                    },
                    [compact(rows)],
                )
            ],
            "按货主核对 SKU、限额、温度、位置、序列及监管批次。|Owner catalog, capacity, temperature, serial and supervision checks.",
        )

    @command(
        "import",
        "送审期初文件|Submit opening file",
        [
            *INPUT,
            csvfile("data", "来源|Source", 2_000_000, readonly=True),
            text("snapshot", "核对签名|Snapshot", 64, readonly=True),
            proof(),
        ],
        create=True,
        style="hidden",
    )
    def submit(self, r, d):
        rows, digest = csv_plan(self, d)
        ensure(d.pop("snapshot") == digest, "输入或库存依据已变化，请重新核对。")
        d.pop("data")
        item = self.add(StockOpening, "WOB", **d, author=self.req.member, items=rows)
        request_action(
            self.req, route(c.OPENINGS, item.pk), "opening", item.number + " · 核对期初库存"
        )
        return item

    @command(
        "review",
        "独立复核|Review balances",
        [
            choice("decision", "决定|Decision", REVIEW),
            proof("全部明细与盘点差异依据|Verification of all lines"),
        ],
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok:
            items = list(restore(r))
            validate_rows(r.contract, r.at, items)
            ensure(r.items == [plain(x) for x in items], "请核对期初依据。")
            r.event = post_opening(self, r, items)
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )
        resolve_action(self.req, route(self.slug, r.pk), "opening", r.state)
