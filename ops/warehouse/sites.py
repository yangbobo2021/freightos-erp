# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Facility and owner operating rules, separate from rate agreements."""

from ..access import LEADS, revise
from ..boards.base import command, group, label, link, page, register, state, table
from ..boards.forms import choice, code, count, day, flag, lines, location, number, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, ensure, qty
from ..boards.freight import amount_text as num
from ..bonded.boards import SITES
from ..hubs.common import STATIONS
from ..regions import TIME_ZONES
from . import common as c
from .identifiers import identifier
from .ledger import load
from .models import Bin, StockPosition, StorageContract, Warehouse


def active(r):
    return r.state == "open"


class OpenBoard(c.StockBoard):
    states = c.OPENS

    @command("block", "停用|Block", [proof()], roles=LEADS, when=active, style="danger")
    def block(self, r, d):
        ensure(not getattr(r, "expected_id", None), "存在待搬入指令。")
        ensure(not getattr(r, "counting", False), "请先完成盘点。")
        if isinstance(r, Bin):
            ensure(not r.handling_out.filter(active=True).exists(), "该货位有未完成的搬出指令。")
        if isinstance(r, Warehouse):
            ensure(not r.bins.filter(expected__isnull=False).exists(), "仓库有未完成的搬运指令。")
            ensure(not r.bins.filter(counting=True).exists(), "存在盘点中的货位。")
        revise(r, state="blocked", reason=d["evidence"])

    @command(
        "restore", "重新开放|Reopen", [proof()], roles=LEADS, when=lambda r: r.state == "blocked"
    )
    def restore(self, r, d):
        revise(r, state="open", reason=d["evidence"])


@register
class Houses(OpenBoard):
    model = Warehouse
    slug = c.HOUSES
    title = "仓库网络|Warehouse network"
    subtitle = "配置作业仓、当地时区、场站和监管场所。|Set up warehouses with local clocks and related facilities."
    noun = "仓库|Warehouse"
    columns = [
        "仓库|Site",
        "名称|Name",
        "类型|Type",
        "所在地|Location",
        "时区|Time zone",
        "GLN",
        "状态|State",
    ]
    search = ("code", "name", "place", "number", "gln", "address")
    filters = {"station": "station_id", "place": "place", "kind": "kind"}

    def row(self, r):
        return [
            c.at_site(r),
            r.name,
            label(c.TYPES[r.kind]),
            r.place,
            r.zone,
            r.gln,
            state(r.state, self.states),
        ]

    def headline(self, r):
        return r.code + " · " + r.name

    def display(self, r):
        physical = StockPosition.objects.filter(bin__warehouse=r, quantity__gt=0)
        current = load(physical)
        return page(
            group(
                "作业地|Site",
                [
                    ("地点|Location", r.place),
                    ("类型|Type", label(c.TYPES[r.kind])),
                    ("地址|Address", r.address),
                    ("时区|Time zone", r.zone),
                    ("当地日期|Local date", str(c.today(r))),
                    ("GLN", r.gln),
                    ("中转站|Hub", link(r.station, "hub-stations", "code") if r.station_id else ""),
                    ("监管场所|Customs premises", r.bond.code if r.bond_id else ""),
                    ("最近变更|Last change", r.reason),
                ],
            ),
            table(
                "货主合同|Owner contracts",
                Contracts.columns,
                [
                    Contracts(self.req).row(x)
                    for x in r.contracts.filter(state="active").select_related(
                        "owner", "warehouse"
                    )[:50]
                ],
            ),
            table(
                "货位|Bins",
                Bins.columns,
                [
                    Bins(self.req).row(x)
                    for x in r.bins.select_related("warehouse").order_by("priority", "code")[:100]
                ],
            ),
            metrics=[
                ("启用货位|Open bins", r.bins.filter(state="open").count()),
                ("在库 SKU|On-hand SKUs", len(current.skus)),
                ("占用 kg|Gross kg", num(current.weight)),
                ("占用 m³|Occupied m³", num(current.volume)),
            ],
        )

    @command(
        "new",
        "新建仓库|New warehouse",
        [
            code("code", "仓库代码|Site code", 32),
            text("name", "仓库名称|Warehouse name", 160),
            choice("kind", "类型|Type", c.TYPES, default="contract"),
            location("place", "所在地|Location"),
            choice("zone", "作业时区|Local time zone", {k: k for k in TIME_ZONES}),
            text("address", "地址|Address", 300),
            code("gln", "GLN", 13, False),
            ref("station", "联运场站|Hub", STATIONS, False),
            ref("bond", "监管授权|Customs authorization", SITES, False),
        ],
        roles=LEADS,
        create=True,
        style="primary",
    )
    def new(self, r, d):
        if d["gln"]:
            identifier(d["gln"], 13, "GLN")
        if d["kind"] == "station":
            ensure(
                d["station"]
                and not self.query().filter(station=d["station"], kind="station").exists(),
                "请指定尚未启用中转仓的联运场站。",
            )
        if d["station"]:
            ensure(d["station"].place == d["place"], "所选场站的地点不一致。")
        ensure(
            bool(d["bond"]) == (d["kind"] in ("combined", "bonded")),
            "监管仓和普保共仓须指定有效场所授权。",
        )
        if d["bond"]:
            ensure(d["bond"].country == d["place"][:2], "监管场所法域与所在地不符。")
        return self.add(Warehouse, "WH", **d)


