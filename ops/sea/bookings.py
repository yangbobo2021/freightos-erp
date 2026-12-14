# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ..access import LEADS, OPERATIONS, record_event, revise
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
from ..boards.forms import (
    Lookup,
    area,
    choice,
    count,
    instant,
    lines,
    pair,
    proof,
    ref,
    text,
)
from ..boards.freight import (
    CATEGORIES,
    DIRECTIONS,
    MODES,
    PARTIES,
    ensure,
    lane,
)
from ..boards.freight import amount_text as fmt
from ..commitments import due
from ..models import Consol, Role, Stage
from ..movement import CONTAINERS, WATER
from ..planning import SNAPSHOT
from . import (
    advice,
    assembly,
    bills,  # noqa: F401
    origin,
    progress,
)
from .assembly import SPACE, WATER_MODES
from .instructions import ShippingPapers, paper_table
from .loads import HANDLERS as WAREHOUSE
from .loads import open_unit
from .models import RELEASED, Booking
from .planning import CHOICES, attach, current, suggest, summary, total
from .service import (
    BOOKING,
    CHANNELS,
    RELATION,
    REPLY,
    REQUEST,
    SERVICE,
    changed,
    detach,
    open_request,
    reconcile,
    response,
)
from .units import unit_fields, unit_table

HANDLERS = (*OPERATIONS, Role.SERVICE, Role.DISPATCH)
RESPONSE = [
    instant("at", "实际回执时间|Response time"),
    text("reference", "承运确认号|Carrier reference", 80, False),
    choice("via", "回复方式|Reply channel", CHANNELS, default="unknown"),
    proof("回执依据|Response evidence"),
]
REQUEST_INPUT = [
    instant("at", "实际申请时间|Requested at"),
    choice("via", "提交方式|Submission channel", CHANNELS, default="unknown"),
    proof("申请凭证|Request evidence"),
]
REPORT_CHANNELS = {**CHANNELS, "verified": "书面补认|Reconciled"}


def available_masters(q, req, r):
    return (
        q.filter(mode__in=WATER_MODES)
        .exclude(sea_bookings__state__in=[k for k in BOOKING if k not in RELEASED])
        .exclude(shipments__stage__in=[s for s in Stage if s not in (Stage.DRAFT, Stage.CANCELLED)])
    )


MASTERS = Lookup(
    Consol,
    ("number", "carrier", "vessel", "voyage", "origin", "destination", "mbl"),
    lambda c: f"{c.number} · {lane(c)} · {c.carrier} · {c.voyage} · {c.etd}",
    available_masters,
)


def planning(r):
    return r.state in ("draft", "change") and not r.carrier_ref


def party(p):
    return external(p, "customers", "name") if p else ""


def requests(r):
    return list(r.requests.select_related("actor__user", "replied_by__user"))


def response_sheet(events):
    return table(
        "订舱申请与回执|Request history",
        [
            "版本|Rev",
            "类型|Request",
            "发起|At",
            "经办|Filed by",
            "提交方式|Submission channel",
            "申请依据|Evidence",
            "计划出发|ETD",
            "件数|Pieces",
            "毛重 kg|Gross kg",
            "答复|Reply",
            "回执|At",
            "承运编号|Reference",
            "回复方式|Reply channel",
            "凭证|Receipt",
        ],
        [
            [
                v.seq,
                label(REQUEST[v.kind]),
                stamp(v.at),
                v.actor.user.username,
                label(REPORT_CHANNELS[v.submitted_via]),
                v.evidence,
                v.snapshot["etd"],
                v.snapshot["total"]["packages"],
                v.snapshot["total"]["weight"],
                state(v.reply, REPLY),
                stamp(v.reply_time),
                v.reference,
                label(REPORT_CHANNELS[v.replied_via]) if v.reply_time else "",
                v.response,
            ]
            for v in events
        ],
    )


