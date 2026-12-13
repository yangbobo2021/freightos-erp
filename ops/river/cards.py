# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, external, group, label, note, page, register, state, table
from ..boards.forms import choice, code, count, day, lines, location, proof, ref, text
from ..boards.freight import PARTIES, country
from ..boards.freight import amount_text as num
from ..controls.registers import CODES, Reviewable
from . import common as c
from . import fleet
from .models import RiverCraft, RiverSet, RiverTerminal


class Register(c.RiverBoard):
    states = CODES
    select = c.VERIFIERS
    write = c.DISPATCH

    @command(
        "review",
        "核实启用|Review and activate",
        c.REVIEW_INPUT,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        fleet.review(self, r, d)

    @command(
        "retire", "注销档案|Retire record", [proof()], roles=LEADS, when=c.accepted, style="danger"
    )
    def retire(self, r, d):
        fleet.retire(self, r, d)


@register
class Terminals(Register):
    slug = c.TERMINALS
    model = RiverTerminal
    title = "内河码头|Barge terminals"
    noun = "码头|Terminal"
    subtitle = "核实驳运节点、接驳范围和设备状态复查时限。|Verify interchange, handling and status refresh requirements."
    write = c.OPS
    columns = [
        "码头|Terminal",
        "网络|Network",
        "地点|Location",
        "运营方|Operator",
        "时区|Time zone",
        "衔接 min|Transfer min",
        "状态|State",
    ]
    select = (*c.VERIFIERS, "operator")
    search = c.TERMINAL.fields
    filters = {"customer": "operator_id", "place": "place", "network": "network"}

    def row(self, r):
        return [
            c.terminal(r),
            r.network,
            r.place,
            r.operator.name,
            r.zone,
            r.transfer,
            state(r.state, CODES),
        ]

    def display(self, r):
        return page(
            group(
                "码头与接驳|Terminal and interchange",
                [
                    ("站名|Terminal", r.name),
                    ("网络|Network", r.network),
                    ("站码|Code", r.code),
                    ("运营方|Operator", external(r.operator, "customers", "name")),
                    ("地点|Location", r.place),
                    ("当地时区|Time zone", r.zone),
                    ("地址|Address", r.address),
                    ("RIS", r.ris),
                    ("最短中转 min|Minimum transfer min", r.transfer),
                    ("状态有效上限 min|Status age limit min", r.refresh),
                ],
            ),
            c.scope(r),
            Reviewable.audit(self, r),
            extra=dict(state=r.state, services=r.services, categories=r.categories),
        )

    @command(
        "new",
        "登记内河码头|Register terminal",
        [
            code("network", "运营网络|Network", 40),
            code("code", "站码|Terminal code", 50),
            text("name", "码头名称|Name", 140),
            ref("operator", "经营方|Operator", PARTIES),
            location("place", "地点代码|Location code"),
            c.ZONE,
            text("address", "地址|Address", 250),
            code("ris", "RIS 地点标识|RIS identifier", 40, False),
            count("transfer", "最短中转分钟|Minimum transfer minutes", 0, 43200),
            count("refresh", "状态有效上限分钟|Maximum status age minutes", 1, 43200),
            *c.scope_fields(True),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return fleet.register_site(self, d)


@register
class Fleet(Register):
    slug = c.CRAFTS
    model = RiverCraft
    title = "内河船舶|Inland craft"
    noun = "船舶|Vessel"
    subtitle = "管理自航货船、拖推船和非自航驳船的使用资质。|Track contracts and availability for self-powered and towed craft."
    columns = [
        "船号|Vessel",
        "类型|Kind",
        "船籍|Flag",
        "船东|Owner",
        "货载 kg|Payload kg",
        "TEU",
        "截止|Through",
        "暂停|Held",
        "状态|State",
    ]
    select = (*c.VERIFIERS, "owner")
    search = (*c.CRAFT.fields, "reference")
    filters = {"customer": "owner_id", "kind": "kind", "flag": "flag"}

    def row(self, r):
        return [
            c.craft(r),
            label(c.KINDS[r.kind]),
            r.flag,
            r.owner.name,
            num(r.payload),
            num(r.teu),
            min(r.end, r.inspection),
            r.held,
            state(r.state, CODES),
        ]

    def display(self, r):
        return page(
            group(
                "船籍与使用权|Registry and rights",
                [
                    ("船名|Name", r.name),
                    ("船号|Vessel ID", r.serial),
                    ("识别体系|Scheme", label(c.SCHEMES[r.scheme])),
                    ("登记机关|Authority", r.authority),
                    ("船籍|Flag", r.flag),
                    ("类型|Kind", label(c.KINDS[r.kind])),
                    ("关系|Tenure", label(c.TENURES[r.tenure])),
                    ("所有人|Owner", external(r.owner, "customers", "name")),
                    ("检验有效至|Inspection through", r.inspection),
                    ("暂停|Held", r.held),
                ],
            ),
            c.limits(r),
            c.scope(r) if r.services else None,
            table(
                "船组|Formations",
                ["船组|Set", "承运方|Operator", "开始|From", "截止|Through", "状态|Status"],
                [
                    [c.formation(s), s.operator.name, s.start, s.end, state(s.state, CODES)]
                    for s in RiverSet.objects.filter(members__vessel=r)
                    .select_related("operator")
                    .order_by("-id")[:100]
                ],
            ),
            Reviewable.audit(self, r),
            notes=[
                note(
                    "船号只校验格式，实际适航与装载由承运人核准。|ID format only. Operator clearance is required."
                )
            ],
            extra=dict(state=r.state, serial=r.serial, held=r.held),
        )

    @command(
        "new",
        "登记船舶|Register craft",
        [
            choice("scheme", "识别体系|Numbering", c.SCHEMES),
            code("authority", "登记机关|Authority", 80),
            code("serial", "船号|Vessel ID", 50),
            text("name", "船名|Name", 140),
            country("flag", "船籍|Flag"),
            ref("owner", "所有人|Owner", PARTIES),
            choice("tenure", "使用关系|Tenure", c.TENURES),
            choice("kind", "类型|Kind", c.KINDS),
            *c.TERM,
            day("inspection", "检验有效至|Inspection through"),
            *c.LIMITS,
            *c.scope_fields(),
            proof("登记、使用期和限额依据|Authority for rights and limits"),
        ],
        create=True,
        style="primary",
        help="专用拖推船商载填零，业务和货类留空。|For a dedicated tug or pusher leave cargo scope empty and limits at zero.",
    )
    def new(self, r, d):
        return fleet.register_craft(self, d)

    @command(
        "hold",
        "暂停安排|Place on hold",
        [proof()],
        when=lambda r: c.accepted(r) and not r.held,
        roles=c.OPS,
        style="danger",
    )
    def hold(self, r, d):
        fleet.hold(self, r, d)

    @command(
        "resume",
        "核准恢复|Reinstate",
        [proof()],
        when=lambda r: c.accepted(r) and r.held,
        roles=LEADS,
    )
    def resume(self, r, d):
        fleet.hold(self, r, d)


@register
class Sets(Register):
    slug = c.SETS
    model = RiverSet
    title = "船组合同|Convoy contracts"
    noun = "合同|Contract"
    subtitle = "独立自航或指定拖推组合，逐船和全组同时限额。|Combine vessel and contractual limits for each service."
    columns = [
        "船组|Vessels",
        "承运人|Carrier",
        "主船|Lead vessel",
        "货载 kg|Payload kg",
        "容积 m³|Volume m³",
        "TEU",
        "截止|Through",
        "状态|State",
    ]
    select = (*c.VERIFIERS, "operator", "lead")
    search = c.FORMATION.fields
    filters = {"customer": "operator_id", "craft": "members__vessel_id"}

    def row(self, r):
        return [
            c.formation(r),
            r.operator.name,
            c.craft(r.lead),
            num(r.payload),
            num(r.volume),
            num(r.teu),
            r.end,
            state(r.state, CODES),
        ]

    def display(self, r):
        boats = fleet.members(r)
        return page(
            group(
                "安排|Arrangement",
                [
                    ("名称|Name", r.name),
                    ("承运人|Carrier", external(r.operator, "customers", "name")),
                    ("主船|Lead", c.craft(r.lead)),
                ],
            ),
            c.limits(r),
            table(
                "船舶明细|Vessels",
                [
                    "船号|Vessel",
                    "类型|Kind",
                    "货载 kg|Payload kg",
                    "非箱货 m³|Loose m³",
                    "TEU",
                    "冷箱插座|Plugs",
                    "可用至|Through",
                    "暂停|Held",
                ],
                [
                    [
                        c.craft(v),
                        label(c.KINDS[v.kind]),
                        num(v.payload),
                        num(v.volume),
                        num(v.teu),
                        v.plugs,
                        min(v.end, v.inspection),
                        v.held,
                    ]
                    for v in boats
                ],
            ),
            Reviewable.audit(self, r),
            extra=dict(
                state=r.state, vessels=[v.pk for v in boats], held=any(v.held for v in boats)
            ),
        )

    @command(
        "new",
        "登记船组|Register formation",
        [
            text("name", "组合名|Name", 140),
            ref("operator", "承运方|Carrier", PARTIES),
            ref("lead", "主船|Lead vessel", c.CRAFT),
            lines(
                "barges", "附属驳船|Lighters", [ref("vessel", "船舶|Vessel", c.CRAFT)], lo=0, hi=40
            ),
            *c.TERM,
            *c.LIMITS,
            proof("船组与授权上限|Formation and agreed limits"),
        ],
        create=True,
        style="primary",
        help="按承运人批准的合同登记，限额不得超过各船合计。|Use the approved formation. Contract limits cannot exceed vessel totals.",
    )
    def new(self, r, d):
        return fleet.composition(self, d)
