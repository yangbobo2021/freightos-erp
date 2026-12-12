# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A posting records an externally evidenced invoice. It never transmits a bill."""

from datetime import date

from django.utils import timezone
from rest_framework import serializers

from ..access import FINANCE, LEADS, Conflict, revise
from ..boards.base import Board, command
from ..boards.forms import choice, count, day, proof, text
from ..boards.freight import ensure, money
from ..charge_sources import issue, withdraw
from ..contracts.calendar import offset
from ..models import Shipment, Stage
from ..money import require_amount
from .engine import snapshot, today
from .models import DwellShare, FeeDispute

IN_REVIEW = ("review", "approved")
FMC_FIELDS = {
    "earliest": "进口可提日或出口最早还重日|Availability or earliest return",
    "date_source": "上述日期凭证|Date evidence",
    "contact": "减免、退款或异议联系人与联系方式|Dispute contact",
    "procedure": "公开异议申请说明网址|Public dispute procedure URL",
    "window": "可申请天数|Days allowed to file",
    "reply": "答复期限说明|Resolution timeframe",
    "conformity": "开票方关于适用规则的声明凭据|Issuer's compliance certification",
    "contribution": "开票方关于未造成或促成费用的声明凭据|Non-contribution certification",
    "original": "收到的原始账单签发日|Original invoice issue date",
    "upstream": "原始账单参考号|Original invoice reference",
    "party_correction": "更正被计费方的原票及更正依据|Evidence of billed party correction",
}


def latest(a):
    return a.calculations.get(revision=a.revision)


def verify(a, c):
    if snapshot(a) != c.snapshot:
        raise Conflict("实际节点、日历、费率或分摊资料已变化，请退回重算。")


def current_deadline(c):
    return c.deadlines[-1]["through"] if c.deadlines else c.invoice.get("dispute_by")


def invoice_record(a, c, d):
    if not c.net:
        return d.copy()
    x = c.snapshot
    issue = d["issued"]
    last = date.fromisoformat(x["last_charge"])
    ensure(last <= issue <= today(a) and d["due"] >= issue, "请核对末次计费、出账日和到期日。")
    if a.regime != "contract":
        ensure(x["mbl"] or all(j["hbl"] for j in x["jobs"]), "缺少关联提单号。")
        ensure(d["earliest"] <= issue, "请核对可提日或最早还重日。")
        if a.tariff.start_event in ("available", "earliest"):
            ensure(str(d["earliest"]) == x["start"], "账单日期与计费依据不符。")
        anchor = last
        if a.regime == "nvocc":
            ensure(last <= d["original"] <= issue, "请核对收到的原账单签发日。")
            if not d["party_correction"]:
                anchor = d["original"]
        cutoff = offset(anchor, 30)
        ensure(issue <= cutoff, "已超出核验窗口，请暂停入账并交由负责人核实。")
        serializers.URLField().run_validation(d["procedure"])
        ensure(d["procedure"].lower().startswith(("https://", "http://")), "请填写公开网页地址。")
        d = dict(d, issue_by=cutoff, dispute_by=offset(issue, d["window"]))
    return {k: str(v) for k, v in d.items() if v != ""}


def amendable(a):
    ensure(
        not a.unit.contents.filter(
            voided="", part__shipment__stage__in=[Stage.CLOSED, Stage.CANCELLED]
        ).exists(),
        "单票已结案，请先重开。",
    )


