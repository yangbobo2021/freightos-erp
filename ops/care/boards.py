# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import LEADS, SALES, STAFF, revise
from ..boards.base import Board, command, external, label, link, page, register, state
from ..boards.forms import Lookup, area, choice, count, day, flag, instant, lines, proof, ref, text
from ..boards.freight import JOBS, PARTIES, currency, ensure, money
from ..models import Document, Membership, Role
from . import flow, offers, panels, papers
from .models import ENDED, ServiceCase

PEOPLE = Lookup(
    Membership,
    ("user__username", "user__first_name", "user__last_name"),
    lambda x: " · ".join(filter(None, (x.user.get_full_name(), x.user.get_username()))),
    lambda q, req, c: q.filter(
        active=True, user__is_active=True, role__in=flow.EXECUTORS
    ).select_related("user"),
)
PAPERS = Lookup(
    Document,
    ("number", "filename"),
    lambda x: x.number + " · " + x.filename,
    lambda q, req, c: q.filter(shipment=c.shipment, archived_reason="", reviewed_by__isnull=False),
)
ATTACH = ref("document", "已复核单证|Reviewed job document", PAPERS, False)
NOTES = proof("接洽记录与凭据|Contact notes and evidence", limit=900)
PRICE = [
    area("scope", "面向客户的服务范围|Scope for customer", 900, True),
    day("expiry", "有效期至|Valid through"),
    flag("included", "原约定已包含，不新增收支|Already included, no additional entries"),
    lines(
        "costs",
        "追加收支（按项合计）|Extra amounts per item",
        [
            text("item", "计费项目|Item", 100),
            currency(default="USD"),
            money("sell", "售价|Sell", "0", default="0"),
            ref("provider", "供应商|Supplier", PARTIES, False),
            money("buy", "成本|Buy", "0", default="0"),
        ],
        lo=0,
        hi=30,
    ),
    proof("内部计价依据|Internal basis", limit=500),
]
REPLIES = {
    "accept": "接受|Accept",
    "change": "要求调整|Request revision",
    "decline": "拒绝|Decline",
}


