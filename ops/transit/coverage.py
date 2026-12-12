# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Track both exposure and irrecoverable calls without guessing at a bank's balance."""

from decimal import Decimal

from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import choice, code, day, lines, proof, text
from ..boards.freight import MODES, country, currency, ensure, money
from ..controls.registers import CODES, REVIEW, independent
from ..money import formatted, require_amount
from ..tariff.books import CustomsBoard
from .models import Guarantee, GuaranteeEntry

COVER = "transit-guarantees"
FILES = "transit-movements"
PROGRAMS = {
    "ncts": "NCTS · 共同或联盟过境|NCTS · Common or Union transit",
    "us": "美国保税运输|US in-bond",
    "cn": "中国转关|China customs transit",
    "tir": "TIR",
    "local": "其他核定程序|Other local procedure",
}
KINDS = {
    "individual": "单项|Individual",
    "general": "综合|Comprehensive",
    "cash": "现金担保|Cash deposit",
    "waiver": "获准豁免（核定参考额）|Authorized waiver (reference limit)",
    "other": "其他许可|Other authorization",
}
JOURNAL = {
    "hold": "预留|Reserve",
    "increase": "追加|Increase",
    "reduce": "调减|Reduce",
    "release": "释放|Release",
    "call": "追偿|Call",
    "restore": "恢复额度|Restore",
}
MOVES = {
    "draft": "待审|Draft",
    "approved": "待递交|Approved",
    "filed": "已递交|Filed",
    "registered": "已受理|Accepted",
    "permit": "待核启运许可|Verify transit permission",
    "permission": "待核放行|Verify goods release",
    "authorized": "准予转运|Authorized",
    "moving": "在途|In transit",
    "arrived": "到达已报|Arrival reported",
    "unloading": "可卸货|Unloading permitted",
    "tallied": "已核卸|Unloading reported",
    "released": "货物已放行|Goods released",
    "discharged": "待核销担保|Awaiting acquittal",
    "closed": "已核销|Closed",
    "denied": "未获准|Not released",
    "rejected": "内部退回|Rejected",
    "void": "已撤回|Withdrawn",
}
MOTION = {
    "whole": "本票主运输段|Main transit movement",
    "inland": "进口到达后转关|Inland after arrival",
}
NOTE = "仅登记授权参考号、额度和使用范围，不录入担保访问码。以担保机构的实际书面确认为准。|Record references, limits and scope only. Exclude access codes and confirm actual availability with the issuer."
FORM = [
    code("reference", "担保参考号|Guarantee reference", 100),
    choice("program", "适用体系|Program", PROGRAMS),
    choice("kind", "形式|Kind", KINDS),
    text("issuer", "担保机构|Guarantor", 180),
    text("authority", "核准机关|Authority", 140),
    text("holder", "持有人|Holder", 160),
    code("holder_code", "持有人标识|Holder ID", 80),
    currency(),
    money("limit", "有效参考额度|Authorized reference amount"),
    day("valid_from", "有效自|From"),
    day("valid_until", "有效至|Through"),
    lines(
        "countries",
        "适用地区|Territorial scope",
        [country("key", "国家或地区|Country or area")],
        hi=249,
    ),
    lines("modes", "运输方式|Modes", [choice("key", "方式|Mode", MODES)], hi=7),
    text("source", "适用依据|Official basis", 500),
    proof(),
]
ZERO = Decimal(0)


def position(g):
    from ..totals import fixed_totals

    held, used = fixed_totals(g.ledger, "guarantee_id", "reserved", "consumed").get(
        g.pk, (ZERO, ZERO)
    )
    return held, used, g.limit - held - used


def applicable(g, d, exclude=None):
    scope = {d["origin"][:2], d["destination"][:2], *(x["location"][:2] for x in d["stops"])}
    ensure(
        g.state == "active"
        and g.program == d["program"]
        and g.currency == d["currency"]
        and g.holder_code == d["holder_code"],
        "担保体系、主体、状态或币种不符。",
    )
    ensure(d["mode"] in g.modes and scope.issubset(g.countries), "担保没有覆盖沿途国家和方式。")
    ensure(
        d["start"] < d["arrival_due"]
        and g.valid_from
        <= timezone.localdate(d["start"])
        <= timezone.localdate(d["arrival_due"])
        <= g.valid_until,
        "担保期间与预计启运、到达不符。",
    )
    if g.kind == "individual":
        ensure(
            not g.ledger.filter(kind="hold").exclude(movement=exclude).exists(),
            "单项担保已被使用。",
        )
    amount = require_amount(d["amount"], g.currency)
    _, _, free = position(g)
    ensure(amount <= free, "有效担保余额不足。")
    return free


def post(board, r, kind, held, used, evidence):
    g = r.guarantee
    free = position(g)[-1] - held - used
    ensure(
        0 <= free <= g.limit and r.balance + held >= 0 and r.claimed + used >= 0,
        "额度或占用余额不足，请重新核对。",
    )
    r.balance += held
    r.claimed += used
    board.add(
        GuaranteeEntry,
        guarantee=g,
        movement=r,
        kind=kind,
        reserved=held,
        consumed=used,
        available=free,
        evidence=evidence,
        actor=board.req.member,
    )
    revise(g)
    record_event(
        board.req, g, kind, movement=r.number, reserved=held, consumed=used, evidence=evidence
    )


