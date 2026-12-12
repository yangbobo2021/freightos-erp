# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import DESK, LEADS, SALES, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    stamp,
    state,
    table,
)
from ..boards.forms import (
    area,
    choice,
    code,
    day,
    instant,
    lines,
    location,
    number,
    pair,
    proof,
    ref,
    text,
)
from ..boards.freight import INCOTERMS, PARTIES, currency, ensure, lane, qty
from ..boards.freight import amount_text as amount
from ..models import Role
from .attention import changed_order
from .catalog import PRODUCTS, WRITERS, check_units
from .models import Production, TradeOrder
from .service import (
    AGREEMENT,
    KIND,
    PHASES,
    REVISION,
    STATUS,
    available,
    balance,
    ensure_ready,
    items,
    proposal,
    respond,
)
from .service import PARTIES as SIDES


def changeable(r):
    return (
        r.state in ("confirmed", "part", "declined")
        and not r.revisions.filter(state="pending").exists()
    )


def active(r):
    return r.state in ("confirmed", "part") and not r.revisions.filter(state="pending").exists()


def order_lines(default=None):
    return lines(
        "items",
        "订单明细|Items",
        [
            code("line", "行号|Line", 24),
            ref("product", "货主商品|Owned product", PRODUCTS),
            qty(),
            number("price", "单价|Unit price", 0, "999999999999.9999", 4),
        ],
        default=default or [],
    )


def dates(r=None):
    return [
        day("ready", "计划备妥日|Planned ready", default=r.ready if r else None),
        day("due", "约定交付日|Delivery commitment", default=r.due if r else None),
    ]


def response(e):
    return f"{e['by']} · {e['reference']}" if e else ""