class Controls(Board):
    @command(
        "review",
        "核定费用|Review assessment",
        [
            choice(
                "decision",
                "复核决定|Decision",
                {"approved": "核准|Approve", "returned": "退回|Return"},
            ),
            proof("复核意见与依据|Review evidence"),
        ],
        roles=LEADS,
        when=lambda a: a.state == "review",
        style="primary",
    )
    def review(self, a, d):
        c = latest(a)
        ensure(c.requested_id != self.req.member.pk, "请交另一名负责人复核。")
        if d["decision"] == "approved":
            verify(a, c)
        revise(
            c,
            state=d["decision"],
            reviewer=self.req.member,
            review=d["evidence"],
            reviewed_at=timezone.now(),
        )
        revise(a, state="approved" if c.state == "approved" else "watch")

    @command(
        "reopen",
        "退回重算|Recalculate",
        [proof("原因|Reason")],
        roles=LEADS,
        when=lambda a: a.state in IN_REVIEW,
        style="danger",
    )
    def reopen(self, a, d):
        revise(latest(a), state="superseded")
        revise(a, state="watch")

    def post_fields(self, a):
        if not latest(a).net:
            return [proof("零金额结清依据|Zero balance clearance")]
        forms = [
            text("invoice", "实际账单号|Invoice number", 100),
            day("issued", "实际出账日|Issue date"),
            day("due", "到期日|Due date"),
        ]
        f = FMC_FIELDS
        if a.regime != "contract":
            if a.regime == "nvocc":
                forms += [
                    day("original", f["original"]),
                    text("upstream", f["upstream"]),
                    text("party_correction", f["party_correction"], 300, False),
                ]
            forms += [
                day("earliest", f["earliest"]),
                text("date_source", f["date_source"], 300),
                text("contact", f["contact"], 240),
                text("procedure", f["procedure"], 800),
                count("window", f["window"], 30, 3650, default=30),
                text("reply", f["reply"], 300),
                proof(f["conformity"], "conformity"),
                proof(f["contribution"], "contribution"),
            ]
        return [*forms, proof("账单及核实依据|Invoice evidence")]

    @command(
        "post",
        "登记账单与分摊|Record and allocate",
        "post_fields",
        roles=FINANCE,
        when=lambda a: a.state == "approved",
        style="primary",
        help="核对实际账单及全部凭证后登记。此操作会更新各票应收或应付。|Check all evidence before recording. This updates job receivables or payables.",
    )
    def post(self, a, d):
        c = latest(a)
        verify(a, c)
        detail = invoice_record(a, c, d)
        jobs = Shipment.objects.filter(
            workspace=self.ws, pk__in=[j["job"] for j in c.snapshot["jobs"]]
        ).in_bulk()
        for row in c.snapshot["allocations"]:
            job = jobs[row["job"]]
            value = require_amount(row["amount"], a.currency, positive=False)
            charge = None
            if value:
                charge = issue(
                    self,
                    a,
                    job,
                    a.side,
                    a.party.name,
                    f"{a.tariff.kind.title()} · {a.unit.code} · {a.number}",
                    a.currency,
                    value,
                    d["invoice"],
                    d["due"],
                )
            self.add(
                DwellShare, assessment=a, calculation=c, shipment=job, charge=charge, amount=value
            )
        revise(
            c,
            state="posted",
            invoice=dict(detail, by=self.req.member.user.username, at=timezone.now().isoformat()),
        )
        revise(a, state="posted")

    @command(
        "extend-window",
        "追加异议期限|Extend filing window",
        [
            day("through", "延至|Through"),
            proof("上游转通知回执或书面延期依据|Upstream notice or extension"),
        ],
        roles=FINANCE,
        when=lambda a: a.state in ("posted", "disputed") and a.regime != "contract",
    )
    def window(self, a, d):
        c = latest(a)
        old = current_deadline(c)
        ensure(old and str(d["through"]) > old, "请提供新的申请期限。")
        if a.side == "AP":
            ensure(
                d["through"] >= offset(date.fromisoformat(old), 30),
                "按下游异议转通知追加时限需核实额外三十日。",
            )
        revise(
            c,
            deadlines=[
                *c.deadlines,
                dict(
                    through=str(d["through"]),
                    evidence=d["evidence"],
                    by=self.req.member.user.username,
                ),
            ],
        )

    @command(
        "dispute",
        "登记异议或减免申请|Raise dispute",
        [
            text("reference", "申请编号|Filing reference"),
            day("raised", "收到申请日|Request received"),
            money("amount", "争议金额|Disputed amount"),
            text("subject", "争议事由|Reason", 300),
            proof("申请与送达凭据|Request evidence"),
        ],
        when=lambda a: a.state in ("posted", "approved", "review"),
    )
    def dispute(self, a, d):
        amendable(a)
        c = latest(a)
        ensure(
            d["raised"] <= today(a)
            and str(d["raised"]) >= c.invoice.get("issued", c.snapshot["end"]),
            "请核对申请日与计费、出账日期。",
        )
        ensure(require_amount(d["amount"], a.currency) <= c.net, "争议金额超过未减免的金额。")
        ensure(not a.disputes.filter(reference=d["reference"]).exists(), "该申请已登记。")
        self.add(
            FeeDispute,
            assessment=a,
            actor=self.req.member,
            previous=a.state,
            reply_by=offset(d["raised"], 30),
            **d,
        )
        revise(a, state="disputed")

    @command(
        "extend",
        "延长答复期限|Extend reply deadline",
        [day("through", "延至|Through"), proof("双方协议凭据|Mutual agreement")],
        roles=LEADS,
        when=lambda a: a.state == "disputed",
    )
    def extend(self, a, d):
        dispute = a.disputes.get(answered=None)
        ensure(d["through"] > dispute.reply_by, "新期限须晚于原期限。")
        revise(
            dispute,
            reply_by=d["through"],
            extensions=[
                *dispute.extensions,
                dict(
                    previous=str(dispute.reply_by),
                    through=str(d["through"]),
                    evidence=d["evidence"],
                    by=self.req.member.user.username,
                ),
            ],
        )

    @command(
        "resolve",
        "登记答复|Resolve dispute",
        [
            day("answered", "实际答复日|Answered"),
            money("reduction", "同意减免额，驳回填 0|Reduction, zero to deny", lo=0),
            proof(
                "答复依据，已出账减免含原票作废或冲销回执|Decision evidence including void or reversal receipt for billed reductions"
            ),
        ],
        roles=LEADS,
        when=lambda a: a.state == "disputed",
        style="primary",
        help="已出账的减免须先处理流水、核实原票冲销凭证。非零减免会撤销本版分摊并要求重新送审。|Clear settlements and confirm invoice reversal before granting relief. Reductions void this allocation and require a fresh review.",
    )
    def resolve(self, a, d):
        case = a.disputes.get(answered=None)
        ensure(case.actor_id != self.req.member.pk, "请由非登记人核对实际答复。")
        ensure(case.raised <= d["answered"] <= today(a), "答复日在受理日之前或尚未发生。")
        relief = require_amount(d["reduction"], a.currency, positive=False)
        ensure(relief <= case.amount, "减免额超过申请金额。")
        c = latest(a)
        if relief:
            for row in c.shares.select_related("charge__shipment"):
                if row.charge_id:
                    withdraw(self, a, row.charge, d["evidence"])
            revise(c, state="superseded")
        revise(
            case,
            answered=d["answered"],
            reduction=relief,
            outcome=d["evidence"],
            closed_by=self.req.member,
        )
        revise(a, state="watch" if relief else case.previous)

    @command(
        "void",
        "撤销核对单|Cancel assessment",
        [proof("撤销依据，已出账时含冲销回执|Cancellation or reversal receipt")],
        roles=LEADS,
        when=lambda a: a.state not in ("void", "disputed"),
        style="danger",
    )
    def void(self, a, d):
        amendable(a)
        if a.revision:
            c = latest(a)
            if c.state == "posted":
                for row in c.shares.select_related("charge__shipment"):
                    if row.charge_id:
                        withdraw(self, a, row.charge, d["evidence"])
            if c.state not in ("returned", "superseded"):
                revise(c, state="void")
        revise(a, state="void")
