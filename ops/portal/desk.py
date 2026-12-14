# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Client-supplied paperwork awaiting a staff disposition."""

from django.utils import timezone

from ..access import OPERATIONS, revise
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
from ..boards.forms import Lookup, area, choice, day, proof, ref
from ..boards.freight import JOBS, ensure
from ..extraction import extract
from ..models import Role
from .destinations import named
from .models import ClientAccess, PaperRequest
from .submissions import KINDS, PENDING, SLUG, STATES, checked, decide, distinct, follow

RIGHTS = (*OPERATIONS, Role.SERVICE, Role.CUSTOMS)
CONTACTS = Lookup(
    ClientAccess,
    ("contact", "username", "customer__name", "number"),
    lambda r: f"{r.customer.name} · {r.contact} · {r.username}",
    lambda q, req, obj: q.filter(
        state="active",
        permissions__icontains='"documents"',
        until__gte=timezone.localdate(),
        customer__active=True,
    ).select_related("customer"),
)
FIELDS = {
    "origin": "起运地|Origin",
    "destination": "目的地|Destination",
    "packages": "件数|Packages",
    "weight": "毛重 kg|Gross kg",
    "volume": "体积 m³|Volume m³",
    "hbl": "分单号|House bill",
    "goods": "品名|Goods",
}


@register
class CustomerFiles(Board):
    slug = SLUG
    title = "客户补件|Client submissions"
    noun = "文件交接|File exchange"
    subtitle = "按单票接收原件并核对，确认后转入单证复核。|Receive originals and pass them to document review."
    module = "services"
    read = (*RIGHTS, Role.AUDITOR)
    write = RIGHTS
    model = PaperRequest
    select = ("access__customer", "shipment", "owner__user", "case")
    states = STATES
    columns = (
        "交接号|Ref.",
        "单票|Shipment",
        "客户|Customer",
        "联系人|Contact",
        "类型|Kind",
        "期限|Due",
        "版本|Version",
        "状态|Status",
    )
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
        "kind": "kind",
    }
    search = (
        "number",
        "case__number",
        "shipment__number",
        "shipment__hbl",
        "shipment__reference",
        "access__contact",
        "access__customer__name",
        "issues__filename",
    )

    def query(self):
        return super().query().distinct()

    def row(self, r):
        return [
            r.number,
            external(r.shipment, "shipments"),
            r.access.customer.name,
            r.access.contact,
            label(KINDS[r.kind]),
            r.due,
            r.revision,
            state(r.state, STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("等客户交件|Requested", q.filter(state="requested").count()),
                ("待核收|In review", q.filter(state="received").count()),
                ("待补正|Correction needed", q.filter(state="change").count()),
                ("逾期|Overdue", q.filter(state__in=PENDING, due__lt=timezone.localdate()).count()),
            ]
        )

    def downloads(self, r):
        if self.req.member.role not in RIGHTS:
            return {}
        return {
            str(v): ("下载原件 V" + str(v) + "|Original V" + str(v), name)
            for v, name in r.issues.values_list("revision", "filename")
        }

    def download(self, r, key):
        return checked(r.issues.get(revision=int(key))), "application/octet-stream"

    def display(self, r):
        current = r.issues.filter(revision=r.revision).first()
        issues = (
            r.issues.defer("data", "text")
            .select_related("document", "decided_by__user")
            .defer("document__data", "document__text")
        )
        parts = [
            group(
                "补件要求|Request",
                [
                    ("单票|Shipment", external(r.shipment, "shipments")),
                    (
                        "服务工单|Service request",
                        link(r.case, "service-cases") if r.case_id else "—",
                    ),
                    ("客户|Customer", r.access.customer.name),
                    ("指定联系人|Contact", r.access.contact + " · " + r.access.username),
                    ("文件类型|Kind", label(KINDS[r.kind])),
                    ("补件期限|Due", r.due),
                    ("对客要求|Request", r.message),
                    ("终止依据|Closure", r.closure),
                ],
            )
        ]
        notices = []
        if current:
            if current.document_id:
                parts.append(
                    group(
                        "核收结果|Intake",
                        [("已收文件|Original", external(current.document, "documents"))],
                    )
                )
            if r.state == "received":
                values = extract(current.text)
                parts.append(
                    table(
                        "提取结果与单票|Extracted vs recorded",
                        ["字段|Field", "客户文件|Submitted", "本票|Shipment"],
                        [
                            [label(title), values[k], getattr(r.shipment, k)]
                            for k, title in FIELDS.items()
                            if values.get(k)
                        ],
                        "请下载并核实原件。|Check the original file.",
                    )
                )
                notices.append(
                    note(
                        "本文件由客户提供。请核实文件来源与内容。核收只会建立待复核单证。|Customer submission. Check its source and content. Acceptance creates a document awaiting review.",
                        "warning",
                    )
                )
        parts.append(
            table(
                "文件版本与回执|Submissions and receipts",
                [
                    "版本|Version",
                    "交件时间|Submitted",
                    "原件|File",
                    "说明|Comment",
                    "经办|Reviewed by",
                    "回复|Reply",
                    "时间|When",
                    "SHA-256",
                ],
                [
                    [
                        x.revision,
                        stamp(x.created_at),
                        x.filename,
                        x.note,
                        x.decided_by.user.username if x.decided_by_id else "",
                        x.reply,
                        stamp(x.decided_at),
                        x.checksum,
                    ]
                    for x in issues
                ],
            )
        )
        return page(
            *parts,
            notes=notices,
            extra=dict(
                state=r.state,
                revision=r.revision,
                document=current.document_id if current else None,
            ),
        )

    @command(
        "new",
        "请求客户补件|Request document",
        [
            ref("shipment", "单票|Shipment", JOBS),
            ref("access", "单票客户及联系人|Shipment customer and contact", CONTACTS),
            choice("kind", "需要的文件|Document", KINDS),
            day("due", "交件期限|Due"),
            area("message", "客户可见的补件要求|Instructions visible to client", 600, True),
        ],
        create=True,
        help="提交后，指定联系人可在门户看到此请求。|The named recipient can see this request immediately.",
    )
    def new(self, _, d):
        return self.request_file(d)

    def request_file(self, d, case=None):
        j = d["shipment"]
        access = d["access"]
        ensure(
            named(
                ClientAccess.objects.filter(workspace=self.ws),
                self.req,
                j.customer,
                j,
                ("track", "documents"),
            )
            .filter(pk=access.pk)
            .exists(),
            "请指定获准查阅本票及提交文件的客户联系人。",
        )
        ensure(d["due"] >= timezone.localdate(), "请核对补件期限。")
        distinct(j, access, d["kind"])
        r = self.add(PaperRequest, "CP", owner=self.req.member, case=case, **d)
        follow(self.req, r)
        return r

    @command(
        "receive",
        "核收客户文件|Check submission",
        [
            choice(
                "decision",
                "处理结果|Decision",
                {
                    "accept": "转入单证复核|Pass to document review",
                    "return": "退回补正|Request correction",
                },
            ),
            proof(
                "客户可见的回执或补正说明|Receipt or correction visible to client", key="message"
            ),
        ],
        when=lambda r: r.state == "received",
        style="primary",
    )
    def receive(self, r, d):
        decide(self.req, r, **d)

    @command(
        "void",
        "终止补件|Discontinue request",
        [proof("客户可见的终止原因|Closure visible to client")],
        when=lambda r: r.state in PENDING,
        style="danger",
    )
    def void(self, r, d):
        revise(
            r,
            closed_by=self.req.member,
            closure=d["evidence"],
            closed_at=timezone.now(),
            state="void",
        )
        follow(self.req, r)
