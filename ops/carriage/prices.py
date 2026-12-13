# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils.dateparse import parse_datetime

from ..access import FINANCE, SALES
from ..boards.base import Board, command, external, group, label, note, stamp, state, table
from ..boards.forms import choice, flag, proof
from ..models import Role, Stage
from ..planning import SNAPSHOT
from . import comparison, costs
from .models import RETIRED

RATING = (*SALES, Role.FINANCE, Role.ACCOUNTANT)


def live(r):
    return r.state not in RETIRED and r.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED)


def available(r):
    return live(r) and r.state != "sent" and not costs.current(r)


def when(status):
    def eligible(r):
        p = costs.current(r)
        return live(r) and bool(p and p.state == status)

    return eligible


def ready(r):
    return r.state in costs.ACCEPTED and when("approved")(r)


class Prices(Board):
    def visible(self, obj):
        commands = super().visible(obj)
        if obj and (p := costs.current(obj)) and p.state == "review":
            hidden = {
                "send",
                "review-cost" if p.author_id == self.req.member.pk else "withdraw-cost",
            }
            return [c for c in commands if c["code"] not in hidden]
        return commands

    def pricing_fields(self, r):
        return comparison.fields(r)

    @command(
        "compare",
        "承运比价|Compare offers",
        "pricing_fields",
        roles=RATING,
        when=available,
        preview=True,
        help="请录入实际收到的报价，含整票同范围费用。交单后仅可核对原承运人、原服务及承运确认日有效的报价。|Use actual offers of identical scope. After dispatch, reconcile only the confirmed carrier and service at acceptance.",
    )
    def compare(self, r, d):
        return comparison.preview(self, r, d)

    @command(
        "propose-cost",
        "提交核价|Submit for review",
        [SNAPSHOT, proof("选择及偏差说明|Selection and exceptions", "rationale", 500)],
        roles=RATING,
        when=available,
    )
    def propose(self, r, d):
        costs.propose(self, r, d)

    @command(
        "review-cost",
        "复核承运报价|Review selected offer",
        [
            choice(
                "decision",
                "决定|Decision",
                {"approve": "核定报价|Approve", "reject": "退回|Return"},
            ),
            proof("复核依据|Review basis", "decision_note", 500),
        ],
        when=when("review"),
        roles=FINANCE,
        help="对外提交前核定承运人及服务。已经交单的委托只核对原服务报价。|Approving sets the carrier and service before dispatch. Existing handovers retain the original service.",
    )
    def review_cost(self, r, d):
        costs.review(self, r, d)

    @command(
        "withdraw-cost",
        "撤回待审报价|Withdraw quote",
        [proof("撤回依据|Evidence", "explanation")],
        when=when("review"),
        roles=RATING,
        style="danger",
    )
    def withdraw_cost(self, r, d):
        costs.release(self, r, d)

    @command("check-cost", "核对应付|Match payable", when=ready, preview=True, roles=FINANCE)
    def check_cost(self, r, d):
        return costs.proposal(self, r)

    @command(
        "post-cost",
        "确认成本归属|Confirm cost link",
        [
            SNAPSHOT,
            proof("核对费用归属和差额的依据|Allocation and variance evidence", "basis", 500),
        ],
        when=ready,
        roles=FINANCE,
    )
    def post_cost(self, r, d):
        costs.post(self, r, d)

    @command(
        "separate-cost",
        "确认新增应付|Confirm separate estimate",
        [
            SNAPSHOT,
            flag("checked", "已核实本票其他费用未包含此项|Other costs do not cover this service"),
            proof("独立计费依据|Reason for a separate cost", "basis", 500),
        ],
        when=ready,
        roles=FINANCE,
    )
    def separate_cost(self, r, d):
        costs.post(self, r, d)

    @command(
        "unlink-cost",
        "撤回核价与归属|Revoke price and link",
        [proof("撤回依据|Evidence", "explanation")],
        when=lambda r: when("approved")(r) or when("posted")(r),
        roles=FINANCE,
        style="danger",
        help="将解除费用关联。由本委托新增且未使用的预估同时作废，已有费用保留。|Unlinks the cost and voids unused estimates created here. Pre-existing costs remain.",
    )
    def unlink_cost(self, r, d):
        costs.release(self, r, d)


def actor(m):
    return m.user.first_name or m.user.username if m else ""