def ledger(records):
    return table(
        "担保变动|Guarantee journal",
        [
            "时间|Posted",
            "转关|Movement",
            "类型|Kind",
            "占用变动|Reserved Δ",
            "已用变动|Called Δ",
            "可用|Available",
            "操作人|By",
            "凭据|Evidence",
        ],
        [
            [
                stamp(x.created_at),
                link(x.movement, FILES),
                label(JOURNAL[x.kind]),
                formatted(x.reserved, x.guarantee.currency),
                formatted(x.consumed, x.guarantee.currency),
                formatted(x.available, x.guarantee.currency),
                x.actor.user.username,
                x.evidence,
            ]
            for x in records.select_related("movement", "guarantee", "actor__user")
        ],
    )


@register
class Guarantees(CustomsBoard):
    slug = COVER
    model = Guarantee
    title = "转关担保|Transit guarantees"
    noun = "转关担保|Guarantee"
    subtitle = "管理担保有效期、参考额、逐票占用、追偿和实际释放。|Review limits, monitor exposure and reconcile calls and returned coverage."
    search = ("number", "reference", "issuer", "holder", "holder_code", "program")
    filters = {"currency": "currency", "program": "program"}
    columns = [
        "编号|Guarantee",
        "参考号|Reference",
        "持有人|Holder",
        "形式|Type",
        "币种|Currency",
        "额度|Limit",
        "占用|Reserved",
        "追偿|Called",
        "可用|Available",
        "到期|Until",
        "状态|State",
    ]
    states = CODES
    select = ("author__user", "reviewer__user")

    def row(self, g):
        held, used, free = position(g)
        return [
            link(g, COVER),
            g.reference,
            g.holder,
            label(KINDS[g.kind]),
            g.currency,
            *[formatted(x, g.currency) for x in (g.limit, held, used, free)],
            g.valid_until,
            state(g.state, CODES),
        ]

    def overview(self, q):
        return page(notes=[note(NOTE)])

    def display(self, g):
        held, called, free = position(g)
        return page(
            group(
                "核准范围|Authorized scope",
                list(zip(self.columns, self.row(g), strict=True))
                + [
                    ("体系|Program", label(PROGRAMS[g.program])),
                    ("持有人标识|Holder ID", g.holder_code),
                    ("机构|Issuer", g.issuer),
                    ("核准机关|Authority", g.authority),
                    ("适用地区|Areas", " · ".join(g.countries)),
                    ("方式|Modes", " · ".join(g.modes)),
                    ("有效自|From", g.valid_from),
                    ("依据|Source", g.source),
                    ("证明|Evidence", g.evidence),
                    ("经办|Author", g.author.user.username),
                    ("复核|Reviewer", g.reviewer.user.username if g.reviewer_id else ""),
                    ("决定|Decision", g.decision),
                    ("停用|Reason", g.reason),
                ],
            ),
            table(
                "未结业务|Open movements",
                ["转关|Movement", "占用|Reserved", "追偿|Called", "限时|Deadline", "状态|State"],
                [
                    [
                        link(r, FILES),
                        formatted(r.balance, g.currency),
                        formatted(r.claimed, g.currency),
                        stamp(r.arrival_due),
                        state(r.state, MOVES),
                    ]
                    for r in g.movements.exclude(state__in=["closed", "void", "rejected"]).order_by(
                        "arrival_due"
                    )
                ],
            ),
            ledger(g.ledger.all()),
            extra=dict(
                state=g.state,
                reserved=formatted(held, g.currency),
                called=formatted(called, g.currency),
                free=formatted(free, g.currency),
            ),
        )

    @command("new", "登记担保|Register guarantee", FORM, create=True, style="primary", help=NOTE)
    def new(self, r, d):
        require_amount(d["limit"], d["currency"])
        ensure(d["valid_from"] <= d["valid_until"], "请核对生效期间。")
        ensure(not self.query().filter(reference=d["reference"]).exists(), "担保参考号已存在。")
        for k in ("modes", "countries"):
            d[k] = sorted(set(item["key"] for item in d[k]))
        return self.add(Guarantee, "TGR", author=self.req.member, **d)

    @command(
        "review",
        "复核担保|Review guarantee",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
    )
    def review(self, r, d):
        independent(self, r)
        revise(
            r,
            state="active" if d["decision"] == "accept" else "rejected",
            decision=d["evidence"],
            reviewer=self.req.member,
        )

    @command(
        "withdraw", "停用担保|Withdraw", [proof()], roles=LEADS, when=lambda r: r.state == "active"
    )
    def withdraw(self, g, d):
        ensure(not position(g)[0], "尚有在途占用，请先办理核销。")
        revise(g, state="withdrawn", reason=d["evidence"])
