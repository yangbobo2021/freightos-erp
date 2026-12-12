# SPDX-FileCopyrightText: 2026 yangbobo2021
import re

from ..access import DESK, revise
from ..boards.base import Board, command, external, group, label, link, page, register, state
from ..boards.forms import Lookup, area, choice, code, number, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, amount_text, country, ensure, qty
from ..models import Role
from ..movement import Category
from .models import Product

WRITERS = (*DESK, Role.WAREHOUSE)
TRACKING = {
    "plain": "普通|Standard",
    "lot": "批号|Lot",
    "expiry": "批号与效期|Lot and expiry",
    "serial": "序列号|Serial",
}
PRODUCTS = Lookup(
    Product,
    ("number", "sku", "name", "barcode", "owner__name"),
    lambda p: f"{p.sku} · {p.name} · {p.uom} · {p.owner.name}",
    lambda q, req, obj: q.filter(state="active", owner__active=True).select_related("owner"),
)


def check_units(product, amount):
    if product.tracking == "serial":
        ensure(amount == int(amount), "序列号商品数量必须为整数。")


@register
class Products(Board):
    module = "supply"
    slug = "products"
    title = "商品目录|Product catalog"
    noun = "货主商品|Product"
    subtitle = (
        "货主、SKU、单位包装、原产地与追溯方式|Owner-specific items, units, origin and traceability"
    )
    model = Product
    write = WRITERS
    search = ("number", "owner__name", "sku", "name", "barcode", "hs_code")
    filters = {
        "customer": "owner_id",
        "owner": "owner_id",
        "category": "category",
        "country": "country",
    }
    select = ("owner",)
    states = {"active": "在用|Active", "inactive": "停用|Inactive"}
    columns = (
        "SKU",
        "商品|Item",
        "货主|Owner",
        "货类|Cargo",
        "原产地|Origin",
        "追溯|Tracking",
        "状态|State",
    )

    def headline(self, r):
        return f"{r.sku} · {r.name}"

    def row(self, r):
        return [
            link(r, self.slug, "sku", r.barcode),
            r.name,
            external(r.owner, "customers", "name"),
            label(CATEGORIES[r.category]),
            r.country,
            label(TRACKING[r.tracking]),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "商品档案|Product",
                [
                    ("货主|Owner", external(r.owner, "customers", "name")),
                    ("货类|Category", label(CATEGORIES[r.category])),
                    ("商品条码|Barcode", r.barcode),
                    ("计量单位|Unit", r.uom),
                    ("包装|Packaging", r.package),
                    ("每包装单位数|Pack size", amount_text(r.multiple)),
                    ("单位毛重 kg|Unit kg", str(r.weight)),
                    ("单位体积 m³|Unit m³", str(r.volume)),
                    ("原产地|Origin", r.country),
                    ("归类参考|HS reference", r.hs_code),
                    ("追溯方式|Traceability", label(TRACKING[r.tracking])),
                    ("温度下限 °C|Minimum °C", amount_text(r.temperature_min)),
                    ("温度上限 °C|Maximum °C", amount_text(r.temperature_max)),
                    ("备注|Notes", r.notes),
                ],
            ),
            extra={"owner": r.owner_id, "sku": r.sku, "tracking": r.tracking},
        )

    @command(
        "new",
        "新建商品|New product",
        [
            ref("owner", "货主|Owner", PARTIES),
            code("sku", "SKU", 80),
            text("name", "商品名称|Product name", 175),
            code("barcode", "商品条码|Barcode", 64, False),
            choice("category", "货类|Category", CATEGORIES, default=Category.GENERAL),
            country(),
            code("hs_code", "归类参考|HS reference", 16, False),
            code("uom", "计量单位|Unit", 12, default="PCS"),
            text("package", "包装|Packaging", 24, default="CTN"),
            qty("multiple", "每包装单位数|Pack size", default="1"),
            choice("tracking", "追溯|Traceability", TRACKING, default="plain"),
            number("weight", "单位毛重 kg|Unit gross kg", "0.000001", "999999.999999", 6),
            number("volume", "单位体积 m³|Unit volume m³", "0.000001", "999999.999999", 6),
            number("temperature_min", "温度下限 °C|Minimum °C", -273, 999, 2, required=False),
            number("temperature_max", "温度上限 °C|Maximum °C", -273, 999, 2, required=False),
            area("notes", "包装与追溯要求|Handling notes"),
        ],
        create=True,
        style="primary",
    )
    def create(self, r, d):
        low, high = d["temperature_min"], d["temperature_max"]
        if low is not None or high is not None or d["category"] == Category.COLD:
            ensure(low is not None and high is not None and low <= high, "请提供完整的温度范围。")
        if d["hs_code"]:
            ensure(re.fullmatch(r"[A-Z0-9.-]{4,16}", d["hs_code"]), "请核对商品的归类资料。")
        if d["tracking"] == "serial":
            ensure(d["multiple"] == int(d["multiple"]), "序列号商品的包装数量必须为整数。")
        return self.add(Product, "IT", **d)

    @command(
        "deactivate",
        "停止新业务|Deactivate",
        [proof()],
        when=lambda r: r.state == "active",
        style="danger",
    )
    def deactivate(self, r, d):
        revise(r, state="inactive")

    @command("activate", "恢复使用|Reactivate", [proof()], when=lambda r: r.state == "inactive")
    def activate(self, r, d):
        ensure(r.owner.active, "请先启用货主。")
        revise(r, state="active")
