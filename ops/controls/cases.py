# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import LEADS, record_event, revise
from ..air.models import AirCredential
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, choice, count, lines, proof, ref, text
from ..boards.freight import JOBS, ensure
from ..models import Stage
from ..records import ensure_open
from . import service
from .models import Screening
from .registers import INSPECT, MEASURES, TEAM, independent
from .sources import KINDS

OUTCOME = {
    "different": "排除匹配|False positive",
    "authorized": "许可或豁免待核|Authorization reported",
    "likely": "需暂停|Escalate",
}
CHECK = {"accept": "复核通过|Verify", "return": "退回补全|Return", "block": "暂停业务|Place hold"}
CREDENTIAL = Lookup(
    AirCredential,
    ("number", "reference", "shipper", "issuer"),
    lambda c: f"{c.number} · {c.shipper} · {c.reference}",
    {"state": "verified"},
)
INPUTS = [
    ref("shipment", "单票|Shipment", JOBS),
    ref("credential", "航空托运人资质|Shipper credential", CREDENTIAL, False),
    lines(
        "extra",
        "补充参与方|Additional parties",
        [
            choice("role", "身份|Role", service.EXTRA),
            text("name", "名称|Name", 240),
            text("address", "地址|Address", 300, False),
        ],
        lo=0,
        hi=50,
        hint="加入受益所有人、交付对象、贸易方或银行等。复筛时请核对是否保留此前补充项。|Consider beneficial owners, recipients, counterparties and banks. Check prior additions when screening again.",
    ),
]
COMMIT = [
    *[replace(x, readonly=True) for x in INPUTS],
    text("snapshot", "快照|Snapshot", 64, readonly=True),
    count("previous", "前次|Previous", required=False, readonly=True),
    proof("复核范围、补充主体及经办依据|Scope, additions and evidence"),
]


def details(f):
    return [
        table(
            "适用核查条件|Controls",
            ["版本|Version", "辖区|Region", "名称|Name", "要求|Measure"],
            [
                [
                    link(TradeKey(r), "trade-controls"),
                    r["jurisdiction"],
                    r["name"],
                    label(MEASURES[r["measure"]]),
                ]
                for r in f["rules"]
            ],
        ),
        table(
            "名单与阈值|List editions",
            ["编号|ID", "来源|Code", "版本|Edition", "最低相似度|Threshold", "文件校验|SHA-256"],
            [
                [
                    link(TradeKey(r), "screening-lists"),
                    r["code"],
                    r["edition"],
                    r["threshold"],
                    r["hash"],
                ]
                for r in f["files"]
            ],
        ),
        table(
            "核验范围|Parties",
            ["身份|Role", "名称|Name", "地址|Address"],
            [[label(service.ROLES[p["role"]]), p["name"], p["address"]] for p in f["parties"]],
        ),
        group(
            "比对依据|Method",
            [
                ("匹配版本|Matcher", f["method"]),
                ("航空资质|Air credential", f["credential"][-1] if f["credential"] else ""),
            ],
        ),
    ]


class TradeKey:
    def __init__(self, r):
        self.pk = r["id"]
        self.number = r["number"]


def hits(rows):
    return table(
        "名称候选|Name matches",
        [
            "序|No.",
            "交易方|Party",
            "身份|Role",
            "机构|Authority",
            "来源编号|Entry",
            "名称|Name",
            "匹配到|Matched",
            "相似度|Score",
            "依据|Method",
        ],
        [
            [
                i,
                x["party"]["name"],
                label(service.ROLES[x["party"]["role"]]),
                x["candidate"]["agency"],
                x["candidate"]["key"],
                x["candidate"]["name"],
                x["candidate"]["matched"],
                x["score"],
                label(KINDS[x["method"]]),
            ]
            for i, x in enumerate(rows, 1)
        ],
        "无名称候选。仍需进行适用范围、所有权等复核。|No name candidates. Review scope, ownership and other controls.",
    )


def preview(board, d):
    p = service.current(d["shipment"])
    ensure(
        not p or p.state not in ("blocked", "submitted"), "此核查正在审批或被暂停，请先处理原单。"
    )
    if p and not d["extra"]:
        d["extra"] = p.facts["extra"]
    f, expiry, rows, token = service.find(d["shipment"], d["extra"], d["credential"])
    values = dict(
        shipment=d["shipment"].pk,
        extra=d["extra"],
        credential=d["credential"].pk if d["credential"] else None,
        snapshot=token,
        previous=p.pk if p else None,
    )
    notes = []
    if p:
        notes.append(
            note(
                [
                    "重新核验会保留原记录并替换 " + p.number + "，在复核完成前暂停受控交接。",
                    "This supersedes " + p.number + ". Controlled actions pause until reviewed.",
                ],
                "warning",
                service.path(p),
            )
        )
        if p.facts["extra"] != d["extra"]:
            notes.append(
                note(
                    "补充参与方有变更，请对照原记录核实。|Additional parties changed. Compare against the previous case.",
                    "warning",
                    service.path(p),
                )
            )
    return suggestions(
        "new",
        [
            option(
                d["shipment"].number,
                [
                    f"共 {len(rows)} 个名称候选，有效期最晚到 {expiry}。",
                    f"{len(rows)} name candidates. Review by {expiry}.",
                ],
                values,
                [hits(rows), *details(f)],
            )
        ],
        "相似度只用于定位资料。请独立核实原始发布、身份、所有权及许可。|Similarity locates possible matches. Check authority publications, identity, ownership and permits independently.",
        notes,
    )