def policies():
    return [
        choice("policy", "取货顺序|Rotation", c.POLICIES, default="fefo"),
        count("min_days", "交接时最少剩余天数|Minimum shelf days at handover", 0, 36500, default=0),
        flag("inspect", "逐批强制质检|Require inspection", True),
        qty("weight", "重量额度 kg|Weight quota kg", required=False),
        qty("volume", "体积额度 m³|Volume quota m³", required=False),
    ]


@register
class Contracts(c.StockBoard):
    model = StorageContract
    slug = c.TERMS
    title = "货主与仓储协议|Storage contracts"
    subtitle = "定义库存归属、轮转顺序、质检和库存容量。|Set ownership, rotation, inspections and space limits."
    noun = "协议|Contract"
    select = ("warehouse", "owner")
    states = {"active": "使用中|Active", "closed": "已终止|Closed"}
    columns = [
        "协议|Contract",
        "仓库|Site",
        "货主|Owner",
        "合同号|Reference",
        "轮转|Rotation",
        "生效日|From",
        "到期日|Until",
        "状态|State",
    ]
    search = ("number", "owner__name", "warehouse__code", "reference")
    filters = {"customer": "owner_id", "warehouse": "warehouse_id", "policy": "policy"}

    def row(self, r):
        return [
            link(r, self.slug),
            c.at_site(r.warehouse),
            c.owner(r),
            r.reference,
            label(c.POLICIES[r.policy]),
            str(r.start),
            str(r.end or ""),
            state(r.state, self.states),
        ]

    def positions(self, r):
        return StockPosition.objects.filter(lot__contract=r, quantity__gt=0).select_related(
            *c.ACTIVE
        )

    def display(self, r):
        from .stock import list_positions

        q = self.positions(r)
        current = load(q)
        return page(
            group(
                "作业约定|Operating agreement",
                [
                    ("仓库|Site", c.at_site(r.warehouse)),
                    ("货主|Owner", c.owner(r)),
                    ("合同号|Reference", r.reference),
                    ("生效|From", str(r.start)),
                    ("到期|Until", str(r.end or "")),
                    ("轮转|Rotation", label(c.POLICIES[r.policy])),
                    ("最少剩余天数|Shelf days", r.min_days),
                    (
                        "质检|Inspection",
                        label("强制|Required" if r.inspect else "按到货情况|By exception"),
                    ),
                    ("约定|Conditions", r.terms),
                    ("最近变更|Latest change", r.reason),
                ],
            ),
            list_positions(q.order_by("-pk")[:100]),
            metrics=[
                ("在库 SKU|SKUs", len(current.skus)),
                (
                    "占用 / 额度 kg|Used / quota kg",
                    num(current.weight) + " / " + (num(r.weight) or "—"),
                ),
                (
                    "占用 / 额度 m³|Used / quota m³",
                    num(current.volume) + " / " + (num(r.volume) or "—"),
                ),
            ],
            extra={
                "weight": num(current.weight),
                "volume": num(current.volume),
                "skus": len(current.skus),
            },
        )

    def downloads(self, r):
        return {
            "statement": ("导出逐位库存|Export inventory by position", r.number + "-inventory.json")
        }

    def download(self, r, key):
        from .stock import statement

        return statement(r, self.positions(r))

    @command(
        "new",
        "开通货主|New owner contract",
        [
            ref("warehouse", "仓库|Warehouse", c.WAREHOUSES),
            ref("owner", "货主|Owner", PARTIES),
            text("reference", "合同号|Reference"),
            day("start", "生效日期|Effective from"),
            day("end", "到期日期|Through", False),
            *policies(),
            proof("作业条件与依据|Operating terms", key="terms"),
        ],
        create=True,
        roles=LEADS,
        style="primary",
    )
    def new(self, r, d):
        ensure(not d["end"] or d["end"] >= d["start"], "请核对合同日期。")
        return self.add(StorageContract, "WC", **d)

    @command(
        "extend",
        "记录续期|Record renewal",
        [day("end", "新到期日|New validity"), proof()],
        roles=LEADS,
        when=lambda r: r.state == "active" and r.end is not None,
    )
    def extend(self, r, d):
        ensure(d["end"] > r.end, "续期须晚于原到期日。")
        revise(r, end=d["end"], reason=d["evidence"])

    @command("close", "终止合同|Close", [proof()], roles=LEADS, when=lambda r: r.state == "active")
    def close(self, r, d):
        ensure(
            not self.positions(r).exists() and not r.openings.filter(state="draft").exists(),
            "该协议仍有库存或待处理期初。",
        )
        ensure(
            not r.transfers_in.filter(state__in=("reserved", "away")).exists(),
            "存在在途或待发调拨。",
        )
        ensure(not r.notices.exclude(state__in=("closed", "void")).exists(), "存在待处理进仓单。")
        ensure(
            not r.releases.exclude(state__in=("sent", "delivered", "void")).exists(),
            "存在待处理出货指令。",
        )
        ensure(
            not r.returns.filter(state__in=("draft", "approved", "intake")).exists(),
            "请先处置待收退货。",
        )
        revise(r, state="closed", reason=d["evidence"])


