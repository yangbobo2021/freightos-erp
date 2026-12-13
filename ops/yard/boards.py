# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, revise
from ..boards.base import command, external, group, label, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, code, count, flag, lines, proof, ref
from ..boards.freight import CATEGORIES, PARTIES, qty
from ..boards.freight import amount_text as num
from ..models import Membership, Role
from ..road import common as truck
from ..road import places
from . import bookings, checkpoints
from . import common as c
from . import resources as a
from .models import Yard, YardBlock, YardGrant, YardPoint

CLERKS = Lookup(
    Membership,
    ("user__username", "user__first_name"),
    lambda x: x.user.username,
    {"active": True, "role": Role.GATE},
)
ASSIGNED = Lookup(
    YardGrant,
    ("clerk__user__username",),
    lambda x: x.clerk.user.username,
    lambda q, req, r: q.filter(yard=r, ended=None),
)
CLOSURES = Lookup(
    YardBlock,
    ("evidence",),
    lambda x: f"{x.start} → {x.end}",
    lambda q, req, r: q.filter(point=r, revoked=None),
)
LEAD_AUDIT = (*LEADS, Role.AUDITOR)
DEFAULT_SERVICES = [dict(service=k) for k in ("load", "unload", "both")]


def current(p, now):
    if p.state != "active" or p.yard.state != "active" or p.yard.site.state != "active":
        return label("暂停|Suspended", "blocked")
    if any(not x.revoked and x.start <= now < x.end for x in p.blocks.all()):
        return label("时段停用|Unavailable", "blocked")
    return label("启用|Active", "active")


def matrix(q):
    now = timezone.now()
    return table(
        "设施和作业位置|Facilities",
        [
            "位置|Position",
            "区域|Area",
            "用途|Type",
            "方向|Direction",
            "贝排层|Stack",
            "总重 kg|Gross kg",
            "供电|Power",
            "状态|State",
        ],
        [
            [
                c.point(p),
                p.area,
                label(c.FACILITIES[p.kind]),
                label(c.DIRECTIONS[p.direction]),
                f"{p.bay}/{p.row}/{p.tier}" if p.tier else "",
                num(p.gross),
                "✓" if p.plugged else "",
                current(p, now),
            ]
            for p in q
        ],
    )


def staff(r):
    return table(
        "门岗分派|Gate assignments",
        [
            "账号|Clerk",
            "分派人|Assigned by",
            "分派时间|Assigned",
            "依据|Evidence",
            "撤回时间|Ended",
            "撤回人|Ended by",
            "撤回依据|Reason",
        ],
        [
            [
                x.clerk.user.username,
                x.actor.user.username,
                stamp(x.created_at),
                x.evidence,
                stamp(x.ended),
                x.ended_by.user.username if x.ended_by_id else "",
                x.reason,
            ]
            for x in r.grants.select_related(
                "clerk__user", "actor__user", "ended_by__user"
            ).order_by("-pk")
        ],
    )


def enabled(r):
    return r.state == "active"


class Control(c.FieldBoard):
    states = c.ACTIVE
    write = LEADS

    @command("suspend", "暂停新作业|Suspend new work", [proof()], when=enabled, style="danger")
    def suspend(self, r, d):
        revise(r, state="blocked", reason=d["evidence"])
        bookings.impacted(self, r)

    @command("resume", "恢复作业|Resume", [proof()], when=lambda r: not enabled(r))
    def resume(self, r, d):
        revise(r, state="active", reason=d["evidence"])
        bookings.impacted(self, r)


