# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.base import Board, command, external, label, page, register, state
from ..boards.forms import area, choice, day, flag, instant, proof, ref, text
from ..boards.freight import JOBS
from ..models import Role, Stage
from ..planning import SNAPSHOT
from ..portal.destinations import CONTACTS, hide, publish
from . import attachments, plans, service
from .common import (
    AGENTS,
    AUDIENCE,
    CHANNELS,
    LANG,
    LIVE,
    PACKS,
    SITES,
    SLUG,
    STAFF,
    STATES,
    TOPICS,
    latest,
)
from .models import DispatchNotice
from .panels import display

PLAN = [
    area(
        "instruction",
        "内部指示（不对外）|Internal request",
        480,
        hint="例如，给代理准备目的港预报。系统会按本票实际进度核对。|For example, prepare an arrival notice. Only verified milestones are used.",
    ),
    choice(
        "language",
        "外发语言|Recipient language",
        {"auto": "按对方资料与收妥记录|Use recipient preferences", **LANG},
        default="auto",
    ),
    ref("site", "指定收件网点（可选）|Recipient site (optional)", SITES, False),
    ref(
        "pack",
        "附电子交单（可选）|Electronic pack (optional)",
        PACKS,
        False,
        hint="须已复核、同票同接收方。请先逐一阅读文件内容。|Use a reviewed pack for this job and party. Inspect each file before attaching.",
    ),
]
CONFIRM = [
    SNAPSHOT,
    proof("通知和附件的对外授权|Recipient and file authority", "authority"),
    area(
        "addition",
        "对外补充（原文附在正文后）|Additional text for recipient",
        1200,
        hint="只写可对外披露的内容。请勿提供内部凭据或他票资料。|This text will be shared. Exclude internal evidence and other jobs.",
    ),
    day("due", "跟进期限|Follow up by"),
    flag("reply", "须跟进收件回执|Require acknowledgment"),
]


def active(*states):
    return lambda n: n.state in states and n.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED)


