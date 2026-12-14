# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authorize measurable cargo for the last handover, retaining the original shipment."""

from datetime import datetime

from django.utils import timezone

from ..access import LEADS, OPERATIONS, record_event, revise
from ..boards.base import (
    Board,
    cell,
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
from ..boards.forms import choice, count, instant, number, proof, ref, text
from ..boards.freight import JOBS, ensure, lane
from ..models import Role, Stage
from ..movement import next_step
from . import outturn, undelivered
from .models import DeliveryVariance

DESK = (*OPERATIONS, Role.DISPATCH, Role.SERVICE)
REVIEW = {"approve": "核准|Approve", "return": "退回|Return"}
ACTIONS = {
    **REVIEW,
    "propose": "提交|Submitted",
    "withdraw": "撤回|Withdrawn",
    "recheck": "凭据变动|Source changed",
    "reopen": "重新核实|Reopened",
    "delivered": "签收|Signed",
    "no-delivery": "申请未交付结案|Request closeout without delivery",
    "undelivered": "未交付结案|Closed without delivery",
}


def rows(basis):
    for source in basis["sources"]:
        for x in source["rows"]:
            yield [
                cell(x["name"], x["link"], x["reference"]),
                x.get("goods", ""),
                x.get("marks", ""),
                x["before"],
                x.get("received", x["after"]),
                x.get("damaged", ""),
                x.get("recovered", ""),
                f"{x['after']} – {x['pieces']}" if x["after"] != x["pieces"] else x["pieces"],
                stamp(x["when"]),
            ]


def contents(c, private):
    if not c:
        return
    if "financial_key" in c:
        if private:
            return group(
                "未交付处置依据|Disposition without delivery",
                [
                    ("客户同意时间|Customer approval", stamp(c["agreed_at"])),
                    ("客户书面指示|Customer instructions", c["customer"]),
                    ("索赔与差异结论|Claim and variance outcome", c["evidence"]),
                    ("监管与运输单证处置|Controls and transport documents", c["authority"]),
                    ("收付核对依据|Financial reconciliation", c["accounts"]),
                ],
            )
        return
    facts = [
        ("实际可交件数|Pieces for delivery", c["packages"]),
        ("实测毛重 kg|Measured kg", c["weight"]),
        ("实测体积 m³|Measured m³", c["volume"]),
        ("交付内容|Contents", c["goods"]),
        ("客户同意时间|Customer approval", stamp(c["agreed_at"])),
    ]
    if private:
        facts += [
            ("同意凭据|Customer authority", c["customer"]),
            ("计量与余货处置|Measure and disposition", c["evidence"]),
        ]
    if signed := c.get("receipt"):
        facts.extend(
            [("实收|Received", signed["pieces"]), ("签收时间|Signed", stamp(signed["at"]))]
        )
        if private:
            facts += [
                ("签收人|Signed by", signed["person"]),
                ("签收凭单|Receipt", signed["reference"]),
            ]
    return group("核对内容|Measured consignment", facts)


def amendable(r):
    if r.shipment.mode == "air" and r.shipment.airhouses.filter(released_at__isnull=False).exists():
        return False
    order = outturn.destination(r.shipment)
    return (
        not order
        or not order.collected_at
        or (order.state in ("moving", "hold") and not outturn.aligned(order, r))
    )


def direct(r):
    return (
        r.state == "approved"
        and next_step(r.shipment) == Stage.DELIVERED
        and not outturn.destination(r.shipment)
    )


@register
class Variances(Board):
    slug = outturn.SLUG
    module = "land"
    model = DeliveryVariance
    title = "短少交付|Short deliveries"
    subtitle = "核对原委托、到货差异和客户授权，按实数安排交付。|Reconcile tallies and customer authority before dispatch."
    noun = "交付核对|Delivery scope"
    write = DESK
    select = ("shipment", "applicant__user", "reviewer__user")
    states = outturn.STATUSES
    search = (
        "number",
        "shipment__number",
        "shipment__reference",
        "shipment__hbl",
        "shipment__customer_name",
    )
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
    }
    columns = (
        "核对单|Review",
        "单票|Shipment",
        "客户|Customer",
        "原委托|Booked",
        "可交上限|Maximum",
        "核准件数|Approved",
        "状态|Status",
    )

    def row(self, r):
        j = r.shipment
        return [
            r.number,
            external(j, "shipments"),
            j.customer_name,
            j.packages,
            r.basis["maximum"],
            r.contents.get("packages") if r.state in ("approved", "delivered") else "",
            state(r.state, self.states),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待核实|Verify", q.filter(state="open").count()),
                ("待独立核准|Review", q.filter(state="review").count()),
                ("待交付|Awaiting delivery", q.filter(state="approved").count()),
                ("已签收|Signed", q.filter(state="delivered").count()),
                ("未交付结案|Closed without delivery", q.filter(state="undelivered").count()),
            ]
        )

    def display(self, r):
        j = r.shipment
        b = r.basis
        private = self.req.member.role in (*DESK, Role.AUDITOR)
        order = outturn.destination(j)
        notices = []
        if r.state == "undelivered":
            notices.append(
                note(
                    "单票已按未交付结案，原委托和账务记录保留。|Closed without delivery. The original instructions and financial records are retained.",
                    "info",
                )
            )
        elif not b["maximum"]:
            notices.append(
                note(
                    "无货可交。请核实客户书面指示，关闭差异并结清收付。未交付结案须独立复核。|No pieces to deliver. Confirm written instructions, resolve discrepancies and settle balances. Closing without delivery requires independent review.",
                    "warning",
                )
            )
        elif r.state == "review":
            notices.append(
                note(
                    "请由另一位主管核对客户授权、实际件重和余货处置。|A different manager must check the authority, measurements and disposition.",
                    "info",
                )
            )
        if order and not outturn.aligned(order, r):
            notices.append(
                note(
                    "原末端委托尚未更正，暂不能交单、提货或出具副本。|Update the existing order before dispatch, pickup or printing.",
                    "warning",
                    f"/work/carrier-orders/{order.pk}",
                )
            )
        sections = [
            group(
                "原委托|Original instruction",
                [
                    ("单票|Shipment", external(j, "shipments", hint=lane(j))),
                    ("客户|Customer", j.customer_name),
                    ("品名|Goods", j.goods),
                    ("件数 · kg|Pieces · kg", f"{j.packages} · {j.weight}"),
                    ("最后核实|Last source", stamp(b["latest"])),
                    ("版次|Revision", r.edition),
                    ("提交人|Submitted by", r.applicant.user.username if r.applicant_id else ""),
                    ("核准人|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("核准时间|Approved at", stamp(r.verified)),
                    ("末端委托|Delivery order", link(order, "carrier-orders") if order else ""),
                ],
            ),
            table(
                "逐项差异|Source discrepancies",
                [
                    "单据|Record",
                    "品名|Goods",
                    "唛头|Marks",
                    "应到|Expected",
                    "实收|Received",
                    "破损|Damaged",
                    "补回|Recovered",
                    "可交范围|Possible",
                    "已核实|Verified",
                ],
                rows(b),
            ),
            contents(r.contents if (private or r.verified) else {}, private),
        ]
        if private:
            sections.append(
                table(
                    "复核与更正|Review history",
                    [
                        "版次|Rev.",
                        "操作|Action",
                        "经办|Actor",
                        "登记|Recorded",
                        "事实时间|Effective",
                        "件数|Pieces",
                        "实测 kg|kg",
                        "交付内容|Contents",
                        "客户凭据|Authority",
                        "依据|Evidence",
                    ],
                    [
                        [
                            e["edition"],
                            label(ACTIONS[e["action"]]),
                            e["actor"],
                            stamp(e["at"]),
                            stamp(e.get("effective")) or e.get("date", ""),
                            c.get("packages", ""),
                            c.get("weight", ""),
                            c.get("goods", ""),
                            c.get("customer", ""),
                            e["evidence"],
                        ]
                        for e in reversed(r.history)
                        for c in [e.get("contents", {})]
                    ],
                )
            )
        return page(
            *sections,
            notes=notices,
            metrics=[
                ("原委托|Booked", b["booked"]),
                ("可交下限|Minimum", b["minimum"]),
                ("可交上限|Maximum", b["maximum"]),
                (
                    "已核准|Approved",
                    r.contents.get("packages") if r.state in ("approved", "delivered") else "—",
                ),
            ],
            extra={
                "shipment": j.pk,
                "edition": r.edition,
                "state": r.state,
                "maximum": b["maximum"],
                "minimum": b["minimum"],
                "approved": r.contents.get("packages")
                if r.state in ("approved", "delivered")
                else None,
                "order": order.pk if order else None,
            },
        )

    @command(
        "new",
        "补核历史差异|Check prior outturn",
        [ref("shipment", "单票|Shipment", JOBS)],
        create=True,
        help="系统自动跟进新差异。仅用于补核以往记录。|New discrepancies open automatically. Use for older records.",
    )
    def new(self, r, d):
        j = d["shipment"]
        prior = outturn.case(j)
        ensure(not prior or prior.basis != outturn.facts(j), "本票已有交付核对记录。")
        entry = outturn.sync(self.req, j)
        ensure(entry, "本票没有需要补核的交付差异。")
        return entry

    def measured(self, r):
        return [
            count(
                "packages",
                "实际可交件数|Pieces for delivery",
                max(1, r.basis["minimum"]),
                r.basis["maximum"],
                default=r.basis["maximum"] if r.basis["maximum"] == r.basis["minimum"] else None,
            ),
            number("weight", "实测毛重 kg|Measured gross kg"),
            number("volume", "实测体积 m³|Measured m³", lo="0", required=False),
            text("goods", "交付内容|Delivery contents", 180),
            instant("agreed_at", "客户同意时间|Customer approval time"),
            proof("客户同意凭据|Customer authority", "customer"),
            proof("余货处置及实际计量凭据|Disposition and measurements"),
        ]

    def change(self, r, action, evidence, **data):
        revise(r, **data)
        revise(r.shipment)
        record_event(
            self.req,
            r.shipment,
            "delivery_scope",
            scope=r.number,
            revision=r.edition,
            operation=action,
            status=r.state,
            approved=r.contents.get("packages") if r.state in ("approved", "delivered") else None,
        )
        outturn.duty(self.req, r, evidence)

    @command(
        "no-delivery",
        "申请未交付结案|Request closeout without delivery",
        [
            instant("agreed_at", "客户同意时间|Customer approval time"),
            proof("客户书面指示|Written customer instructions", "customer"),
            proof("索赔与差异结论|Claim and discrepancy outcome"),
            proof(
                "监管及运输单证处置依据|Controls and transport document disposition", "authority"
            ),
            proof("收付核对依据|Financial reconciliation reference", "accounts"),
        ],
        when=lambda r: r.state == "open" and undelivered.zero(r.basis),
        help="仅限整票均无实收。请先撤销未执行的末端委托，处理还箱、单证、任务及所有费用。|Only for a verified zero outturn. Cancel unused delivery orders and clear equipment, documents, tasks and charges first.",
        style="primary",
    )
    def no_delivery(self, r, d):
        c = undelivered.application(r, d)
        r.edition += 1
        self.change(
            r,
            "no-delivery",
            d["evidence"],
            state="review",
            applicant=self.req.member,
            contents=c,
            history=outturn.track(
                self.req, r, "no-delivery", d["evidence"], effective=c["agreed_at"], contents=c
            ),
        )

    @command(
        "decide-close",
        "复核未交付结案|Review closeout without delivery",
        [
            choice(
                "decision",
                "复核结果|Decision",
                {"approve": "批准并结案|Approve and close", "return": "退回|Return"},
            ),
            instant("at", "复核时间|Review time"),
            proof("复核依据|Review evidence"),
        ],
        when=lambda r: r.state == "review" and r.basis["maximum"] == 0,
        roles=LEADS,
        style="danger",
        help="批准会立即结束单票，未交付且未签收。请逐项核实原凭据和账务。|Approval immediately closes the shipment without delivery or a receipt. Check all source records and balances.",
    )
    def decide_close(self, r, d):
        ensure(self.req.member != r.applicant, "请由另一位主管核准交付范围。")
        ensure(
            datetime.fromisoformat(r.contents["agreed_at"]) <= d["at"] <= timezone.now(),
            "请核对客户同意和复核时间。",
        )
        if d["decision"] == "approve":
            undelivered.approve(self, r, d)
        else:
            self.change(
                r,
                "return",
                d["evidence"],
                state="open",
                history=outturn.track(
                    self.req, r, "return", d["evidence"], effective=d["at"].isoformat()
                ),
            )

    @command(
        "propose",
        "核对交付范围|Propose delivery scope",
        "measured",
        when=lambda r: r.state == "open" and r.basis["maximum"] > 0,
        style="primary",
        help="保留原运单。请实测件重，核实是否接收受损件并取得客户同意。|Keep the original waybill. Measure the cargo and confirm customer acceptance of any damaged pieces.",
    )
    def propose(self, r, d):
        outturn.current(r)
        ensure(amendable(r), "末端已提货，请保留交付记录。")
        order = outturn.destination(r.shipment)
        if order:
            ensure(d["packages"] >= order.received, "核对件数不能少于已有签收件数。")
            ensure(
                not order.collected_at or d["agreed_at"] >= order.collected_at,
                "请核对提货和更正授权的时间。",
            )
        ensure(
            datetime.fromisoformat(r.basis["latest"]) <= d["agreed_at"] <= timezone.now(),
            "请核对点收处置与客户授权的时间。",
        )
        c = d | dict(
            weight=str(d["weight"]),
            volume="" if d["volume"] is None else str(d["volume"]),
            agreed_at=d["agreed_at"].isoformat(),
        )
        r.edition += 1
        self.change(
            r,
            "propose",
            d["evidence"],
            state="review",
            applicant=self.req.member,
            contents=c,
            history=outturn.track(
                self.req, r, "propose", d["evidence"], effective=c["agreed_at"], contents=c
            ),
        )

    @command(
        "review",
        "独立核准|Independent review",
        [
            choice("decision", "复核结果|Decision", REVIEW),
            instant("at", "复核时间|Review time"),
            proof("复核依据|Review evidence"),
        ],
        when=lambda r: r.state == "review" and r.basis["maximum"] > 0,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        outturn.current(r)
        ensure(self.req.member != r.applicant, "请由另一位主管核准交付范围。")
        ensure(
            datetime.fromisoformat(r.contents["agreed_at"]) <= d["at"] <= timezone.now(),
            "请核对客户同意和复核时间。",
        )
        approved = d["decision"] == "approve"
        self.change(
            r,
            d["decision"],
            d["evidence"],
            state="approved" if approved else "open",
            reviewer=self.req.member if approved else None,
            verified=d["at"] if approved else None,
            history=outturn.track(
                self.req, r, d["decision"], d["evidence"], effective=d["at"].isoformat()
            ),
        )

    @command(
        "withdraw",
        "撤回核对|Withdraw proposal",
        [proof("撤回原因|Reason")],
        when=lambda r: r.state == "review",
    )
    def withdraw(self, r, d):
        ensure(self.req.member == r.applicant, "请由原提交人撤回交付核对。")
        self.change(
            r,
            "withdraw",
            d["evidence"],
            state="open",
            history=outturn.track(self.req, r, "withdraw", d["evidence"]),
        )

    @command(
        "reopen",
        "重新核实|Reopen scope",
        [proof("重核原因及暂停交接凭据|Reason and handover hold")],
        when=lambda r: r.state == "approved" and amendable(r),
        roles=LEADS,
        style="danger",
    )
    def reopen(self, r, d):
        outturn.current(r)
        self.change(
            r,
            "reopen",
            d["evidence"],
            state="open",
            reviewer=None,
            verified=None,
            history=outturn.track(self.req, r, "reopen", d["evidence"]),
        )

    def proof_of_delivery(self, r):
        n = r.contents["packages"]
        return [
            count("pieces", "实际签收件数|Pieces signed for", n, n),
            text("person", "签收人|Signed by", 200),
            text("reference", "签收凭单号|Receipt number", 120),
            instant("at", "签收时间|Signed at"),
            proof("签收依据|Receipt evidence"),
        ]

    @command(
        "sign",
        "登记实收|Record signed delivery",
        "proof_of_delivery",
        when=direct,
        roles=(*OPERATIONS, Role.DISPATCH),
        style="primary",
        help="没有外包委托时，请核实全部核准件数及原始签收凭单后登记。|Without a carrier order, record only the full approved quantity against the original receipt.",
    )
    def sign(self, r, d):
        from ..transport import record_stage
        from .guards import release_for_delivery

        outturn.current(r)
        ensure(r.verified <= d["at"] <= timezone.now(), "请核对交付核准和签收时间。")
        release_for_delivery(r.shipment, d["at"])
        revise(r, contents=r.contents | {"receipt": d | {"at": d["at"].isoformat()}})
        record_stage(
            self.req, r.shipment, Stage.DELIVERED, timezone.localdate(d["at"]), d["evidence"]
        )
        r.refresh_from_db()
