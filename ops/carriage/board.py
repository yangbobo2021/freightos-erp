# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import F
from django.utils import timezone

from ..access import OPERATIONS
from ..boards.base import cell, command, external, label, page, register, stamp, state
from ..boards.forms import area, choice, count, instant, proof, ref, text
from ..boards.freight import JOBS, MODES
from ..models import Role
from . import outturn, plans, service
from .models import FINAL, CarrierOrder
from .panels import display
from .prices import Prices

J = [ref("shipment", "单票|Shipment", JOBS)]
ADDRESS = [
    *J,
    text("plan", "委托版本|Plan", 64, readonly=True),
    choice("mode", "运输方式|Mode", plans.MODAL),
    text("carrier", "承运人|Carrier", 100),
    text("service", "约定服务|Service", 120),
    text("collect", "取货地址|Collect from", 240),
    text("deliver", "交货地址|Deliver to", 240),
    text("contact", "指定联络方式|Handover contact", 200),
    instant("ready_at", "最早取货|Collection from"),
    instant("collect_by", "最晚取货|Collect by"),
    instant("due_at", "最晚交付|Due by"),
    area("instructions", "交接要求|Handover instructions", 900),
]
WHEN = instant("at", "实际时间|Actual time")
DIRECTION = [
    text("person", "接收方及渠道|Recipient and channel", 200),
    WHEN,
    proof("交单凭据|Dispatch evidence"),
]
HISTORY = [WHEN, proof()]
DESK = (*OPERATIONS, Role.DISPATCH)


