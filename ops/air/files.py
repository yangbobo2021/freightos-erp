# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime

from django.db.models import Sum
from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..airports import airports
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, area, choice, instant, proof, ref, text
from ..carriage import outturn
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Stage
from ..movement import Direction, reached
from ..planning import SNAPSHOT
from ..product import tracked
from . import advice, assembly, disclosure, evidence, progress
from .common import (
    ACTIVE,
    BOOKING,
    CONTROL,
    DIRECTIONS,
    FIELDS,
    GROUND,
    PLANNING,
    Amount,
    demand,
    lane,
)
from .guards import canonical
from .models import AirCredential, AirDisclosure, AirFile, House, Waybill
from .papers import papers
from .planner import ROUTE, SCHEDULE, SEARCH, allocation_form, build, plan, remaining
from .stock import MASTERS


def verify_party(h, date):
    c = h.credential
    if c:
        demand(
            c.state == "verified" and c.valid_from <= date <= c.valid_until,
            "资质已失效或被撤销，请重新复核分单。",
        )
        j = h.shipment
        demand(
            c.customer_id == j.customer_id
            and c.shipper.casefold() == j.shipper.casefold()
            and (not c.origin or c.origin == j.origin),
            "托运人、客户或机场与资质不一致。",
        )


def file_status(file):
    return file.state == "open"


def house_choices(file, only_ready=False):
    rows = file.houses.filter(released_at=None).exclude(shipment__stage=Stage.UNDELIVERED)
    if only_ready:
        rows = rows.filter(reviewed_at__isnull=False)
    return choice("house", "运单|Waybill", {r.pk: r.label for r in rows})


