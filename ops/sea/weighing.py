# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve the shipper's mass document and each recipient's acknowledgement."""

from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import Board, command, label, stamp, state, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, instant, number, proof, text
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from .loads import HANDLERS, expected, last, max_payload
from .models import GrossMass

METHODS = {"packed": "整体称量|Packed container", "sum": "经批准的分项汇总|Approved calculation"}
STATES = {
    "review": "差异待复核|Variance review",
    "verified": "待回执|Awaiting receipts",
    "accepted": "已收回执|Receipts recorded",
    "void": "已撤回|Withdrawn",
}


def path(u):
    return f"/work/sea-units/{u.pk}"


def mass(u):
    return u.masses.exclude(status="void").first()


def can_weigh(u):
    return u.booking.service != "loose" and u.state in ("sealed", "gated")


def clear(req, u, reason):
    for role in ("documents", "review", "recipients"):
        resolve_action(req, path(u), "vgm-" + role, reason)


def task(req, u, role):
    if u.booking.service == "loose":
        return
    title = {
        "documents": "取得托运人核实总重",
        "review": "复核核实总重差异",
        "recipients": "核对承运人与码头回执",
    }[role]
    request_action(
        req,
        path(u),
        "vgm-" + role,
        f"{title} · {u.code}",
        u.booking.number,
        due=u.booking.consol.cutoff or u.booking.consol.etd,
    )


def mass_table(u):
    return table(
        "核实总重与报送记录|Verified gross mass",
        [
            "版本|Revision",
            "方式|Method",
            "核实 kg|Verified",
            "汇总 kg|Expected",
            "时间|At",
            "托运人|Shipper",
            "签署人|Signed by",
            "称量单位|Provider",
            "资质或方法|Authority",
            "依据|Source",
            "差异依据|Variance",
            "差异复核|Review",
            "承运回执|Carrier",
            "时间|Received",
            "码头回执|Terminal",
            "时间|Received",
            "状态|Status",
            "撤回|Withdrawal",
        ],
        [
            [
                m.revision,
                label(METHODS[m.method]),
                fmt(m.kg),
                fmt(m.expected),
                stamp(m.measured),
                m.shipper,
                m.signed_by,
                m.provider,
                m.authorization,
                m.basis,
                m.variance,
                m.assessment,
                m.carrier_ref,
                stamp(m.carrier_at),
                m.terminal_ref,
                stamp(m.terminal_at),
                state(m.status, STATES),
                m.correction,
            ]
            for m in u.masses.order_by("-revision")
        ],
    )


def evidence(req, u, m, phase, **facts):
    record_event(req, m, phase, u.number, revision=m.revision, kg=m.kg, **facts)


class Weighing(Board):
    write = HANDLERS

    def mass_fields(self, u):
        return [
            choice("method", "方式|Verification method", METHODS),
            number("kg", "核实总重 kg|Verified gross kg"),
            instant("measured", "计量凭证时间|Verification time"),
            text("shipper", "责任托运人|Responsible shipper", 180, default=u.booking.shipper),
            text("signed_by", "授权签署人|Authorized signatory"),
            text("provider", "计量或核算单位|Provider", 140),
            text("authorization", "资质或核准方法凭据|Certification or approval", 180),
            text("variance", "与装箱汇总差异说明|Variance explanation", 300, False),
            proof("托运人签署凭据|Signed record"),
        ]

    @command(
        "mass",
        "登记核实总重|Record VGM",
        "mass_fields",
        when=lambda u: can_weigh(u) and not mass(u),
        style="primary",
        help="请依据托运人签署的文件填写。差异需复核，登记后另收承运人和码头回执。|Use the signed record. Review discrepancies and record both carrier and terminal acknowledgments.",
    )
    def weigh(self, u, d):
        when = d["measured"]
        ensure(
            last(u, "sealed").at <= when <= timezone.now(),
            "总重核实应在本次封装后且不晚于当前时刻。",
        )
        ensure(
            u.tare < d["kg"] <= u.tare + max_payload(u),
            "核实总重应高于空箱重且符合额定总重和订舱载重限制。",
        )
        ensure(
            d["shipper"].casefold() == u.booking.shipper.casefold(), "责任托运人应与订舱主单一致。"
        )
        calc = expected(u)
        gap = calc != d["kg"]
        ensure(not gap or d["method"] == "packed", "分项核算结果应与货重、额外材料和自重汇总一致。")
        ensure(not gap or d["variance"], "请说明核实总重与装箱汇总差异。")
        m = self.add(
            GrossMass,
            unit=u,
            by=self.req.member,
            revision=u.masses.count() + 1,
            expected=calc,
            status="review" if gap else "verified",
            basis=d.pop("evidence"),
            **d,
        )
        evidence(
            self.req,
            u,
            m,
            "vgm",
            method=m.method,
            expected=calc,
            variance=m.variance,
            source=m.basis,
        )
        clear(self.req, u, "已收到称量文件")
        task(self.req, u, "review" if gap else "recipients")

    @command(
        "review-mass",
        "复核重量差异|Review mass variance",
        [proof("经核实的差异依据|Resolution")],
        roles=LEADS,
        when=lambda u: can_weigh(u) and (m := mass(u)) and m.status == "review",
        style="primary",
    )
    def approve(self, u, d):
        m = mass(u)
        ensure(m.by_id != self.req.member.pk, "请由另一位负责人核实差异。")
        revise(
            m,
            status="verified",
            reviewed=self.req.member,
            reviewed_at=timezone.now(),
            assessment=d["evidence"],
        )
        evidence(self.req, u, m, "vgm_review", resolution=d["evidence"])
        clear(self.req, u, d["evidence"])
        task(self.req, u, "recipients")

    @command(
        "mass-receipts",
        "核对总重回执|Record VGM receipts",
        [
            text("carrier_ref", "承运人接收凭证|Carrier receipt", 180),
            instant("carrier_at", "承运人收件时间|Carrier receipt time"),
            text("terminal_ref", "码头接收凭证|Terminal receipt", 180),
            instant("terminal_at", "码头收件时间|Terminal receipt time"),
        ],
        when=lambda u: can_weigh(u) and (m := mass(u)) and m.status == "verified",
        style="primary",
    )
    def receipts(self, u, d):
        m = mass(u)
        ensure(
            all(m.measured <= d[k] <= timezone.now() for k in ("carrier_at", "terminal_at")),
            "报送回执时间应在核实后且不晚于当前。",
        )
        revise(m, status="accepted", **d)
        evidence(self.req, u, m, "vgm_receipts", **d)
        clear(self.req, u, "已记录承运人及码头回执")

    @command(
        "void-mass",
        "撤回称量凭证|Withdraw VGM",
        [proof("撤回及外部更正凭证|Correction evidence")],
        roles=LEADS,
        when=lambda u: can_weigh(u) and mass(u) is not None,
        style="danger",
    )
    def void_mass(self, u, d):
        m = mass(u)
        revise(m, status="void", correction=d["evidence"])
        evidence(self.req, u, m, "vgm_withdraw", reason=d["evidence"])
        clear(self.req, u, d["evidence"])
        task(self.req, u, "documents")