def terms(r):
    c = r.consol
    return group(
        "订舱资料|Booking details",
        [
            ("参考号|Reference", r.service_ref),
            ("集运|Consol", external(c, "consols")),
            ("承运人|Carrier", c.carrier),
            ("船舶 / 航次|Vessel / voyage", c.vessel + " · " + c.voyage),
            ("方向|Direction", label(DIRECTIONS[c.direction])),
            ("起讫地|Lane", lane(c)),
            ("运输方式|Mode", label(MODES[c.mode])),
            ("受理方式|Relationship", label(RELATION[r.relation])),
            ("指定客户|Account", party(r.customer)),
            ("同行或代理|Partner", party(r.partner)),
            ("装载方式|Service", label(SERVICE[r.service])),
            ("箱型与数量|Equipment", f"{r.slots} × {r.equipment}"),
            (
                "舱位上限|Load limits",
                label("代理订妥 · 仅跟踪|Partner booking · tracking only")
                if r.partner_space
                else f"{fmt(r.max_weight * r.slots)} kg · {fmt(r.max_volume * r.slots)} m³",
            ),
            ("货类|Class", label(CATEGORIES.get(r.category, "按单票|By shipment"))),
            ("主单发货人|Master shipper", r.shipper),
            ("主单收货人|Master consignee", r.consignee),
            ("截点|Cutoff", c.cutoff),
            ("计划出发|ETD", c.etd),
            ("预计到达|ETA", c.eta),
            ("承运确认号|Carrier reference", r.carrier_ref),
            ("委托凭证|Authority", r.terms),
            ("作业说明|Instructions", r.notes),
        ],
    )