@register
class AirFiles(Board):
    slug = "air-files"
    module = "air"
    title = "航空档案|Air files"
    noun = "航空档案|Air file"
    subtitle = "拼单、航班选路、进口预报、分单放货|Consolidation, routing, pre-alert and release"
    model = AirFile
    select = ("consol", "waybill")
    states = {
        "open": "作业中|In progress",
        "reconciled": "已拆单|Broken down",
        "released": "已放货|Released",
        "completed": "已办结（含未交付）|Complete with undelivered freight",
        "cancelled": "已撤销|Cancelled",
    }
    columns = (
        "航空档案|File",
        "主运单|MAWB",
        "方向|Direction",
        "机场|Route",
        "件重体积|Freight",
        "预报|Pre-alert",
        "状态|State",
    )
    search = (
        "number",
        "waybill__code",
        "consol__number",
        "prealert",
        "houses__label",
        "houses__shipment__number",
        "consol__origin",
        "consol__destination",
    )
    filters = {
        "consol": "consol_id",
        "shipment": "houses__shipment_id",
        "direction": "consol__direction",
    }

    def row(self, r):
        c = r.consol
        return [
            link(r, self.slug),
            r.waybill.code,
            label(DIRECTIONS[c.direction]),
            lane(c.origin, c.destination),
            Amount.of(r).show(),
            r.prealert,
            state(r.state, self.states),
        ]

    def visible(self, obj):
        actions = super().visible(obj)
        if obj is None or obj.state != "open":
            return actions
        occupied = obj.bookings.filter(state__in=ACTIVE)
        assigned = occupied.aggregate(n=Sum("pieces"))["n"] or 0
        hide = set()
        if assigned:
            hide.add("cancel")
        if assigned == obj.pieces:
            hide.update(("request", "plan"))
        if assigned < obj.pieces or occupied.exclude(state="arrived").exists():
            hide.add("reconcile")
        return [a for a in actions if a["code"] not in hide]

    def display(self, r):
        c = r.consol
        houses = list(
            r.houses.select_related("shipment", "shipment__delivery_variance", "credential")
            .prefetch_related("loads__booking")
            .order_by("id")
        )
        orders = list(r.bookings.prefetch_related("hops__flight").order_by("id"))
        spare = sum((remaining(h) for h in houses), Amount())
        notices = []
        short = [(h, v) for h in houses if (v := getattr(h.shipment, "delivery_variance", None))]
        if r.state == "open":
            if spare.pieces:
                notices.append(
                    note(
                        f"尚待分配 {spare.show()}，可按货量查询直飞或中转组合。|Unassigned {spare.show()}. Check direct or connecting services."
                    )
                )
            if todo := [h.label for h in houses if not h.reviewed_at]:
                names = ", ".join(todo[:4]) + ("…" if len(todo) > 4 else "")
                notices.append(
                    note(
                        [
                            f"收运前还需复核 {len(todo)} 票 · {names}",
                            f"Check {len(todo)} waybills before acceptance · {names}",
                        ],
                        "warning",
                    )
                )
            if any(o.review for o in orders):
                notices.append(
                    note(
                        "航班变更影响本档案，请进入订舱核对衔接。|Schedule changes require a booking review.",
                        "warning",
                    )
                )
        return page(
            table(
                "分批订舱|Bookings",
                [
                    "订舱|Booking",
                    "有效航班|Active services",
                    "申请凭据|Request",
                    "确认回执|Response",
                    "货量|Freight",
                    "进度|Progress",
                    "变更|Change",
                ],
                [
                    [
                        link(o, "air-bookings"),
                        " → ".join(
                            h.flight.code
                            for h in sorted(o.hops.all(), key=lambda h: h.sequence)
                            if h.active
                        ),
                        o.request_ref,
                        o.confirmation,
                        Amount.of(o).show(),
                        state(o.state, BOOKING),
                        label("需核对|Review", "review") if o.review else "",
                    ]
                    for o in orders
                ],
                "全部或部分货量可组合订舱。|Book all or part of a consignment.",
            ),
            group(
                "主运单|Master",
                [
                    ("主单号|MAWB", link(r.waybill, "waybills", "code")),
                    ("集运|Consol", external(c, "consols")),
                    ("承运人|Carrier", c.carrier),
                    ("方向|Direction", label(DIRECTIONS[c.direction])),
                    ("起运代理|Origin agent", r.origin_agent),
                    ("目的代理|Destination agent", r.destination_agent),
                    ("产品|Service", r.product),
                    ("预报号|Pre-alert", r.prealert),
                    ("备注|Remarks", r.instructions),
                    ("拆单时间|Breakdown", stamp(r.received)),
                    ("凭据|Evidence", r.evidence),
                ],
            ),
            table(
                "分单与直单|Houses and direct shipments",
                [
                    "运单|Waybill",
                    "单票|Shipment",
                    "下一步|Next",
                    "发货人|Shipper",
                    "收货人|Consignee",
                    "货量|Freight",
                    "待分配|Unassigned",
                    "复核|Review",
                    "放货|Release",
                ],
                [
                    [
                        h.label,
                        external(h.shipment, "shipments"),
                        label(progress.first_status(h)) if r.state != "cancelled" else "—",
                        h.shipment.shipper,
                        h.shipment.consignee,
                        Amount.of(h).show(),
                        remaining(h).show() if remaining(h).pieces else "—",
                        stamp(h.reviewed_at),
                        label("未交付结案|Closed without delivery")
                        if h.shipment.stage == Stage.UNDELIVERED
                        else stamp(h.released_at),
                    ]
                    for h in houses
                ],
            ),
            table(
                "少到后的交付核对|Short landing and delivery",
                [
                    "运单|Waybill",
                    "原委托|Booked",
                    "已核准未补回|Confirmed shortfall",
                    "核准交付|Approved",
                    "状态|Status",
                    "核对单|Review",
                ],
                [
                    [
                        h.label,
                        h.pieces,
                        h.pieces - v.basis["maximum"],
                        v.contents.get("packages") if v.state in ("approved", "delivered") else "—",
                        state(v.state, outturn.STATUSES),
                        link(v, outturn.SLUG),
                    ]
                    for h, v in short
                ],
            )
            if short
            else None,
            advice.audit(advice.original(r)),
            disclosure.links(self.req, AirDisclosure.objects.filter(house__file=r)),
            table(
                "分单凭据|House evidence",
                [
                    "运单|Waybill",
                    "资质|Credential",
                    "复核|Review",
                    "传递回执|Acknowledgement",
                    "接收人|Recipient",
                    "放货凭据|Release",
                ],
                [
                    [
                        h.label,
                        link(h.credential, "air-credentials") if h.credential_id else "",
                        h.review,
                        h.shared_receipt if self.req.member.role in disclosure.VIEW else None,
                        h.release_to,
                        h.receipt,
                    ]
                    for h in houses
                    if h.reviewed_at
                ],
            ),
            notes=notices,
            metrics=[
                ("航线|Airports", lane(c.origin, c.destination)),
                ("总件数|Pieces", r.pieces),
                ("毛重 kg|Gross kg", str(r.weight)),
                ("待分配件数|Unassigned", spare.pieces),
            ],
            prints=papers(r, houses, orders) if r.state != "cancelled" else [],
            extra={
                "houses": [
                    {
                        "id": h.pk,
                        "label": h.label,
                        "shipment": h.shipment_id,
                        "remaining": remaining(h).payload(),
                    }
                    for h in houses
                ],
                "mawb": r.waybill.code,
            },
        )

    @command(
        "match",
        "从单票配舱|Plan from shipments",
        assembly.SELECT,
        create=True,
        preview=True,
        style="ai",
        help="直接选用未关联集运的同向单票。默认从现在和最晚备妥日起查 14 天，可调整到 45 天。可用舱位须先在航班与舱位登记。|Select unassigned jobs in one direction. Searches 14 days from now or readiness, up to 45 days. Uses registered capacity.",
    )
    def match(self, obj, d):
        return assembly.propose(self, d)

    @command(
        "assemble",
        "核对主单并申请舱位|Check MAWB and request space",
        assembly.OPEN,
        create=True,
        style="hidden",
        help="按已核对的分单汇总生成主单及舱位申请。请核实原始凭据。承运人确认需单独登记。|Create the master and request space from reviewed house totals. Check originals. Record a carrier response separately.",
    )
    def assemble(self, obj, d):
        return assembly.assemble(self, d)

    @command(
        "new",
        "建立航空档案|Open air file",
        [
            ref("consol", "已关联单票的空运集运|Air consol with shipments", MASTERS),
            text("origin_agent", "起运代理|Origin agent", 160),
            text("destination_agent", "目的代理|Destination agent", 160),
            text("prealert", "预报或委托编号|Pre-alert or instruction", 160),
            text("product", "运输产品|Product", 60, False),
            *FIELDS,
            area("instructions", "操作备注|Remarks"),
        ],
        create=True,
        style="primary",
        help="选择已关联分单或单票直单的空运集运。按原始主单录入件重体积，系统将与单票汇总核对并锁定。|Choose a consol with houses or a direct shipment. Enter the master totals from source documents to reconcile and lock.",
    )
    def open(self, obj, d):
        c = d["consol"]
        for location in (c.origin, c.destination):
            demand(
                location == airports().get(location[-3:], {}).get("code"), "请核实集运的起讫机场。"
            )
        code = canonical(c.mbl)
        valid = c.shipments.exclude(stage=Stage.CANCELLED)
        if tracked(self.ws, "supply"):
            demand(
                not valid.filter(order_batches__state="reserved").exists(), "请先核对订单发运实装。"
            )
        jobs = list(valid.prefetch_related("cargo_lines").order_by("id")[:301])
        demand(1 <= len(jobs) <= 300, "请先关联 1 到 300 票有效单票。")
        total = Amount()
        labels = set()
        for j in jobs:
            demand(j.stage in (Stage.DRAFT, Stage.BOOKED), "请在办理实物交接前建立航空档案。")
            demand(j.goods and j.packages and j.volume and j.weight, "请先补齐单票品名及件重体积。")
            demand(
                (j.direct and len(jobs) == 1)
                or (not j.direct and j.hbl and j.hbl not in labels and j.hbl != code),
                "直单须独占主单，拼单需逐票提供唯一的分单号。",
            )
            labels.add(j.hbl)
            verify_cargo(j)
            total += Amount(j.packages, j.weight, j.volume)
        demand(
            Amount.of(d) == total, localized("主单与单票汇总不一致。单票合计为 {0}。", total.show())
        )
        awb = Waybill.objects.filter(workspace=self.ws, code=code).first()
        if awb:
            demand(awb.state == "issued" and awb.consol_id == c.pk, "请核对主单领用状态。")
        else:
            awb = self.add(
                Waybill,
                code=code,
                state="issued",
                supply=d["prealert"],
                carrier=c.carrier,
                consol=c,
                issued_at=timezone.now(),
                issued_by=self.req.member,
                evidence=d["prealert"],
                external=True,
            )
            record_event(
                self.req, awb, "external_awb", code, consol=c.number, reference=d["prealert"]
            )
        file = self.add(AirFile, "AF", waybill=awb, **d)
        for j in jobs:
            self.add(
                House,
                file=file,
                shipment=j,
                label=code if j.direct else j.hbl,
                pieces=j.packages,
                volume=j.volume,
                weight=j.weight,
            )
            revise(j, booking=j.booking or d["prealert"][:80])
            record_event(self.req, j, "join_airfile", file=file.number, master=code)
        revise(c)
        record_event(self.req, c, "open_airfile", file=file.number, master=code, houses=len(jobs))
        return file

    def downloads(self, r):
        return advice.downloads(self, r)

    def download(self, r, key):
        return advice.download(self, r, key)

    @command(
        "read-advice",
        "核对代理预报|Review pre-alert",
        advice.READ,
        create=True,
        preview=True,
        style="ai",
        help="据代理确认的主单填写总件重及航段，再上传一份分单清单。结果可核对后修正。|Enter master totals and partner-confirmed flights, then upload the house manifest for review.",
    )
    def read_advice(self, obj, d):
        return advice.preview(self, d)

    @command(
        "import-advice",
        "接收代理预报|Accept pre-alert",
        advice.CONFIRM,
        create=True,
        style="hidden",
        help="请按原件逐项核实，特别检查相似单票和时效变化。保存只登记资料与代理订舱确认。|Check the originals, similar jobs and any delivery changes. Saves information and agent space confirmation only.",
    )
    def intake(self, obj, d):
        return advice.ingest(self, d)

    @command(
        "proof",
        "核对声明交接|Review declaration exchange",
        disclosure.INPUTS,
        roles=CONTROL,
        when=lambda f: file_status(f) and f.houses.filter(credential__isnull=False).exists(),
        style="ai",
        preview=True,
        help="先在单票上传并复核实际签发的声明原件，类型选其他证明。传递仅记录现有渠道凭据。|Upload and review the original as Other on the job first. Record handovers made through existing channels.",
    )
    def proof_preview(self, r, d):
        return disclosure.preview(r, d)

    @command(
        "prepare-proof",
        "提交声明复核|Submit declaration for review",
        disclosure.COMMIT,
        roles=CONTROL,
        when=file_status,
        help="对象标识请按原件或伙伴约定填写完整 HTTPS 或 urn:uuid 标识。修改传递条件请重新核对。|Use complete HTTPS or urn:uuid identifiers from the documents or agreed with the partner. Reopen the preview to change terms.",
    )
    def submit_proof(self, r, d):
        return disclosure.prepare(self, r, d)

    def review_fields(self, r):
        return [
            house_choices(r),
            ref(
                "credential",
                "适用资质|Applicable credential",
                Lookup(
                    AirCredential,
                    ("shipper", "reference", "number", "issuer"),
                    lambda a: f"{a.number} · {a.shipper} · {a.reference} · {a.valid_until}",
                    {"state": "verified"},
                ),
                False,
            ),
            proof("经办人核实委托及货物的依据|Instruction and commodity review"),
            text("shared_receipt", "资质传递回执|Transmission acknowledgement", 300, False),
        ]

    @command("review", "复核运单|Review waybill", "review_fields", roles=CONTROL, when=file_status)
    def review_house(self, r, d):
        h = r.houses.get(pk=d["house"])
        demand(not h.credential_id or d["credential"], "已引用资质，续期时须选择新的有效资质。")
        if h.reviewed_at:
            record_event(
                self.req,
                h,
                "previous_review",
                h.label,
                at=h.reviewed_at,
                review=h.review,
                credential=h.credential_id,
                ack=h.shared_receipt,
            )
        h.credential = d["credential"]
        verify_party(h, disclosure.local_day(h.shipment))
        demand(not d["shared_receipt"] or h.credential_id, "请先选择传递的资质。")
        revise(
            h, reviewed_at=timezone.now(), review=d["evidence"], shared_receipt=d["shared_receipt"]
        )
        disclosure.invalidate(self.req, h.disclosures, "reviewed")
        record_event(
            self.req,
            h,
            "review_house",
            h.label,
            file=r.number,
            credential=h.credential_id,
            ack=d["shared_receipt"],
            evidence=d["evidence"],
        )

    def search_fields(self, r):
        return [allocation_form(r), *SEARCH, *SCHEDULE]

    @command(
        "plan",
        "智能选路|Find flights",
        "search_fields",
        roles=PLANNING,
        when=file_status,
        preview=True,
        style="ai",
        help="依据已登记仓位比选航班。时间窗按实际时刻比较，订舱前可分别调节分单货量。|Compare registered space by time and capacity. Adjust the allocation for each house before booking.",
    )
    def suggest(self, r, d):
        return plan(self.ws, r, d)

    def booking_fields(self, r):
        return [
            allocation_form(r),
            *ROUTE,
            *SCHEDULE,
            text("request_ref", "订舱申请号|Request reference", 160),
            instant("applied_at", evidence.APPLIED, False),
            text("confirmation", "补录时的确认回执|Past confirmation", 300, False),
            instant(
                "answered_at", "补录时的实际首复时刻|First reply for a past confirmation", False
            ),
        ]

    @command(
        "request",
        "登记订舱|Request space",
        "booking_fields",
        roles=PLANNING,
        when=file_status,
        style="primary",
        help="本操作在本公司登记并预占舱位。需另外核实承运人回执。|Reserves space internally. Confirm the actual carrier response separately.",
    )
    def book(self, r, d):
        return "air-bookings", build(self, r, d)

    def progress_fields(self, r):
        return progress.fields(r)

    @command(
        "progress",
        "核对整票进度|Review shipment progress",
        "progress_fields",
        roles=GROUND,
        when=lambda r: r.state in ("open", "reconciled"),
        preview=True,
        style="ai",
        help="按已确认的订舱和每批实绩核对单票节点。清关、放货和签收须另行登记。|Use confirmed bookings and actual movements. Record clearance, release and delivery separately.",
    )
    def milestones(self, r, d):
        return progress.preview(self, r, d)

    @command(
        "post-progress",
        "登记整票节点|Post shipment milestones",
        [SNAPSHOT, proof("核对依据|Verification reference")],
        roles=GROUND,
        when=lambda r: r.state in ("open", "reconciled"),
    )
    def record_milestones(self, r, d):
        progress.apply(self, r, d)

    @command(
        "reconcile",
        "到货拆单|Break down",
        [
            instant("received", "实际拆单时间|Breakdown time"),
            proof("仓库理货及拆单凭据|Warehouse reconciliation"),
        ],
        roles=PLANNING,
        when=file_status,
    )
    def reconcile(self, r, d):
        demand(d["received"] <= timezone.now(), "拆单时间尚未到达。")
        for house in r.houses.all():
            demand(
                not remaining(house).pieces
                and not house.loads.filter(booking__state__in=ACTIVE)
                .exclude(booking__state="arrived")
                .exists(),
                "请核对每个分单的航段到货和差异处理。",
            )
            demand(not house.incidents.filter(state="open").exists(), "仍有未结航空差异。")
            for event in house.incidents.filter(state__in=("closed", "claim")):
                demand(
                    datetime.fromisoformat(event.history[-1]["at"]) <= d["received"],
                    "拆单早于差异核实时间。",
                )
        demand(
            not r.bookings.filter(hops__active=True, hops__arrive__gt=d["received"]).exists(),
            "拆单早于最后一批到达。",
        )
        revise(r, state="reconciled", received=d["received"], evidence=d["evidence"])
        for h in r.houses.filter(incidents__state="claim").select_related("shipment").distinct():
            outturn.sync(self.req, h.shipment)

    def release_fields(self, r):
        return [
            house_choices(r, True),
            text("release_to", "接收人|Consignee or agent", 180),
            instant("at", "交付时刻|Hand-over time"),
            proof("放货与收货凭据|Release evidence"),
        ]

    @command(
        "release",
        "分单放货|Release house",
        "release_fields",
        roles=CONTROL,
        when=lambda r: r.state == "reconciled",
        style="primary",
    )
    def release(self, r, d):
        h = r.houses.get(pk=d["house"])
        j = h.shipment
        from ..billing.exposure import guard as credit
        from ..controls.service import guard
        from ..operator_hooks import customs_release

        credit(self.ws, [j], "release")
        guard(j, recipient=d["release_to"], day=timezone.localdate(d["at"]))
        customs_release(j, at=d["at"])
        from ..advance.guards import guard as advance

        advance(j, "arrive", d["at"])
        step = Stage.CLEARED if j.direction == Direction.IMPORT else Stage.ARRIVED
        demand(reached(j, step), "请先在单票中完成到达与适用的进口清关。")
        demand(not h.incidents.filter(state="open").exists(), "请先核对到货差异。")
        demand(r.received <= d["at"] <= timezone.now(), "交接须在拆单后且不在未来。")
        demand(
            not j.milestones.filter(occurred_on__gt=timezone.localdate(d["at"])).exists(),
            "放货时间早于单票节点。",
        )
        authority = outturn.ready(j)
        if authority:
            demand(d["at"] >= authority.verified, "实物放货早于短少交付核准。")
        revise(h, released_at=d["at"], release_to=d["release_to"], receipt=d["evidence"])
        record_event(
            self.req,
            j,
            "air_release",
            pieces=authority.contents["packages"] if authority else h.pieces,
            authority=authority.number if authority else "",
            master=r.waybill.code,
            house=h.label,
            recipient=d["release_to"],
            evidence=d["evidence"],
        )
        from .guards import finish_handovers

        finish_handovers(r)

    @command(
        "cancel",
        "撤销档案|Cancel file",
        [proof("撤销依据|Reason")],
        roles=LEADS,
        when=file_status,
        style="danger",
    )
    def cancel(self, r, d):
        demand(not r.bookings.filter(state__in=ACTIVE).exists(), "请先处置已登记的舱位。")
        from .common import complete
        from .models import AirIncident

        for case in AirIncident.objects.filter(house__file=r, state="open"):
            revise(case, state="abandoned", resolution=d["evidence"])
            complete(self.req, case.task, d["evidence"])
        disclosure.invalidate(
            self.req, AirDisclosure.objects.filter(house__file=r), "file_cancelled", closed=True
        )
        revise(r, state="cancelled", evidence=d["evidence"])
