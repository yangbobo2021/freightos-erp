# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from ..access import LEADS, revise
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import Lookup, area, choice, code, count, day, instant, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import country, currency, ensure, money, qty
from ..controls.registers import CODES, REVIEW, independent
from ..entries.models import Entry
from ..entries.validation import attrs
from ..models import CargoLine, Stage
from ..money import formatted, require_amount
from ..supply.catalog import PRODUCTS
from ..tariff.books import CustomsBoard
from . import service as s
from .models import BondExtension, BondLot, BondMove, BondSite

REGIMES = {
    "bond": "保税仓|Customs warehouse",
    "zone": "自由区或特殊监管区|Free or special zone",
    "temp": "临时存储|Temporary storage",
    "processing": "加工监管|Inward processing",
}
MODES = {
    "domestic": "内销进口|Home use",
    "export": "复运出境|Re-export",
    "transfer": "监管调拨|Transfer",
    "temporary": "核准暂离|Temporary removal",
    "destroy": "核准销毁|Authorized destruction",
    "loss": "核准损耗|Authorized shortage",
    "process": "加工核销|Processing discharge",
}
KINDS = {
    **MODES,
    "admit": "入区|Admission",
    "reserve": "预留|Reserve",
    "cancel": "解锁|Unreserve",
    "leave": "暂出或调出|Depart",
    "return": "返还|Return",
    "receive": "调入|Receipt",
    "count": "盘点|Count",
    "reconcile": "解冻|Release hold",
    "extend": "延期|Extension",
}
SITES = Lookup(
    BondSite,
    ("number", "reference", "code", "holder"),
    lambda a: f"{a.code} · {a.reference} · {a.country} · {a.currency}",
    {"state": "active"},
)
GOODS = Lookup(
    CargoLine,
    ("goods", "sku", "lot", "shipment__number", "shipment__customer_name"),
    lambda x: f"{x.shipment.number} · {x.shipment.customer_name} · {x.sku} · {x.goods} · #{x.pk}",
    lambda q, req, obj: (
        q.filter(void_reason="")
        .exclude(shipment__stage__in=[Stage.CANCELLED, Stage.CLOSED])
        .select_related("shipment")
    ),
)
ENTRIES = Lookup(
    Entry,
    ("number", "authority_ref", "procedure"),
    lambda e: f"{e.number} · {e.jurisdiction} · {e.authority_ref}",
    lambda q, req, obj: q.filter(
        shipment=obj.cargo.shipment, jurisdiction=obj.site.country, state="released"
    ),
)
SIGN = [choice("decision", "决定|Decision", REVIEW), proof("独立核验依据|Independent verification")]
REF = [code("reference", "凭证号|Authority reference", 120), count("line", "项次|Line", default=1)]
PROC = code("procedure", "监管程序|Procedure", 60)
STATUS = code("status", "海关状态代码|Customs status", 60)
EXP = day("expiry", "监管有效至|Supervision through")
AT = instant("at", "实际时间|Actual time")


def APPROVED(r):
    return r.state == "active"


def audit(r):
    return group(
        "依据与复核|Evidence and review",
        [
            ("经办|Operator", r.author.user.username),
            ("依据|Evidence", r.evidence),
            ("复核|Reviewer", r.reviewer.user.username if r.reviewer else ""),
            ("核验|Decision", r.decision),
            ("备注|Reason", r.reason),
        ],
    )


def amt(n, a):
    return a.currency + " " + formatted(n, a.currency)


def path(r):
    return link(r, s.LOTS)


def posted(r):
    return [
        path(r),
        r.product.sku,
        r.reference + " / " + str(r.line),
        str(r.expiry),
        num(r.stock) + " " + r.product.uom,
        num(r.away),
        num(r.reserved),
        amt(r.exposure, r.site),
        label("差异冻结|On hold", "blocked") if r.hold else state(r.state, Lots.states),
    ]


