# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS, revise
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
from ..boards.forms import Lookup, area, choice, count, instant, number, proof, ref, text
from ..boards.freight import amount_text, ensure, lane
from ..controls.registers import REVIEW
from ..models import Consol
from ..tariff.books import CustomsBoard
from . import filing as service
from . import reconciliation as reconcile
from .catalog import CAUTION, POINTS, REPORTS, RULES, applicable
from .guards import HEADER, deadline, local
from .models import AdvancePolicy, CargoReport, ReportAction, ReportPart

CONSOL = ref(
    "consol",
    "集运主单|Consolidation",
    Lookup(
        Consol,
        ("number", "mbl", "carrier", "voyage", "destination"),
        lambda c: f"{c.mbl} · {c.number} · {lane(c)}",
    ),
)
POLICY = ref(
    "policy",
    "报送规则|Reporting rule",
    Lookup(
        AdvancePolicy,
        ("number", "code", "jurisdiction", "scheme"),
        lambda p: f"{p.code} · {p.edition} · {p.authority}",
        {"state": "active"},
    ),
)
DATE = instant("scheduled", "预计节点时刻|Scheduled checkpoint")
HEAD = [
    DATE,
    text("reference", "报送参考号|Filing reference"),
    text("filer", "责任方|Filer", 160),
    text("identifier", "责任方标识|Filer identifier", 80),
    text("office", "受理机关代码|Receiving office", 80),
    count("packages", "主单件数|Master pieces"),
    number("gross", "主单毛重 kg|Master gross kg"),
    proof("主单资料和预计时间依据|Master and schedule evidence"),
]
RECALL = "请先核实外部撤回、更正或作废资料。此处只更新内部追踪。|Reconcile external cancellation or correction first. Updates internal tracking only."


def header(board, r, c, p, d):
    d["cutoff"] = deadline(c, p, d["scheduled"])
    existing = board.query().exclude(state="void")
    if r:
        existing = existing.exclude(pk=r.pk)
    ensure(not existing.filter(reference__iexact=d["reference"]).exists(), "报送参考号已使用。")
    ensure(not existing.filter(consol=c, policy=p).exists(), "已存在该主单的同规则预报。")


def offered(r):
    return r.state == "draft"


def parts(r):
    return ReportPart.objects.filter(
        revision__report=r, revision__edition=r.edition
    ).select_related("shipment")


