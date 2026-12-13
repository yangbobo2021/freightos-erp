# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Signed-off haulage statements shared with the original contractor only."""

from decimal import Decimal

from django.db.models import F, Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import command, group, label, link, note, page, register, stamp, table
from ..boards.forms import code, proof
from ..boards.freight import ensure
from ..ledger import received
from ..models import Role
from ..money import formatted
from . import billing as a
from . import common, plans, quotation
from .models import RoadPayAdvice


def account(bill):
    shift = bill.run.shift
    return shift.assigned if bill.selection == "driver" else shift.relief


def statement(r):
    d = r.facts
    summary = group(
        "对账信息|Statement",
        [
            ("单号|Number", r.number),
            ("账单|Invoice", r.invoice),
            ("运次|Trip", d["run"]),
            ("服务日|Service date", d["date"]),
            ("委托|Order", d["order"]),
            ("司机|Driver", d["driver"]),
            ("往来方|Account", d["party"]),
            ("合计|Total", r.currency + " " + d["amount"]),
            ("到期|Due", r.due),
        ],
    )
    items = table(
        "另计杂费|Accessorials",
        ["类别|Type", "凭据号|Voucher", "金额|Amount"],
        [[label(a.EXTRAS[x["kind"]]), x["reference"], x["amount"]] for x in d["extras"]],
    )
    return [summary, quotation.results(d)[1], items]


def issuable(bill):
    return bill.state == "issued" and not bill.recheck


def publish(board, bill, d):
    member = account(bill)
    ensure(
        issuable(bill) and bill.tariff.side == "driver" and bill.direction == "AP",
        "仅限已开账的签约司机。",
    )
    ensure(
        member
        and member.active
        and member.role == Role.DRIVER
        and member.workspace_id == bill.workspace_id
        and bill.tariff.driver.account_id == member.pk
        and bill.tariff.driver_id == getattr(bill.run.shift, bill.selection + "_id"),
        "司机未绑定或当班账号已变更，请另行核实。",
    )
    ensure(not bill.advices.filter(withdrawn=None).exists(), "对账单已发布。")
    ensure(member.user.username == d["username"], "请核对本次发布对象的账号。")
    row = board.add(
        RoadPayAdvice,
        "HRA",
        bill=bill,
        payee=member,
        publisher=board.req.member,
        evidence=d["evidence"],
    )
    record_event(board.req, row, "publish", bill=bill.number, payee=member.pk)


def withdraw(board, bill, d):
    row = bill.advices.filter(withdrawn=None).first()
    ensure(row, "没有已发布的对账单。")
    revise(row, withdrawn=timezone.now(), withdrawn_by=board.req.member, reason=d["evidence"])
    record_event(board.req, row, "withdraw", bill=bill.number, reason=row.reason)


def releases(bill):
    if bill.tariff.side != "driver":
        return None
    recipient = account(bill)
    return group(
        "当班签约司机|Assigned contractor",
        [
            ("账号|Account", recipient.user.username if recipient else ""),
            ("司机|Driver", bill.tariff.driver.name),
            ("收款方|Payee", bill.facts["party"]),
        ],
    ), table(
        "发布与收阅|Statement access",
        [
            "编号|Advice",
            "账号|Account",
            "发布|Shared",
            "发布人|By",
            "依据|Evidence",
            "收阅|Seen",
            "回执|Receipt",
            "收回|Recalled",
            "说明|Reason",
        ],
        [
            [
                x.number,
                x.payee.user.username,
                stamp(x.created_at),
                x.publisher.user.username,
                x.evidence,
                stamp(x.acknowledged),
                x.receipt,
                stamp(x.withdrawn),
                x.reason,
            ]
            for x in bill.advices.select_related("publisher__user", "payee__user").order_by("-pk")
        ],
    )


def condition(r):
    if r.state == "void":
        return label("已撤销|Cancelled", "void")
    if r.state == "disputed":
        return label("异议中|Disputed", "disputed")
    if r.recheck:
        return label("复核中|Under review", "warning")
    return label("已开账|Posted", "issued")