@register
class Sites(Control):
    slug = c.YARDS
    model = Yard
    title = "场站资源|Yards"
    subtitle = "管理闸口、车辆与设备作业位置、门岗分派及营业规则。|Configure gates, handling facilities and clerk assignments."
    noun = "场站|Yard"
    yard_key = "pk"
    search = ("code", "number", "site__name", "site__place", "site__code")
    columns = [
        "场站|Yard",
        "类别|Type",
        "地点|Location",
        "时区|Time zone",
        "服务|Services",
        "状态|State",
    ]
    filters = {
        "customer": "operator_id",
        "site": "site_id",
        "warehouse": "site__warehouse_id",
        "kind": "kind",
    }
    select = ("site__warehouse", "operator")
    order = ("code",)

    def row(self, r):
        return [
            c.yard(r),
            label(c.KINDS[r.kind]),
            r.site.place,
            r.site.zone,
            c.text_list(r.services, c.SERVICES),
            state(r.state, self.states),
        ]

    def headline(self, r):
        return r.code + " · " + r.site.name

    def display(self, r):
        audit = self.req.member.role in LEAD_AUDIT
        gate = c.clerk(self.req)
        p = r.site
        facilities = (
            r.points.select_related("yard__site")
            .prefetch_related("blocks")
            .order_by("area", "kind", "bay", "row", "tier", "code")
        )
        hours = table(
            "场所营业时间|Site hours",
            ["当地星期|Weekday", "开始|From", "结束|To"],
            [[label(places.DAYS[x["weekday"]]), x["opens"], x["closes"]] for x in p.hours],
            "全周全天|Open 24/7",
        )
        return page(
            group(
                "场站范围|Site",
                [
                    ("编号|Code", r.code),
                    ("类别|Type", label(c.KINDS[r.kind])),
                    (
                        "场所|Facility",
                        p.name if gate or self.req.member.role == Role.CUSTOMS else places.addr(p),
                    ),
                    ("地点|Location", p.place),
                    ("当地时区|Time zone", p.zone),
                    ("地址|Address", p.address),
                    ("服务|Services", c.text_list(r.services, c.SERVICES)),
                    ("现场要求|Instructions", p.instructions),
                    ("场所状态|Site status", state(p.state, c.ACTIVE)),
                    ("仓库|Warehouse", p.warehouse.code if p.warehouse_id else ""),
                    *(
                        []
                        if gate
                        else [
                            (
                                "经营单位|Operator",
                                external(r.operator, "customers", "name")
                                if r.operator_id
                                else label("自营|In house"),
                            ),
                            ("开通依据|Authority", r.evidence),
                            ("调整依据|Reason", r.reason),
                        ]
                    ),
                ],
            ),
            group(
                "预约参数 · 分钟|Booking parameters · minutes",
                [
                    (k, getattr(r, v))
                    for k, v in [
                        ("进闸|Entry", "inbound"),
                        ("出闸|Exit", "outbound"),
                        ("场内移动|Internal transfer", "transfer"),
                        ("单次过磅|Weighing", "scale"),
                        ("提前报到|Early arrival", "early"),
                        ("迟到容许|Late arrival", "late"),
                    ]
                ],
            ),
            hours,
            table(
                "临时关闭|Site closures",
                ["开始日|First day", "截止日|Through"],
                [
                    [str(x.start), str(x.end)]
                    for x in p.closures.filter(reason="").order_by("start")
                ],
            ),
            checkpoints.queue(r.visits),
            matrix(facilities[:300]),
            staff(r) if audit else None,
            metrics=[
                ("作业位置|Positions", facilities.count()),
                ("在用闸口|Active gates", facilities.filter(state="active", kind="gate").count()),
                ("堆位|Stack slots", facilities.filter(kind="stack").count()),
            ],
            extra=dict(state=r.state, services=r.services),
        )

    @command(
        "new",
        "开通场站|Open yard",
        [
            ref("site", "取送场所|Road site", places.LOCATIONS),
            code("code", "场站代码|Yard code", 40),
            choice("kind", "场站类型|Type", c.KINDS),
            ref("operator", "外部经营单位|External operator", PARTIES, False),
            lines(
                "services",
                "受理作业|Services",
                [choice("service", "作业|Service", c.SERVICES)],
                hi=len(c.SERVICES),
                default=DEFAULT_SERVICES,
            ),
            count("inbound", "进闸时长 min|Gate in min", 1, 120, default=5),
            count("outbound", "出闸时长 min|Gate out min", 1, 120, default=5),
            count("transfer", "场内转场 min|Internal transfer min", 0, 120, default=5),
            count("scale", "过磅时长 min|Weighing min", 1, 120, default=5),
            count("early", "提前报到 min|Early tolerance min", 0, 360, default=30),
            count("late", "迟到容许 min|Late tolerance min", 0, 360, default=15),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return a.create(self, d)

    @command(
        "grant",
        "分派门岗|Assign gate clerk",
        [ref("clerk", "门岗账号|Clerk", CLERKS), proof()],
        when=enabled,
    )
    def grant(self, r, d):
        a.grant(self, r, d)

    @command(
        "revoke",
        "撤回门岗分派|Revoke gate access",
        [ref("grant", "在岗人员|Assignment", ASSIGNED), proof()],
    )
    def revoke(self, r, d):
        a.release(self, r, d)


@register
class Points(Control):
    slug = c.POINTS
    model = YardPoint
    title = "闸口与作业位|Yard facilities"
    subtitle = "核对车辆和货类适用条件，登记临时停用时段。|Check vehicle and cargo compatibility and manage downtime."
    noun = "位置|Position"
    search = ("code", "area", "number", "yard__code", "yard__site__name")
    filters = {"yard": "yard_id", "kind": "kind", "area": "area"}
    columns = [
        "位置|Position",
        "场站|Yard",
        "用途|Type",
        "方向|Direction",
        "总重 kg|Gross kg",
        "箱型|Equipment",
        "优先级|Priority",
        "状态|Status",
    ]
    select = ("yard__site",)
    prefetch = ("blocks",)
    order = ("yard__code", "priority", "area", "code")

    def headline(self, r):
        return r.yard.code + " · " + r.code

    def row(self, r):
        return [
            c.point(r),
            c.yard(r.yard),
            label(c.FACILITIES[r.kind]),
            label(c.DIRECTIONS[r.direction]),
            num(r.gross),
            " / ".join(r.equipment),
            r.priority,
            current(r, timezone.now()),
        ]

    def display(self, r):
        gate = c.clerk(self.req)
        blocks = list(r.blocks.select_related("actor__user", "revoked_by__user").order_by("-start"))
        return page(
            group(
                "场内位置|Facility",
                [
                    ("场站|Yard", c.yard(r.yard)),
                    ("区域|Area", r.area),
                    ("用途|Type", label(c.FACILITIES[r.kind])),
                    ("方向|Direction", label(c.DIRECTIONS[r.direction])),
                    ("贝排层|Stack position", f"{r.bay}/{r.row}/{r.tier}" if r.tier else ""),
                    ("优先级|Priority", r.priority),
                    ("允许车型|Vehicles", c.text_list(r.classes, truck.POWER)),
                    ("高度上限 m|Height limit m", num(r.height)),
                    ("总重上限 kg|Gross kg", num(r.gross)),
                    ("箱型|Equipment", " / ".join(r.equipment)),
                    ("支持供电|Power", label("是|Yes" if r.plugged else "否|No")),
                    ("货类|Categories", c.text_list(r.categories, CATEGORIES)),
                    ("当前状态|Availability", current(r, timezone.now())),
                    *(
                        []
                        if gate
                        else [("登记依据|Source", r.evidence), ("变更|Changes", r.reason)]
                    ),
                ],
            ),
            checkpoints.movement(r),
            table(
                "局部停用|Downtime",
                [
                    "开始|Start",
                    "结束|Finish",
                    "已撤回|Revoked",
                    *(
                        []
                        if gate
                        else ["经办|By", "依据|Evidence", "撤回人|Revoked by", "撤回依据|Reason"]
                    ),
                ],
                [
                    [
                        stamp(x.start),
                        stamp(x.end),
                        stamp(x.revoked),
                        *(
                            []
                            if gate
                            else [
                                x.actor.user.username,
                                x.evidence,
                                x.revoked_by.user.username if x.revoked_by_id else "",
                                x.reason,
                            ]
                        ),
                    ]
                    for x in blocks
                ],
            ),
            extra=dict(state=r.state, open_blocks=[x.pk for x in blocks if not x.revoked]),
        )

    @command(
        "new",
        "新增作业位|Add facility",
        [
            ref("yard", "场站|Yard", c.YARD),
            code("code", "位置代码|Position code", 40),
            code("area", "区域|Area", 40),
            choice("kind", "用途|Purpose", c.FACILITIES),
            choice("direction", "方向|Direction", c.DIRECTIONS, default="both"),
            count("priority", "分配优先级 · 小值优先|Priority · low first", 1, 9999, default=100),
            qty("gross", "总重上限 kg|Gross kg"),
            qty("height", "车辆限高 m|Height limit m", required=False),
            count("bay", "堆位贝号|Stack bay", 1, 9999, required=False),
            count("row", "堆位排号|Stack row", 1, 999, required=False),
            count("tier", "堆位层号|Tier", 1, 99, required=False),
            flag("plugged", "支持冷箱供电|Reefer power"),
            lines(
                "classes",
                "允许车型|Vehicle types",
                [choice("kind", "动力|Power unit", truck.POWER)],
                lo=0,
                hi=len(truck.POWER),
                default=[],
                hint="留空沿用场所设置。|Leave blank to inherit from site.",
            ),
            lines(
                "equipment",
                "箱型范围|Container sizes",
                [choice("equipment", "箱型|Equipment", c.SIZES)],
                lo=0,
                hi=len(c.SIZES),
                default=[],
                hint="堆位必填。其他位置留空表示不限箱型。|Required for stack slots, optional elsewhere.",
            ),
            truck.goods(),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return a.resources(self, d)

    @command("close", "安排临时停用|Schedule downtime", [*truck.interval(), proof()], roles=c.STORE)
    def close(self, r, d):
        a.close(self, r, d)
        bookings.impacted(self, r)

    @command(
        "reopen", "撤回停用时段|Revoke downtime", [ref("block", "原时段|Period", CLOSURES), proof()]
    )
    def reopen(self, r, d):
        a.reopen(self, r, d)
        bookings.impacted(self, r)