LOTCOLS = [
    "批次|Lot",
    "SKU",
    "入区凭据|Admission",
    "有效至|Expiry",
    "监管数|Units",
    "在外|Away",
    "预留|Reserved",
    "递延|Exposure",
    "状态|State",
]
MOVECOLS = [
    "出区|Movement",
    "批次|Lot",
    "方式|Type",
    "依据|Reference",
    "数量|Quantity",
    "递延|Suspense",
    "接收方|Recipient",
    "状态|State",
]


def movement(r):
    return [
        link(r, s.MOVES),
        path(r.lot),
        label(MODES[r.kind]),
        r.reference + " / " + str(r.line),
        num(r.quantity) + " " + r.lot.product.uom,
        amt(r.duty, r.lot.site),
        r.recipient,
        state(r.state, Moves.states),
    ]


def document(r):
    def extract(p):
        return dict(
            actor=p.actor.user.username,
            movement=p.move.number if p.move else None,
            **attrs(
                p,
                (
                    "pk",
                    "created_at",
                    "at",
                    "kind",
                    "evidence",
                    "change",
                    "delta",
                    "counted",
                    "stock",
                    "away",
                    "reserved",
                    "committed",
                    "exposure",
                    "hold",
                ),
            ),
        )

    return dict(
        purpose="portfold.bond.lot.v1",
        site=r.site.code,
        authorization=r.site.reference,
        owner=r.product.owner.number,
        shipment=r.cargo.shipment.number,
        product=r.product.sku,
        uom=r.product.uom,
        currency=r.site.currency,
        parent=r.parent.number if r.parent else None,
        source=r.facts,
        **attrs(
            r,
            (
                "number",
                "state",
                "reference",
                "line",
                "procedure",
                "status",
                "declared",
                "quantity",
                "duty",
                "admitted",
                "expiry",
                "evidence",
                "decision",
            ),
        ),
        transactions=[extract(p) for p in r.posts.select_related("move", "actor__user")],
    )


def ledger(r):
    return table(
        "账册最新 100 笔|Latest 100 postings",
        [
            "发生时间|Effective",
            "事项|Activity",
            "出区|Movement",
            "数量变化|Change",
            "递延变化|Duty change",
            "监管数|Units",
            "在外|Away",
            "占用|Reserved",
            "实盘|Count",
            "递延余额|Suspended",
            "经办|Operator",
            "证据|Evidence",
        ],
        [
            (
                stamp(p.at),
                label(KINDS[p.kind]),
                link(p.move, s.MOVES) if p.move else "",
                num(p.change),
                amt(p.delta, r.site),
                num(p.stock),
                num(p.away),
                num(p.reserved),
                num(p.counted),
                amt(p.exposure, r.site),
                p.actor.user.username,
                p.evidence,
            )
            for p in r.posts.select_related("actor__user", "move").order_by("-pk")[:100]
        ],
    )


