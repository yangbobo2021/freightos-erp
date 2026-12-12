# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Channel demand and vendor planning. Counteroffers are history, never silent replacements."""

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from ..access import LEADS, SALES, Conflict, record_event, revise
from ..boards.base import Board, command, link, note, option, page, register, state, suggestions
from ..boards.forms import choice, count, day, lines, location, number, proof, ref, text
from ..boards.freight import INCOTERMS, PARTIES, currency, digest, ensure, qty
from ..boards.freight import amount_text as fmt
from .attention import LIVE, attention, latest, new_input
from .catalog import PRODUCTS, WRITERS, check_units
from .forecast import basis, fingerprint, inputs, plan_live, project, require_current, stock
from .models import Forecast, ForecastRelease, InventoryReading, SalesObservation, SupplyPlan
from .orders import OrderBoard
from .panel import REPLIES, SIDES, STATES, periods, rationale, show, warnings


def ongoing(r):
    return r.state != "closed"


def report(req, d):
    return {"by": req.user.username, "at": timezone.now().isoformat(), "evidence": d["evidence"]}


def revision_token(b):
    return digest(b, timezone.localdate())


def adjust(rows, previous):
    """Base a revision on counteroffers when both projections use the same calendar."""
    if not previous:
        return []
    offered = {s["due"]: s for s in previous.periods}
    demand = previous.channel_ack.get("counter", {})
    supply = previous.seller_ack.get("counter", {})
    if not (demand or supply) or set(offered) != {s["due"] for s in rows}:
        return []
    return [
        dict(
            due=k,
            demand=Decimal(demand.get(k, s["demand"])),
            supply=Decimal(supply.get(k, s["supply"])),
        )
        for k, s in offered.items()
    ]


def can_negotiate(r):
    return r.state in ("proposed", "conflict") and not (
        (v := latest(r)).channel_ack and v.seller_ack
    )


def authorise(req, r, v, code):
    plan_live(r)
    require_current(r, v)
    computed = project(
        r,
        v.basis,
        [
            dict(due=x["due"], demand=Decimal(x["demand"]), supply=Decimal(x["supply"]))
            for x in v.periods
        ],
    )
    ensure(
        all(s["ending"] == prior["ending"] for s, prior in zip(computed, v.periods, strict=True)),
        "库存推演发生改变，请重新核对。",
    )
    record_event(req, v, code, r.number, revision=v.seq, snapshot=v.digest)