@register
class ServiceCases(Board):
    slug = flow.SLUG
    module = "services"
    model = ServiceCase
    title = "客户服务工单|Customer service"
    noun = "服务工单|Service request"
    subtitle = "处理客户补件、异议与追加服务，复核交付和费用。|Resolve requests and complaints. Confirm extra work and charges."
    read = (*STAFF, Role.AUDITOR)
    write = flow.DESK_ROLES
    states = flow.STATES
    filters = {"customer": "customer_id", "shipment": "shipment_id", "kind": "kind"}
    search = (
        "number",
        "subject",
        "reference",
        "contact",
        "customer__name",
        "shipment__number",
        "shipment__hbl",
    )
    order = ("due_on", "-pk")
    select = ("customer", "shipment", "created_by__user", "portal")
    columns = (
        "编号|Case",
        "类型|Type",
        "客户|Customer",
        "主题|Subject",
        "单票|Shipment",
        "期限|Due",
        "进度|Status",
    )

    def row(self, c):
        return [
            link(c, self.slug),
            label(flow.KIND[c.kind]),
            external(c.customer, "customers", "name"),
            c.subject,
            external(c.shipment, "shipments") if c.shipment_id else "—",
            c.due_on,
            state(c.state, flow.STATES),
        ]

    def overview(self, query):
        counts = query.aggregate(
            active=Count("pk", filter=~Q(state__in=ENDED)),
            late=Count("pk", filter=~Q(state__in=ENDED) & Q(due_on__lt=timezone.localdate())),
            open_issues=Count("pk", filter=Q(state="disputed")),
            waiting=Count("pk", filter=Q(state__in=["sent", "waiting", "delivered", "file"])),
        )
        return page(
            metrics=[
                ("未结工单|Open", counts["active"]),
                ("已过工单跟进日|Past case due date", counts["late"]),
                ("等待客户|Awaiting customer", counts["waiting"]),
                ("返工|Rework", counts["open_issues"]),
            ]
        )

    def display(self, c):
        return panels.display(self, c)

    @command(
        "new",
        "登记客户请求|New service request",
        [
            ref("shipment", "关联单票|Shipment", JOBS, False),
            ref("customer", "客户（已选单票时可留空）|Customer if no shipment", PARTIES, False),
            choice("kind", "请求类型|Request", flow.KIND),
            choice(
                "channel",
                "接洽方式|Channel",
                {k: v for k, v in flow.CHANNEL.items() if k != "portal"},
            ),
            text("reference", "客户请求编号|Customer reference", 120),
            text("contact", "联系人|Contact", 160),
            text("subject", "主题|Subject", 130),
            day("due_on", "跟进期限|Due by"),
            area(
                "request",
                "具体要求（勿填内部价格）|Request, excluding commercial notes",
                1400,
                True,
            ),
        ],
        create=True,
        style="primary",
    )
    def new(self, c, d):
        return flow.start(self, d)

    @command(
        "bind",
        "关联单票|Link shipment",
        [ref("shipment", "单票|Shipment", JOBS), proof()],
        when=lambda c: not c.shipment_id and c.state in ("new", "waiting"),
    )
    def bind(self, c, d):
        flow.bind(self, c, d)

    @command("note", "记录接洽|Log contact", [NOTES, ATTACH], when=lambda c: c.state not in ENDED)
    def note(self, c, d):
        flow.event(self, c, "note", d["evidence"], doc=d["document"])

    @command(
        "share",
        "答复客户|Reply in portal",
        [proof("直接发给客户的消息|Message visible to customer", "message", 900)],
        when=lambda c: c.portal_id and c.state not in ENDED,
        help="消息会显示在原联系人的客户门户中。|This message is visible to the original client contact.",
    )
    def share(self, c, d):
        from ..portal.services import permitted_contact

        permitted_contact(self.req, c)
        flow.event(self, c, "message", c.number, message=d["message"])

    @command(
        "request-file",
        "指定原件补交|Request original file",
        [
            choice("kind", "所需文件|Required document", papers.KINDS),
            day("due", "交件期限|Submission due"),
            area("message", "对客补件要求|Instructions visible to customer", 600, True),
        ],
        roles=papers.STAFF,
        when=lambda c: c.portal_id and c.shipment_id and c.state == "new",
        help="向工单原联系人请求一份文件，须已授权本票单证。|Ask the original contact for one file. Document access is required.",
    )
    def request_file(self, c, d):
        from ..portal.desk import CustomerFiles
        from ..portal.services import permitted_contact

        permitted_contact(self.req, c)
        r = CustomerFiles(self.req).request_file(
            dict(d, shipment=c.shipment, access=c.portal), case=c
        )
        return papers.SLUG, r

    def check_fields(self, c):
        return papers.inputs(c)

    @command(
        "file-check",
        "核对补件结果|Confirm document review",
        "check_fields",
        roles=papers.STAFF,
        when=lambda c: c.state == "filing",
        style="primary",
        help="复核单证后恢复办理。已归档原件只登记退回，需另补原件。|Resume after review. Archived files need replacement.",
    )
    def file_check(self, c, d):
        papers.finish(self, c, d)

    def ask_fields(self, c):
        prompt = (
            proof("发给客户的补充问题|Question visible in the portal", limit=900)
            if c.portal_id
            else NOTES
        )
        return [prompt, day("due_on", "补件期限|Reply due")]

    @command(
        "ask",
        "请求补件|Request information",
        "ask_fields",
        when=lambda c: c.state == "new",
    )
    def ask(self, c, d):
        ensure(d["due_on"] >= timezone.localdate(), "请填写未过期的补件期限。")
        if c.portal_id:
            from ..portal.services import permitted_contact

            permitted_contact(self.req, c)
        flow.move(
            self,
            c,
            "waiting",
            "ask",
            d["evidence"],
            attrs={"due_on": d["due_on"]},
            message=d["evidence"] if c.portal_id else "",
        )

    @command(
        "reply",
        "登记客户补件|Record response",
        [NOTES, ATTACH],
        when=lambda c: not c.portal_id and c.state == "waiting",
        style="primary",
    )
    def reply(self, c, d):
        flow.move(self, c, "new", "reply", d["evidence"], doc=d["document"])

    @command(
        "pricing",
        "交销售核价|Request pricing",
        [proof("转交说明|Handoff reference")],
        when=lambda c: c.kind == "extra" and c.state == "new" and c.shipment_id,
        style="primary",
    )
    def pricing(self, c, d):
        flow.move(self, c, "pricing", "pricing", d["evidence"])

    @command(
        "price",
        "提交服务报价|Submit service offer",
        PRICE,
        roles=SALES,
        when=lambda c: c.state == "pricing",
        style="primary",
        help="给客户的确认稿只会列出服务范围和正数售价。成本行必须指定供应商。|Only the scope and positive sale amounts appear on the customer copy. Identify suppliers on cost lines.",
    )
    def price(self, c, d):
        offers.prepare(self, c, d)

    @command(
        "review",
        "复核服务报价|Review service offer",
        [
            choice(
                "decision", "结论|Decision", {"approve": "批准|Approve", "return": "退补|Return"}
            ),
            proof("复核意见|Review notes"),
        ],
        roles=LEADS,
        when=lambda c: c.state == "review",
        style="primary",
    )
    def review(self, c, d):
        offers.review(self, c, d)

    @command(
        "amend",
        "撤回改价|Withdraw to revise",
        [proof("失效通知与改价依据|Withdrawal and revision evidence")],
        roles=SALES,
        when=lambda c: c.state in ("review", "ready", "sent"),
    )
    def amend(self, c, d):
        offers.change(self, c, d)

    @command(
        "publish",
        "发布追加报价|Publish service offer",
        [proof("内部核对依据|Internal release evidence")],
        roles=SALES,
        when=lambda c: bool(c.portal_id) and c.state == "ready",
        style="primary",
        help="发布后指定联系人可在原工单按此版本回复。|Release the reviewed version for a decision by the original customer contact.",
    )
    def publish(self, c, d):
        from ..portal.services import publish

        publish(self, c, d["evidence"])

    @command(
        "send",
        "登记报价送达|Record delivery of offer",
        [text("recipient", "收件人|Recipient", 240), proof("送达凭据|Delivery evidence")],
        roles=SALES,
        when=lambda c: not c.portal_id and c.state == "ready",
        style="primary",
        help="请先通过授权渠道交付确认稿，再记录实际送达情况。|Deliver through an approved channel before recording receipt here.",
    )
    def send(self, c, d):
        offers.deliver(self, c, d)

    @command(
        "answer",
        "登记客户选择|Record customer decision",
        [
            count("revision", "客户确认的版本号|Confirmed revision"),
            choice("decision", "客户选择|Decision", REPLIES),
            proof("客户回执|Customer evidence"),
        ],
        roles=SALES,
        when=lambda c: not c.portal_id and c.state == "sent",
        style="primary",
    )
    def answer(self, c, d):
        offers.answer(self, c, d)

    @command(
        "start",
        "安排办理|Assign work",
        [
            ref("operator", "承办人|Assignee", PEOPLE),
            day("due_on", "交付期限|Delivery due"),
            proof("作业要求与依据|Instructions and evidence", limit=900),
        ],
        when=lambda c: (
            c.state in ("accepted", "disputed") or c.state == "new" and c.kind != "extra"
        ),
        style="primary",
    )
    def start(self, c, d):
        flow.assign(self, c, d)

    def result_fields(self, c):
        fields = [
            instant("at", "实际交付时间|Delivered at"),
            proof("内部履约及交付凭据|Internal result and evidence", limit=900),
            ATTACH,
        ]
        if c.portal_id:
            fields.append(proof("发给客户的办理结果|Result visible in portal", "message", 900))
        return fields

    @command(
        "deliver",
        "登记办理结果|Record completion",
        "result_fields",
        roles=flow.EXECUTORS,
        when=lambda c: c.state == "working",
        style="primary",
    )
    def deliver(self, c, d):
        if c.portal_id:
            from ..portal.services import permitted_contact

            permitted_contact(self.req, c)
        flow.delivery(self, c, d)

    @command(
        "verify",
        "复核门户验收|Verify customer receipt",
        [proof("内部验收核对依据|Internal receipt evidence", limit=900)],
        when=lambda c: bool(c.portal_id) and c.state == "confirming",
        style="primary",
        help="追加服务须由承办人以外的人员复核，按客户同意的价格生成预估。|Extra services require separate verification and create estimates at approved prices.",
    )
    def verify(self, c, d):
        ensure(
            c.history.filter(
                portal_id=c.portal_id, kind="client_accept", created_at__gte=c.delivered_at
            ).exists(),
            "需先取得本次交付的验收凭据。",
        )
        flow.acknowledge(self, c, dict(decision="accept", **d))

    @command(
        "finish",
        "核对客户验收|Review acknowledgement",
        [
            choice(
                "decision",
                "客户反馈|Customer response",
                {"accept": "确认结果|Accept", "dispute": "提出异议|Dispute"},
            ),
            proof("客户验收或异议凭据|Customer evidence", limit=900),
        ],
        when=lambda c: not c.portal_id and c.state == "delivered",
        style="primary",
        help="确认已履约的追加服务会生成预估费用。异议进入返工，不会重复计费。|Acknowledged extra work creates estimates. Disputes go back to operations.",
    )
    def finish(self, c, d):
        flow.acknowledge(self, c, d)

    @command(
        "void",
        "撤回工单|Withdraw request",
        [
            proof("客户撤回依据|Customer withdrawal evidence"),
            area(
                "release", "已受理服务的撤销与供应商解约凭据|Release of accepted obligations", 500
            ),
        ],
        roles=LEADS,
        when=lambda c: c.state not in (*ENDED, "file", "receipt"),
        style="danger",
    )
    def void(self, c, d):
        if c.kind == "extra" and c.revision:
            v = offers.current(c)
            if v.state == "accepted" and not d["release"]:
                raise ValidationError("请先核实客户与供应商的撤销凭据。")
            revise(v, state="void")
        flow.move(self, c, "void", "void", d["evidence"], release=d["release"])