@register
class DriverStatements(common.RoadBoard):
    model = RoadPayAdvice
    slug = "driver-statements"
    read = write = (Role.DRIVER,)
    title = "我的结算|My statements"
    subtitle = "核对已发布的签约服务费和收付记录。|Review your shared contractor statements."
    noun = "签约司机对账单|Contract driver statement"
    columns = [
        "对账单|Statement",
        "运次|Trip",
        "应付额|Posted amount",
        "到期日|Due",
        "状态|Status",
        "已收阅|Seen",
    ]
    select = ("bill__run",)
    search = ("number", "bill__invoice", "bill__number", "bill__run__number")

    def query(self):
        member = self.req.member
        return (
            super()
            .query()
            .filter(
                Q(
                    bill__selection="driver",
                    bill__run__shift__assigned=member,
                    bill__run__shift__driver_id=F("bill__tariff__driver_id"),
                )
                | Q(
                    bill__selection="partner",
                    bill__run__shift__relief=member,
                    bill__run__shift__partner_id=F("bill__tariff__driver_id"),
                ),
                payee=member,
                withdrawn=None,
                bill__workspace=self.ws,
                bill__tariff__driver__account=member,
                bill__tariff__side="driver",
                bill__direction="AP",
                bill__state__in=("issued", "disputed", "void"),
            )
        )

    def row(self, x):
        r = x.bill
        return [
            link(x, self.slug),
            link(r.run, plans.RUNS),
            r.currency + " " + r.facts["amount"],
            r.due,
            condition(r),
            stamp(x.acknowledged),
        ]

    def display(self, x):
        r = x.bill
        posted = sum(
            (
                received(p.charge)
                for p in r.postings.select_related("charge").prefetch_related("charge__payments")
            ),
            Decimal(0),
        )
        total = r.amount if r.state != "void" else Decimal(0)
        sections = statement(r)
        return page(
            group(
                "核销记录|Payment record",
                [
                    ("运次|Trip", link(r.run, plans.RUNS)),
                    ("状态|Status", condition(r)),
                    ("发布时间|Shared", stamp(x.created_at)),
                    ("登记已付|Paid", formatted(posted, r.currency)),
                    ("剩余|Outstanding", formatted(total - posted, r.currency)),
                    ("收阅|Seen", stamp(x.acknowledged)),
                    ("回执|Acknowledgement", x.receipt),
                ],
            ),
            *sections,
            table(
                "本人异议|My disputes",
                ["编号|Reference", "提出日期|Raised", "依据|Evidence", "处理状态|Status"],
                [
                    [
                        item.reference,
                        stamp(item.created_at),
                        item.evidence,
                        label(
                            {
                                "open": "处理中|Open",
                                "uphold": "维持原单|Upheld",
                                "cancel": "已撤销|Cancelled",
                            }[item.state]
                        ),
                    ]
                    for item in r.disputes.filter(author=self.req.member).order_by("-pk")
                ],
            ),
            notes=[
                note(
                    "收阅只确认已看到对账单。已付金额以到账凭证为准。|Acknowledgement is for receipt of the statement only. Check funds independently."
                )
            ],
            prints=[
                dict(
                    title=["签约司机对账单", "Driver statement"],
                    code=x.number,
                    sections=sections,
                    footer=["请核对实际到账", "Verify funds independently"],
                )
            ]
            if issuable(r)
            else [],
            extra=dict(
                confirmed=bool(x.acknowledged),
                balance=formatted(total - posted, r.currency),
                state=r.state,
            ),
        )

    @command(
        "acknowledge",
        "确认收阅|Acknowledge statement",
        [proof("收阅备注|Acknowledgement")],
        style="primary",
        when=lambda x: not x.acknowledged and issuable(x.bill),
    )
    def acknowledge(self, x, d):
        revise(x, acknowledged=timezone.now(), receipt=d["evidence"])
        revise(x.bill)
        record_event(self.req, x.bill, "seen", advice=x.number)

    @command(
        "object",
        "提出结算异议|Contest settlement",
        [
            code("reference", "异议编号|Reference", 100),
            proof("具体差异及依据|Discrepancy and evidence"),
        ],
        when=lambda x: x.bill.state == "issued",
    )
    def contest(self, x, d):
        a.dispute(self, x.bill, d)
        record_event(self.req, x.bill, "driver_dispute", reference=d["reference"], advice=x.number)