@register
class Carriage(Prices):
    slug = service.SLUG
    module = "land"
    model = CarrierOrder
    title = "承运委托|Carrier orders"
    subtitle = "组织外包取货、干线运输、中转及派送，核对分批签收。|Coordinate collections, external haulage, transfers and proof of delivery."
    noun = "承运委托|Carrier order"
    write = DESK
    select = ("shipment", "leg")
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
        "mode": "mode",
        "purpose": "purpose",
        "carrier": "carrier",
    }
    search = (
        "number",
        "carrier",
        "tracking",
        "service",
        "collect",
        "deliver",
        "shipment__number",
        "shipment__hbl",
        "shipment__reference",
    )
    states = service.STATES
    columns = (
        "委托 · 运单|Order · Tracking",
        "单票|Job",
        "阶段|Service",
        "方式|Mode",
        "承运人|Carrier",
        "取货截止|Collect by",
        "预计交付|Expected",
        "进度|Status",
    )

    def row(self, r):
        return [
            cell(r.number, hint=r.tracking),
            external(r.shipment, "shipments"),
            label(plans.PURPOSE[r.purpose]),
            label(MODES[r.mode]),
            r.carrier,
            stamp(r.collect_by),
            stamp(r.forecast),
            state(r.state, self.states),
        ]

    def overview(self, q):
        now = timezone.now()
        live = q.exclude(state__in=FINAL)
        return page(
            metrics=[
                ("待回执|Awaiting reply", q.filter(state="sent").count()),
                (
                    "已过取货时间|Missed pickup",
                    live.filter(collected_at=None, collect_by__lt=now).count(),
                ),
                ("异常待处理|On hold", q.filter(state="hold").count()),
                ("超出约定交期|Past original due", live.filter(due_at__lt=now).count()),
                ("准时交接|On time", q.filter(state="done", received_at__lte=F("due_at")).count()),
            ]
        )

    def display(self, r):
        return display(self, r)

    @command("prepare", "安排承运|Arrange carriage", J, create=True, preview=True)
    def prepare(self, r, d):
        return plans.prepare(d["shipment"])

    @command(
        "new",
        "确认委托|Prepare order",
        ADDRESS,
        create=True,
        help="请按交接要求核对实际地址。此操作只在公司内建立委托。|Confirm the street addresses. Creates an internal order only.",
    )
    def new(self, r, d):
        return plans.create(self, d)

    def amendment(self, r):
        return [
            text(
                "person",
                "承运人回执及确认人|Carrier acknowledgement and contact",
                200,
                r.state != "ready",
            ),
            area("instructions", "更正后交接要求|Revised instructions", 900, required=True),
            WHEN,
            proof("更正依据及承运费用核实凭据|Amendment and cost review evidence"),
        ]

    @command(
        "resize",
        "更正交付范围|Update delivery scope",
        "amendment",
        when=service.can_resize,
        style="primary",
        help="按已核准件重替换交付范围。保留原账单，费用有变化时需单独更正。请先核对承运人确认的更正要求。若已签收全部核准件数，此操作将确认完成交付。|Verify the amended instructions with the carrier. Record cost changes separately. If signed receipts cover the approved quantity, this confirms delivery.",
    )
    def resize(self, r, d):
        service.resize(self, r, d)

    @command(
        "send",
        "登记交单|Record dispatch",
        DIRECTION,
        when=lambda r: r.state == "ready" and not outturn.held(r),
        help="请先自行交付核准的委托书，再登记接收方和交付依据。|Record a handover only after delivering the instructions.",
    )
    def send(self, r, d):
        service.event(self, r, d, "send", "sent", sent_to=d["person"])

    @command(
        "accept",
        "承运确认|Record acceptance",
        [text("tracking", "跟踪号或承运确认号|Tracking or acceptance no.", 120), *HISTORY],
        when=lambda r: r.state == "sent" and not outturn.held(r),
    )
    def accept(self, r, d):
        service.event(self, r, d, "accept", "accepted", tracking=d["tracking"])

    @command("decline", "承运人拒单|Record rejection", HISTORY, when=lambda r: r.state == "sent")
    def decline(self, r, d):
        service.event(self, r, d, "decline", "declined")

    def master(self, r):
        return [
            text(
                "waybill",
                "承运运单号|Waybill",
                48,
                default=r.tracking if len(r.tracking) <= 48 else "",
            ),
            text(
                "reference",
                "委托确认号|Booking reference",
                80,
                default=r.tracking if len(r.tracking) <= 80 else "",
            ),
            text(
                "service",
                "承运服务|Carrier service",
                100,
                default=r.service if len(r.service) <= 100 else "",
            ),
            text("run", "班次或运输识别号|Service or movement ID", 40),
            text(
                "hbl",
                "分单号（直单留空）|House bill (blank for direct)",
                48,
                False,
                default=r.shipment.hbl,
            ),
            *HISTORY,
        ]

    @command(
        "book",
        "登记运输单据|Book with waybill",
        "master",
        when=service.unbooked,
        roles=OPERATIONS,
        help="核对实际承运单据后建立主单并登记订舱。直单不再关联其他票。|Confirm the actual transport document. Direct jobs have an exclusive master.",
    )
    def book(self, r, d):
        service.book(self, r, d)

    @command(
        "collect",
        "登记提货|Record pickup",
        [text("person", "交货人|Released by", 200), *HISTORY],
        when=lambda r: r.state == "accepted" and not service.unbooked(r) and not outturn.held(r),
        help="首段或干线取货将同步登记单票启运。|Collection on the first or main leg also records job departure.",
    )
    def collect(self, r, d):
        service.collect(self, r, d)

    def receipt(self, r):
        return [
            text("person", "签收人|Signed by", 200),
            text("receipt", "签收凭单号|Receipt no.", 120),
            count(
                "pieces", "本次实收件数|Pieces received now", hi=r.basis["packages"] - r.received
            ),
            *HISTORY,
        ]

    @command(
        "receive",
        "登记签收|Record receipt",
        "receipt",
        when=lambda r: r.state == "moving" and not outturn.held(r),
        help="按凭单分别登记。收齐后将完成相应交接，末段到达或派送签收将同步单票。|Record each signed receipt separately. The last receipt completes the handover and any related arrival or delivery.",
    )
    def receive(self, r, d):
        service.receive(self, r, d)

    @command(
        "issue",
        "异常暂停|Report issue",
        [choice("incident", "异常类型|Issue type", service.ISSUES), *HISTORY],
        when=lambda r: r.state in ("accepted", "moving"),
        style="danger",
    )
    def issue(self, r, d):
        service.event(self, r, d, "issue", "hold", incident=d["incident"], issues=r.issues + 1)

    @command(
        "recover",
        "确认处理结果|Resolve issue",
        [
            instant("forecast", "更新预计交付|Revised ETA"),
            WHEN,
            proof("处理与恢复凭据|Resolution evidence"),
        ],
        when=lambda r: r.state == "hold",
        roles=OPERATIONS,
    )
    def recover(self, r, d):
        service.reopen(self, r, d)

    @command(
        "void",
        "撤销委托|Cancel order",
        [WHEN, proof("撤销原因或承运人撤销回执|Reason or carrier confirmation")],
        when=lambda r: r.state not in FINAL and not r.collected_at,
        style="danger",
    )
    def void(self, r, d):
        service.change(self, r, d)
