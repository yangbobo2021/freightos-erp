# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The chosen contract drives the fields requested at the review step."""

import json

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
from ..boards.forms import Lookup, area, choice, code, count, day, lines, pair, proof, ref, text
from ..models import Document
from ..planning import SNAPSHOT
from ..railnet import handoff_board as handoff
from . import common as c
from . import notes as n
from . import papers as p
from .models import RailLot, RailNote, RailPart
from .path_board import PathActions

PRIOR = Lookup(
    RailNote,
    ("number", "reference"),
    lambda x: x.reference + " · " + x.number,
    lambda q, req, r: q.filter(plan__order=r, state="accepted"),
)
REPLACE = Lookup(
    RailNote,
    ("number", "reference"),
    PRIOR.label,
    lambda q, req, r: q.filter(
        plan__order=r, state__in=("rejected", "void"), replacement__isnull=True
    ),
)
LOT = Lookup(
    RailLot, ("mark", "box__code"), lambda x: x.mark, lambda q, req, r: q.filter(order=r, reason="")
)
PART = Lookup(
    RailPart,
    ("goods", "lot__mark"),
    lambda x: x.lot.mark + " · " + x.goods + " · " + str(x.packages),
    lambda q, req, r: q.filter(lot__order=r, lot__reason="").select_related("lot"),
)
DOCUMENT = Lookup(
    Document,
    ("number", "filename"),
    lambda x: x.number + " · " + x.filename,
    lambda q, req, r: (
        q.filter(shipment_id=r.shipment_id, reviewed_by__isnull=False, archived_reason="").defer(
            "data", "text"
        )
        if r
        else q.none()
    ),
)
CONVERSIONS = {"to_smgs": "CIM → SMGS", "to_cim": "SMGS → CIM"}
SELECTION = [
    choice("profile", "适用约定|Applicable rules", p.PROFILES),
    count("first", "首个配载段|First allocated leg", 1, 6, default=1),
    count(
        "last",
        "末个配载段|Last allocated leg",
        1,
        6,
        required=False,
        hint="留空至末段。|Blank through the end.",
    ),
    lines(
        "lots",
        "覆盖货批|Covered lots",
        [ref("lot", "货批|Lot", LOT)],
        lo=0,
        hi=500,
        hint="留空包含全部货批。|Blank for all lots.",
    ),
    ref("boundary", "共同运单转换站|Common note transition", c.STATION, False),
    ref("prior", "重办前程运单|Reconsigned from", PRIOR, False),
    ref("replaces", "替代旧版|Replace withdrawn version", REPLACE, False),
]
DETAILS = [
    SNAPSHOT,
    code("reference", "承运单号|Carrier document", 100),
    choice("medium", "介质|Medium", p.MEDIUM),
    day("issued", "制单日期|Date made out"),
    text("place", "制单地点|Place made out", 140),
    day("takeover", "约定接管日|Takeover date"),
    text("consignor_address", "托运人地址|Consignor address", 250),
    text("consignee_address", "收货人地址|Consignee address", 250),
    text("carrier_address", "合同承运人地址|Carrier address", 250),
    text("receiver", "实际接管人及地址（如不同）|Other receiver and address", 250, False),
    area("terms", "约定期限与运输条件|Delivery period and terms", 500, True),
    area("payment", "运费、负担方与相关条款依据|Charge terms and payer reference", 300, True),
    text("cover", "车封及篷布号|Wagon seals and sheets", 200, False),
    area("special", "专项复核、特殊事项与文件依据|Special arrangements and evidence", 500),
    text("scope_authority", "适用约定、版本与凭证|Rules, edition and authority", 260),
]
TERMS = {
    "cn": [
        text("consignor_contact", "托运人联系方式|Consignor contact", 140),
        text("consignee_contact", "收货人联系方式|Consignee contact", 140),
        text("agent", "经办人|Representative", 140),
        text("agent_contact", "经办人联系方式|Representative contact", 140),
    ],
    "cim": [
        area("clause", "适用声明原文或核准引用|Approved CIM statement or reference", 500, True),
        text("group_authority", "多车同单约定|Multi-wagon agreement", 220, False),
        text("last_carrier", "约定交付承运人及依据|Agreed delivering carrier", 220, False),
    ],
    "smgs": [
        text("border", "过境站及路局|Border stations and railways", 240),
        text("weight_method", "定重依据|Mass determination", 160),
        text("provider", "供车方|Wagon provider", 160),
        text("language", "运单语言依据|Language arrangement", 140),
        day("contracted", "承运合同日|Contract date"),
    ],
    "joint": [
        text("participants", "适用承运方、区段与约定依据|Participants and covered route", 280),
        choice("transition", "转换方向|Direction", CONVERSIONS),
    ],
    "na": [text("routing", "承运及交接路由|Routing and interchanges", 250)],
}
END = [
    text("attachments_statement", "随附清单或无附件依据|Attachments or reason for none", 220),
    lines(
        "attachments",
        "随附与备查凭证|Attached or held",
        [
            text("label", "名称|Name", 140),
            text("reference", "编号|Reference", 120),
            text("held_by", "交接方式与保管处|Method and custodian", 200),
            ref("document", "已核对单证|Reviewed file", DOCUMENT, False),
        ],
        lo=0,
        hi=200,
    ),
    proof("制单凭证|Source evidence"),
]