def sections(board, r, notes, extra):
    p = costs.current(r)
    if p and p.state == "review" and r.state == "ready":
        notes.append(
            note("已送交独立复核，请在核定后交单。|Review required before dispatch.", "warning")
        )
    if not board.req.commercial:
        return []
    all_prices = list(
        r.prices.select_related(
            "author__user", "reviewer__user", "charge", "poster__user", "closed_by__user"
        )
    )
    out = []
    if p:
        p = next(v for v in all_prices if v.pk == p.pk)
        selected = p.selection
        summary = p.comparison
        sheet = summary["sheet"]
        hint = []
        if p.charge_id:
            hint = [
                ("成本来源|Payable", external(p.charge, "charges")),
                ("归属时金额|Amount at link", p.booked["amount"]),
                (
                    "当前账面|Current charge",
                    p.charge.currency + " " + costs.formatted(p.charge.amount, p.charge.currency)
                    if p.charge.state != "void"
                    else label("已冲销|Voided", "warning"),
                ),
                ("账单号|Invoice", p.charge.invoice),
                ("核对人|Allocated by", actor(p.poster)),
                ("归属说明|Allocation", p.evidence),
            ]
        out.append(
            group(
                "核价与成本|Price and cost",
                [
                    ("版本|Revision", p.revision),
                    ("状态|Status", state(p.state, costs.PRICES)),
                    ("承运人|Carrier", selected["carrier"]),
                    ("服务|Service", selected["service"]),
                    ("报价凭据|Quote", selected["quote"]),
                    ("报价|Offered", selected["currency"] + " " + selected["amount"]),
                    ("承诺交付|Promise", stamp(parse_datetime(selected["eta"]))),
                    ("有效至|Valid through", selected["expires"]),
                    ("目标|Objective", label(comparison.PRIORITIES[summary["objective"]])),
                    ("核价日|Pricing date", summary["day"]),
                    (
                        "预算汇率|Planning rates",
                        sheet["number"] + " · " + sheet["edition"] if sheet else "",
                    ),
                    ("提交人|Submitted by", actor(p.author)),
                    ("选择依据|Basis", p.rationale),
                    ("复核人|Reviewer", actor(p.reviewer)),
                    ("复核依据|Decision", p.decision),
                    *hint,
                ],
            )
        )
        out.append(
            table(
                "比选时依据 · 365 天|Comparison at submission · 365 days",
                [
                    "选价|Pick",
                    "承运人|Carrier",
                    "凭据|Ref",
                    "服务|Service",
                    "原币|Original",
                    summary["target"],
                    "承诺|Promise",
                    "准时 / 完成 · 估计准时率|On time / completed · estimate",
                    "异常|Issues",
                ],
                [
                    [
                        "✓" if q["position"] == selected["position"] else "",
                        q["carrier"],
                        q["quote"],
                        q["service"],
                        q["currency"] + " " + q["amount"],
                        q["value"],
                        stamp(parse_datetime(q["eta"])),
                        comparison.performance(q["observed"]),
                        q["observed"]["incidents"],
                    ]
                    for q in summary["rows"]
                ],
            )
        )
        if selected["late"]:
            notes.append(
                note(
                    "所选报价的交付承诺晚于原委托时限，请核实授权和客户通知。|The selected promise misses the deadline. Check authority and customer notification.",
                    "warning",
                )
            )
        extra["price"] = dict(
            revision=p.revision,
            state=p.state,
            charge=p.charge_id,
            new=p.new_estimate,
            offer=selected,
            comparison=summary,
            booked=p.booked,
        )
    if len(all_prices) > int(bool(p)):
        out.append(
            table(
                "历次核价|Price history",
                [
                    "版本|Revision",
                    "状态|Status",
                    "提交|Submitted",
                    "选价|Selection",
                    "选择说明|Basis",
                    "复核|Review",
                    "应付|Payable",
                    "撤回|Withdrawal",
                ],
                [
                    [
                        v.revision,
                        state(v.state, costs.PRICES),
                        actor(v.author),
                        v.selection["quote"]
                        + " · "
                        + v.selection["currency"]
                        + " "
                        + v.selection["amount"],
                        v.rationale,
                        v.decision,
                        external(v.charge, "charges") if v.charge_id else "",
                        v.reason,
                    ]
                    for v in all_prices
                ],
            )
        )
    return out
