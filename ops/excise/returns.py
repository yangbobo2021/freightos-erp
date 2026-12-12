# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from decimal import Decimal

from django.utils import timezone

from ..access import FINANCE, LEADS
from ..boards.base import (
    cell,
    command,
    group,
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
from ..boards.forms import Lookup, choice, code, day, flag, instant, proof, ref, text
from ..boards.freight import canonical_digest, country, currency, ensure, money
from ..controls.registers import REVIEW, independent
from ..dossiers.common import chronological
from ..duty.plans import PEOPLE
from ..money import require_amount
from ..tariff.books import CustomsBoard
from . import periods
from .models import ExciseReturn
from .service import SLUG
from .service import STATES as MOVE_STATES

PRIOR = Lookup(
    ExciseReturn,
    ("number", "receipt", "authority", "holder"),
    lambda r: f"{r.number} · {r.holder} · {r.start} → {r.end}",
    {"state__in": ["settled", "returned"]},
)
DATA = [
    country("jurisdiction", "法域|Jurisdiction"),
    code("holder", "登记主体|Registered trader", 80),
    text("facility", "登记场所|Facility", 100),
    currency(),
    day("start", "期间起|From"),
    day("end", "期间止|Until"),
    day("due", "办理期限|Due"),
    ref("prior", "原申报|Prior return", PRIOR, False),
    money("adjustment", "核准调整额|Approved adjustment", lo="-99999999999999.999", default="0"),
    text("basis", "调整或更正依据|Adjustment or amendment basis", 300, False),
]


def breakdown(d):
    cc = d["scope"]["currency"]
    summary = group(
        ["期间汇总 · " + cc, "Return · " + cc],
        [
            ("主体|Holder", d["scope"]["holder"]),
            ("场所|Facility", d["scope"]["facility"]),
            ("期间|Period", d["start"] + " → " + d["end"]),
            ("税款|Assessed", d["gross"]),
            ("抵扣|Credits", d["credits"]),
            ("调整|Adjustment", d["adjustment"]),
            ("归属本期|Net for period", d["assessed"]),
            ("前期已结|Prior settlement", d["paid"]),
            ("应付或应退|Due or refund", d["balance"]),
            ("调整依据|Reason", d["basis"]),
        ],
    )
    rows = table(
        "核销明细|Discharged goods",
        [
            "监管单|Movement",
            "监管编号|ARC",
            "归属日|Date",
            "品目|Product",
            "SKU",
            "单位|Unit",
            "申报|Declared",
            "收货|Accepted",
            "计税量|Taxable",
            "应缴|Duty",
            "已缴抵扣|Credit",
            "凭据|Evidence",
        ],
        [
            [
                cell(x["number"], route(SLUG, x["move"])),
                x["arc"],
                x["day"],
                x["product"],
                x["sku"],
                x["unit"],
                x["quantity"],
                x["accepted"],
                x["taxable"],
                x["levy"],
                x["credit"],
                x["basis"],
            ]
            for x in d["rows"]
        ],
    )
    blocks = [summary, rows]
    if d["pending"]:
        blocks.append(
            table(
                "期间末前计划发运的未结事项|Open movements planned by period end",
                ["单据|Movement", "期限|Due", "状态|Status"],
                [
                    [
                        cell(x["number"], route(SLUG, x["id"])),
                        x["deadline"],
                        state(x["state"], MOVE_STATES),
                    ]
                    for x in d["pending"]
                ],
            )
        )
    return blocks


@register
class Returns(CustomsBoard):
    model = ExciseReturn
    slug = periods.REPORTS
    title = "消费税申报|Excise returns"
    noun = "申报|Return"
    subtitle = "按核销归属日汇总税额、已缴抵扣及调整，跟踪申报和结清。|Reconcile duty, credits, amendments and settlement for the period."
    states = periods.STATES
    read = PEOPLE
    select = ("prior", "author__user", "reviewer__user")
    columns = [
        "申报|Return",
        "法域|Market",
        "主体|Holder",
        "场所|Facility",
        "期间|Period",
        "币种|Currency",
        "应付或应退|Due / refund",
        "状态|State",
    ]
    search = ("number", "holder", "facility", "jurisdiction", "authority", "receipt", "settlement")
    filters = {
        "shipment": "moves__shipment_id",
        "move": "moves__id",
        "holder": "holder",
        "jurisdiction": "jurisdiction",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            r.jurisdiction,
            r.holder,
            r.facility,
            f"{r.start} → {r.end}",
            r.currency,
            r.data["balance"],
            state(r.state, self.states),
        ]

    def visible(self, obj):
        return [x for x in super().visible(obj) if x["code"] != "new"]

    def display(self, r):
        notes = []
        if r.data["pending"]:
            notes.append(
                note(
                    "底稿含未结事项。核对申报方式及是否需要后续更正。|Open items were identified. Verify any follow-up obligation.",
                    "warning",
                )
            )
        later = r.replacements.exclude(state__in=("rejected", "void")).first()
        if later:
            notes.append(
                note(
                    "查看更正或重新申报|View subsequent return", "info", route(self.slug, later.pk)
                )
            )
        recent = r.moves.model.objects.filter(
            workspace=self.ws,
            holder=r.holder,
            facility=r.facility,
            jurisdiction=r.jurisdiction,
            currency=r.currency,
            state="done",
            duty_date__range=(r.start, r.end),
        ).exclude(returns=r)
        if recent.exists() and not later:
            notes.append(
                note(
                    "期间有新增核销，请核对是否补报。|New discharges in this period. Review for amendment.",
                    "warning",
                )
            )
        return page(
            *breakdown(r.data),
            group(
                "申报与回执|Filing and receipt",
                [
                    ("原申报|Prior", link(r.prior, self.slug) if r.prior else ""),
                    ("截止|Deadline", str(r.due)),
                    ("底稿依据|Evidence", r.evidence),
                    ("经办|Preparer", r.author.user.username),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("意见|Review", r.decision),
                    ("递交|Filing", stamp(r.filed_at)),
                    ("渠道|Channel", r.channel),
                    ("回执|Receipt", r.receipt),
                    ("结果时间|Decision", stamp(r.result_at)),
                    ("主管机关编号|Reference", r.authority),
                    ("结果|Decision evidence", r.result),
                    ("收付日期|Settled", str(r.paid_on or "")),
                    ("收付凭据|Reference", r.settlement),
                    ("核实|Payment evidence", r.payment),
                    ("撤销|Void", r.reason),
                    ("SHA-256", r.digest),
                ],
            ),
            notes=notes,
            extra=dict(
                state=r.state,
                balance=r.data["balance"],
                pending=len(r.data["pending"]),
                rows=len(r.data["rows"]),
            ),
        )

    def downloads(self, r):
        return {"statement": ("期间底稿|Period file", r.number + ".json")}

    def download(self, r, key):
        ensure(canonical_digest(r.data) == r.digest, "请核对原始底稿。")
        return json.dumps(
            dict(number=r.number, sha256=r.digest, contents=r.data),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ).encode(), "application/json"

    @command(
        "compile", "汇总监管流水|Prepare period", DATA, create=True, preview=True, style="primary"
    )
    def compile(self, r, d):
        data, token, _ = periods.summarize(self.ws, d)
        inputs = dict(d, prior=d["prior"].pk if d["prior"] else None, snapshot=token)
        return suggestions(
            "new",
            [
                option(
                    "生成期间底稿|Create return",
                    "负数表示净应退。请核实全部未结和调整依据。|Negative amounts indicate net refunds. Review adjustments and open movements.",
                    inputs,
                    breakdown(data),
                    d["currency"] + " " + data["balance"],
                )
            ],
            "按消费税登记主体、场所、币种和核销归属日汇总。|Aggregated by registration, facility, currency and duty date.",
        )

    @command(
        "new",
        "建立申报底稿|Submit return for review",
        [*DATA, text("snapshot", "版本|Snapshot", 64, readonly=True), proof()],
        create=True,
    )
    def new(self, r, d):
        return periods.draft(self, d)

    @command(
        "review",
        "复核消费税|Review return",
        [
            choice("decision", "决定|Decision", REVIEW),
            flag("pending", "已核实未结或零申报口径|Verified open movements or nil reporting"),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok:
            periods.verify(r)
            ensure(
                (r.data["rows"] and not r.data["pending"]) or d["pending"],
                "请对照未结事项或零申报口径。",
            )
        periods.change(
            self,
            r,
            "approved" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "file",
        "登记实际申报|Record filing",
        [
            instant("at", "递交时间|At"),
            text("channel", "渠道及凭据|Channel and evidence", 180),
            text("receipt", "收件凭据|Receipt", 140),
        ],
        when=lambda r: r.state == "approved",
    )
    def file(self, r, d):
        periods.verify(r)
        chronological(d["at"])
        ensure(timezone.localdate(d["at"]) >= r.end, "递交日期早于期间结束。")
        periods.change(
            self, r, "submitted", filed_at=d["at"], receipt=d["receipt"], channel=d["channel"]
        )

    @command(
        "reply",
        "登记申报答复|Record authority response",
        [
            instant("at", "答复时间|At"),
            choice("decision", "结果|Decision", REVIEW),
            text("authority", "答复编号|Reference", 140),
            proof(),
        ],
        when=lambda r: r.state == "submitted",
    )
    def reply(self, r, d):
        chronological(d["at"], r.filed_at)
        periods.change(
            self,
            r,
            "accepted" if d["decision"] == "accept" else "returned",
            result_at=d["at"],
            authority=d["authority"],
            result=d["evidence"],
        )

    @command(
        "settle",
        "核实收付|Confirm settlement",
        [
            day("paid_on", "实际日期|Settlement date"),
            choice(
                "direction",
                "收付方向|Direction",
                {"AP": "支付|Paid", "AR": "退回|Refunded", "none": "无差额|Zero"},
            ),
            money("amount", "实际金额|Absolute amount", lo="0"),
            text("settlement", "交易或零额依据编号|Reference", 140),
            proof(),
        ],
        roles=FINANCE,
        when=lambda r: r.state == "accepted",
        style="primary",
    )
    def settle(self, r, d):
        amt = Decimal(r.data["balance"])
        expected = "AP" if amt > 0 else "AR" if amt < 0 else "none"
        ensure(
            timezone.localdate(r.result_at) <= d["paid_on"] <= timezone.localdate(),
            "请核对结算日期。",
        )
        ensure(
            expected == d["direction"]
            and require_amount(d["amount"], r.currency, positive=False) == abs(amt),
            "收付方向或金额与差额不符。",
        )
        ensure(
            not self.query()
            .filter(holder=r.holder, settlement=d["settlement"], state="settled")
            .exists(),
            "此凭证已登记，请补充对应明细行。",
        )
        periods.change(
            self,
            r,
            "settled",
            paid_on=d["paid_on"],
            settlement=d["settlement"],
            payment=d["evidence"],
        )

    @command(
        "void",
        "撤回申报准备|Withdraw preparation",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state in ("draft", "approved"),
        style="danger",
    )
    def void(self, r, d):
        periods.change(self, r, "void", reason=d["evidence"])