def specific(profile):
    return [
        f
        for key in (["cim", "smgs", "joint"] if profile == "joint" else [profile])
        for f in TERMS.get(key, [])
    ]


def prepare_action(profile):
    def prepare(board, r, d):
        return n.prepare(board, r, d, profile)

    prepare.__name__ = "prepare_" + profile
    fields = [
        *DETAILS,
        *specific(profile),
        lines(
            "codes",
            "逐项货物编码|Commodity codes",
            [
                ref("part", "货物|Goods", PART),
                code("code", "STCC" if profile == "na" else "铁路货物编码|Rail code", 40),
            ],
            lo=0,
            hi=1000,
        ),
        *END,
    ]
    zh, en = pair(p.PROFILES[profile])
    return command(
        "prepare-" + profile,
        f"准备 {zh} 运单|Prepare {en} note",
        fields,
        when=lambda r: r.state in ("planned", "moving"),
    )(prepare)


class NoteActions(PathActions):
    @command(
        "papers",
        "准备铁路运单|Prepare rail note",
        SELECTION,
        when=lambda r: r.state in ("planned", "moving"),
        style="ai",
        preview=True,
    )
    def papers(self, r, d):
        return p.suggest(self, r, d)

    prepare_cn = prepare_action("cn")
    prepare_cim = prepare_action("cim")
    prepare_smgs = prepare_action("smgs")
    prepare_joint = prepare_action("joint")
    prepare_na = prepare_action("na")
    prepare_local = prepare_action("local")


def register_notes(r):
    return table(
        "运单与覆盖|Consignment notes",
        [
            "运单|Note",
            "承运单号|Document",
            "版次|Edition",
            "约定|Terms",
            "起止段|Legs",
            "前程|Predecessor",
            "状态|State",
        ],
        [
            [
                link(x, c.NOTES),
                x.reference,
                x.edition,
                label(p.PROFILES[x.profile]),
                f"{x.first} – {x.last}",
                x.facts["prior"],
                state(x.state, p.STATES),
            ]
            for x in RailNote.objects.filter(plan__order=r).order_by("-pk")
        ],
    )


def parties(n):
    fields = DETAILS + specific(n.profile) + END[:1]
    return group(
        "核对项目|Particulars",
        [
            ("适用约定|Rules", label(p.PROFILES[n.profile])),
            ("承运单号|Carrier reference", n.reference),
            ("介质|Medium", label(p.MEDIUM[n.medium])),
            ("制单日期|Date made out", n.issued),
            ("接管日|Takeover", n.takeover),
            *[
                (
                    f.label,
                    label(CONVERSIONS[n.terms[f.key]]) if f.key == "transition" else n.terms[f.key],
                )
                for f in fields
                if n.terms.get(f.key)
            ],
        ],
    )


def itinerary(n):
    return table(
        "经由站|Stations",
        [
            "路网|Network",
            "站码|Code",
            "名称|Name",
            "地点|Location",
            "运营企业|Operator",
            "专用线|Siding",
        ],
        [
            [x[k] for k in ("network", "code", "name", "place", "operator", "yard")]
            for x in n.facts["route"]
        ],
    )


def references(n):
    return table(
        "随附材料|Attachments",
        ["名称|Name", "编号|Reference", "交接与保管|Custody", "核对档案|File", "SHA-256"],
        [
            [x["label"], x["reference"], x["held_by"], x["document"], x["checksum"]]
            for x in n.terms["attachments"]
        ],
    )


def handover(r):
    return group(
        "签认与正本|Acceptance and original",
        [
            ("签认回执|Receipt", r.receipt),
            ("签认时刻|Accepted at", stamp(r.accepted_at)),
            ("责任方|Party", r.counterparty),
            ("签章依据|Authentication", r.signature),
            ("正本保管|Custody", r.original),
            ("经办人|Operator", r.actor.user.username if r.actor_id else ""),
            ("回执依据|Evidence", r.authority),
            ("解除凭证|Release", r.withdrawal.get("reference", "")),
            ("解除时刻|Released", stamp(r.withdrawal.get("at"))),
            ("释放人|Released by", r.withdrawal.get("actor", "")),
            ("对方|Counterparty", r.withdrawal.get("counterparty", "")),
        ],
    )


def receipt(n):
    return dict(
        reference=n.receipt,
        at=n.accepted_at.isoformat() if n.accepted_at else "",
        counterparty=n.counterparty,
        original=n.original,
        signature=n.signature,
        evidence=n.authority,
    )