@register
class Sites(CustomsBoard):
    model = BondSite
    slug = s.SITE
    title = "监管场所授权|Customs premises"
    subtitle = "核实场所、制度、递延限额和授权期限。|Control authorization, regime and exposure."
    noun = "场所|Premises"
    columns = [
        "编号|Number",
        "代码|Code",
        "法域|Country",
        "类型|Regime",
        "持证方|Holder",
        "递延上限|Ceiling",
        "有效至|Through",
        "状态|State",
    ]
    states = CODES
    search = ("number", "code", "holder", "authority", "country", "reference")
    filters = {"country": "country", "kind": "kind"}

    def row(self, r):
        return [
            link(r, self.slug),
            r.code,
            r.country,
            label(REGIMES[r.kind]),
            r.holder,
            amt(r.limit, r),
            str(r.valid_until),
            state(r.state, self.states),
        ]

    def display(self, r):
        active, draft, incoming = s.balances(r)
        return page(
            group(
                "监管授权|Authorization",
                [
                    ("场所|Facility", r.code),
                    ("法域|Jurisdiction", r.country),
                    ("授权|Authority reference", r.reference),
                    ("类型|Regime", label(REGIMES[r.kind])),
                    ("主管机关|Authority", r.authority),
                    ("持证人|Holder", r.holder),
                    ("地址|Address", r.address),
                    ("有效期|Effective", f"{r.valid_from} — {r.valid_until}"),
                    ("监管条件|Terms", r.terms),
                    ("限额|Limit", amt(r.limit, r)),
                ],
            ),
            table(
                "近期批次|Recent lots",
                LOTCOLS,
                [posted(x) for x in r.lots.select_related("product", "site").order_by("-pk")[:80]],
            ),
            history(r),
            audit(r),
            metrics=[
                ("已用|Used", amt(active, r)),
                ("待入区|Pending", amt(draft, r)),
                ("待调入|Inbound", amt(incoming, r)),
                ("剩余|Free", amt(r.limit - active - draft - incoming, r)),
            ],
            extra={"exposure": str(active), "available": str(r.limit - active - draft - incoming)},
        )

    @command(
        "new",
        "登记授权|Register authorization",
        [
            code("code", "场所代码|Site code"),
            code("reference", "批文号|Authorization", 100),
            choice("kind", "监管制度|Regime", REGIMES),
            country("country", "监管地|Jurisdiction"),
            text("authority", "主管机关|Authority", 160),
            text("holder", "持证方|Holder", 180),
            text("address", "场所地址|Address", 300),
            day("valid_from", "有效自|From"),
            day("valid_until", "有效至|Through"),
            currency(),
            money("limit", "据批文核定的递延上限|Authorized exposure limit", lo=0),
            area(
                "terms", "适用范围、期限与限制|Scope, time limits and restrictions", required=True
            ),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        ensure(d["valid_from"] <= d["valid_until"], "请核对授权期限。")
        require_amount(d["limit"], d["currency"], positive=False)
        return self.add(BondSite, "BZS", author=self.req.member, **d)

    @command(
        "review",
        "复核授权|Review authorization",
        SIGN,
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        revise(
            r,
            state="active" if d["decision"] == "accept" else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command("retire", "注销场所|Retire", [proof()], when=APPROVED, roles=LEADS)
    def retire(self, r, d):
        ensure(
            not r.lots.filter(state__in=["draft", "active"]).exists()
            and not r.pending.filter(state__in=s.OPEN).exists(),
            "请先结清入区、在库和在途业务。",
        )
        revise(r, state="withdrawn", reason=d["evidence"])


@register
class Lots(CustomsBoard):
    model = BondLot
    slug = s.LOTS
    title = "保税与自由区账册|Bonded stock"
    subtitle = "按原始货项、凭证行和货主追踪数量及递延。|Track stock and suspended charges by owner and admission line."
    noun = "批次|Lot"
    columns = LOTCOLS
    select = ("product__owner", "site", "cargo__shipment", "author__user", "reviewer__user")
    filters = {
        "site": "site_id",
        "customer": "product__owner_id",
        "shipment": "cargo__shipment_id",
        "product": "product_id",
    }
    search = (
        "number",
        "reference",
        "site__code",
        "cargo__shipment__number",
        "product__sku",
        "product__owner__name",
    )
    states = {**CODES, "active": "监管中|Under supervision", "closed": "已核销|Discharged"}

    def row(self, r):
        return posted(r)

    def display(self, r):
        notices = []
        if r.hold:
            notices.append(
                note(
                    "实物差异待核实。先盘点或按核准损耗处理。|Investigate stock, recount or discharge an authorized shortage.",
                    "danger",
                )
            )
        if r.state == "active" and timezone.localdate() > r.expiry:
            notices.append(
                note(
                    "监管期限已过，请核对主管机关的处置意见。|Past supervision deadline. Verify written instructions.",
                    "danger",
                )
            )
        return page(
            group(
                "入区追溯|Admission details",
                [
                    ("场所|Facility", link(r.site, s.SITE, "code")),
                    ("凭证与项次|Reference", r.reference + " / " + str(r.line)),
                    ("程序|Procedure", r.procedure),
                    ("海关状态|Customs status", r.status),
                    ("货主|Owner", external(r.product.owner, "customers", "name")),
                    ("商品|Product", link(r.product, "products", "sku")),
                    ("单票|Shipment", external(r.cargo.shipment, "shipments")),
                    ("源货物|Cargo", r.cargo.goods + " · #" + str(r.cargo_id)),
                    ("转自|Transferred from", path(r.parent) if r.parent else ""),
                    ("申报总数|Declared", num(r.declared)),
                    ("监管期限|Through", str(r.expiry)),
                    ("入区|Admitted", stamp(r.admitted)),
                    ("初始数|Entered", num(r.quantity) + " " + r.product.uom),
                    ("初始递延|Initial duty", amt(r.duty, r.site)),
                    ("已占用|Committed", amt(r.committed, r.site)),
                    ("含在外占用|Reserved incl. away", num(r.reserved)),
                ],
            ),
            history(r),
            physical(r),
            ledger(r),
            table(
                "出区与暂离|Movements",
                MOVECOLS,
                [
                    movement(x)
                    for x in r.moves.select_related("lot__site", "lot__product").order_by("-pk")[
                        :80
                    ]
                ],
            ),
            audit(r),
            notes=notices,
            metrics=[
                ("场内|On site", num(r.stock - r.away) + " " + r.product.uom),
                ("在外|Away", num(r.away)),
                ("可申请|Available", num(r.available if not r.hold else Decimal(0))),
                ("递延余额|Suspended", amt(r.exposure, r.site)),
            ],
            extra=attrs(
                r,
                (
                    "stock",
                    "exposure",
                    "reserved",
                    "committed",
                    "away",
                    "hold",
                    "available",
                    "state",
                ),
            ),
        )

    def downloads(self, r):
        return {"ledger": ("下载完整账册|Download ledger", r.number + "-ledger.json")}

    def download(self, r, key):
        return json.dumps(
            document(r), cls=DjangoJSONEncoder, ensure_ascii=False, indent=2
        ).encode(), "application/json"

    @command(
        "new",
        "登记入区|Admit goods",
        [
            ref("site", "监管场所|Facility", SITES),
            ref("cargo", "单票货项|Shipment cargo", GOODS),
            ref("product", "货主商品|Owner product", PRODUCTS),
            *REF,
            PROC,
            STATUS,
            qty("declared", "整项申报数量（商品单位）|Declared units for entire cargo line"),
            qty(),
            money("duty", "本批递延金额（场所币种）|Suspended amount in facility currency", lo=0),
            instant("admitted", "入区时间|Admission time"),
            EXP,
            proof("入区许可和实收凭据|Admission and actual goods receipt"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return s.new(self, d)

    @command(
        "review",
        "复核入区|Verify admission",
        SIGN,
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        s.accept(self, r, d)

    @command(
        "move",
        "申请出区或暂离|Request movement",
        [
            choice("kind", "出区方式|Movement", MODES),
            *REF,
            PROC,
            qty(),
            text("recipient", "接收或处置方|Recipient", 180),
            ref("target", "调入场所|Destination facility", SITES, False),
            day("due", "调入或返还期限|Receipt or return due", False),
            ref("entry", "关联放行版本|Released declaration", ENTRIES, False),
            proof("许可原件、申报及处置条件|Authority, filing and terms"),
        ],
        when=APPROVED,
        style="primary",
    )
    def move(self, r, d):
        return s.propose(self, r, d)

    @command(
        "count",
        "登记实盘|Count on site",
        [AT, qty("counted", "场内盘点数量|Physical units", lo="0"), proof()],
        when=APPROVED,
    )
    def count_stock(self, r, d):
        s.count(self, r, d)

    @command("clear", "复核解冻|Reconcile", [proof()], roles=LEADS, when=lambda r: r.hold)
    def clear(self, r, d):
        s.clear(self, r, d)


@register
class Moves(CustomsBoard):
    model = BondMove
    slug = s.MOVES
    title = "出区与核销|Bond movements"
    subtitle = "核实出区、调拨接收及暂离返还凭据。|Verify exits, transfers and temporary removal."
    noun = "申请|Request"
    states = {
        **CODES,
        "approved": "待出区|Authorized",
        "away": "待接收或返还|Away",
        "closed": "完成|Complete",
        "void": "撤回|Withdrawn",
    }
    search = (
        "number",
        "reference",
        "lot__number",
        "recipient",
        "lot__site__code",
        "lot__product__sku",
        "lot__cargo__shipment__number",
    )
    filters = {
        "shipment": "lot__cargo__shipment_id",
        "customer": "lot__product__owner_id",
        "lot": "lot_id",
        "kind": "kind",
    }
    columns = MOVECOLS
    select = (
        "lot__site",
        "lot__cargo__shipment",
        "lot__product",
        "author__user",
        "reviewer__user",
        "target",
        "entry",
    )

    def row(self, r):
        return movement(r)

    def display(self, r):
        return page(
            group(
                "处置与核销|Disposition",
                [
                    ("批次|Lot", path(r.lot)),
                    ("单票|Shipment", external(r.lot.cargo.shipment, "shipments")),
                    ("凭据与项次|Reference", r.reference + " / " + str(r.line)),
                    ("程序|Procedure", r.procedure),
                    ("接收或处置方|Recipient", r.recipient),
                    (
                        "申报|Declaration",
                        link(r.entry, "entries", hint="v" + str(r.entry_revision))
                        if r.entry
                        else "",
                    ),
                    ("调往|Destination", link(r.target, s.SITE, "code") if r.target else ""),
                    ("调入批次|New lot", path(r.intake) if r.intake_id else ""),
                    ("应返或收讫|Due", str(r.due or "")),
                    ("出区|Departure", stamp(r.left_at)),
                    ("办结|Completed", stamp(r.finished_at)),
                    ("回执|Receipt", r.outcome),
                ],
            ),
            table(
                "凭据流水|Activity",
                ["时间|Effective", "批次|Lot", "事项|Event", "经办|Actor", "凭据|Evidence"],
                [
                    (
                        stamp(x.at),
                        path(x.lot),
                        label(KINDS[x.kind]),
                        x.actor.user.username,
                        x.evidence,
                    )
                    for x in r.posts.select_related("lot", "actor__user")
                ],
            ),
            audit(r),
            metrics=[
                ("方式|Mode", label(MODES[r.kind])),
                ("数量|Quantity", num(r.quantity) + " " + r.lot.product.uom),
                ("对应递延|Allocated", amt(r.duty, r.lot.site)),
            ],
            extra=attrs(r, ("quantity", "duty", "state", "intake_id")),
        )

    @command(
        "review",
        "核准处置|Review movement",
        SIGN,
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        s.review(self, r, d)

    @command(
        "cancel",
        "核实撤回|Withdraw",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state in ("draft", "approved"),
    )
    def cancel(self, r, d):
        s.cancel(self, r, d)

    @command(
        "depart",
        "确认实际出区|Confirm physical exit",
        [AT, proof("放行或处置凭据与实际出区记录|Authorization and exit record")],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def depart(self, r, d):
        s.dispatch(self, r, d)

    @command(
        "receive",
        "核实转入|Verify receipt",
        [AT, *REF, STATUS, EXP, proof("入区许可和收讫回执|Admission and receipt")],
        when=lambda r: r.state == "away" and r.kind == "transfer",
        style="primary",
    )
    def receive(self, r, d):
        return s.receive(self, r, d)

    @command(
        "return",
        "核实返还|Confirm return",
        [AT, proof("返还核验记录|Return receipt")],
        when=lambda r: r.state == "away" and r.kind == "temporary",
        style="primary",
    )
    def returned(self, r, d):
        return s.receive(self, r, d)


EXT = "bond-extensions"


def history(record):
    q = record.extensions.all()
    if isinstance(record, BondSite):
        q = q.filter(lot=None)
    return (
        table(
            "延期批文|Extensions",
            ["编号|Number", "批文|Reference", "原期限|Previous", "延至|New date", "状态|State"],
            [
                (
                    link(x, EXT),
                    x.reference,
                    str(x.previous),
                    str(x.valid_until),
                    state(x.state, CODES),
                )
                for x in q.order_by("-pk")[:30]
            ],
        )
        if q.exists()
        else None
    )


def verify_term(site, lot, until):
    ensure(
        site.state == "active"
        and (
            not lot
            or (lot.site_id == site.pk and lot.state == "active" and until <= site.valid_until)
        ),
        "请核对场所、批次和场所授权期限。",
    )
    previous = lot.expiry if lot else site.valid_until
    ensure(until > previous, "延长期限须晚于原期限。")
    return previous


@register
class Extensions(CustomsBoard):
    model = BondExtension
    slug = EXT
    title = "监管延期|Supervision extensions"
    subtitle = "明确区分场所授权和特定入区批次的延长。|Separate facility renewal from individual lot extensions."
    noun = "延期|Extension"
    states = CODES
    columns = [
        "编号|Number",
        "场所|Facility",
        "批次|Lot",
        "批文|Authority reference",
        "原期限|Through",
        "新期限|Extended",
        "状态|State",
    ]
    search = ("number", "reference", "site__code", "lot__number")
    select = ("lot", "site")
    filters = {"lot": "lot_id", "site": "site_id"}

    def row(self, r):
        return [
            link(r, EXT),
            link(r.site, s.SITE, "code"),
            path(r.lot) if r.lot else "",
            r.reference,
            str(r.previous),
            str(r.valid_until),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "监管变更|Supervision",
                list(zip(self.columns[1:-1], self.row(r)[1:-1], strict=True)),
            ),
            audit(r),
        )

    @command(
        "new",
        "登记延期|Record extension",
        [
            ref("site", "场所|Facility", SITES),
            ref(
                "lot",
                "特定批次（空白为场所续期）|Individual lot (blank for facility renewal)",
                Lookup(
                    BondLot,
                    ("number", "reference", "product__sku"),
                    lambda x: f"{x.number} · {x.reference} · {x.expiry}",
                    {"state": "active"},
                ),
                False,
            ),
            code("reference", "延期批文|Authority reference", 120),
            day("valid_until", "延长至|Extended through"),
            proof("主管机关原件与适用条件|Order and conditions"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        previous = verify_term(d["site"], d["lot"], d["valid_until"])
        return self.add(BondExtension, "BEX", author=self.req.member, previous=previous, **d)

    @command(
        "review",
        "复核延期|Verify extension",
        SIGN,
        when=lambda r: r.state == "draft",
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        approved = d["decision"] == "accept"
        if approved:
            ensure(
                verify_term(r.site, r.lot, r.valid_until) == r.previous, "期限已更新，请重新核实。"
            )
            if r.lot:
                r.lot.expiry = r.valid_until
                s.resolve_action(self.req, s.route(s.LOTS, r.lot_id), "bond-term", r.number)
                s.post(self, r.lot, "extend", r.reference + " · " + d["evidence"][:170])
            else:
                revise(r.site, valid_until=r.valid_until)
        revise(
            r,
            reviewer=self.req.member,
            decision=d["evidence"],
            state="active" if approved else "rejected",
        )


def physical(r):
    if not r.physical.exists() and not hasattr(r.site, "warehouse"):
        return None
    from ..warehouse.transit import tally

    t = tally(r)
    return group(
        "监管与仓库数量|Ledger vs physical stock",
        [
            ("场内监管数|On site per register", num(r.stock - r.away)),
            ("仓库场内数|On site per warehouse", num(t["onsite"])),
            ("未匹配场内|On-site difference", num(t["gap"])),
            ("监管在外|Off site per register", num(r.away)),
            ("仓库在途|In transit per warehouse", num(t["away"])),
            ("未匹配在途|Off-site difference", num(t["transit_gap"])),
        ],
    )