def bin_fields():
    return [
        code("code", "货位代码|Bin code", 60),
        text("gln_extension", "已分配的 GLN 扩展|Assigned GLN extension", 20, False),
        code("zone", "库区|Zone", 60),
        choice("usage", "用途|Use", c.USES),
        count("aisle", "巷道|Aisle", 0, 9999, default=0),
        count("bay", "列|Bay", 0, 9999, default=0),
        count("level", "层|Level", 0, 999, default=0),
        count("priority", "货位顺序|Sequence", 0, 999999, default=100),
        qty("weight", "承重 kg|Max kg"),
        qty("volume", "容量 m³|Max m³"),
        count("max_skus", "最大 SKU 数|SKU limit", 1, 99999, default=1),
        flag("mixed", "允许混放货主|Allow multiple owners"),
        ref("owner", "专属货主|Dedicated owner", PARTIES, False),
        number("low", "库温下限 °C|Lower °C", -273, 999, 2, required=False),
        number("high", "库温上限 °C|Upper °C", -273, 999, 2, required=False),
    ]


@register
class Bins(OpenBoard):
    model = Bin
    slug = c.BINS
    title = "库区与货位|Zones and bins"
    subtitle = "按用途、容量、温控、货类和混放规则管理库位。|Control slotting, temperature, categories and mixing."
    noun = "货位|Bin"
    columns = [
        "货位|Bin",
        "仓库|Site",
        "库区|Zone",
        "用途|Use",
        "巷列层|Address",
        "承重 kg|Max kg",
        "容积 m³|Max m³",
        "状态|State",
    ]
    search = ("code", "warehouse__code", "zone", "number", "owner__name")
    filters = {
        "customer": "owner_id",
        "warehouse": "warehouse_id",
        "zone": "zone",
        "usage": "usage",
    }
    select = ("warehouse", "owner")
    order = ("warehouse_id", "priority", "aisle", "bay", "level", "code")

    def row(self, r):
        return [
            c.at_bin(r),
            c.at_site(r.warehouse),
            r.zone,
            label(c.USES[r.usage]),
            f"{r.aisle} · {r.bay} · {r.level}",
            num(r.weight),
            num(r.volume),
            state(r.state, self.states),
        ]

    def headline(self, r):
        return r.warehouse.code + " · " + r.code

    def display(self, r):
        from .stock import list_positions

        q = r.positions.filter(quantity__gt=0).select_related(*c.ACTIVE)
        current = load(q)
        from .relay import occupancy
        from .relay_board import stored

        if r.usage in ("relay", "relay_stage"):
            current.weight, current.volume, _, _ = occupancy(r)
        return page(
            group(
                "货位条件|Bin restrictions",
                [
                    ("仓库|Site", c.at_site(r.warehouse)),
                    ("用途|Use", label(c.USES[r.usage])),
                    ("GLN 扩展|GLN extension", r.gln_extension),
                    (
                        "待搬入|Expected handling",
                        link(r.expected, "handling-jobs") if r.expected_id else "",
                    ),
                    ("库区|Zone", r.zone),
                    ("巷列层|Aisle · bay · level", f"{r.aisle} · {r.bay} · {r.level}"),
                    ("顺序|Sequence", r.priority),
                    ("专属货主|Dedicated", c.owner(r) if r.owner_id else ""),
                    ("混放|Multiple owners", label("允许|Yes" if r.mixed else "禁止|No")),
                    (
                        "温度 °C|Temperature °C",
                        f"{num(r.low)} – {num(r.high)}" if r.low is not None else "",
                    ),
                    (
                        "货类|Categories",
                        [
                            "、".join(CATEGORIES[k].split("|")[0] for k in r.categories),
                            ", ".join(CATEGORIES[k].split("|")[-1] for k in r.categories),
                        ]
                        if r.categories
                        else label("未指定|Unspecified"),
                    ),
                    ("依据|Reason", r.reason),
                ],
            ),
            stored(r)
            if r.usage in ("relay", "relay_stage")
            else list_positions(q.order_by("-pk")[:100]),
            metrics=[
                ("占用 / 承重 kg|Used / max kg", num(current.weight) + " / " + num(r.weight)),
                ("占用 / 容积 m³|Used / max m³", num(current.volume) + " / " + num(r.volume)),
                ("SKU", str(len(current.skus)) + " / " + str(r.max_skus)),
            ],
            extra={"weight": num(current.weight), "volume": num(current.volume)},
        )

    def add_bin(self, house, row, categories):
        import re

        ext = row["gln_extension"]
        ensure(
            not ext
            or (
                house.gln and ext not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._-]{1,20}", ext)
            ),
            "货位扩展须有仓库 GLN，并用字母、数字、下划线、点或短横。",
        )
        ensure(
            row["usage"] not in ("relay", "relay_stage") or house.kind == "station",
            "中转专用位须在场站中转仓设置。",
        )
        ensure(
            (row["low"] is None and row["high"] is None)
            or (row["low"] is not None and row["high"] is not None and row["low"] <= row["high"]),
            "温控范围须完整。",
        )
        ensure(not (row["mixed"] and row["owner"]), "专属货位不能混放货主。")
        return self.add(Bin, "WB", warehouse=house, categories=categories, **row)

    @command(
        "new",
        "新建货位|Add bin",
        [
            ref("warehouse", "仓库|Warehouse", c.WAREHOUSES),
            *bin_fields(),
            lines(
                "categories",
                "限定货类|Restrict categories",
                [choice("category", "货类|Category", CATEGORIES)],
                lo=0,
                hi=19,
            ),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        categories = sorted({x["category"] for x in d.pop("categories")})
        return self.add_bin(d.pop("warehouse"), d, categories)
