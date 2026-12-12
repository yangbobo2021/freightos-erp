# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS
from ..boards.base import (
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
from ..boards.forms import Lookup, choice, code, day, instant, lines, proof, ref, text
from ..boards.freight import JOBS, amount_text, country, currency, ensure, money, qty
from ..controls.registers import REVIEW, independent
from ..duty.models import DutyNotice
from ..duty.plans import PEOPLE
from ..duty.posting import NOTICES
from ..models import CargoLine, Role
from ..money import formatted
from ..tariff.books import CustomsBoard
from . import service
from .models import ExciseMove
from .service import ACTIONS, GATES, KINDS, SLUG, STATES

LINE = Lookup(
    CargoLine,
    ("sku", "lot", "goods", "shipment__number"),
    lambda x: f"{x.shipment.number} · {x.sku} · {x.goods} · {x.lot}",
    lambda q, req, obj: q.filter(void_reason="").select_related("shipment"),
)
NOTICE = Lookup(
    DutyNotice,
    ("reference", "number", "run__revision__entry__shipment__number"),
    lambda x: f"{x.number} · {x.reference} · {x.currency}",
    {"state": "issued", "disputed": False},
)
DEST = [
    text("receiver", "收货主体及注册信息|Consignee and registration", 180),
    text("destination", "目的场所|Place of delivery", 180),
]
RECEIPT = [
    instant("at", "实际时间|Occurred at"),
    text("reference", "凭据编号|Reference", 100),
    proof(),
]


def row_fields(r, finish):
    choices = {
        str(x.pk): f"{x.position} · {x.cargo.sku} · {x.quantity} {x.unit}"
        for x in r.lines.select_related("cargo")
    }
    cols = (
        [
            qty("taxable", "计税数量|Taxable quantity", lo="0"),
            money("levy", "核定税额|Assessed duty", lo="0"),
            proof("核准及差异处置依据|Decision and discrepancy handling", "basis"),
        ]
        if finish
        else [
            qty("received", "到场数量|Received", lo="0"),
            qty("accepted", "实际接受|Accepted", lo="0"),
            text("difference", "短溢拒收依据|Shortage, excess or refusal", 300, False),
        ]
    )
    return lines(
        "items",
        "逐行核对|Goods",
        [choice("line", "货项|Goods item", choices), *cols],
        lo=len(choices),
        hi=len(choices),
        default=[dict(line=k) for k in choices],
    )


def ledger(r):
    result = []
    for event in r.events.filter(kind="receive").order_by("pk"):
        for x in event.data["items"]:
            result.append(
                [
                    stamp(event.at),
                    event.reference,
                    x["receiver"],
                    x["position"],
                    x["remaining"],
                    x["received"],
                    x["accepted"],
                    x["difference"],
                ]
            )
    return (
        table(
            "收货与短溢|Receipt details",
            [
                "时间|Time",
                "凭据|Reference",
                "收货人|Receiver",
                "行|Line",
                "预期|Expected",
                "到场|Received",
                "接受|Accepted",
                "说明|Variance",
            ],
            result,
        )
        if result
        else None
    )


@register
class ExciseMoves(CustomsBoard):
    model = ExciseMove
    slug = SLUG
    title = "消费税运输|Excise movements"
    noun = "监管运输|Movement"
    subtitle = "追踪监管引用、变更目的地、实际收货、差异和主管机关核销。|Track references, diversions, physical receipt, discrepancies and discharge."
    read = (*PEOPLE, Role.WAREHOUSE, Role.DISPATCH)
    states = STATES
    select = ("shipment", "notice", "author__user", "reviewer__user")
    columns = [
        "编号|Movement",
        "单票|Shipment",
        "法域|Market",
        "程序|Procedure",
        "监管编号|ARC",
        "收货人|Receiver",
        "报告期限|Due",
        "状态|State",
    ]
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "jurisdiction": "jurisdiction",
        "notice": "notice_id",
        "holder": "holder",
    }
    search = (
        "number",
        "shipment__number",
        "receiver",
        "facility",
        "holder",
        "destination",
        "arc",
        "reference",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            external(r.shipment, "shipments"),
            r.jurisdiction,
            label(KINDS[r.kind]),
            r.arc,
            r.receiver,
            str(r.deadline),
            state(r.state, STATES),
        ]

    def display(self, r):
        goods = list(r.lines.select_related("cargo"))
        allowed = self.req.member.role in PEOPLE
        alerts = []
        if r.state not in service.TERMINAL and r.deadline < timezone.localdate():
            alerts.append(
                note(
                    "已超过登记期限，请核实收货及报告回执。|Past recorded deadline. Reconcile receipt and report.",
                    "warning",
                )
            )
        return page(
            group(
                "监管依据|Controls",
                [
                    ("单票|Job", external(r.shipment, "shipments")),
                    ("适用环节|Gate", label(GATES[r.gate])),
                    ("程序|Procedure", label(KINDS[r.kind])),
                    ("法域|Jurisdiction", r.jurisdiction),
                    ("登记主体|Trader", r.holder),
                    ("场所|Facility", r.facility),
                    ("资质|License", r.license),
                    ("有效期|Validity", f"{r.valid_from} → {r.valid_until}"),
                    ("担保或豁免|Guarantee or waiver", r.guarantee),
                    ("收货人|Consignee", r.receiver),
                    ("目的地|Destination", r.destination),
                    ("计划发运|Planned", stamp(r.planned)),
                    ("报告期限|Due", str(r.deadline)),
                    ("提交号|Submitted", r.reference),
                    ("监管编号|ARC", r.arc),
                    (
                        "税单|Duty notice",
                        link(r.notice, NOTICES) if r.notice_id and allowed else "",
                    ),
                    ("完税依据|Proof paid", r.facts["credit"] if allowed else ""),
                    ("计税日期|Duty date", str(r.duty_date or "")),
                    ("核销|Discharge", stamp(r.discharged_at)),
                    ("委托依据|Evidence", r.evidence),
                    ("复核|Review", r.decision),
                ],
            ),
            table(
                "监管货物|Goods",
                [
                    "行|Line",
                    "SKU",
                    "名称|Name",
                    "监管品目|Product",
                    "单位|Unit",
                    "申报量|Declared",
                    "实收|Accepted",
                    "差异|Difference",
                ],
                [
                    [
                        x.position,
                        x.cargo.sku,
                        x.cargo.goods,
                        x.product,
                        x.unit,
                        amount_text(x.quantity),
                        amount_text(x.accepted),
                        amount_text(x.accepted - x.quantity),
                    ]
                    for x in goods
                ],
            ),
            ledger(r),
            table(
                "税款依据|Duty record",
                [
                    "行|Line",
                    "计税数量|Taxable",
                    "币种|Currency",
                    "核定税额|Assessed",
                    "已缴抵扣|Credit",
                    "凭据|Evidence",
                ],
                [
                    [
                        x.position,
                        amount_text(x.taxable),
                        r.currency,
                        formatted(x.levy, r.currency),
                        formatted(x.credit, r.currency),
                        x.basis,
                    ]
                    for x in goods
                ],
            )
            if allowed
            else None,
            table(
                "业务轨迹|Trail",
                [
                    "操作|Action",
                    "实际时间|At",
                    "收件或监管编号|Reference",
                    "状态|State",
                    "变化|Change",
                    "经办|Operator",
                    "依据|Evidence",
                ],
                [
                    [
                        label(ACTIONS[x.kind]),
                        stamp(x.at),
                        x.reference,
                        state(x.state, STATES),
                        x.data.get("destination", ""),
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.events.select_related("actor__user")
                ],
            ),
            notes=alerts,
            extra=dict(
                state=r.state,
                arc=r.arc,
                lines=[dict(id=x.pk, accepted=amount_text(x.accepted)) for x in goods],
            ),
        )

    @command(
        "new",
        "登记监管运输|Register movement",
        [
            ref("shipment", "运输单票|Shipment", JOBS),
            country("jurisdiction", "适用法域|Jurisdiction"),
            choice("kind", "监管程序|Procedure", KINDS),
            choice("gate", "适用环节|Gate", GATES),
            code("holder", "登记主体|Trader registration", 80),
            text("facility", "登记场所|Registered facility", 100),
            *DEST,
            text("license", "资质或核准凭据|Authorization", 180),
            day("valid_from", "有效自|From"),
            day("valid_until", "有效至|Until"),
            text("guarantee", "担保或豁免依据|Guarantee or relief", 220),
            instant("planned", "计划发运|Planned dispatch"),
            day("deadline", "报告期限|Reporting due"),
            currency(),
            ref("notice", "完税税单|Settled duty notice", NOTICE, False),
            text("paid_proof", "其他已缴凭据|Other payment evidence", 300, False),
            lines(
                "items",
                "监管货项|Regulated goods",
                [
                    ref("cargo", "货项|Cargo", LINE),
                    code("product", "监管品目|Product code", 40),
                    code("unit", "计量单位|Unit", 12),
                    qty(),
                    money("credit", "已缴抵扣|Credit claimed", lo="0", default="0"),
                ],
                hi=300,
            ),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return service.create(self, d)

    @command(
        "review",
        "复核运输|Review movement",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok:
            service.verify(r)
        service.history(
            self,
            r,
            "review",
            "ready" if ok else "rejected",
            d,
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "submit",
        "登记实际提交|Record filing",
        RECEIPT,
        when=lambda r: r.state == "ready",
        style="primary",
    )
    def submit(self, r, d):
        service.verify(r)
        service.history(self, r, "submit", "submitted", d, reference=d["reference"])

    @command(
        "validate",
        "登记监管答复|Record validation",
        [
            choice("decision", "外部结果|Decision", REVIEW),
            code("arc", "监管编号 ARC|Administrative reference", 80, False),
            *RECEIPT,
        ],
        when=lambda r: r.state == "submitted",
        style="primary",
    )
    def validate(self, r, d):
        ok = d["decision"] == "accept"
        ensure(bool(d["arc"]) == ok, "通过验证须有监管编号，退回时留空。")
        if ok:
            service.verify(r)
        service.history(self, r, "validate", "validated" if ok else "rejected", d, arc=d["arc"])

    @command(
        "dispatch",
        "登记监管发运|Dispatch",
        RECEIPT,
        roles=(*CustomsBoard.write, Role.DISPATCH),
        when=lambda r: r.state == "validated",
        style="primary",
    )
    def dispatch(self, r, d):
        service.send(self, r, d)

    @command(
        "redirect",
        "登记批准改送|Record authorized redirect",
        [*DEST, day("deadline", "新报告期限|New reporting deadline"), *RECEIPT],
        when=lambda r: r.state in ("validated", "moving", "reported"),
    )
    def reroute(self, r, d):
        service.redirect(self, r, d)

    def receipt_fields(self, r):
        return [row_fields(r, False), *RECEIPT]

    @command(
        "receive",
        "核对实际收货|Report goods received",
        "receipt_fields",
        roles=(*CustomsBoard.write, Role.WAREHOUSE),
        when=lambda r: r.state == "moving",
        style="primary",
    )
    def receive(self, r, d):
        service.receive(self, r, d)

    @command(
        "report",
        "登记收货报告|Record report submission",
        RECEIPT,
        when=lambda r: r.state == "arrived",
        style="primary",
    )
    def report(self, r, d):
        service.history(self, r, "report", "reported", d)

    @command(
        "return", "登记报告退补|Record report return", RECEIPT, when=lambda r: r.state == "reported"
    )
    def returned(self, r, d):
        service.history(self, r, "return", "arrived", d)

    def decision_fields(self, r):
        return [day("duty_date", "计税归属日|Duty date"), row_fields(r, True), *RECEIPT]

    @command(
        "finish",
        "核实监管核销|Verify discharge",
        "decision_fields",
        roles=LEADS,
        when=lambda r: r.state == "reported",
        style="primary",
    )
    def finish(self, r, d):
        service.finish(self, r, d)

    @command(
        "void",
        "撤销运输|Cancel movement",
        RECEIPT,
        roles=LEADS,
        when=lambda r: r.state in ("draft", "ready", "submitted", "validated"),
        style="danger",
    )
    def void(self, r, d):
        service.history(self, r, "void", "void", d, reason=d["evidence"])