@register
class Dispatches(Board):
    slug = SLUG
    module = "services"
    title = "客户与代理通知|Customer & agent notices"
    noun = "对外通知|Notice"
    subtitle = "按单票和收件范围拟稿，复核附件，登记真实交付和回执。|Review job facts and attachments, then record handover and replies."
    model = DispatchNotice
    states = STATES
    read = (*STAFF, Role.SALES, Role.AUDITOR)
    write = STAFF
    select = ("shipment__consol", "recipient", "owner__user")
    filters = {
        "shipment": "shipment_id",
        "customer": ("shipment__customer_id", "recipient_id"),
        "consol": "shipment__consol_id",
        "audience": "audience",
        "topic": "topic",
    }
    search = (
        "number",
        "shipment__number",
        "shipment__hbl",
        "shipment__reference",
        "recipient__name",
        "reference",
        "editions__reference",
    )
    columns = (
        "通知|Notice",
        "类型|Type",
        "单票|Job",
        "收件方|Recipient",
        "对象|Audience",
        "版本|Version",
        "跟进期限|Due",
        "发送凭据|Tracking ref.",
        "状态|Status",
    )

    def query(self):
        return super().query().distinct()

    def row(self, n):
        return [
            n.number,
            label(TOPICS[n.topic]),
            external(n.shipment, "shipments"),
            n.recipient.name,
            label(AUDIENCE[n.audience]),
            n.revision,
            n.due,
            n.reference,
            state(n.state, STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待复核|In review", q.filter(state="review").count()),
                ("待重拟|Changes needed", q.filter(state="change").count()),
                ("可交付|Ready", q.filter(state="ready").count()),
                ("等回执|Awaiting", q.filter(state="sent").count()),
                (
                    "跟进已逾期|Overdue",
                    q.filter(state__in=LIVE, due__lt=timezone.localdate()).count(),
                ),
            ]
        )

    def display(self, n):
        return display(self, n)

    def visible(self, n):
        result = super().visible(n)
        if n and n.state in ("review", "ready"):
            v = latest(n)
            if (
                not service.current(n, v)
                or n.state == "review"
                and v.author_id == self.req.member.pk
            ):
                result = [
                    item
                    for item in result
                    if item["code"] not in ("review", "send", "publish", "connect")
                ]
        return result

    def downloads(self, n):
        if self.req.member.role in STAFF and n.state == "ready":
            v = latest(n)
            if service.current(n, v) and attachments.checked_address(v.basis["recipient"]["email"]):
                return {
                    "email": ("下载邮件草稿|Download email draft", f"{n.number}-v{n.revision}.eml")
                }
        return {}

    def download(self, n, key):
        v = latest(n)
        service.verified(n, v)
        return attachments.message(n.shipment, v)

    @command(
        "prepare",
        "拟写通知|Prepare notice",
        [
            ref("shipment", "单票|Shipment", JOBS),
            ref("agent", "指定代理（留空发给委托客户）|Agent (blank for customer)", AGENTS, False),
            choice(
                "topic",
                "通知事项|Topic",
                {"auto": "结合指示和业务节点建议|Suggest by intent and stage", **TOPICS},
                default="auto",
            ),
            *PLAN,
        ],
        create=True,
        preview=True,
        style="ai",
    )
    def prepare(self, n, d):
        return plans.propose(self, n, d)

    @command(
        "new",
        "提交通知复核|Request approval",
        CONFIRM,
        create=True,
        help="将保留正文和收件范围，尚未对外发送。|Save a reviewable edition. No delivery yet.",
    )
    def new(self, n, d):
        return service.prepare(self, n, d)

    def fields(self, n):
        v = latest(n)
        return [
            *PLAN[:2],
            ref("site", "收件网点|Recipient site", SITES, False, default=v.site_id),
            ref(
                "pack",
                "附电子交单|Electronic pack",
                PACKS,
                False,
                default=v.pack_id if v.pack_id and v.pack.state == "ready" else None,
            ),
        ]

    @command(
        "replan",
        "按最新资料重拟|Refresh draft",
        "fields",
        preview=True,
        when=active("review", "change", "ready"),
        help="相同对象、相同事项。若用途已变，请终止旧通知后另拟。|Same recipient and topic. Discontinue this notice if the purpose changed.",
    )
    def replan(self, n, d):
        return plans.propose(self, n, d)

    @command(
        "amend", "提交修订稿|Submit revision", CONFIRM, when=active("review", "change", "ready")
    )
    def amend(self, n, d):
        return service.prepare(self, n, d)

    @command(
        "review",
        "独立复核通知|Verify notice",
        [
            choice(
                "decision",
                "复核结果|Decision",
                {"approve": "核准交付|Approve", "reject": "退回重拟|Return for revision"},
            ),
            proof("正文、收件人与附件核对依据|Recipient, text and file checks"),
        ],
        when=active("review"),
        style="primary",
    )
    def review(self, n, d):
        service.review(self, n, d)

    @command(
        "publish",
        "发布到客户门户|Publish to client portal",
        [
            ref("contact", "核对指定收件人及账号|Named recipient and account", CONTACTS),
            proof("该联系人可取阅本版正文和附件的依据|Authority for this recipient and edition"),
        ],
        when=lambda n: active("ready")(n) and n.audience == "customer",
        help="确认后对方可立即取阅。本次发布将同步交接附件，通知与文件回执分别记录。|Publishes this edition and hands over attachments immediately. Message and document receipts are separate.",
    )
    def publish(self, n, d):
        publish(self.req, n, latest(n), **d)

    @command(
        "hide",
        "停止门户展示|Remove from portal",
        [proof("停止展示依据|Reason to remove access")],
        when=lambda n: (
            n.state in ("sent", "complete", "confirmed")
            and n.editions.filter(
                revision=n.revision, portal__isnull=False, hidden_at=None
            ).exists()
        ),
        style="danger",
        help="阻止后续查看，保留发出记录。已下载的文件无法收回。|Stops new access and retains handover evidence. Earlier downloads cannot be recalled.",
    )
    def hide(self, n, d):
        hide(self.req, n, latest(n), **d)

    def transmission(self, n):
        v = latest(n)
        result = [
            choice(
                "channel",
                "实际渠道|Channel",
                {k: CHANNELS[k] for k in ("email", "platform")},
                default="email"
                if attachments.checked_address(v.basis["recipient"]["email"])
                else "platform",
            ),
            instant("at", "实际交付时间|Handed over at"),
            text("reference", "渠道消息号或交付凭单号|Message or tracking ID"),
            proof("实际发送依据|Handover evidence"),
        ]
        if v.source_id and n.audience == "customer" and v.source.source.startswith("sailing-"):
            result.append(
                flag(
                    "finish",
                    "一并确认已完成本票班期变更通知任务|Also complete the schedule notice task",
                )
            )
        return result

    @command(
        "send",
        "登记通知发出|Record delivery",
        "transmission",
        when=active("ready"),
        style="primary",
        help="核对已发出的版本和实际时间。若含电子清单，将同步登记交接。仍须逐项核对收妥。|Check the actual edition and time. An attached pack will be marked sent. Record item receipts separately.",
    )
    def send(self, n, d):
        d.setdefault("finish", False)
        service.send(self, n, d)

    @command(
        "answer",
        "核对通知回执|Record response",
        [
            choice(
                "kind",
                "通知结果|Reply",
                {
                    "confirm": "确认收到通知|Acknowledged",
                    "bounce": "未送达|Not delivered",
                    "amend": "要求更正|Correction requested",
                },
            ),
            instant("at", "回执时间|Reply time"),
            proof("答复或退回依据|Response evidence"),
        ],
        when=lambda n: n.state in ("sent", "complete"),
        style="primary",
        help="收件确认不会单独核销交单清单。退回涉及附件时须核实原批次。|Acknowledgment does not complete document receipts. Resolve returned attachments on the pack.",
    )
    def answer(self, n, d):
        service.receive(self.req, n, latest(n), **d)

    @command(
        "void",
        "终止通知跟进|Discontinue notice",
        [proof("终止依据及已发版本的处理|Reason and disposition")],
        when=active(*LIVE),
        style="danger",
        help="保留先前版本和交接记录，不撤回已经发出的邮件。|Retains previous editions and receipts. Cannot recall sent mail.",
    )
    def withdraw(self, n, d):
        service.withdraw(self, n, d)
