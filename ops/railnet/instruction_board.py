# SPDX-FileCopyrightText: 2026 yangbobo2021
"""File hand-off and two-stage acknowledgement under carrier agreements."""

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
from ..boards.forms import choice, edifile, instant, proof, ref
from ..boards.freight import ensure
from ..models import Role
from ..rail import common as c
from . import billing, carload, x12
from . import instructions as a
from .boards import LIMIT
from .flow import CHANNEL_STATES, digest
from .models import RailAdvice, RailInstruction, RailMailbox

REVIEW = ("author__user", "reviewer__user")
READ = (*c.OFFICE, Role.CUSTOMS, Role.AUDITOR)
RELEASE = "本约定包含放车指令。交出前再次核对权限和现场状态。|Release instruction included. Recheck authority and conditions before transmission."
TEST = "仅供测试，不能证明实际承运。|Test exchange only. Verify real acceptance separately."


def result(key):
    return label(x12.RESULT[key]) if key else ""


def ledger(pool):
    return table(
        "托运指令|Shipment instructions",
        [
            "编号|ID",
            "环境|Environment",
            "运单|Note",
            "信封号|Interchange",
            "997",
            "824",
            "状态|State",
        ],
        [
            [
                link(r, a.ORDERS),
                label(x12.ENVS[r.account.usage]),
                link(r.note, c.NOTES),
                r.interchange,
                result(r.functional),
                result(r.outcome),
                state(r.state, a.STATES),
            ]
            for r in pool.select_related("account", "note").defer("original").order_by("-pk")[:100]
        ],
    )


def detail(rows):
    return table(
        "回复明细|Response history",
        [
            "回执|Reply",
            "信封号|Interchange",
            "类型|Document",
            "处理|Result",
            "接收|Received",
            "状态|State",
        ],
        [
            [
                link(r, a.REPLIES),
                r.interchange,
                r.message,
                result(r.status),
                stamp(r.received),
                state(r.state, a.REPLY_STATES),
            ]
            for r in rows.defer("original").order_by("-received")
        ],
    )


