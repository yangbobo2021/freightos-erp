# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A posting records an externally evidenced invoice. It never transmits a bill."""

from datetime import date

from django.utils import timezone

from ..access import FINANCE, LEADS, revise
from ..boards.base import command
from ..boards.forms import choice, day, flag, proof, ref, text
from ..boards.freight import ensure, money
from ..charge_sources import issue, withdraw
from ..models import Shipment, Stage
from ..money import require_amount
from . import filing, inspection
from .engine import today
from .inspection import latest, verify
from .models import DwellShare

IN_REVIEW = ("review", "approved")


def invoice_record(a, c, d):
    if not c.net:
        return d.copy()
    x = c.snapshot
    issue = d["issued"]
    last = date.fromisoformat(x["last_charge"])
    ensure(last <= issue <= today(a) and d["due"] >= issue, "请核对末次计费、出账日和到期日。")
    return {k: str(v) for k, v in d.items() if v != ""}


def amendable(a):
    ensure(
        not a.unit.contents.filter(
            voided="", part__shipment__stage__in=[Stage.CLOSED, Stage.CANCELLED]
        ).exists(),
        "单票已结案，请先重开。",
    )


class Controls(inspection.Inspections):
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
        if inspection.required(a):
            return inspection.post_fields(latest(a))
        if not latest(a).net:
            return [proof("零金额结清依据|Zero balance clearance")]
        forms = [
            text("invoice", "实际账单号|Invoice number", 100),
            day("issued", "实际出账日|Issue date"),
            day("due", "到期日|Due date"),
        ]
        return [*forms, proof("账单及核实依据|Invoice evidence")]

    @command(
        "post",
        "登记账单与分摊|Record and allocate",
        "post_fields",
        roles=FINANCE,
        when=inspection.available,
        style="primary",
        help="核对实际账单及全部凭证后登记。此操作会更新各票应收或应付。|Check all evidence before recording. This updates job receivables or payables.",
    )
    def post(self, a, d):
        c = latest(a)
        if inspection.required(a):
            detail = inspection.release(self, a, c, d)
        else:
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
                    detail["invoice"],
                    date.fromisoformat(detail["due"]),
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
        "协议延长申请期|Agreed filing extension",
        [
            day("through", "延至|Through"),
            proof("书面延期依据|Filing extension agreement"),
        ],
        roles=FINANCE,
        when=filing.can_extend,
    )
    def window(self, a, d):
        filing.extend(self.req, a, latest(a), d)

    @command(
        "pass-notice",
        "登记无船承运人转通知|Record NVOCC notice",
        [
            text("upstream", "本单上游账单号|Upstream invoice", 100),
            text("downstream", "对应下游账单号|Downstream invoice", 100),
            text("request", "下游异议编号|Downstream dispute reference", 120),
            ref("case", "本机构同箱下游申请|Local downstream claim", filing.RELATED, False),
            day("received", "收到下游申请日|Downstream request received"),
            day("notified", "上游收到转通知日|Upstream notice received"),
            day("through", "已核实的额外申请期限|Confirmed extended filing deadline"),
            flag(
                "dual_role",
                "本机构作为无船承运人对同一收费既为被计费方又为开票方|Verified NVOCC as both billed and billing party for this charge",
            ),
            proof(
                "两份账单、申请、通知与展期凭据|Invoices, dispute, notice and extended window evidence"
            ),
        ],
        roles=FINANCE,
        when=lambda a: filing.can_extend(a, notice=True),
        help="核实同一收费和实际通知回执后登记，不会向外发送。额外申请期与双方协议延长答复期分开记录。|Confirm the same charge and the actual notice. No external sending. Filing and response extensions are recorded separately.",
    )
    def notice(self, a, d):
        filing.extend(self.req, a, latest(a), d, notice=True)

    @command(
        "dispute",
        "登记异议或减免申请|Raise dispute",
        [
            text("reference", "申请编号|Filing reference"),
            day(
                "filed",
                "实际提出申请日|Filed on",
                False,
                hint="无法核实时留空，不以收件日替代。|Leave blank if unknown. Receipt does not establish filing.",
            ),
            day("raised", "收到申请日|Request received"),
            money("amount", "争议金额|Disputed amount"),
            text("subject", "争议事由|Reason", 300),
            proof("申请与送达凭据|Request evidence"),
        ],
        roles=FINANCE,
        when=lambda a: a.state in ("posted", "approved", "review"),
    )
    def dispute(self, a, d):
        amendable(a)
        filing.receipt(self, a, latest(a), d)

    @command(
        "attempt",
        "登记办理经过|Record handling",
        [
            day("attempted", "实际办理日|Attempt date"),
            proof("核实处理或联系的凭据|Evidence of action taken"),
        ],
        roles=FINANCE,
        when=lambda a: a.state == "disputed",
        help="记录实际办理，保留答复跟进及核销冻结。|Record an attempt without closing the case or releasing settlement.",
    )
    def attempt(self, a, d):
        filing.attempt(self.req, a, d)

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
                    at=timezone.now().isoformat(),
                ),
            ],
        )

    def decision_fields(self, a):
        case = a.disputes.select_related("inspected").get(answered=None)
        fields = [day("answered", "实际答复日|Answered")]
        if filing.excess(latest(a), case.inspected):
            fields.append(
                money(
                    "correction",
                    "仅更正多列部分，核定额不变|Invoiced excess corrected without reducing approved net",
                    lo=0,
                    default="0",
                )
            )
        return [
            *fields,
            money(
                "reduction",
                "核定净额另行减免，无减免填 0|Approved net reduction, zero if none",
                lo=0,
            ),
            proof(
                "答复依据，已出账减免含原票作废或冲销回执|Decision evidence including void or reversal receipt for billed reductions"
            ),
        ]

    @command(
        "resolve",
        "登记答复|Resolve dispute",
        "decision_fields",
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
        c = latest(a)
        correction = require_amount(d.get("correction", "0"), a.currency, positive=False)
        ensure(correction <= filing.excess(c, case.inspected), "票面更正超过同币种的多列金额。")
        ensure(
            relief <= c.net and relief + correction <= case.amount, "减免和更正超过核定或申请金额。"
        )
        ensure(
            all(item["attempted"] <= str(d["answered"]) for item in case.attempts),
            "答复日在已登记的办理日期之前。",
        )
        if relief:
            for row in c.shares.select_related("charge__shipment"):
                if row.charge_id:
                    withdraw(self, a, row.charge, d["evidence"])
            revise(c, state="superseded")
        revise(
            case,
            answered=d["answered"],
            reduction=relief,
            correction=correction,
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