@register
class Programs(Board):
    module = "supply"
    slug = "replenishment"
    noun = "供需协议|Supply agreement"
    title = "渠道预测与补货|Demand & replenishment"
    subtitle = (
        "按渠道核对库存、协商分期数量、签发补货|Reconcile, negotiate and approve weekly releases"
    )
    model = SupplyPlan
    write = SALES
    states = {k: v for k, v in STATES.items() if k != "superseded"}
    select = ("product__owner", "seller")
    search = (
        "number",
        "product__sku",
        "product__name",
        "product__owner__name",
        "channel",
        "seller__name",
    )
    filters = {
        "customer": ("product__owner_id", "seller_id"),
        "product": "product_id",
        "owner": "product__owner_id",
        "seller": "seller_id",
        "channel": "channel",
    }
    columns = (
        "协议|Agreement",
        "商品|Item",
        "渠道|Channel",
        "供应方|Vendor",
        "库存下限|Minimum",
        "库存上限|Maximum",
        "版本|Rev",
        "状态|State",
    )

    def row(self, r):
        return [
            link(r, self.slug, hint=r.product.owner.name),
            link(r.product, "products", "sku"),
            r.channel,
            r.seller.name,
            fmt(r.minimum),
            fmt(r.maximum),
            r.revision,
            state(r.state, STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("协商中|Negotiating", q.filter(state="proposed").count()),
                ("有分歧|Disagreements", q.filter(state="conflict").count()),
                ("待重算|Changed", q.filter(state="changed").count()),
                ("待签发|Review", q.filter(state="review").count()),
            ]
        )

    def display(self, r):
        return show(r)

    @command(
        "new",
        "新增供需协议|New supply agreement",
        [
            ref("product", "货主商品|Product", PRODUCTS),
            ref("seller", "供应方|Supplier", PARTIES),
            text("channel", "库存及销售渠道|Channel", 60),
            location("origin", "发货地|Origin"),
            location("destination", "到货地|Destination"),
            count("horizon", "计划周数|Weeks", 1, 16, default=4),
            count("lead", "最短供货天数|Lead days", 0, 365, default=5),
            qty("minimum", "库存下限|Minimum stock", 0),
            qty("maximum", "库存上限|Maximum stock"),
            qty("capacity", "每周最大供货量|Weekly supply capacity"),
            proof("供需协议凭证|Agreement"),
        ],
        create=True,
        style="primary",
    )
    def create(self, r, d):
        p = d["product"]
        ensure(d["seller"] != p.owner and d["origin"] != d["destination"], "请核对供应方和起讫地。")
        ensure(
            d["minimum"] < d["maximum"] and d["capacity"] % p.multiple == 0,
            "请检查库存上下限。每周供货上限应为整包装。",
        )
        for field in ("minimum", "maximum", "capacity"):
            check_units(p, d[field])
        return self.add(SupplyPlan, "SP", terms=d.pop("evidence"), **d)

    @command(
        "signals",
        "汇入实销|Record sales",
        [
            lines(
                "items",
                "渠道销售周报|Reported weeks",
                [
                    day("end", "周末日期|Week ending"),
                    qty("sold", "本周销量|Sales", 0),
                    text("source", "报表凭证|Statement", 160),
                ],
            )
        ],
        when=ongoing,
        roles=WRITERS,
        help="按连续七天汇总。补录同一周会保留之前的版本。未报周不作零处理。|One total per seven days. Corrections preserve history. Missing weeks do not count as zero.",
    )
    def observations(self, r, d):
        ends = set()
        old = r.signals.filter(current=True).order_by("-end").first()
        reading = stock(r)
        reference = old.end if old else (reading.day if reading else d["items"][0]["end"])
        for x in d["items"]:
            end = x["end"]
            ensure(
                end not in ends and end <= timezone.localdate() and (reference - end).days % 7 == 0,
                "请按相同星期的周末日期填写，不能重复或晚于今天。",
            )
            ends.add(end)
            check_units(r.product, x["sold"])
            current = r.signals.filter(current=True, end=end).first()
            if current:
                ensure(
                    current.source != x["source"] or current.sold != x["sold"],
                    "已登记相同的实销凭证。",
                )
                revise(current, current=False)
            self.add(SalesObservation, plan=r, actor=self.req.member, **x)
        new_input(self.req, r)

    @command(
        "stock",
        "更新渠道库存|Inventory snapshot",
        [
            day("day", "盘存截止日|Stock through"),
            qty("stock", "账面现货|On hand", 0),
            qty("held", "冻结或隔离|Held stock", 0, default="0"),
            qty("external", "系统外已占用|Other reservations", 0, default="0"),
            proof("盘存依据|Inventory statement"),
        ],
        when=ongoing,
        roles=WRITERS,
        help="请使用销售周报同一截止日口径。本渠道的在途及销售订单会自动纳入，不要重复扣减。|Match the week ending day. Exclude orders managed here from other reservations.",
    )
    def capture(self, r, d):
        before = stock(r)
        sample = r.signals.filter(current=True).first()
        ref = before.day if before else (sample.end if sample else d["day"])
        ensure(
            d["day"] <= timezone.localdate()
            and (d["day"] - ref).days % 7 == 0
            and (not before or d["day"] >= before.day),
            "请选择同一周末，不能早于最近库存或晚于今天。",
        )
        ensure(d["held"] + d["external"] <= d["stock"], "冻结与占用总和不能超过现货。")
        for field in ("held", "external", "stock"):
            check_units(r.product, d[field])
        self.add(InventoryReading, plan=r, actor=self.req.member, source=d.pop("evidence"), **d)
        new_input(self.req, r)

    @command("evaluate", "推演补货|Project supply", when=ongoing, preview=True, style="ai")
    def evaluate(self, r, d):
        plan_live(r)
        b = basis(r)
        rows = project(r, b)
        tips = warnings(b, rows)
        info = "按最近十六周有记录的实际销量回测下一期，从最近值、均值和加权均值中择优。取预测与销售承诺较高者，低于下限按整包装补至上限。|Select by rolling error on reported weeks. Use the larger of demand and confirmed sales. Round up replenishment to full packs when below minimum."
        if (timezone.localdate() - date.fromisoformat(b["asof"])).days >= 7:
            return suggestions(
                "propose",
                [],
                info,
                tips
                + [
                    note(
                        "库存周报已过期，请更新。|Inventory has expired. Record a new snapshot.",
                        "warning",
                    )
                ],
            )
        if b["pending"]:
            return suggestions("propose", [], info, tips)
        candidates = []

        def add(title, selected, reason):
            qty_total = fmt(sum(Decimal(x["supply"]) for x in selected))
            candidates.append(
                option(
                    title,
                    reason,
                    dict(snapshot=revision_token(b), items=inputs(selected)),
                    [rationale(b), periods(selected)],
                    [f"补货 {qty_total} {r.product.uom}", f"Supply {qty_total} {r.product.uom}"],
                )
            )

        add(
            "滚动预测|Rolling forecast"
            if b["estimate"]["n"]
            else "仅按已确认订单起算|Confirmed orders only",
            rows,
            "逐周复核预计结余和交付限制，可调整并留下依据。|Check projected balances and lead time. Document manual adjustments.",
        )
        changes = adjust(rows, latest(r) if r.revision else None)
        if changes:
            from rest_framework.exceptions import ValidationError

            try:
                amended = project(r, b, changes)
            except ValidationError:
                tips.append(
                    note(
                        "上版反馈已超出本期供货条件，请手工协商。|Last counteroffer is outside current limits. Review manually.",
                        "warning",
                    )
                )
            else:
                add(
                    "按对方反馈调整|Apply counteroffers",
                    amended,
                    "合并供需双方建议，保留上版未协商项。|Combine partner suggestions, retaining other quantities.",
                )
        return suggestions("propose", candidates, info, tips)

    @command(
        "propose",
        "提交协商|Propose schedule",
        [
            lines(
                "items",
                "分期计划|Weekly plan",
                [
                    day("due", "期末日|Week ending"),
                    qty("demand", "预测需求|Demand", 0),
                    qty("supply", "补货量|Supply", 0),
                ],
                hi=16,
            ),
            text("snapshot", "推演依据|Basis", 64, False, readonly=True),
            proof("修订或采纳依据|Planning evidence"),
        ],
        when=ongoing,
        help="先使用推演补货载入建议，也可按库存截止日期后每七天手工录入一期。|Load a projection first, or enter every seven-day period after the stock date manually.",
    )
    def propose(self, r, d):
        plan_live(r)
        b = basis(r)
        if d["snapshot"] and d["snapshot"] != revision_token(b):
            raise Conflict("推演依据已更新，请重新核对。")
        ensure(not b["pending"], "请先处理待确认或修订的关联订单。")
        ensure(
            (timezone.localdate() - date.fromisoformat(b["asof"])).days < 7,
            "库存数据已超过一周，请更新。",
        )
        periods = project(r, b, d["items"])
        if r.state in LIVE or r.state == "changed":
            revise(latest(r), state="superseded")
        self.add(
            Forecast,
            plan=r,
            seq=r.revision + 1,
            by=self.req.member,
            reason=d["evidence"],
            digest=fingerprint(b),
            basis=b,
            periods=periods,
        )
        revise(r, state="proposed", revision=r.revision + 1)
        attention(self.req, r)

    def reply_fields(self, r):
        v = latest(r)
        sides = {k: title for k, title in SIDES.items() if not getattr(v, k + "_ack")}
        return [
            choice("side", "反馈方|Respondent", sides, default=next(iter(sides))),
            choice("decision", "处理意见|Reply", REPLIES),
            lines(
                "items",
                "建议调整的周次|Counteroffer",
                [
                    choice("due", "期末日|Week ending", {x["due"]: x["due"] for x in v.periods}),
                    qty("amount", "渠道需求或供应用量|Demand or supply", 0),
                ],
                lo=0,
                hi=r.horizon,
                hint="仅在提出调整时填写，其他情况留空。|Only supply rows for counteroffers.",
            ),
            proof("对方回执|Receipt"),
        ]

    @command(
        "respond",
        "登记预测回执|Record forecast response",
        "reply_fields",
        when=can_negotiate,
        style="primary",
    )
    def reply(self, r, d):
        v = latest(r)
        require_current(r, v)
        ensure(
            bool(d["items"]) == (d["decision"] == "counter"),
            "调整意见需要对应的分期建议，其他情况请留空。",
        )
        other = v.seller_ack if d["side"] == "channel" else v.channel_ack
        ensure(not other or other["evidence"] != d["evidence"], "每方须提供独立回执。")
        counter = {}
        for item in d["items"]:
            ensure(item["due"] not in counter, "同一周有重复建议。")
            check_units(r.product, item["amount"])
            counter[item["due"]] = fmt(item["amount"])
        ack = {**report(self.req, d), "counter": counter, "decision": d["decision"]}
        state = (
            "conflict"
            if d["decision"] != "agree" or other and other["decision"] != "agree"
            else "review"
            if other
            else "proposed"
        )
        revise(v, state=state, **{d["side"] + "_ack": ack})
        revise(r, state=state)
        attention(self.req, r)

    @command(
        "approve",
        "签发计划|Approve plan",
        [
            choice(
                "decision",
                "复核结论|Decision",
                {"agree": "同意签发|Approve", "return": "退回协商|Return"},
            ),
            proof("独立复核依据|Decision record"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def approve(self, r, d):
        v = latest(r)
        ensure(self.req.member != v.by, "计划编制人与签发人必须不同。")
        if d["decision"] == "agree":
            authorise(self.req, r, v, "approve")
            state = "approved"
        else:
            state = "conflict"
        revise(
            v,
            state=state,
            approval={**report(self.req, d), "decision": d["decision"]},
            signed=self.req.member,
        )
        revise(r, state=state)
        attention(self.req, r)

    @command(
        "release",
        "按期生成采购单|Create purchase orders",
        [
            currency(default="USD"),
            choice("incoterm", "贸易条款|Incoterm", INCOTERMS),
            number("price", "采购单价|Unit price", 0, "999999999999.9999", 4),
            proof("价格及下单凭证|Pricing and purchase authority"),
        ],
        when=lambda r: r.state == "approved",
        style="primary",
        help="每个正补货量的周次各建一张采购单，仍需双方确认。|Create one order per non-zero release. Each requires separate confirmation.",
    )
    def release(self, r, d):
        v = latest(r)
        authorise(self.req, r, v, "release")
        revise(r, state="released")
        orders = OrderBoard(self.req)
        for i, period in enumerate(v.periods, 1):
            supply = Decimal(period["supply"])
            if supply <= 0:
                continue
            due = date.fromisoformat(period["due"])
            po = orders.submit(
                None,
                dict(
                    reference=f"{r.number}-{v.seq}-{i:02d}",
                    kind="purchase",
                    channel=r.channel,
                    buyer=r.product.owner,
                    seller=r.seller,
                    origin=r.origin,
                    destination=r.destination,
                    placed=timezone.localdate(),
                    ready=due - timedelta(days=r.lead),
                    due=due,
                    currency=d["currency"],
                    incoterm=d["incoterm"],
                    evidence=d["evidence"],
                    items=[dict(product=r.product, quantity=supply, price=d["price"], line="001")],
                    notes=f"{r.number} · V{v.seq}",
                ),
            )
            self.add(ForecastRelease, forecast=v, order=po, quantity=supply, due=due)
            record_event(
                self.req, po, "supply_release", plan=r.number, revision=v.seq, quantity=supply
            )
        ensure(v.releases.exists(), "本计划无需下单。")
        revise(v, state="released")

    @command(
        "close",
        "结束协议|End agreement",
        [proof("结束依据|Reason")],
        roles=LEADS,
        when=ongoing,
        style="danger",
    )
    def close(self, r, d):
        if r.state in LIVE:
            revise(latest(r), state="closed")
        revise(r, state="closed")
        attention(self.req, r)
