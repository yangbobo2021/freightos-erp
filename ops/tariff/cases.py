# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS
from ..boards.base import (
    cell,
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    route,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, area, choice, code, day, flag, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, country
from ..controls.registers import REVIEW
from ..models import CargoLine, Stage
from ..supply.catalog import PRODUCTS
from .books import TARIFF_ITEMS, CustomsBoard, item_info
from .decisions import KINDS, STATES, approve, bind, detach, open_decision, withdraw
from .models import Classification, CodeBinding
from .parsing import FLOWS
from .recommend import recommend

PROPERTIES = [
    text("material", "材质与组成|Composition", 300),
    text("purpose", "用途|Function", 300),
    area("features", "规格、工艺及其他特征|Specifications, process and properties", 600),
    country("jurisdiction", "申报法域|Jurisdiction"),
    choice("flow", "申报流向|Flow", FLOWS),
    day("valid_from", "适用起日|From"),
]
PROFILE = [
    ref("owner", "货主|Owner", PARTIES),
    ref("product", "货主商品|Product", PRODUCTS, False),
    code("sku", "货主 SKU|SKU", 80),
    text("name", "商品描述|Description", 200),
    choice("category", "货类|Category", CATEGORIES, default="general"),
    country("origin"),
    *PROPERTIES,
]
EXISTING = [ref("product", "货主商品|Product", PRODUCTS), *PROPERTIES]
LINE = Lookup(
    CargoLine,
    ("sku", "goods", "shipment__number", "shipment__hbl"),
    lambda x: f"{x.shipment.number} · {x.sku} · {x.goods}",
    lambda q, req, c: (
        q.filter(void_reason="", shipment__customer=c.owner, country=c.origin, category=c.category)
        .exclude(shipment__stage__in=[Stage.CLOSED, Stage.CANCELLED])
        .select_related("shipment")
    ),
)
BINDING = Lookup(
    CodeBinding,
    ("cargo__sku", "cargo__shipment__number"),
    lambda x: f"{x.cargo.shipment.number} · {x.cargo.goods}",
    lambda q, req, c: q.filter(classification=c, superseded="").select_related("cargo__shipment"),
)


def other_markets(report, code):
    peers = report.get("peers", [])
    if not peers:
        return None
    return table(
        "同款跨境对照|Same item across jurisdictions",
        ["法域|Market", "流向|Flow", "原记录|Decision", "本地编码|Local code", "比对|Difference"],
        [
            [
                p["jurisdiction"],
                label(FLOWS[p["flow"]]),
                cell(p["number"], route("classifications", p["id"])),
                p["code"],
                label("待查本地编码|Research local code")
                if not code
                else label("前六位不同|HS differs", "warning")
                if p["code"][:6] != code[:6]
                else label("本地细分不同|National suffix differs")
                if p["code"] != code
                else label("编码相同|Same code"),
            ]
            for p in peers
        ],
    )


def evidence(r):
    return table(
        "已核定的相似商品|Reviewed product matches",
        [
            "归类|Decision",
            "SKU",
            "文字相似度|Text similarity",
            "重合词|Matched terms",
            "相同商品|Same SKU",
            "曾修正|Corrected",
        ],
        [
            [
                cell(x["number"], route("classifications", x["id"])),
                x["sku"],
                str(x["agreement"]) + "%",
                ", ".join(x["matched"]),
                label("是|Yes" if x["exact"] else "否|No"),
                label("是|Yes" if x["corrected"] else "否|No"),
            ]
            for x in r["history"]
        ],
    )


def suggest(d):
    if "owner" not in d:
        product = d["product"]
        d.update(
            owner=product.owner,
            sku=product.sku,
            name=product.name,
            category=product.category,
            origin=product.country,
        )
    report, items, token = recommend(d)
    data = {
        **d,
        "owner": d["owner"].pk,
        "product": d["product"].pk if d.get("product") else None,
        "snapshot": token,
    }
    choices = []
    for x in report["ranking"]:
        item = items[x["id"]]
        n = len(x["history"])
        words = "、".join(x["words"])
        sections = [item_info(item)]
        if n:
            sections.append(evidence(x))
        if report["peers"]:
            sections.append(other_markets(report, item.code))
        choices.append(
            option(
                item.code + " · " + item.description[:96],
                [
                    f"同货主已核案例 {n} 条。品目重合词 {words or '无'}。",
                    f"{n} prior decisions from this owner. Schedule matches {words or 'none'}.",
                ],
                {**data, "item": item.pk, "valid_until": str(item.book.valid_until)},
                sections,
                [f"排序分 {x['score']}", f"Rank score {x['score']}"],
            )
        )
    if not choices:
        choices.append(
            option(
                "补充人工依据|Manual research",
                "当前范围未找到足够依据。请查阅当地税则，再选择品目。|Insufficient evidence. Research the applicable schedule before selecting an item.",
                data,
                [other_markets(report, "")] if report["peers"] else [],
            )
        )
    return suggestions(
        "new",
        choices,
        [
            f"已查 {len(report['sources'])} 版税则及 {report['examples']} 份本货主归类。",
            f"Checked {len(report['sources'])} schedules and {report['examples']} owner decisions.",
        ],
        [
            note(
                "排序分仅用于本次比较。复核前请核实适用注释、原料及加工工艺。|Scores rank this search only. Verify applicable notes, materials and production details.",
                "warning",
            )
        ],
    )


@register
class Classifications(CustomsBoard):
    model = Classification
    slug = "classifications"
    title = "商品归类|Classification"
    noun = "归类|Classification"
    subtitle = "结合商品属性、历史核定与本地税则，比较候选并核定用途。|Compare product evidence and approved history with jurisdiction-specific schedules."
    select = ("owner", "product", "item__book", "author__user", "reviewer__user", "prior")
    search = (
        "number",
        "owner__name",
        "sku",
        "name",
        "item__code",
        "material",
        "jurisdiction",
        "reference",
    )
    states = STATES
    filters = {
        "customer": "owner_id",
        "product": "product_id",
        "shipment": "bindings__cargo__shipment_id",
        "jurisdiction": "jurisdiction",
        "flow": "flow",
        "book": "item__book_id",
    }
    columns = [
        "归类|Decision",
        "货主|Owner",
        "SKU",
        "商品|Product",
        "法域|Market",
        "流向|Flow",
        "编码|Code",
        "截至|Until",
        "核定|Review",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.owner.name,
            r.sku,
            r.name,
            r.jurisdiction,
            label(FLOWS[r.flow]),
            link(r.item, "tariff-items", "code"),
            str(r.valid_until),
            state(r.state, STATES),
        ]

    def display(self, r):
        ranking = r.suggestion.get("ranking", [])
        bindings = r.bindings.select_related("cargo__shipment", "actor__user").order_by("-pk")
        alerts = []
        if (
            r.item.book.state != "active"
            or not r.valid_from <= timezone.localdate() <= r.valid_until
            or (r.product_id and r.product.state != "active")
        ):
            alerts.append(
                note(
                    "商品、归类或税则已不在适用范围。|Product, classification or schedule is outside current scope.",
                    "warning",
                )
            )
        return page(
            group(
                "商品依据|Goods",
                [
                    ("货主|Owner", external(r.owner, "customers", "name")),
                    ("SKU", link(r.product, "products", "sku") if r.product else r.sku),
                    ("描述|Name", r.name),
                    ("货类|Cargo", label(CATEGORIES[r.category])),
                    ("原产地|Origin", r.origin),
                    ("组成|Composition", r.material),
                    ("用途|Purpose", r.purpose),
                    ("规格|Properties", r.features),
                ],
            ),
            item_info(r.item),
            group(
                "核定依据|Decision",
                [
                    ("适用时间|Validity", f"{r.valid_from} → {r.valid_until}"),
                    ("来源类型|Basis", label(KINDS[r.kind])),
                    ("文号|Authority", r.reference),
                    ("证照核实|Permits", r.permits),
                    ("归类理由|Reasoning", r.rationale),
                    ("验证依据|Evidence", r.evidence),
                    ("修正理由|Correction", r.correction),
                    ("原归类|Prior", link(r.prior, self.slug) if r.prior else ""),
                    ("提请人|By", r.author.user.username),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("核定时间|Approved", stamp(r.approved_at)),
                    ("复核意见|Review", r.decision),
                    ("终止|Reason", r.reason),
                ],
            ),
            table(
                "单票货项|Cargo bindings",
                [
                    "单票|Shipment",
                    "货品|Goods",
                    "原始编码|Previous",
                    "写入|Copied",
                    "依据|Evidence",
                    "经办|By",
                    "终止|Ended",
                ],
                [
                    [
                        external(x.cargo.shipment, "shipments"),
                        x.cargo.goods,
                        x.previous,
                        label("是|Yes" if x.copied else "否|No"),
                        x.evidence,
                        x.actor.user.username,
                        x.superseded,
                    ]
                    for x in bindings
                ],
            ),
            other_markets(r.suggestion, r.item.code),
            table(
                "当时的候选|Original ranking",
                ["编码|Code", "版本|Source", "排序分|Score", "词项|Terms", "历史核定|History"],
                [
                    [
                        cell(x["code"], route("tariff-items", x["id"])),
                        x["book"],
                        str(x["score"]),
                        ", ".join(x["words"]),
                        ", ".join(y["number"] for y in x["history"]),
                    ]
                    for x in ranking
                ],
            )
            if ranking
            else None,
            evidence(ranking[0]) if ranking and ranking[0]["history"] else None,
            notes=alerts,
            extra={
                "state": r.state,
                "code": r.item.code,
                "algorithm": r.suggestion.get("model"),
                "prior": r.prior_id,
                "bindings": [
                    {"id": x.pk, "cargo": x.cargo_id, "ended": x.superseded} for x in bindings
                ],
            },
        )

    @command(
        "recommend",
        "智能归类|Suggest classifications",
        PROFILE,
        create=True,
        preview=True,
        style="ai",
    )
    def find(self, r, d):
        return suggest(d)

    @command("sku", "按商品找税号|Match a product", EXISTING, create=True, preview=True)
    def bysku(self, r, d):
        return suggest(d)

    @command(
        "new",
        "提请归类|Propose classification",
        [
            *PROFILE,
            ref("item", "适用税号|Schedule item", TARIFF_ITEMS),
            day("valid_until", "有效至|Valid until"),
            choice("kind", "依据类型|Authority", KINDS, default="internal"),
            text("reference", "依据文号|Decision reference", 180, False),
            text("permits", "证照核实|Special cargo review", 300, False),
            area("rationale", "归类说明|Classification rationale", 800, True),
            text("correction", "调整原因|Reason for change", 300, False),
            text("snapshot", "建议版本|Version", 64, False, readonly=True),
            proof("商品资料及归类凭证|Product data and basis"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return open_decision(self, d)

    @command(
        "review",
        "核定归类|Review classification",
        [choice("decision", "决定|Decision", REVIEW), proof("归类复核依据|Review evidence")],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        approve(self, r, d)

    @command(
        "apply",
        "关联货项|Apply to cargo",
        [
            ref("cargo", "单票货项|Cargo line", LINE),
            flag("copy", "同时更新货项原编码|Update the cargo HS field too"),
            proof("适用范围及一致性依据|Scope and product verification"),
        ],
        when=lambda r: r.state == "active",
        style="primary",
    )
    def apply(self, r, d):
        bind(self, r, d)

    @command(
        "release",
        "解除货项关联|End cargo link",
        [ref("binding", "关联货项|Binding", BINDING), proof()],
        when=lambda r: r.bindings.filter(superseded="").exists(),
    )
    def release(self, r, d):
        detach(self.req, d["binding"], d["evidence"])

    @command(
        "withdraw",
        "撤销归类|Withdraw classification",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
    )
    def withdraw(self, r, d):
        withdraw(self.req, r, "withdrawn", d["evidence"])