@register
class Mailboxes(c.RailBoard):
    read = READ
    model = RailMailbox
    slug = a.ACCOUNTS
    states = CHANNEL_STATES
    title = "北美铁路交换约定|North American rail EDI"
    subtitle = "核准交换标识、用途和版本。从北美运单准备 404。|Verify trading profiles. Prepare a 404 from a North American note."
    noun = "约定|Agreement"
    select = ("carrier", *REVIEW)
    columns = [
        "约定|Agreement",
        "承运方|Carrier",
        "版本|Profile",
        "环境|Environment",
        "本方|Sender",
        "批准|Status",
    ]
    search = ("number", "agreement", "carrier__name", "sender", "application")
    filters = {"customer": "carrier_id"}

    def row(self, r):
        return [
            link(r, self.slug),
            r.carrier.name,
            x12.PROFILES[r.profile],
            label(x12.ENVS[r.usage]),
            r.sender,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "伙伴约定|Partner agreement",
                [
                    ("承运方|Carrier", external(r.carrier, "customers", "name")),
                    ("版本|Version", x12.PROFILES[r.profile]),
                    ("用途|Usage", label(x12.ENVS[r.usage])),
                    ("承运代码|SCAC", x12.SCAC[r.profile]),
                    ("协议|Authority", r.agreement),
                    ("发送方|Sender", r.qualifier + " · " + r.sender),
                    ("应用代码|Application", r.application),
                    ("时区|Zone", r.zone),
                    ("段终止符|Terminator", x12.SEPARATORS[r.separator]),
                ],
            ),
            c.decisions(r),
            ledger(r.instructions.all()),
            notes=[note(LIMIT)],
            extra=dict(profile=r.profile, usage=r.usage, state=r.state),
        )

    @command(
        "new",
        "新建伙伴约定|New partner profile",
        carload.SETUP,
        create=True,
        style="primary",
        help=LIMIT,
    )
    def create(self, r, d):
        return a.create(self, d)

    @command(
        "review",
        "核准交换约定|Verify profile",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        a.approve(self, r, d)

    @command(
        "retire", "停用交换约定|Retire", [proof()], roles=LEADS, when=c.approved, style="danger"
    )
    def retire(self, r, d):
        a.retire(self, r, d)

    @command(
        "assemble",
        "从运单准备 404|Prepare a 404",
        [ref("note", "已核对北美运单|Verified North American note", carload.NOTE)],
        when=billing.active,
        preview=True,
        style="ai",
        help=LIMIT,
    )
    def propose(self, r, d):
        return billing.propose(self, r, d["note"])

    prepare_bnsf = carload.action("bnsf")
    prepare_USUS = carload.action("USUS")
    prepare_CACA = carload.action("CACA")
    prepare_CAUS = carload.action("CAUS")
    prepare_USCA = carload.action("USCA")


class Interchange(c.RailBoard):
    read = READ

    def query(self):
        return super().query().defer("original")

    def download(self, r, key):
        ensure(digest(r.original) == r.checksum, "原文校验不符。")
        return r.original.encode("ascii"), "application/edi-x12"


def pending(r):
    return r.state in a.WAIT


def segments(r, account):
    return table(
        "逐段核对|Segments",
        ["序号|No.", "段|ID", "数据元|Elements"],
        [
            [idx, row.split("*")[0], " · ".join(row.split("*")[1:])]
            for idx, row in enumerate(r.original.split(x12.END[account.separator])[:-1], 1)
        ],
    )


def handover(r):
    data = r.resolution
    return group(
        "交接与回执|Exchange",
        [
            ("交出|Dispatched", stamp(r.sent)),
            ("交出编号|External ref", r.external),
            ("凭证|Evidence", r.proof),
            ("经办|Operator", r.clerk.user.username if r.clerk_id else ""),
            ("997", result(r.functional)),
            ("824", result(r.outcome)),
            ("最新处理|Last response", stamp(r.outcome_at)),
            ("另核结果|Resolution", label(a.DECISIONS[data["decision"]]) if data else ""),
            ("回复方|Respondent", data.get("counterparty")),
            ("处理引用|Reference", data.get("reference")),
            ("核实人|Verifier", data.get("actor")),
            ("结论凭证|Evidence", data.get("evidence")),
        ],
    )


@register
class Instructions(Interchange):
    model = RailInstruction
    slug = a.ORDERS
    states = a.STATES
    title = "铁路托运指令 404|Rail instructions 404"
    subtitle = "核准文件并记录交出。按控制号分别追踪 997 和 824。|Verify before hand-off. Reconcile the 997 and 824 independently."
    noun = "指令|Instruction"
    select = ("account", "note", "clerk__user", *REVIEW)
    filters = {
        "customer": ("account__carrier_id", "note__plan__order__shipment__customer_id"),
        "account": "account_id",
        "note": "note_id",
        "shipment": "note__plan__order__shipment_id",
    }
    search = (
        "number",
        "interchange",
        "batch",
        "transaction",
        "note__reference",
        "note__number",
        "external",
        "account__sender",
        "account__carrier__name",
    )
    columns = [
        "指令|Instruction",
        "用途|Usage",
        "单号|Bill",
        "设备|Car",
        "组号|Group",
        "997",
        "824",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            label(x12.ENVS[r.account.usage]),
            r.note.reference,
            r.summary["equipment"],
            r.batch,
            result(r.functional),
            result(r.outcome),
            state(r.state, self.states),
        ]

    def display(self, r):
        info = r.summary
        terms = r.terms
        warnings = [note(LIMIT)]
        if r.account.usage == "T":
            warnings.append(note(TEST, "warn"))
        if terms.get("release"):
            warnings.append(note(RELEASE, "warn"))
        return page(
            group(
                "托运范围|Instruction",
                [
                    ("伙伴约定|Profile", link(r.account, a.ACCOUNTS)),
                    ("用途|Usage", label(x12.ENVS[r.account.usage])),
                    ("版本|Version", x12.PROFILES[r.account.profile]),
                    ("方向|Route", label(billing.ROUTES[info["route"]])),
                    ("指令|Scope", label(billing.ATTACH[info["template"]])),
                    ("运单|Note", link(r.note, c.NOTES)),
                    ("单号|Bill", info["bill"]),
                    ("车号|Car", info["equipment"]),
                    ("STCC", info["stcc"]),
                    ("毛重 kg|Gross kg", info["gross"]),
                    ("申报净重|Reported net", info["net"] + " " + info["unit"]),
                    ("净重 kg|Net kg", info["kg"]),
                    ("计量依据|Weighing", terms["scale"]),
                    (
                        "信封 / 组 / 事务|ISA / GS / ST",
                        " / ".join([r.interchange, r.batch, r.transaction]),
                    ),
                    ("制单|Generated", stamp(r.generated)),
                    ("SHA-256", r.checksum),
                    ("本次授权|Authority", terms["authority"]),
                    ("原产地|Origin", terms.get("origin")),
                    ("代理委托|Broker mandate", terms.get("broker_authority")),
                    ("申报复核|Border review", terms.get("cross_proof")),
                ],
            ),
            handover(r),
            detail(r.notices.all()),
            c.decisions(r),
            segments(r, r.account),
            notes=warnings,
            extra=dict(
                state=r.state,
                usage=r.account.usage,
                checksum=r.checksum,
                route=info["route"],
                functional=r.functional,
                outcome=r.outcome,
            ),
        )

    def downloads(self, r):
        if r.state in ("draft", "rejected", "void"):
            return {}
        title = "测试 404|Test 404" if r.account.usage == "T" else "正式 404|Production 404"
        return {"edi": (title, r.number + "-" + r.account.usage + "-404.edi")}

    def download(self, r, key):
        if r.state == "ready":
            a.compare(r)
        return super().download(r, key)

    @command(
        "review",
        "复核 404 指令|Review 404",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
        help=LIMIT,
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "withdraw",
        "撤回未交指令|Withdraw",
        [proof()],
        when=lambda r: r.state in ("draft", "ready"),
        style="danger",
    )
    def withdraw(self, r, d):
        a.withdraw(self, r, d)

    @command(
        "dispatch",
        "登记 404 交出|Record handoff",
        [c.AT, c.REF, proof("对外交接凭据|Handover evidence")],
        when=lambda r: r.state == "ready",
        style="primary",
        help=LIMIT,
    )
    def dispatch(self, r, d):
        a.dispatch(self, r, d)

    @command(
        "receive",
        "核对 997 或 824|Import 997 or 824",
        [
            edifile("original", "回复原文|Original reply"),
            instant("received", "接收时间|Received"),
            proof("来源与真实性依据|Authenticity evidence"),
        ],
        when=pending,
        style="primary",
        help=LIMIT,
    )
    def receive(self, r, d):
        return a.receive(self, r, d)

    @command(
        "settle",
        "核实异常或另收结论|Resolve exception",
        [choice("decision", "处理结论|Decision", a.DECISIONS), *c.TRACE],
        when=pending,
        roles=LEADS,
        help="仅在差错已核实、承运方另行确认，或有拒绝和取消凭证时办理。|Requires verified error resolution, carrier confirmation or proof of rejection or cancellation.",
    )
    def settle(self, r, d):
        a.settle(self, r, d)


@register
class Advice(Interchange):
    model = RailAdvice
    slug = a.REPLIES
    states = a.REPLY_STATES
    title = "铁路托运回执|Rail advice"
    subtitle = "按原文及交接依据复核功能确认和业务回复。|Verify the source and correlate functional and application responses."
    noun = "回执|Reply"
    select = ("instruction__account", *REVIEW)
    filters = {
        "customer": "instruction__account__carrier_id",
        "instruction": "instruction_id",
        "shipment": "instruction__note__plan__order__shipment_id",
    }
    search = (
        "number",
        "interchange",
        "batch",
        "message",
        "instruction__number",
        "instruction__note__reference",
    )
    columns = [
        "回执|Reply",
        "指令|Instruction",
        "用途|Usage",
        "报文|Message",
        "结果|Response",
        "接收|Received",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.instruction, a.ORDERS),
            label(x12.ENVS[r.instruction.account.usage]),
            r.message,
            result(r.status),
            stamp(r.received),
            state(r.state, self.states),
        ]

    def display(self, r):
        account = r.instruction.account
        return page(
            group(
                "回复核对|Response",
                [
                    ("原指令|Instruction", link(r.instruction, a.ORDERS)),
                    ("约定|Agreement", link(account, a.ACCOUNTS)),
                    ("用途|Usage", label(x12.ENVS[account.usage])),
                    ("类型|Type", r.message),
                    ("回复|Response", result(r.status)),
                    ("本地制单|Local message time", r.facts["created"]),
                    ("接收|Received", stamp(r.received)),
                    (
                        "信封 / 组 / 事务|ISA / GS / ST",
                        " / ".join([r.interchange, r.batch, r.transaction]),
                    ),
                    ("SHA-256", r.checksum),
                ],
            ),
            table(
                "引用|References",
                ["代码|Code", "编号|Ref"],
                [[key, v] for key, v in r.facts.get("references", {}).items()],
            ),
            table("差错和备注|Messages", ["内容|Detail"], [[v] for v in r.facts["messages"]]),
            c.decisions(r),
            segments(r, account),
            notes=[
                note(
                    "功能确认只涉及格式。承运签认、交付和放行各有凭证。|Functional acknowledgement covers format only. Verify acceptance, custody and release separately."
                )
            ],
            extra=dict(state=r.state, status=r.status, message=r.message, checksum=r.checksum),
        )

    def downloads(self, r):
        return {"edi": ("回复原文|Original reply", r.number + "-" + r.message + ".edi")}

    @command(
        "review",
        "复核托运回执|Verify advice",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        a.apply(self, r, d)