@register
class Reports(CustomsBoard):
    slug = REPORTS
    model = CargoReport
    title = "装运与抵达前舱单|Advance cargo reports"
    subtitle = "按主分单交接申报，追踪核对、时限、逐份回执及更正。|Reconcile bills, allocate filings and check deadlines, receipts and amendments."
    noun = "预报舱单|Cargo report"
    columns = [
        "编号|Report",
        "主单|Master",
        "规则|Policy",
        "责任方|Filer",
        "参考|Reference",
        "截止时间|Due by",
        "版本|Revision",
        "状态|State",
    ]
    states = service.STATES
    select = ("policy", "consol", "author__user", "editor__user", "confirmed_by__user")
    filters = {
        "consol": "consol_id",
        "shipment": "houses__shipment_id",
        "policy": "policy_id",
        "customer": "houses__shipment__customer_id",
    }
    search = (
        "number",
        "reference",
        "consol__mbl",
        "policy__code",
        "identifier",
        "filer",
        "houses__reference",
        "houses__shipment__hbl",
        "versions__parts__reference",
    )
    order = ("cutoff", "-pk")

    def row(self, r):
        return [
            link(r, self.slug),
            external(r.consol, "consols", "mbl"),
            link(r.policy, RULES, "code"),
            r.filer,
            r.reference,
            stamp(r.cutoff),
            r.edition,
            state(r.state, self.states),
        ]

    def overview(self, q):
        pending = q.exclude(state__in=["completed", "void"])
        return page(
            metrics=[
                ("待办|Pending", pending.count()),
                ("超期|Past deadline", pending.filter(cutoff__lte=timezone.now()).count()),
                ("待处理回执|Exceptions", q.filter(state__in=["held", "refused"]).count()),
            ],
            notes=[note(CAUTION)],
        )

    def display(self, r):
        all_parts = list(
            ReportPart.objects.filter(revision__report=r)
            .select_related("revision", "shipment")
            .order_by("-revision__edition", "pk")
        )
        history = (
            ReportAction.objects.filter(part__revision__report=r)
            .select_related("actor__user", "part__revision")
            .order_by("-pk")
        )
        notes = []
        if r.cutoff <= timezone.now() and r.state not in ("completed", "void"):
            notes.append(
                note(
                    "已过办理期限。请先核对报送时效和补救依据。|Past deadline. Check actual filing time and evidence.",
                    "warning",
                )
            )
        if r.state == "accepted":
            notes.append(
                note(
                    "收到回执后仍须独立核实是否允许作业。|Independently verify permission to proceed."
                )
            )
        return page(
            group(
                "舱单|Reporting",
                list(zip(self.columns, self.row(r), strict=True))
                + [
                    ("流转|Lane", lane(r.consol)),
                    ("承运人|Carrier", r.consol.carrier),
                    ("班次|Service", r.consol.voyage),
                    ("责任方标识|Filer ID", r.identifier),
                    ("受理机关代码|Office", r.office),
                    ("件数|Pieces", r.packages),
                    ("毛重 kg|Gross kg", amount_text(r.gross)),
                    ("要求|Point", label(POINTS[r.policy.stage])),
                    ("预计|Expected", stamp(r.scheduled)),
                    (
                        "当地截止|Local deadline",
                        r.cutoff.astimezone(ZoneInfo(r.policy.zone)).isoformat(),
                    ),
                    ("经办|Prepared by", r.editor.user.username),
                    ("依据|Evidence", r.evidence),
                    ("退改|Revision", r.reason),
                    ("差异核实|Reconciliation", r.correction),
                    ("清单 SHA-256|List SHA-256", r.proposal.get("sha256", "")),
                    ("核实人|Verifier", r.confirmed_by.user.username if r.confirmed_by else ""),
                    ("实际允许时间|Permitted from", stamp(r.permitted_at)),
                    ("核实依据|Verification", r.confirmation),
                ],
            ),
            table(
                "分票|Houses",
                [
                    "单票|Shipment",
                    "提运单|Bill",
                    "参考号|Reference",
                    "责任方|Filer",
                    "标识|ID",
                    "关联申报|Link key",
                    "发货人地址|Shipper",
                    "收货人地址|Consignee",
                    "通知方|Notify",
                ],
                [
                    [
                        external(h.shipment, "shipments"),
                        reconcile.bill(h.shipment, r.consol),
                        h.reference,
                        h.filer,
                        h.identifier,
                        h.link_key,
                        h.shipper_address,
                        h.consignee_address,
                        h.party,
                    ]
                    for h in r.houses.select_related("shipment")
                ],
            ),
            reconcile.explain(r.proposal) if r.proposal else None,
            table(
                "逐份报送|Filings",
                [
                    "版本|Revision",
                    "范围|Scope",
                    "运单|Bill",
                    "单票|Shipment",
                    "责任方|Filer",
                    "外部编号|Reference",
                    "递交|Sent",
                    "受理|Accepted",
                    "状态|Status",
                ],
                [
                    [
                        p.revision.edition,
                        label(service.SCOPES[p.scope]),
                        p.bill,
                        external(p.shipment, "shipments") if p.shipment_id else "",
                        p.filer,
                        p.reference,
                        stamp(p.sent),
                        stamp(p.accepted),
                        state(p.state, service.PART_STATES),
                    ]
                    for p in all_parts
                ],
            ),
            table(
                "回执|Messages",
                [
                    "版本|Revision",
                    "范围|Scope",
                    "运单|Bill",
                    "事件|Event",
                    "时间|At",
                    "消息|Message",
                    "凭据|Evidence",
                    "说明|Explanation",
                    "经办|By",
                ],
                [
                    [
                        x.part.revision.edition,
                        label(service.SCOPES[x.part.scope]),
                        x.part.bill,
                        state(x.kind, service.PART_STATES),
                        stamp(x.at),
                        x.message,
                        x.evidence,
                        x.explanation,
                        x.actor.user.username,
                    ]
                    for x in history
                ],
            ),
            table(
                "历次核验|Review history",
                [
                    "版|Revision",
                    "状态|State",
                    "送审|Submitted",
                    "复核|Reviewer",
                    "结论|Decision",
                    "许可核实|Permission",
                    "退改|Amendment",
                    "SHA-256",
                ],
                [
                    [
                        v.edition,
                        state(v.state, self.states),
                        v.author.user.username + " · " + v.evidence,
                        v.reviewer.user.username if v.reviewer_id else "",
                        v.decision,
                        " / ".join(
                            x["actor"] + " · " + x["at"] + " · " + x["evidence"]
                            for x in v.confirmation
                        ),
                        v.reason,
                        v.digest,
                    ]
                    for v in r.versions.select_related("reviewer__user", "author__user")
                ],
            ),
            notes=notes,
            extra=dict(
                state=r.state,
                cutoff=r.cutoff,
                edition=r.edition,
                parts=[
                    dict(id=p.pk, scope=p.scope, bill=p.bill, state=p.state)
                    for p in all_parts
                    if p.revision.edition == r.edition
                ],
            ),
        )

    def downloads(self, r):
        if r.state not in service.ACTIVE or r.state == "refused":
            return {}
        return {
            f"p{p.pk}": (
                [f"{t} · {p.bill} · JSON" for t in service.SCOPES[p.scope].split("|")],
                f"{r.number}-{r.edition}-{p.scope}-{p.pk}.json",
            )
            for p in parts(r)
        }

    def download(self, r, key):
        return service.exchange(r, key)

    @command(
        "plan",
        "检索预报要求|Find obligations",
        [CONSOL, DATE],
        create=True,
        preview=True,
        style="primary",
        help=CAUTION,
    )
    def plan(self, r, d):
        c, t = d["consol"], d["scheduled"]
        choices = []
        jobs = reconcile.jobs(c)
        for p in AdvancePolicy.objects.filter(
            applicable(c), workspace=self.ws, state="active"
        ).order_by("-mandatory", "-lead"):
            if not p.valid_from <= local(t, p) <= p.valid_until:
                continue
            due = deadline(c, p, t)
            choices.append(
                option(
                    [f"{p.code} · {z}" for z in POINTS[p.stage].split("|")],
                    [p.authority] * 2,
                    dict(
                        consol=c.pk,
                        policy=p.pk,
                        scheduled=t,
                        packages=sum(j.packages for j in jobs),
                        gross=amount_text(sum(j.weight for j in jobs)),
                    ),
                    [
                        group(
                            "时限|Deadline",
                            [
                                ("预计|Scheduled", stamp(t)),
                                ("办理期限|Submit by", stamp(due)),
                                ("依据|Source", p.source),
                            ],
                        )
                    ],
                    "强制|Required" if p.mandatory else "适用时办理|If applicable",
                )
            )
        return suggestions(
            "new",
            choices,
            "请逐一确认适用规则，多个强制节点须分别办理。|Check each obligation and prepare every applicable filing.",
        )

    @command("new", "建立预报|New report", [CONSOL, POLICY, *HEAD], create=True)
    def new(self, r, d):
        header(self, None, d["consol"], d["policy"], d)
        r = self.add(CargoReport, "ACR", author=self.req.member, editor=self.req.member, **d)
        service.task(self, r)
        return r

    def head(self, r):
        from dataclasses import replace

        return [
            replace(f, default=getattr(r, f.key)) if f.key in (*HEADER, "scheduled") else f
            for f in HEAD
        ]

    @command("update", "调整主单资料|Edit header", "head", when=offered)
    def update(self, r, d):
        header(self, r, r.consol, r.policy, d)
        revise(r, editor=self.req.member, **d)
        service.task(self, r)

    @command(
        "match",
        "匹配分票|Match bills",
        [reconcile.LIST],
        preview=True,
        when=offered,
        style="ai",
        help=reconcile.CAVEAT,
    )
    def match(self, r, d):
        return reconcile.match(r, d["partner"])

    def house_fields(self, r):
        return reconcile.fields(r)

    @command("details", "核对分票|Review bills", "house_fields", when=offered)
    def details(self, r, d):
        reconcile.save(self, r, d)

    @command(
        "submit",
        "送审舱单|Submit for review",
        [proof()],
        when=lambda r: offered(r) and bool(r.proposal),
        style="primary",
    )
    def submit(self, r, d):
        service.submit(self, r, d)

    @command(
        "review",
        "复核舱单|Review report",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def review(self, r, d):
        service.review(self, r, d)

    def event_fields(self, r):
        return [
            choice(
                "part",
                "报送范围|Filing",
                {
                    str(p.pk): [
                        f"{x} · {p.bill} · {p.identifier}"
                        for x in service.SCOPES[p.scope].split("|")
                    ]
                    for p in service.receivable(r)
                },
            ),
            choice("kind", "事件|Event", service.EVENTS),
            instant("at", "实际时间|Occurred"),
            text("message", "消息编号|Message ID", 140),
            text("reference", "外部编号|External reference", 120, False),
            proof(),
            area("explanation", "逾期、补充或其他说明|Late filing, supplement or remarks", 300),
        ]

    @command(
        "event",
        "登记报送回执|Record event",
        "event_fields",
        when=lambda r: r.state in service.ACTIVE and service.receivable(r).exists(),
        style="primary",
    )
    def event(self, r, d):
        service.event(self, r, d)

    @command(
        "confirm",
        "核实全部回执|Verify permission",
        [
            instant("permitted_at", "实际允许时间|Permitted from"),
            proof("当局允许作业的依据|Evidence of permission"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "accepted",
        style="primary",
    )
    def confirm(self, r, d):
        service.confirm(self, r, d)

    @command(
        "amend",
        "办理更正|Amend",
        [proof("变更原因和外部依据|Reason and external evidence")],
        roles=LEADS,
        when=lambda r: r.state in service.ACTIVE,
        help=RECALL,
    )
    def amend(self, r, d):
        service.reopen(self, r, d, False)

    @command(
        "void",
        "撤回舱单|Withdraw report",
        [proof("撤销依据|Withdrawal evidence")],
        roles=LEADS,
        when=lambda r: r.state != "void",
        help=RECALL,
    )
    def void(self, r, d):
        service.reopen(self, r, d, True)