def open_job(r):
    return r.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED)


def working(r):
    return r.state == "draft" and open_job(r)


def block(board, r, d):
    ensure_open(r.shipment)
    revise(
        r,
        state="blocked",
        reviewer=board.req.member,
        checked_at=timezone.now(),
        decision=d["evidence"],
    )
    service.refresh_task(board.req, r)


@register
class Cases(Board):
    module = "controls"
    slug = "screenings"
    title = "贸易核验|Trade reviews"
    subtitle = "按单票收集名单候选、受益人和许可依据，跟进变化。|Review parties, beneficial owners, permits and changes by shipment."
    noun = "核验记录|Case"
    model = Screening
    read = INSPECT
    write = TEAM
    states = {
        "draft": "待调查|Investigate",
        "submitted": "待复核|In review",
        "verified": "已复核|Verified",
        "blocked": "已暂停|Blocked",
        "superseded": "历史|Replaced",
        "recheck": "待重核|Recheck",
        "dismissed": "已解除|Dismissed",
    }
    columns = [
        "核验号|Review",
        "单票|Shipment",
        "客户|Client",
        "候选|Hits",
        "最晚复核|Expiry",
        "状态|Status",
    ]
    select = ("shipment__customer", "credential", "author__user", "reviewer__user", "prior")
    search = (
        "number",
        "shipment__number",
        "shipment__hbl",
        "shipment__customer_name",
        "shipment__shipper",
        "shipment__consignee",
    )
    filters = {
        "shipment": "shipment_id",
        "consol": "shipment__consol_id",
        "customer": "shipment__customer_id",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            external(r.shipment, "shipments"),
            r.shipment.customer_name,
            r.count,
            str(r.expiry),
            state(r.state, self.states),
        ]

    def display(self, r):
        candidates = list(r.matches.select_related("release", "actor__user").order_by("position"))
        notices = []
        fresh = True
        if r.state in service.ACTIVE:
            try:
                service.check_fresh(r)
            except ValidationError:
                fresh = False
                notices.append(
                    note(
                        "已超过复核日或资料有变动。请重新核验，旧结论不能用于业务。|Expired or changed source. Rerun before controlled work.",
                        "warning",
                    )
                )
        if r.state == "blocked":
            notices.append(
                note(
                    "业务暂停。仅凭正式处置依据由主管发起重新核验。|On hold. A supervisor must record a formal disposition to reopen.",
                    "warning",
                )
            )
        if any(x["measure"] == "stop" for x in r.facts["rules"]):
            notices.append(
                note(
                    "适用暂停办理条件，不能复核通过。|A blocking rule is in force. Approval is unavailable.",
                    "warning",
                )
            )
        previous = link(r.prior, self.slug) if r.prior else ""
        return page(
            group(
                "调查记录|Investigation",
                [
                    ("单票|Shipment", external(r.shipment, "shipments")),
                    ("截至|Expires", str(r.expiry)),
                    ("前次|Previous", previous),
                    ("经办|Author", r.author.user.username),
                    ("经办依据|Source", r.evidence),
                    ("许可或豁免|Authorization", r.permit),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("复核时间|Checked", stamp(r.checked_at)),
                    ("结论依据|Decision", r.decision),
                    ("变更|Change", r.reason),
                ],
            ),
            hits(
                [
                    dict(party=m.party, candidate=m.candidate, method=m.method, score=m.score)
                    for m in candidates
                ]
            ),
            table(
                "逐项核对|Disposition",
                [
                    "序|No.",
                    "版本|Edition",
                    "地址|Addresses",
                    "计划|Programs",
                    "来源|Authority",
                    "调查|Assessment",
                    "依据|Evidence",
                    "调查人|By",
                ],
                [
                    [
                        m.position,
                        link(m.release, "screening-lists"),
                        m.candidate["address"],
                        m.candidate["program"],
                        m.candidate["reference"],
                        label(OUTCOME[m.decision]) if m.decision else "",
                        m.rationale,
                        m.actor.user.username if m.actor else "",
                    ]
                    for m in candidates
                ],
            ),
            *details(r.facts),
            notes=notices,
            extra={
                "fresh": fresh,
                "state": r.state,
                "count": r.count,
                "candidates": [
                    {
                        "position": m.position,
                        "kind": m.method,
                        "score": m.score,
                        "decision": m.decision,
                    }
                    for m in candidates
                ],
            },
        )

    @command("find", "查找核验依据|Screen parties", INPUTS, create=True, preview=True, style="ai")
    def find(self, r, d):
        return preview(self, d)

    @command("new", "发起贸易核验|Open review", COMMIT, create=True, style="hidden")
    def new(self, r, d):
        return service.create(self, d)

    def retained(self, r):
        return [
            replace(
                INPUTS[1],
                default=r.credential_id
                if r.credential and r.credential.state == "verified"
                else None,
            ),
            replace(INPUTS[2], default=r.facts["extra"]),
        ]

    @command(
        "rerun",
        "重新核验|Rescreen",
        "retained",
        when=lambda r: r.state in ("draft", "recheck", "verified") and open_job(r),
        preview=True,
        style="ai",
    )
    def rerun(self, r, d):
        data = preview(self, {**d, "shipment": r.shipment})
        data["next"] = "renew"
        return data

    @command(
        "renew",
        "确认新核验|Open new review",
        COMMIT,
        when=lambda r: r.state in ("draft", "recheck", "verified") and open_job(r),
        style="hidden",
    )
    def renew(self, r, d):
        ensure(d["shipment"] == r.shipment and d["previous"] == r.pk, "核验来源不一致。")
        return service.create(self, d)

    def match_fields(self, r):
        choices = {
            str(m.pk): f"{m.position} · {m.party['name']} → {m.candidate['name']}"
            for m in r.matches.order_by("position")
        }
        return [
            choice("match", "候选|Candidate", choices),
            choice("finding", "初步结论|Initial finding", OUTCOME),
            proof("身份、来源及比对证据|Identity, authority and comparison"),
        ]

    @command(
        "investigate",
        "调查候选|Assess match",
        "match_fields",
        when=lambda r: working(r) and r.count > 0,
        style="primary",
    )
    def investigate(self, r, d):
        service.check_fresh(r)
        m = r.matches.get(pk=d["match"])
        record_event(
            self.req,
            m,
            "assess",
            r.number,
            prior=m.decision,
            previous=m.rationale,
            finding=d["finding"],
            evidence=d["evidence"],
        )
        revise(m, decision=d["finding"], rationale=d["evidence"], actor=self.req.member)

    @command(
        "submit",
        "提交贸易复核|Send for review",
        [
            text("permit", "许可或豁免依据|Authorization", 300, False),
            proof("原始名录、所有权及其他限制核实|Authority, ownership and restrictions"),
        ],
        when=working,
    )
    def submit(self, r, d):
        service.check_fresh(r)
        ensure(not r.matches.filter(decision="").exists(), "请逐一核对全部候选。")
        if r.matches.filter(decision="authorized").exists() or any(
            x["measure"] == "permit" for x in r.facts["rules"]
        ):
            ensure(d["permit"], "请记录许可或豁免依据。")
        record_event(
            self.req,
            r,
            "file_review",
            r.number,
            actor=self.req.member.pk,
            evidence=d["evidence"],
            permit=d["permit"],
        )
        revise(
            r,
            state="submitted",
            permit=d["permit"],
            reason=d["evidence"],
            submitter=self.req.member,
        )

    @command(
        "review",
        "独立复核|Review case",
        [choice("decision", "结论|Decision", CHECK), proof("独立复核依据|Review evidence")],
        when=lambda r: r.state == "submitted" and open_job(r),
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ensure(
            r.submitter_id != self.req.member.pk
            and not r.matches.filter(actor=self.req.member).exists(),
            "请由调查、送审之外的主管复核。",
        )
        if d["decision"] == "block":
            block(self, r, d)
            return
        accept = d["decision"] == "accept"
        if accept:
            service.check_fresh(r)
            ensure(
                not r.matches.filter(decision__in=["likely", ""]).exists(),
                "疑似命中未排除，不能通过。",
            )
            ensure(
                not any(x["measure"] == "stop" for x in r.facts["rules"]),
                "存在禁止办理的核查条件。",
            )
        revise(
            r,
            state="verified" if accept else "draft",
            reviewer=self.req.member,
            checked_at=timezone.now(),
            decision=d["evidence"],
        )
        service.refresh_task(self.req, r, accept)

    @command(
        "block",
        "紧急暂停|Place hold",
        [proof()],
        when=lambda r: r.state in ("draft", "verified", "recheck") and open_job(r),
        style="danger",
    )
    def block(self, r, d):
        block(self, r, d)

    @command(
        "reopen",
        "登记处置并重核|Record disposition",
        [proof("主管处置、主管机关依据与重核原因|Disposition and official authority")],
        roles=LEADS,
        when=lambda r: r.state == "blocked" and open_job(r),
    )
    def reopen(self, r, d):
        ensure(r.reviewer_id != self.req.member.pk, "请由暂停决定人以外的主管复核处置。")
        revise(r, state="recheck", reason=d["evidence"])
        service.refresh_task(self.req, r)

    @command(
        "dismiss",
        "核实不再适用|Dismiss as out of scope",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state in ("verified", "draft", "recheck") and open_job(r),
    )
    def dismiss(self, r, d):
        independent(self, r)
        ensure(not service.scope(r.shipment)[0], "仍有适用核查条件。")
        revise(r, state="dismissed", reason=d["evidence"])
        service.refresh_task(self.req, r, True)