class OrderBoard(Board):
    module = "supply"
    slug = "orders"
    title = "采购与销售订单|Purchase & sales orders"
    noun = "订单|Order"
    subtitle = "供需确认、生产交接、按行拆分或合并发运|Agree revisions, follow production and split or merge fulfilment"
    model = TradeOrder
    write = DESK
    select = ("owner", "buyer", "seller")
    columns = (
        "订单|Order",
        "类型|Kind",
        "货主|Owner",
        "供应方|Seller",
        "线路|Lane",
        "交付日|Due",
        "状态|State",
    )
    states = STATUS
    search = (
        "number",
        "buyer__name",
        "seller__name",
        "owner__name",
        "channel",
        "reference",
        "items__product__sku",
        "items__product__name",
    )
    filters = {
        "customer": ("buyer_id", "seller_id"),
        "buyer": "buyer_id",
        "seller": "seller_id",
        "owner": "owner_id",
        "channel": "channel",
        "kind": "kind",
        "shipment": ("items__allocations__dispatch__shipment_id", "releases__shipment_id"),
    }
    order = ("due", "-id")

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            label(KIND[r.kind]),
            r.owner.name,
            r.seller.name,
            lane(r),
            r.due,
            state(r.state, STATUS),
        ]

    def overview(self, q):
        live = q.filter(state__in=["confirmed", "part"])
        return page(
            metrics=[
                ("待确认修改|Awaiting responses", q.filter(revisions__state="pending").count()),
                ("在执行|Open", live.count()),
                ("已超交期|Past due", live.filter(due__lt=timezone.localdate()).count()),
                ("已交付|Delivered", q.filter(state="fulfilled").count()),
            ]
        )

    def display(self, r):
        revisions = list(r.revisions.order_by("-seq"))
        rows = list(items(r))
        outstanding = next((rev for rev in revisions if rev.state == "pending"), None)
        active_revision = next((v for v in revisions if v.seq == r.revision), None)
        latest = outstanding or active_revision or revisions[0]
        money = self.req.commercial
        notes = []
        if outstanding:
            pending = [
                p.name
                for p, reply in [
                    (r.buyer, latest.buyer_response),
                    (r.seller, latest.seller_response),
                ]
                if not reply
            ]
            names = " · ".join(pending)
            notes.append(
                note(
                    [
                        f"第 {latest.seq} 版待确认 · {names}。暂停新增分配。",
                        f"Revision {latest.seq} pending · {names}. New allocations paused.",
                    ],
                    "warning",
                )
            )
        if r.state in ("confirmed", "part") and r.due < timezone.localdate():
            notes.append(
                note(
                    "已超过约定交期，请核对余量及供应方更新。|Past the agreed date. Review remaining quantities with the supplier.",
                    "warning",
                )
            )
        if r.closed:
            notes.append(note([r.closed, r.closed]))
        summary = group(
            "订单信息|Order terms",
            [
                ("客户参考号|Reference", r.reference),
                ("类型|Type", label(KIND[r.kind])),
                ("货主|Owner", external(r.owner, "customers", "name")),
                ("买方|Buyer", external(r.buyer, "customers", "name")),
                ("供应方|Seller", external(r.seller, "customers", "name")),
                ("渠道|Channel", r.channel),
                ("线路|Lane", lane(r)),
                ("贸易条款|Incoterm", r.incoterm),
                ("下单日|Placed", r.placed),
                ("备货日|Ready", r.ready),
                ("交付日|Due", r.due),
                ("备注|Notes", r.notes),
            ],
        )

        def price_sheet(v):
            zh, en = pair(REVISION[v.state])
            return table(
                [
                    f"第 {v.seq} 版 · {zh} · {v.ready} → {v.due}",
                    f"Revision {v.seq} · {en} · {v.ready} → {v.due}",
                ],
                [
                    "行|Line",
                    "SKU",
                    "品名|Product",
                    "数量|Qty",
                    *([f"单价 {r.currency}|Price {r.currency}", "总值|Amount"] if money else []),
                ],
                [
                    [
                        a["line"],
                        a["sku"],
                        a["name"],
                        a["quantity"],
                        *([a["price"], a["value"]] if money else []),
                    ]
                    for a in v.items
                ],
            )

        docs = []
        if active_revision:
            docs.append(
                {
                    "title": pair(KIND[r.kind]),
                    "code": r.reference,
                    "sections": [summary, price_sheet(active_revision)],
                    "footer": pair(f"生效版本 {r.revision}|Agreed revision {r.revision}"),
                }
            )
        choices = []
        fulfil = []
        for row in rows:
            reserved, loaded, delivered = balance(row)
            free = available(row)
            fulfil.append(
                [
                    row.line,
                    link(row.product, "products", "sku", row.product.uom),
                    *[
                        amount(n)
                        for n in (
                            row.quantity,
                            row.produced,
                            row.ready,
                            row.handed,
                            reserved,
                            loaded,
                            delivered,
                            free,
                        )
                    ],
                ]
            )
            choices.append(
                {
                    "line": row.line,
                    "id": row.pk,
                    "quantity": amount(row.quantity),
                    "available": amount(free),
                    "reserved": amount(reserved),
                    "loaded": amount(loaded),
                    "delivered": amount(delivered),
                }
            )
        events = (
            Production.objects.filter(line__order=r)
            .select_related("line", "actor__user")
            .order_by("-at", "-id")
        )
        allocations = [a for row in rows for a in row.allocations.all()]
        return page(
            summary,
            price_sheet(latest),
            table(
                "仓库出货|Warehouse releases",
                ["指令|Order", "仓库|Warehouse", "交期|Due", "状态|State"],
                [
                    [link(x, "outbound"), x.contract.warehouse.code, stamp(x.due), x.state]
                    for x in r.releases.select_related("contract__warehouse")
                ],
            )
            if r.kind == "sale" and r.releases.exists()
            else None,
            table(
                "生效订单履约|Effective fulfilment",
                [
                    "行|Line",
                    "SKU",
                    "约定|Order",
                    "完工|Made",
                    "备妥|Ready",
                    "交接|Handed",
                    "已分配|Reserved",
                    "已装|Loaded",
                    "交付|Delivered",
                    "可发|Free",
                ],
                fulfil,
            ),
            table(
                "发运记录|Dispatches",
                ["批次|Batch", "行|Line", "单票|Job", "计划|Planned", "实际|Actual"],
                [
                    [
                        link(a.dispatch, "dispatches"),
                        a.line.line,
                        external(a.dispatch.shipment, "shipments"),
                        amount(a.quantity),
                        amount(a.actual),
                    ]
                    for a in allocations
                ],
            ),
            table(
                "订单修订|Revision history",
                [
                    "版本|Rev",
                    "备货|Ready",
                    "交期|Due",
                    "买方|Buyer",
                    "供应方|Seller",
                    "状态|State",
                    "依据|Reason",
                ],
                [
                    [
                        rev.seq,
                        rev.ready,
                        rev.due,
                        response(rev.buyer_response),
                        response(rev.seller_response),
                        state(rev.state, REVISION),
                        rev.reason,
                    ]
                    for rev in revisions
                ],
            ),
            table(
                "生产交接|Production history",
                ["行|Line", "环节|Phase", "数量|Qty", "发生时间|At", "凭据|Reference", "记录人|By"],
                [
                    [
                        e.line.line,
                        label(PHASES[e.phase]),
                        amount(e.quantity),
                        stamp(e.at),
                        e.reference,
                        e.actor.user.username,
                    ]
                    for e in events
                ],
            ),
            *[price_sheet(v) for v in revisions if v != latest],
            notes=notes,
            prints=docs,
            metrics=[
                ("生效版本|Effective revision", r.revision),
                ("订单行|Items", len(latest.items)),
                ("可发货行|Ready lines", sum(available(row) > 0 for row in rows)),
                ("约定交付日|Delivery date", r.due),
            ],
            extra={
                "state": r.state,
                "revision": r.revision,
                "lines": choices,
                "pending": outstanding.seq if outstanding else None,
            },
        )

    @command(
        "new",
        "新建订单|New order",
        [
            choice("kind", "订单类型|Type", KIND, default="purchase"),
            text("reference", "外部订单号|Order reference"),
            ref("buyer", "买方|Buyer", PARTIES),
            ref("seller", "供应方|Supplier", PARTIES),
            text("channel", "渠道|Channel", 60, default="B2B"),
            currency(default="USD"),
            choice("incoterm", "贸易条款|Incoterm", INCOTERMS),
            location("origin", "起运地|Origin"),
            location("destination", "目的地|Destination"),
            day("placed", "订购日|Order date"),
            *dates(),
            order_lines(),
            area("notes", "协作备注|Notes"),
            proof("订单依据|Order evidence"),
        ],
        create=True,
        style="primary",
        roles=SALES,
        help="采购单以买方为货主，销售单以供应方为货主。商品须属于货主。|Buyer owns a purchase order. Seller owns a sales order. Use items from the owner's catalog.",
    )
    def submit(self, r, d):
        ensure(d["buyer"] != d["seller"], "请分别选择买方与供应方。")
        ensure(d["origin"] != d["destination"], "起讫地必须不同。")
        ensure(d["placed"] <= timezone.localdate(), "下单日不能在未来。")
        purchase = d["kind"] == "purchase"
        order = self.add(
            TradeOrder,
            "PO" if purchase else "SO",
            owner=d["buyer" if purchase else "seller"],
            **{k: v for k, v in d.items() if k not in ("items", "evidence")},
        )
        proposal(self.req, order, d, d["evidence"])
        return order

    def release_fields(self, r):
        from ..fulfilment.outbound import new_fields

        return new_fields(r)

    @command(
        "outbound",
        "从仓库出货|Fulfil from warehouse",
        "release_fields",
        roles=(*LEADS, Role.OPS, Role.WAREHOUSE, Role.SERVICE),
        when=lambda r: r.kind == "sale" and active(r),
    )
    def from_warehouse(self, r, d):
        from ..fulfilment import service

        return service.OUT, service.create(self, d, r)

    def response_fields(self, r):
        rev = r.revisions.get(state="pending")
        available = {k: v for k, v in SIDES.items() if not getattr(rev, k + "_response")}
        return [
            choice("party", "反馈方|Respondent", available, default=next(iter(available))),
            choice("decision", "意见|Response", AGREEMENT),
            proof("对方确认或拒绝凭证|Counterparty evidence"),
        ]

    @command(
        "respond",
        "登记供需回执|Record response",
        "response_fields",
        when=lambda r: r.revisions.filter(state="pending").exists(),
        style="primary",
        help="按实际收到的回执登记。双方接受后启用新版本。|Record an actual response. Both parties must agree for a revision to take effect.",
    )
    def answer(self, r, d):
        respond(self.req, r, d)

    def amend_fields(self, r):
        v = r.revisions.get(seq=r.revision) if r.revision else r.revisions.order_by("-seq").first()
        return [
            *dates(v),
            order_lines(
                [{k: item[k] for k in ("product", "line", "quantity", "price")} for item in v.items]
            ),
            proof("变更原因|Change reason"),
        ]

    @command("amend", "发起修订|Propose change", "amend_fields", when=changeable, roles=SALES)
    def amend(self, r, d):
        proposal(self.req, r, d, d["evidence"])

    def production_fields(self, r):
        return [
            choice(
                "line",
                "订单行|Order item",
                {i.pk: f"{i.line} · {i.product.sku} · {i.product.uom}" for i in items(r)},
            ),
            choice("phase", "生产环节|Phase", PHASES),
            qty("quantity", "本次增量|Additional units"),
            instant("at", "发生时间|Event time"),
            text("reference", "本次作业凭据|Event receipt", 160),
        ]

    @command(
        "production",
        "登记生产交接|Production event",
        "production_fields",
        roles=WRITERS,
        when=active,
    )
    def record(self, r, d):
        ensure_ready(r)
        line = r.items.get(pk=d["line"])
        key = d["phase"]
        value = getattr(line, key) + d["quantity"]
        check_units(line.product, value)
        ensure(
            value <= {"produced": line.quantity, "ready": line.produced, "handed": line.ready}[key],
            "当前环节累计数量超过上游完成量。",
        )
        ensure(
            timezone.localdate(d["at"]) >= r.placed
            and d["at"] <= timezone.now()
            and not line.events.filter(at__gt=d["at"]).exists(),
            "请按时间顺序登记下单后的实际进度。",
        )
        event = self.add(
            Production,
            line=line,
            phase=key,
            at=d["at"],
            reference=d["reference"],
            quantity=d["quantity"],
            actor=self.req.member,
        )
        revise(line, **{key: value})
        record_event(
            self.req,
            event,
            "production",
            r.number,
            line=line.line,
            phase=key,
            quantity=d["quantity"],
        )

    @command(
        "cancel",
        "撤销订单|Cancel order",
        [proof("撤销凭据|Evidence")],
        roles=LEADS,
        style="danger",
        when=lambda r: r.state not in ("cancelled", "fulfilled"),
    )
    def cancel(self, r, d):
        ensure(not any(any(balance(item)) for item in items(r)), "存在已发运或已分配的货量。")
        for pending in r.revisions.filter(state="pending"):
            revise(pending, state="withdrawn")
        revise(r, state="cancelled", closed=d["evidence"])
        changed_order(self.req, r)
