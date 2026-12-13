# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Offer lifecycle. Existing conversions keep their approved rate and capacity evidence."""

from dataclasses import replace

from django.utils import timezone

from ..access import COMMERCIAL, LEADS, SALES, record_event, revise
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, choice, day, flag, lines, number, proof, ref, text
from ..boards.freight import CATEGORIES, currency, ensure, lane, qty
from ..boards.freight import amount_text as fmt
from ..models import Rate, Shipment, Stage
from ..movement import LANE_FIELDS, Basis
from ..portal import prices
from ..pricing import normalize_breaks, normalize_lines
from .models import Quota, TariffRevision
from .pools import (
    ACTIVE,
    BASES,
    COUNTING,
    MEASURES,
    allocations,
    commitment,
    integer_units,
    open_pool,
)
from .space import Balance, draw, projection

RATES = {
    "pending": "待审批|Pending",
    "approved": "待启用|Scheduled",
    "active": "有效|Active",
    "retired": "已终止|Retired",
    "rejected": "已退回|Rejected",
}


def jobs(q, req, r):
    q = q.filter(
        stage__in=[Stage.DRAFT, Stage.BOOKED],
        category=r.category,
        equipment=r.pool.equipment,
        **{k: getattr(r.pool, k) for k in LANE_FIELDS},
    ).exclude(allotments__state__in=["held", "used"])
    return q.filter(customer=r.customer) if r.customer_id else q


AVAILABLE = Lookup(
    Shipment,
    ("number", "booking", "hbl", "reference", "customer_name"),
    lambda j: f"{j.number} · {j.customer_name} · {j.reference}",
    jobs,
)


def activate(req, v):
    q = v.quota
    ensure(
        v.rate.valid_from <= timezone.localdate() <= v.rate.valid_until,
        "价表生效日尚未到达或已过期。",
    )
    for old in q.tariffs.filter(state="active"):
        revise(old, state="retired")
        revise(old.rate, active=False)
        record_event(req, old.rate, "retire", quota=q.number, replacement=v.rate.number)
    revise(v, state="active")
    revise(v.rate, active=True)
    record_event(req, v.rate, "activate", quota=q.number, seq=v.seq)


def rate_details(v):
    r = v.rate
    rows = [
        group(
            f"第 {v.seq} 版 · {r.number}|Revision {v.seq} · {r.number}",
            [
                ("计费|Pricing", label(BASES[r.basis])),
                ("时段|Validity", f"{r.valid_from} → {r.valid_until}"),
                ("买价|Buy", f"{r.currency} {r.buy}"),
                ("卖价|Sell", f"{r.currency} {r.sell}"),
                ("最低买价|Minimum buy", str(r.minimum_buy)),
                ("最低卖价|Minimum sell", str(r.minimum_sell)),
                ("进位|Increment", fmt(r.increment)),
                ("体积除数|Divisor", r.divisor),
                ("编制|Prepared by", v.proposed_by.user.username),
                ("依据|Source", v.evidence),
                ("审批依据|Review", v.review),
                ("审批日期|Reviewed", stamp(v.reviewed_at)),
            ],
        )
    ]
    if r.breaks:
        rows.append(
            table(
                "分段费率|Weight breaks",
                ["起始 kg|Minimum kg", "买价|Buy", "卖价|Sell", "高档计费|As weight"],
                [
                    [x["threshold"], x["buy"], x["sell"], "✓" if x["higher"] else ""]
                    for x in r.breaks
                ],
            )
        )
    if v.extras:
        rows.append(
            table(
                "约定附加费|Required services",
                [
                    "服务|Service",
                    "费用方|Provider",
                    "计费|Basis",
                    "币种|Currency",
                    "买价|Buy",
                    "卖价|Sell",
                ],
                [
                    [x[k] for k in ("item", "party", "basis", "currency", "buy", "sell")]
                    for x in v.extras
                ],
            )
        )
    return rows


def price(key, title, minimum="0.001", **kw):
    return number(key, title, minimum, "9999999999.999", 3, **kw)


