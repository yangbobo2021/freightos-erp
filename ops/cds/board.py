# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256

from django.db.models import Exists, OuterRef

from ..access import LEADS, Conflict
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, flag, proof, ref, text, xmlfile
from ..borders.models import Filing
from ..borders.policy import FILINGS
from ..controls.registers import REVIEW
from ..tariff.books import CustomsBoard
from . import declaration, staging
from . import transport as delivery
from .models import ACTIVE, CDSTransmission
from .releases import REVISION


def selectable(q, req, obj):
    existing = CDSTransmission.objects.filter(filing=OuterRef("pk"), state__in=ACTIVE)
    return q.filter(
        ~Exists(existing), state="approved", entry__jurisdiction="GB", profile__channel="gateway"
    ).select_related("profile", "entry__shipment", "revision", "workspace")


SOURCE = ref(
    "filing",
    "英国申报交接|UK filing",
    Lookup(
        Filing,
        ("number", "entry__shipment__number", "entry__party"),
        lambda f: f.number + " · " + f.entry.shipment.number + " · " + f.entry.party,
        selectable,
    ),
)
CAUTION = "仅为初次申报的工作底稿。请按实际授权和当地规范核对运输、包装、许可、税费与补充字段。校验和复核都不会发出报文。|Initial working draft. Verify mandate, conveyance, packaging, permits, duties and local details. Validation and approval never send."


def links(f):
    rows = list(f.cds_transmissions.defer("xml").order_by("-pk")[:15])
    if rows:
        return table(
            "英国 CDS 接口|UK submissions",
            ["记录|Message", "版本|API", "LRN", "状态|Status"],
            [
                [link(m, staging.SLUG), m.api_version, m.lrn, state(m.state, staging.STATES)]
                for m in rows
            ],
        )
    return None