@register
class Notes(handoff.HandoverActions):
    model = RailNote
    slug = c.NOTES
    title = "铁路运单|Rail consignment notes"
    noun = "运单|Consignment note"
    subtitle = "从委托配载制单。逐批复核承运范围，追溯转换、重办及签认。|Create from an allocation. Verify scope, reconsignment and original custody."
    states = p.STATES
    select = (
        "issuer",
        "plan__order__shipment",
        "author__user",
        "reviewer__user",
        "predecessor",
        "replaces",
        "actor__user",
    )
    filters = {
        "customer": ("issuer_id", "plan__order__shipment__customer_id"),
        "shipment": "plan__order__shipment_id",
        "consol": "plan__order__shipment__consol_id",
        "container": "coverage__load__lot__box_id",
        "order": "plan__order_id",
    }
    search = (
        "number",
        "reference",
        "receipt",
        "issuer__name",
        "plan__order__number",
        "plan__order__shipment__number",
        "coverage__load__lot__mark",
        "coverage__load__slot__wagon__serial",
    )
    columns = [
        "运单|Note",
        "承运单号|Carrier doc",
        "约定|Rules",
        "版次|Edition",
        "委托|Booking",
        "发站|From",
        "到站|To",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.reference,
            label(p.PROFILES[r.profile]),
            r.edition,
            link(r.plan.order, c.BOOKINGS),
            r.facts["origin"]["code"],
            r.facts["destination"]["code"],
            state(r.state, self.states),
        ]

    def downloads(self, r):
        return {
            "copy": (
                "下载结构化核对件|Reconciliation data",
                r.number + "-R" + str(r.edition) + ".json",
            )
        }

    def download(self, r, key):
        contents = dict(
            number=r.number,
            state=r.state,
            edition=r.edition,
            profile=r.profile,
            reference=r.reference,
            medium=r.medium,
            issued=str(r.issued),
            takeover=str(r.takeover),
            facts=r.facts,
            terms=r.terms,
            evidence=r.evidence,
            decision=r.decision,
            receipt=receipt(r),
            withdrawal=r.withdrawal,
            sha256=r.digest,
        )
        return json.dumps(contents, ensure_ascii=False, indent=2).encode(), "application/json"

    def display(self, r):
        from ..railnet import ecn_board
        from ..railnet.instruction_board import READ, ledger

        sections = [
            p.header(r.facts),
            parties(r),
            itinerary(r),
            *p.lists(r.facts, r.terms["codes"]),
            references(r),
            handover(r),
        ]
        notice = "内部核对用。签发、原件和适用约定以有权方核准为据。|Internal reconciliation copy. Check authority, terms and original with the issuer."
        return page(
            group(
                "版本与依据|Version and source",
                [
                    ("委托|Order", link(r.plan.order, c.BOOKINGS)),
                    ("单票|Shipment", external(r.plan.order.shipment, "shipments")),
                    ("约定版次|Edition", r.edition),
                    (
                        "重办前单|Preceding note",
                        link(r.predecessor, c.NOTES) if r.predecessor_id else "",
                    ),
                    ("替代旧版|Replaces", link(r.replaces, c.NOTES) if r.replaces_id else ""),
                    ("参考记录|Matched records", " · ".join(x[0] for x in r.proposal["history"])),
                    ("SHA-256", r.digest),
                ],
            ),
            *sections,
            handoff.register_view(r)
            if r.medium == "electronic"
            and r.profile in ("cn", "smgs", "joint", "cim")
            and self.req.member.role in handoff.READ
            else None,
            ecn_board.register_view(r)
            if r.profile == "joint"
            and r.medium == "electronic"
            and self.req.member.role in ecn_board.READ
            else None,
            ledger(r.instructions.all())
            if r.profile == "na" and self.req.member.role in READ
            else None,
            c.decisions(r),
            notes=[note(notice)],
            prints=[
                dict(
                    title=pair("铁路运单核对件|Rail consignment working copy"),
                    code=r.number + " R" + str(r.edition) + " · " + pair(p.STATES[r.state])[0],
                    sections=sections,
                    footer=pair(notice),
                )
            ],
            extra=dict(state=r.state, edition=r.edition, digest=r.digest),
        )

    @command(
        "review", "复核运单|Review note", c.DECISION, roles=LEADS, when=c.pending, style="primary"
    )
    def review(self, r, d):
        n.review(self, r, d)

    @command(
        "accept",
        "登记签认与正本|Record acceptance",
        [
            *c.TRACE,
            text("signature", "签认或电子认证依据|Signature authority", 240),
            text("original", "原件保管或系统引用|Original location or system ref", 300),
        ],
        when=lambda r: r.state == "verified" and not handoff.pending(r),
        style="primary",
    )
    def accept(self, r, d):
        n.accept(self, r, d)

    @command(
        "revoke",
        "根据凭证撤销|Withdraw note",
        c.TRACE,
        roles=LEADS,
        when=lambda r: r.state in p.LIVE,
        style="danger",
    )
    def revoke(self, r, d):
        n.revoke(self, r, d)