@register
class Agreements(Board):
    slug = "quotas"
    module = "trade"
    title = "客户协议与价表|Customer agreements"
    noun = "协议配额|Quota"
    subtitle = (
        "保护承诺量、维护分期价格和审批版本|Protect quotas, publish tariffs and review revisions"
    )
    states = ACTIVE
    model = Quota
    read = COMMERCIAL
    write = SALES
    select = ("pool", "customer")
    filters = {
        "pool": "pool_id",
        "customer": "customer_id",
        "category": "category",
        "shipment": "draws__shipment_id",
    }
    search = (
        "number",
        "pool__number",
        "pool__reference",
        "customer__name",
        "pool__carrier",
        "pool__origin",
        "pool__destination",
        "tariffs__rate__number",
    )
    columns = (
        "协议|Quota",
        "客户|Customer",
        "线路|Lane",
        "货类|Cargo",
        "保留|Protected",
        "上限|Ceiling",
        "可用|Available",
        "价表|Tariff",
        "状态|State",
    )

    def row(self, r):
        v = r.tariffs.filter(state="active").select_related("rate").first()
        return [
            link(r, self.slug, hint=r.pool.number),
            commitment(r),
            lane(r.pool),
            label(CATEGORIES[r.category]),
            fmt(r.reserved),
            fmt(r.ceiling),
            fmt(Balance(r.pool).available(r)),
            external(v.rate, "rates") if v else "",
            state(r.state, ACTIVE),
        ]

    def display(self, r):
        ledger = Balance(r.pool)
        versions = list(r.tariffs.select_related("rate", "proposed_by__user", "reviewed_by__user"))
        current = next((v for v in versions if v.state == "active"), None)
        notes = []
        if any(v.state == "pending" for v in versions):
            notes.append(
                note(
                    "新版本待独立审批，原生效价在此期间保留。|Revision awaiting independent review. Existing active rates remain in effect."
                )
            )
        if current and current.rate.valid_until < timezone.localdate():
            notes.append(
                note(
                    "当前版本已过期，请更新。|Current tariff expired. Submit new terms.", "warning"
                )
            )
        return page(
            group(
                "协议范围|Terms",
                [
                    ("承运合同|Allotment", link(r.pool, "allotments")),
                    ("客户|Customer", commitment(r)),
                    ("货类|Cargo", label(CATEGORIES[r.category])),
                    ("承运人|Carrier", r.pool.carrier),
                    ("线路|Lane", lane(r.pool)),
                    ("计量|Measure", label(MEASURES[r.pool.measure])),
                    ("已发布价表|Published", external(current.rate, "rates") if current else ""),
                    ("签约依据|Terms", r.terms),
                ],
            ),
            table(
                "价表版本|Tariff versions",
                [
                    "版本|Rev",
                    "价表|Rate",
                    "有效期|Valid",
                    "币种|Currency",
                    "买价|Buy",
                    "卖价|Sell",
                    "审批人|Reviewer",
                    "状态|Status",
                ],
                [
                    [
                        v.seq,
                        external(v.rate, "rates"),
                        f"{v.rate.valid_from} → {v.rate.valid_until}",
                        v.rate.currency,
                        str(v.rate.buy),
                        str(v.rate.sell),
                        v.reviewed_by.user.username if v.reviewed_by_id else "",
                        state(v.state, RATES),
                    ]
                    for v in versions
                ],
            ),
            prices.shared(r) if r.customer_id else None,
            allocations(r.draws.select_related("shipment", "quota").order_by("-pk")[:120]),
            *[s for v in versions for s in rate_details(v)],
            notes=notes,
            metrics=[
                ("承诺保留|Guaranteed", fmt(r.reserved)),
                ("最高使用|Ceiling", fmt(r.ceiling)),
                ("已占|Drawn", fmt(ledger.used.get(r.pk, 0))),
                ("可用|Available", fmt(ledger.available(r))),
            ],
            extra={
                "available": fmt(ledger.available(r)),
                "used": fmt(ledger.used.get(r.pk, 0)),
                "rate": current.rate_id if current else None,
                "revisions": [dict(seq=v.seq, rate=v.rate_id, state=v.state) for v in versions],
            },
        )

    def share_form(self, r):
        return prices.share_fields(r)

    @command(
        "share",
        "开放专属价|Share price",
        "share_form",
        when=prices.active,
        help="向指定联系人展示当前版本的销售价、计量规则、对客附加费和下方条款。换版后须重新授权。|Share this revision’s sell rates, rating rules, chargeable extras and public terms. New revisions require fresh authorization.",
    )
    def share(self, r, d):
        prices.share(self, r, d)

    @command(
        "unshare",
        "收回查价权限|Remove price access",
        [
            ref("grant", "联系人和版本|Recipient and revision", prices.REVOKE),
            proof("收回原因|Reason"),
        ],
        when=lambda r: r.customer_id and prices.history(r).filter(hidden_at=None).exists(),
        style="danger",
    )
    def unshare(self, r, d):
        prices.withdraw(self, r, d)

    def fields(self, r):
        prior = r.tariffs.select_related("rate").first()

        def default(k, fallback=None):
            return getattr(prior.rate, k, fallback) if prior else fallback

        return [
            day("valid_from", "有效自|Valid from", default=timezone.localdate()),
            day("valid_until", "有效至|Valid through", default=r.pool.end),
            currency(default=default("currency", "USD")),
            choice(
                "basis", "计费依据|Pricing basis", BASES, default=default("basis", r.pool.measure)
            ),
            price("buy", "买价|Buy", default=default("buy")),
            price("sell", "卖价|Sell", default=default("sell")),
            price("minimum_buy", "最低买价|Minimum buy", 0, default=default("minimum_buy", "0")),
            price("minimum_sell", "最低卖价|Minimum sell", 0, default=default("minimum_sell", "0")),
            *[replace(f, default=default(f.key, getattr(r.pool, f.key))) for f in COUNTING],
            lines(
                "breaks",
                "重量档|Weight tiers",
                [
                    number("threshold", "起始重量 kg|Minimum kg"),
                    price("buy", "买价|Buy"),
                    price("sell", "卖价|Sell"),
                    flag("higher", "可按此档起重计价|Rate as weight", True),
                ],
                lo=0,
                hi=40,
                default=default("breaks", []),
            ),
            lines(
                "extras",
                "同币种合约附加费|Required services in the tariff currency",
                [
                    text("item", "收费项|Item", 100),
                    text("party", "供应方|Provider", 160, False),
                    choice(
                        "basis",
                        "收取依据|Basis",
                        {
                            "unit": "运输单元|Unit",
                            "job": "票|Job",
                            "freight": "主运费计量|Freight quantity",
                        },
                        default="job",
                    ),
                    price("buy", "成本|Buy", 0),
                    price("sell", "售价|Sell", 0),
                ],
                lo=0,
                hi=20,
                default=[{k: v for k, v in x.items() if k != "currency"} for x in prior.extras]
                if prior
                else [],
            ),
            proof("约价或调价凭证|Pricing authority"),
        ]

    @command(
        "tariff",
        "提交协议价|Submit tariff",
        "fields",
        when=lambda r: (
            open_pool(r) and not r.tariffs.filter(state__in=["pending", "approved"]).exists()
        ),
        style="primary",
    )
    def tariff(self, r, d):
        pool = r.pool
        ensure(
            d["valid_from"] <= d["valid_until"] <= pool.end
            and d["valid_until"] >= max(pool.start, timezone.localdate()),
            "有效期应覆盖首程合约窗口内的日期且不超过合同结束日。",
        )
        d["breaks"] = normalize_breaks(d["breaks"])
        ensure(not d["breaks"] or d["basis"] in (Basis.KG, Basis.CHARGEABLE), "分档限重量计费。")
        extras = normalize_lines([dict(x, currency=d["currency"]) for x in d.pop("extras")])
        authority = d.pop("evidence")
        days = sum(s.transit for s in pool.segments.all())
        rate = self.add(
            Rate,
            "R",
            **{k: getattr(pool, k) for k in (*LANE_FIELDS, "equipment", "carrier")},
            category=r.category,
            transit_days=max(1, days),
            active=False,
            **d,
        )
        seq = r.tariffs.count() + 1
        self.add(
            TariffRevision,
            quota=r,
            seq=seq,
            rate=rate,
            proposed_by=self.req.member,
            evidence=authority,
            extras=extras,
        )
        record_event(self.req, rate, "propose", agreement=r.number, seq=seq, source=authority)

    @command(
        "review",
        "审批协议价|Review pricing",
        [
            choice(
                "decision", "结论|Decision", {"approve": "批准|Approve", "reject": "退回|Reject"}
            ),
            proof("审批凭证|Review"),
        ],
        roles=LEADS,
        when=lambda r: open_pool(r) and r.tariffs.filter(state="pending").exists(),
        style="primary",
    )
    def review(self, r, d):
        v = r.tariffs.get(state="pending")
        ensure(v.proposed_by_id != self.req.member.pk, "制价人与审批人应分开。")
        accepted = d["decision"] == "approve"
        if accepted:
            ensure(v.rate.valid_until >= timezone.localdate(), "价表已过期。")
        revise(
            v,
            state="approved" if accepted else "rejected",
            review=d["evidence"],
            reviewed_by=self.req.member,
            reviewed_at=timezone.now(),
        )
        if accepted and v.rate.valid_from <= timezone.localdate():
            activate(self.req, v)

    @command(
        "publish",
        "启用待生效价表|Publish scheduled rate",
        [proof("生效依据|Evidence")],
        when=lambda r: open_pool(r) and r.tariffs.filter(state="approved").exists(),
    )
    def publish(self, r, d):
        activate(self.req, r.tariffs.get(state="approved"))

    @command(
        "withdraw",
        "撤回待生效版本|Withdraw scheduled tariff",
        [proof("撤回理由|Reason")],
        when=lambda r: open_pool(r) and r.tariffs.filter(state="approved").exists(),
        roles=LEADS,
        style="danger",
    )
    def withdraw(self, r, d):
        revise(r.tariffs.get(state="approved"), state="retired")

    @command(
        "reserve",
        "为既有单票预留|Reserve for shipment",
        [ref("shipment", "符合条件单票|Eligible shipment", AVAILABLE), proof("占用依据|Authority")],
        when=open_pool,
        help="仅预留运力。报价和单票费用不会因本操作改写。|Capacity only. Existing prices and charges remain unchanged.",
    )
    def reserve(self, r, d):
        job = d["shipment"]
        item = draw(self.req, r, job, projection(r, job), d["evidence"])
        revise(job)
        return "draws", item

    @command(
        "limits",
        "修订配额|Revise quota",
        [
            qty("reserved", "保留量|Protected", 0),
            qty("ceiling", "上限|Ceiling"),
            proof("依据|Evidence"),
        ],
        roles=LEADS,
        when=open_pool,
    )
    def limits(self, r, d):
        integer_units(r.pool, d["reserved"], d["ceiling"])
        ensure(r.customer_id or not d["reserved"], "共享协议不能单独保留。")
        ensure(d["reserved"] <= d["ceiling"] <= r.pool.total, "请核对保留量和上限。")
        ledger = Balance(r.pool)
        used = ledger.used.get(r.pk, 0)
        ensure(
            used <= d["ceiling"]
            and max(0, d["reserved"] - used)
            <= ledger.free - ledger.protected + ledger.reserved.get(r.pk, 0),
            "额度已被占用或受保护。",
        )
        record_event(
            self.req,
            r,
            "limits",
            before=[r.reserved, r.ceiling],
            after=[d["reserved"], d["ceiling"]],
        )
        revise(r, reserved=d["reserved"], ceiling=d["ceiling"])

    @command(
        "close",
        "停止协议|Retire agreement",
        [proof("终止依据|Authority")],
        roles=LEADS,
        when=open_pool,
        style="danger",
    )
    def stop(self, r, d):
        ensure(not r.draws.filter(state="held").exists(), "请先处理已预留的单票。")
        for v in r.tariffs.exclude(state__in=["retired", "rejected"]):
            revise(v, state="retired")
            if v.rate.active:
                revise(v.rate, active=False)
        revise(r, state="closed")