@register
class CDSBoard(CustomsBoard):
    model = CDSTransmission
    slug = staging.SLUG
    title = "英国 CDS 报文|UK CDS messages"
    noun = "报文|Message"
    subtitle = "核对本地字段与初次申报 XML，独立复核后交由获授权的传输服务递交。|Reconcile the initial filing and review before an authorized transmission."
    states = staging.STATES
    columns = [
        "报文|Message",
        "交接|Filing",
        "环境|Environment",
        "版本|Version",
        "LRN",
        "申报人|Declarant",
        "行数|Items",
        "状态|Status",
    ]
    search = ("number", "filing__number", "filing__entry__shipment__number", "lrn", "conversation")
    filters = {
        "shipment": "filing__entry__shipment_id",
        "customer": "filing__entry__shipment__customer_id",
        "consol": "filing__entry__shipment__consol_id",
        "filing": "filing_id",
    }
    select = (
        "workspace",
        "filing__entry__shipment",
        "filing__revision",
        "filing__profile",
        "author__user",
        "reviewer__user",
    )

    def query(self):
        return super().query().defer("xml")

    def row(self, m):
        return [
            link(m, self.slug),
            link(m.filing, FILINGS),
            label(staging.ENVIRONMENTS[m.environment]),
            m.api_version,
            m.lrn,
            m.facts["declarant"],
            m.facts["items"],
            state(m.state, self.states),
        ]

    def overview(self, q):
        return page(
            notes=[note(CAUTION)],
            metrics=[
                ("待复核|Review", q.filter(state="draft").count()),
                ("待发送|Approved", q.filter(state="approved").count()),
                ("需核实|Investigate", q.filter(state__in=("sending", "uncertain")).count()),
            ],
        )

    def transport(self, m):
        from .inbox import HEADERS, summary

        if not m.started_at:
            return []
        return [
            table(
                "通知|Notifications",
                HEADERS,
                [summary(n) for n in m.notices.defer("xml").order_by("-pk")[:30]],
            ),
            group(
                "传输与接收|Transmission",
                [
                    ("开始|Started", stamp(m.started_at)),
                    ("答复|Finished", stamp(m.finished_at)),
                    ("HTTP", m.http_status or ""),
                    ("外部会话|Conversation", m.conversation),
                    ("答复摘要|Response digest", m.response_digest),
                    ("通道核实|Reconciliation", m.resolution),
                ],
            ),
        ]

    @command(
        "reconcile",
        "核实传输结果|Resolve uncertain submission",
        [
            choice(
                "outcome",
                "实查结果|Confirmed outcome",
                {
                    "received": "渠道已收到|Receipt verified",
                    "absent": "渠道确认没有递交|Confirmed absent",
                },
            ),
            text("conversation", "实际会话号|Actual conversation ID", 64, False),
            proof("渠道查询凭据|Channel verification"),
        ],
        roles=LEADS,
        when=delivery.available,
        help="请先核查外部记录。仅在确认未递交后才可重建。|Check external records. Only re-stage after verified absence.",
    )
    def reconcile(self, m, d):
        delivery.reconcile(self, m, d)

    def display(self, m):
        f = m.filing
        return page(
            group(
                "报文核对|Reconciliation",
                [
                    ("所属单票|Shipment", external(f.entry.shipment, "shipments")),
                    ("交接|Filing", link(f, FILINGS)),
                    ("接口环境|Environment", label(staging.ENVIRONMENTS[m.environment])),
                    ("接口版本|API version", m.api_version),
                    ("LRN", m.lrn),
                    ("申报类别|Type", m.facts["type_code"]),
                    ("申报人|Declarant", m.facts["declarant"]),
                    ("进出口商|Trader", m.facts["trader"]),
                    ("商品行|Items", m.facts["items"]),
                    ("币种|Currencies", ", ".join(m.facts["currency"])),
                    ("总毛重 kg|Gross kg", m.facts["gross"]),
                    ("XML SHA-256", m.checksum),
                    ("业务校验摘要|Contract digest", m.contract),
                ],
            ),
            *self.transport(m),
            group(
                "复核与授权|Review",
                [
                    ("经办|Author", m.author.user.username),
                    ("经办检查|Basis", m.evidence),
                    ("复核|Reviewer", m.reviewer.user.username if m.reviewer else ""),
                    ("核准|Reviewed", stamp(m.reviewed_at)),
                    ("复核依据|Decision", m.decision),
                    ("说明|Remark", m.reason),
                ],
            ),
            notes=[note(CAUTION)],
            extra={
                "state": m.state,
                "checksum": m.checksum,
                "facts": m.facts,
                "environment": m.environment,
                "conversation": m.conversation,
            },
        )

    def downloads(self, m):
        if self.req.member.role in self.write:
            return {"xml": ("下载原始 XML|Download exact XML", m.number + ".xml")}
        return {}

    def download(self, m, key):
        data = m.xml.encode()
        if sha256(data).hexdigest() != m.checksum:
            raise Conflict("原始报文摘要不符。")
        return data, "application/xml"

    def source(self, obj):
        return [
            SOURCE,
            choice(
                "api_version",
                "接口版本|API version",
                staging.VERSIONS if self.ws.training else {"1.0": "1.0"},
                default="1.0",
            ),
        ]

    def input_fields(self, obj):
        return [
            *self.source(obj),
            xmlfile("xml", "报文文件|Declaration XML"),
            proof("当地资料、委托与全部内容核对依据|Mandate and local verification"),
        ]

    @command(
        "plan", "按申报起草|Draft from filing", "source", create=True, preview=True, style="ai"
    )
    def plan(self, obj, d):
        f = d["filing"]
        xml = declaration.draft(f)
        return suggestions(
            "new",
            [
                option(
                    f.number + " · " + d["api_version"],
                    CAUTION,
                    {"filing": f.pk, "api_version": d["api_version"], "xml": xml},
                    [
                        group(
                            "起草范围|Drafted fields",
                            [
                                ("交接|Filing", link(f, FILINGS)),
                                ("LRN", f.payload["local"]["header"]["LRN"]),
                                (
                                    "环境|Environment",
                                    label(staging.ENVIRONMENTS[staging.environment(self.ws)]),
                                ),
                                ("官方模式版本|Schema revision", REVISION),
                            ],
                        )
                    ],
                )
            ],
            CAUTION,
        )

    @command(
        "new",
        "核验报文并送审|Validate and stage",
        "input_fields",
        create=True,
        style="primary",
        help=CAUTION,
    )
    def new(self, obj, d):
        return staging.create(self, d)

    @command(
        "review",
        "复核报文|Review message",
        [
            choice("decision", "结论|Decision", REVIEW),
            flag(
                "confirmed",
                "已逐项核实申报内容、准入及发送授权|Checked every item, eligibility and authority to transmit",
            ),
            proof(),
        ],
        roles=LEADS,
        when=lambda m: m.state == "draft",
        style="primary",
        help=CAUTION,
    )
    def review(self, m, d):
        staging.review(self, m, d)

    @command(
        "recall",
        "撤回报文|Recall message",
        [proof()],
        when=lambda m: m.state in ("approved", "draft"),
        style="danger",
    )
    def recall(self, m, d):
        staging.recall(self, m, d)