@register
class SeaBookings(ShippingPapers):
    slug = "ocean-bookings"
    module = "ocean"
    title = "海运订舱|Sea bookings"
    noun = "海运订舱|Sea booking"
    subtitle = "整箱、拼箱、非箱货与同行协作|FCL, LCL, breakbulk and co-loading"
    model = Booking
    select = ("consol", "partner", "customer")
    states = BOOKING
    write = HANDLERS
    columns = (
        "订舱|Booking",
        "承运人|Carrier",
        "线路|Lane",
        "航次|Voyage",
        "装载|Equipment",
        "截点|Cutoff",
        "预计开航|ETD",
        "状态|State",
    )
    filters = {
        "customer": ("customer_id", "partner_id", "parts__shipment__customer_id"),
        "consol": "consol_id",
        "shipment": "parts__shipment_id",
        "service": "service",
        "relation": "relation",
        "direction": "consol__direction",
    }
    search = (
        "number",
        "consol__number",
        "consol__vessel",
        "consol__voyage",
        "consol__carrier",
        "service_ref",
        "carrier_ref",
        "customer__name",
        "partner__name",
        "parts__shipment__number",
        "parts__shipment__hbl",
    )
    order = ("-consol__etd", "-pk")

    def row(self, r):
        c = r.consol
        return [
            link(r, self.slug, hint=r.service_ref),
            c.carrier,
            lane(c),
            c.voyage,
            f"{r.slots} × {r.equipment}",
            c.cutoff,
            c.etd,
            state(r.state, BOOKING),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待回执|Awaiting", q.filter(state__in=["requested", "cancelling"]).count()),
                ("待补正|Changes", q.filter(state="change").count()),
                ("待开航|Confirmed", q.filter(state="confirmed").count()),
                (
                    "未来七天截点|Cutoff in 7 days",
                    q.filter(
                        state__in=["draft", "requested", "change", "confirmed"],
                        consol__cutoff__range=(
                            timezone.localdate(),
                            timezone.localdate() + timedelta(days=7),
                        ),
                    ).count(),
                ),
            ]
        )

    def display(self, r):
        parts = current(r)
        jobs = [e.shipment for e in parts]
        used = total(jobs)
        w, v = (None, None) if r.partner_space else used.ratio(r)
        warnings = []
        if r.state == "confirmed" and changed(r):
            warnings.append(
                note(
                    "当前货量或船期与最后一份确认不符。请先取得更新回执。|Cargo or schedule changed. Reconcile the current carrier confirmation.",
                    "warning",
                )
            )
        if r.partner_space and r.units.filter(state="advised").exists():
            warnings.append(
                note(
                    "当前为代理预报，按上游实际凭证办理交接。|Manifest recorded. Verify handover using origin evidence."
                )
            )
        if not r.partner_space and not used.fits(r):
            warnings.append(
                note(
                    "实际总量超过现有预留。请先改订。|Actual load exceeds the reservation. Rebook first.",
                    "warning",
                )
            )
        if not jobs and planning(r):
            warnings.append(
                note(
                    "使用预配查找待发单票，也可逐票指定。|Plan against eligible shipments or assign directly."
                )
            )
        if any(due(j) and due(j) < r.consol.eta for j in jobs):
            warnings.append(
                note("预计抵达晚于订单交期，请复核。|ETA follows an order deadline.", "warning")
            )
        history = requests(r)
        items = summary(jobs, attached=True)
        main = terms(r)
        detail = page(
            main,
            advice.panel(r),
            progress.history(r),
            unit_table(r),
            paper_table(r),
            items,
            table(
                "关联与交接|Shipment references",
                [
                    "单票|Shipment",
                    "分单号|House bill",
                    "委托参考|Reference",
                    "关联依据|Evidence",
                    "状态|Attached",
                    "下一步|Next step",
                ],
                [
                    [
                        external(e.shipment, "shipments"),
                        e.shipment.hbl,
                        e.party_ref,
                        e.notes,
                        label("已关联|Active" if e.active else "已解除|Released"),
                        progress.next_action(e.shipment) if e.active else "",
                    ]
                    for e in r.parts.select_related("shipment").order_by("pk")
                ],
            ),
            response_sheet(history),
            notes=warnings,
            metrics=[
                ("票数 / 件数|Jobs / pcs", f"{len(jobs)} / {used.pieces}"),
                (
                    "毛重 kg|Weight kg",
                    fmt(used.weight) if w is None else f"{fmt(used.weight)} · {w:.1%}",
                ),
                (
                    "体积 m³|Volume m³",
                    fmt(used.volume) if v is None else f"{fmt(used.volume)} · {v:.1%}",
                ),
                ("密度 kg/m³|Density kg/m³", used.density()),
            ],
            extra={
                "total": used.payload(),
                "references": [e.pk for e in parts],
                "shipments": [e.shipment_id for e in parts],
                "state": r.state,
                "revision": r.revision,
                "partner_space": r.partner_space,
                "changed": changed(r) if r.state == "confirmed" else False,
            },
            prints=[
                dict(
                    code=r.number,
                    title=pair("订舱核对单|Booking record"),
                    sections=[main, items],
                    footer=pair(BOOKING[r.state]),
                )
            ]
            if jobs
            else [],
        )
        return detail

    def downloads(self, r):
        return advice.downloads(self, r) if r else {}

    def download(self, r, key):
        return advice.download(self, r, key)

    @command(
        "match",
        "从委托预配|Plan from jobs",
        assembly.SELECT,
        roles=OPERATIONS,
        create=True,
        preview=True,
        style="ai",
        help="选择同线委托，输入实际船期和每箱或每批可用容量。拼箱请选实际箱型。|Select jobs on one lane. Enter the sailing and real capacity per slot. Specify a container for LCL.",
    )
    def match(self, r, d):
        return assembly.preview(self, d)

    @command(
        "assemble", "保存海运预配|Save sea plan", assembly.CONFIRM, roles=OPERATIONS, create=True
    )
    def assemble(self, r, d):
        return assembly.assemble(self, d)

    @command(
        "read-advice",
        "核对海运预报|Review sea pre-alert",
        advice.READ,
        roles=OPERATIONS,
        create=True,
        preview=True,
        style="ai",
        help="来自起运代理的已确认订舱。按实际每箱每票件重体积核对，不登记本地配额。|For confirmed partner bookings. Check quantities per unit and shipment without allocating local space.",
    )
    def read_advice(self, r, d):
        return advice.preview(self, d)

    @command(
        "import-advice",
        "接收海运预报|Receive sea pre-alert",
        advice.CONFIRM,
        roles=OPERATIONS,
        create=True,
    )
    def accept_advice(self, r, d):
        return advice.ingest(self, d)

    @command(
        "new",
        "新建海运订舱|New booking",
        [
            ref("consol", "水路集运|Master shipment", MASTERS),
            text("service_ref", "委托参考号|Service request"),
            choice("relation", "受理方式|Relationship", RELATION, default="carrier"),
            ref("partner", "同行或代理|Partner", PARTIES, False),
            ref("customer", "限定客户|Dedicated account", PARTIES, False),
            choice("service", "装载方式|Service", SERVICE, default="fcl"),
            choice(
                "equipment",
                "实际装载单元|Actual equipment",
                {k: k for k in WATER if k != "LCL"},
                default="40HQ",
            ),
            choice("category", "货类|Commodity type", CATEGORIES, default="general"),
            *SPACE,
            text("shipper", "主单发货人|Master shipper", 180),
            text("consignee", "主单收货人|Master consignee", 180),
            area("notes", "作业说明|Instructions"),
            proof("委托或授权凭证|Authority", key="terms"),
        ],
        create=True,
        style="primary",
        help="选择已建集运或空航次。拼箱请指定实际使用的箱型。配载上限按实际合同填写。|Select a master file. Use physical equipment for LCL. Enter the actual limits supplied by the carrier.",
    )
    def new(self, r, d):
        ensure(d["relation"] == "carrier" or d["partner"], "同行或代理业务需登记合作方。")
        ensure(
            (d["equipment"] in CONTAINERS) == (d["service"] != "loose"), "装载方式与实际单元不符。"
        )
        return self.add(Booking, "SB", **d)

    @command(
        "plan",
        "智能预配|Plan loads",
        [
            ref("customer", "优先限定客户|Restrict to customer", PARTIES, False),
            count("limit", "最多新增票数|Maximum new shipments", 1, 100, default=30),
        ],
        style="ai",
        preview=True,
        when=planning,
    )
    def plan(self, r, d):
        return suggest(self, r, d)

    @command(
        "attach",
        "关联单票|Attach shipments",
        [
            lines(
                "items",
                "拟装单票|Shipments",
                [
                    ref("shipment", "单票|Shipment", CHOICES),
                    text("party_ref", "同行或代理编号|Partner reference", 120, False),
                ],
            ),
            text(
                "variance", "时限或承运人例外依据|Timing or carrier exception authority", 300, False
            ),
            text("snapshot", "预配版本|Proposal reference", 64, False, readonly=True),
            proof("预配依据|Planning basis"),
        ],
        when=planning,
    )
    def attach(self, r, d):
        attach(self, r, d)

    def assigned(self, r):
        return [
            choice("part", "单票|Shipment", {e.pk: e.shipment.number for e in current(r)}),
            proof("移除依据|Reason"),
        ]

    @command(
        "detach",
        "移出预配|Remove shipment",
        "assigned",
        when=lambda r: planning(r) and r.parts.filter(active=True).exists(),
        style="danger",
    )
    def detach(self, r, d):
        detach(self.req, r.parts.get(pk=d["part"], active=True), d["evidence"])

    @command(
        "resize",
        "修订申请量|Revise capacity",
        [*SPACE, proof("修订凭证|Change evidence")],
        when=planning,
    )
    def resize(self, r, d):
        prior = [r.slots, r.max_weight, r.max_volume]
        revise(r, **{f.key: d[f.key] for f in SPACE})
        ensure(total([p.shipment for p in current(r)]).fits(r), "现有单票已超过调整后容量。")
        record_event(
            self.req, r, "resize", before=prior, after=[r.slots, r.max_weight, r.max_volume]
        )

    @command(
        "request",
        "登记订舱申请|Record booking request",
        [*REQUEST_INPUT, text("variance", "例外授权|Exception authority", 300, False)],
        when=lambda r: r.state in ("draft", "change"),
        style="primary",
        help="登记实际申请及送达凭证，留待对方确认。|Log the actual request and evidence. A separate carrier response is required.",
    )
    def submit(self, r, d):
        open_request(self, r, d)

    @command(
        "reply",
        "登记订舱回执|Record carrier reply",
        [
            choice(
                "reply",
                "对方应答|Carrier decision",
                {k: v for k, v in REPLY.items() if k != "pending"},
            ),
            *RESPONSE,
        ],
        when=lambda r: r.state in ("requested", "cancelling"),
        style="primary",
    )
    def reply(self, r, d):
        response(self, r, d)

    @command(
        "reconcile",
        "确认变更回执|Reconcile carrier update",
        [proof("承运人对变更后资料的书面确认|Revised confirmation")],
        roles=LEADS,
        when=lambda r: r.state == "confirmed" and changed(r),
    )
    def reconcile(self, r, d):
        reconcile(self.req, r, d["evidence"])

    @command(
        "cancel",
        "登记撤销申请|Request cancellation",
        REQUEST_INPUT,
        when=lambda r: r.state == "confirmed" and not r.partner_space,
        style="danger",
    )
    def cancel(self, r, d):
        open_request(self, r, d, cancel=True)

    @command(
        "withdraw",
        "撤回预配|Discard plan",
        [proof("撤回原因|Reason")],
        when=planning,
        style="danger",
    )
    def withdraw(self, r, d):
        for p in current(r):
            detach(self.req, p, d["evidence"])
        from ..boards.duties import resolve_action
        from .service import DEVIATION, path

        resolve_action(self.req, path(r), DEVIATION, d["evidence"])
        revise(r, state="cancelled", response=d["evidence"])

    def upstream_fields(self, r):
        return origin.actual_fields(r)

    @command(
        "origin",
        "核实上游装船|Verify origin loading",
        "upstream_fields",
        roles=OPERATIONS,
        when=origin.awaiting,
        style="primary",
        help="请先核对单票订舱。用实际装船证明核对船名、航次、箱封和货量。第三国及过境还需原始交接依据。|Confirm the bookings first. Check vessel, voyage, seals and load against actual evidence. Transit and cross-trade also need the earlier handover.",
    )
    def upstream(self, r, d):
        origin.onboard(self, r, d)

    @command(
        "withdraw-advice",
        "撤销未作业预报|Withdraw unworked manifest",
        [proof("上游更正及撤销依据|Correction or withdrawal authority")],
        roles=LEADS,
        when=origin.unstarted,
        style="danger",
        help="保留原始清单及单票。尚未装船时可解除关联，重新核对最新预报。|Keep the source and jobs. Detach the manifest before loading so a corrected one can be checked.",
    )
    def withdraw_manifest(self, r, d):
        origin.withdraw(self, r, d["evidence"])

    def progress_fields(self, r):
        return progress.choices(self, r)

    @command(
        "progress",
        "核对整票进度|Review shipment milestones",
        "progress_fields",
        roles=WAREHOUSE,
        when=progress.eligible,
        preview=True,
        style="ai",
    )
    def check_progress(self, r, d):
        return progress.preview(self, r, d)

    def departure_fields(self, r):
        return progress.movement_fields(r, Stage.DEPARTED)

    def arrival_fields(self, r):
        return progress.movement_fields(r, Stage.ARRIVED)

    @command(
        "sailed",
        "核对实际开航|Check departure",
        "departure_fields",
        roles=(*OPERATIONS, Role.DISPATCH),
        when=lambda r: progress.allows(r, Stage.DEPARTED),
        preview=True,
        style="ai",
    )
    def sailing(self, r, d):
        return progress.preview(self, r, d, Stage.DEPARTED)

    @command(
        "arrived",
        "核对实际到港|Check arrival",
        "arrival_fields",
        roles=(*OPERATIONS, Role.DISPATCH),
        when=lambda r: progress.allows(r, Stage.ARRIVED),
        preview=True,
        style="ai",
    )
    def arrival(self, r, d):
        return progress.preview(self, r, d, Stage.ARRIVED)

    @command(
        "post-progress",
        "登记整票节点|Post shipment milestones",
        [SNAPSHOT, proof("核对依据|Review reference")],
        roles=WAREHOUSE,
        when=lambda r: r.state in ("confirmed", "moving"),
    )
    def post_progress(self, r, d):
        progress.apply(self, r, d)

    def unit_fields(self, r):
        return unit_fields(r)

    @command(
        "unit",
        "接收箱或批次|Receive container or lot",
        "unit_fields",
        roles=WAREHOUSE,
        when=lambda r: r.state == "confirmed" and not r.partner_space,
        style="primary",
        help="集装箱按实际编号及铭牌资料登记。整箱如已分配到单票，请输入同一箱号。|Use actual equipment details. For FCL, enter the container ID already assigned to the shipment if present.",
    )
    def unit(self, r, d):
        return open_unit(self, r, d)
