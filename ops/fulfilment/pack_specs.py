# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import command, group, label, link, page, register, state
from ..boards.forms import choice, code, count, flag, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import ensure, qty
from ..supply.catalog import PRODUCTS, check_units
from ..warehouse import common as c
from . import carton_plan as plan
from .models import BoxType, PackRule

KINDS = {
    "carton": "纸箱|Carton",
    "crate": "木箱|Crate",
    "tote": "周转箱|Reusable box",
    "pallet": "托盘单元|Pallet unit",
    "other": "其他|Other",
}
ROTATION = {
    "any": "允许转向|All rotations",
    "upright": "保持直立|Upright",
    "fixed": "固定朝向|Fixed orientation",
}
AXES = {"length": "长|Length", "width": "宽|Width", "height": "高|Height"}


def dimensions(zh, en, prefix=""):
    result = []
    for key, v in AXES.items():
        a, b = v.split("|")
        result.append(count(prefix + key, f"{zh}{a} mm|{en} {b} mm", 1, 100000))
    return result


def active(x):
    return x.state == "active"


class Versioned(c.StockBoard):
    write = LEADS
    states = {"active": "启用|Active", "inactive": "停用|Retired"}

    @command("retire", "停用规格|Retire", [proof()], when=active, style="danger")
    def retire(self, r, d):
        revise(r, state="inactive", reason=d["evidence"])


@register
class Boxes(Versioned):
    title = "包装规格|Packaging"
    subtitle = "按协议维护实测内外尺寸、皮重、限重和混装范围。|Approved inner and outer sizes, tare and gross limits by agreement."
    slug = plan.BOXES
    noun = "包装规格|Packaging"
    model = BoxType
    select = ("contract__warehouse", "contract__owner")
    search = ("number", "code", "contract__warehouse__code", "contract__owner__name")
    filters = {
        "customer": "contract__owner_id",
        "warehouse": "contract__warehouse_id",
        "contract": "contract_id",
    }
    columns = [
        "包装|Package",
        "仓库|Warehouse",
        "货主|Owner",
        "类型|Kind",
        "内尺寸 mm|Inner mm",
        "皮重 kg|Tare kg",
        "限重 kg|Limit kg",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            label(KINDS[r.kind]),
            plan.dimensions(r.size),
            num(r.tare),
            num(r.limit),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "规格与约束|Specification",
                [
                    ("包装代码|Code", r.code),
                    ("协议|Agreement", link(r.contract, c.TERMS)),
                    ("类型|Kind", label(KINDS[r.kind])),
                    ("可用内尺寸 mm|Usable inside mm", plan.dimensions(r.size)),
                    ("交运外尺寸 mm|Outside mm", plan.dimensions(r.outer)),
                    ("皮重 kg|Tare kg", num(r.tare)),
                    ("毛重上限 kg|Gross limit kg", num(r.limit)),
                    ("允许混装|Mix products", "✓" if r.mixed else "×"),
                    ("实测依据|Evidence", r.evidence),
                    ("停用原因|Retired", r.reason),
                ],
            )
        )

    @command(
        "new",
        "新增包装规格|New packaging",
        [
            ref("contract", "仓储协议|Agreement", c.CONTRACTS),
            code("code", "包装代码|Code", 48),
            choice("kind", "类型|Kind", KINDS, default="carton"),
            *dimensions("内", "Inner"),
            *dimensions("外", "Outer", "outer_"),
            qty("tare", "皮重 kg|Tare kg", 0),
            qty("limit", "毛重上限 kg|Gross limit kg"),
            flag("mixed", "允许不同商品混装|Mix compatible products"),
            proof("实测依据|Measurement reference"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        c.applicable(d["contract"])
        ensure(d["tare"] < d["limit"], "皮重须低于毛重上限。")
        ensure(all(d["outer_" + k] >= d[k] for k in AXES), "外尺寸不得小于可用内尺寸。")
        return self.add(BoxType, "BX", **d)


@register
class Rules(Versioned):
    title = "商品装箱规则|Packing rules"
    subtitle = "按实测包装单元限定数量、尺寸、允许转向和叠放。|Measured product packs, orientations and stacking restrictions."
    slug = plan.RULES
    noun = "装箱规则|Pack rule"
    model = PackRule
    select = ("product__owner",)
    search = ("number", "product__sku", "product__name", "product__owner__name", "group")
    filters = {"customer": "product__owner_id", "product": "product_id"}
    columns = [
        "规则|Rule",
        "SKU",
        "货主|Owner",
        "单元数量|Units in pack",
        "尺寸 mm|Size mm",
        "摆向|Rotation",
        "混装组|Group",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.product(r.product),
            r.product.owner.name,
            num(r.content),
            plan.dimensions(r.size),
            label(ROTATION[r.rotation]),
            r.group,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "单元与摆向|Unit and orientation",
                [
                    ("商品|Product", c.product(r.product)),
                    ("单位|Unit", r.product.uom),
                    ("每单元数量|Pack quantity", num(r.content)),
                    ("重量 kg|Weight kg", num(r.product.weight * r.content)),
                    ("尺寸 mm|Size mm", plan.dimensions(r.size)),
                    ("摆向|Rotation", label(ROTATION[r.rotation])),
                    ("允许叠放|Stackable", "✓" if r.stack else "×"),
                    ("混装组|Compatible group", r.group),
                    ("依据|Evidence", r.evidence),
                    ("停用原因|Retired", r.reason),
                ],
            )
        )

    @command(
        "new",
        "新增装箱规则|New pack rule",
        [
            ref("product", "商品|Product", PRODUCTS),
            qty("content", "每单元数量|Units per pack", default="1"),
            *dimensions("单元", "Pack"),
            choice("rotation", "摆向|Orientation", ROTATION, default="fixed"),
            flag("stack", "允许叠放|Stackable"),
            text(
                "group",
                "混装组|Mix group",
                80,
                False,
                hint="仅同组可混装。留空视为默认组。|Only matching groups can mix. Blank means the default group.",
            ),
            proof("实测依据|Measured dimensions and constraints"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        p = d["product"]
        check_units(p, d["content"])
        ensure(p.tracking != "serial" or d["content"] == 1, "序列号商品须逐件追踪。")
        return self.add(PackRule, "PRL", **d)
