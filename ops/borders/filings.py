# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone
from rest_framework.exceptions import APIException

from ..access import LEADS
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, proof, ref
from ..cds.staging import available
from ..controls.registers import REVIEW
from ..entries.common import ENTRIES
from ..entries.models import Entry
from ..tariff.books import CustomsBoard
from ..tariff.parsing import FLOWS
from . import handoff, preparation
from . import policy as rules
from .models import BorderProfile, Filing

ENTRY = Lookup(
    Entry,
    ("number", "shipment__number", "party", "jurisdiction"),
    lambda e: e.number + " · " + e.jurisdiction + " · " + e.shipment.number,
    lambda q, req, f: q.filter(state="approved").select_related("shipment"),
)
PROFILE = Lookup(
    BorderProfile,
    ("number", "code", "authority", "edition", "jurisdiction"),
    lambda p: f"{p.code} · {p.edition} · {p.jurisdiction} · {p.authority}",
    {"state": "active"},
)
SOURCE = ref("entry", "已核准申报|Approved declaration", ENTRY)


def related(e):
    prior = e.filings.select_related("profile").order_by("-id")[:20]
    if not prior:
        return []
    return [
        table(
            "地区申报交接|Regional filings",
            ["交接|Filing", "规则|Rule", "系统|System", "状态|Status", "回执号|Reference"],
            [
                [
                    link(f, rules.FILINGS),
                    link(f.profile, rules.PROFILES, "code"),
                    f.profile.authority,
                    state(f.state, handoff.STATES),
                    f.authority_ref,
                ]
                for f in prior
            ],
        )
    ]


def local_table(f):
    result = []
    if not f.payload:
        return result
    data = f.payload["local"]
    rows = preparation.items(f.revision)
    if data["header"]:
        result.append(
            group(
                "本地表头|Local header",
                [
                    ([s["zh"], s["en"]], data["header"][s["key"]])
                    for s in preparation.subset(f, "header")
                ],
            )
        )
    if data["goods"]:
        spec = preparation.subset(f, "item")
        result.append(
            table(
                "逐行补充|Local item details",
                ["商品行|Item", *[[s["zh"], s["en"]] for s in spec]],
                [
                    [preparation.name(*rows[key]), *[v[s["key"]] for s in spec]]
                    for key, v in data["goods"].items()
                ],
            )
        )
    result.append(
        table(
            "交接清单|Contents",
            ["单证|Document", "用途|Purpose", "提交版本|Version", "原件校验|SHA-256"],
            [
                [external(x.document, "documents"), x.purpose, x.file_version, x.checksum]
                for x in handoff.sources(f)
            ],
        )
    )
    if f.proposal:
        result.append(
            table(
                "预填依据|Prefill evidence",
                ["来源|Record", "字段|Field", "候选值|Proposal", "依据|Basis"],
                [[ref, key, value, label(why)] for ref, key, value, why in f.proposal["sources"]],
            )
        )
    return result


class FilingWork(CustomsBoard):
    slug = rules.FILINGS
    model = Filing
    title = "申报交接与回执|Filings & notifications"
    noun = "申报交接|Filing"
    subtitle = "按当地规则准备交接，核实实际申报、放行和清关凭据。|Match local rules, verify hand-off and follow official decisions."
    states = handoff.STATES
    select = (
        "entry__shipment",
        "profile",
        "revision",
        "author__user",
        "editor__user",
        "reviewer__user",
    )
    search = (
        "number",
        "entry__number",
        "entry__shipment__number",
        "entry__party",
        "profile__code",
        "profile__recipient",
        "authority_ref",
    )
    filters = {
        "entry": "entry_id",
        "shipment": "entry__shipment_id",
        "customer": "entry__shipment__customer_id",
        "consol": "entry__shipment__consol_id",
        "jurisdiction": "entry__jurisdiction",
        "flow": "entry__flow",
        "profile": "profile_id",
    }
    columns = [
        "编号|Filing",
        "申报|Declaration",
        "法域|Market",
        "方向|Flow",
        "接收方|Recipient",
        "渠道|Channel",
        "期限|Due",
        "外部受理号|Official ref.",
        "状态|Status",
    ]

    def row(self, f):
        e = f.entry
        return [
            link(f, self.slug),
            link(e, ENTRIES),
            e.jurisdiction,
            label(FLOWS[e.flow]),
            f.profile.recipient,
            label(rules.CHANNELS[f.profile.channel]),
            str(e.due),
            f.authority_ref,
            state(f.state, self.states),
        ]

    def overview(self, q):
        live = q.exclude(state__in=[*rules.RETIRED, "cleared"])
        return page(
            metrics=[
                ("待递交|Ready", q.filter(state="approved").count()),
                ("未完成|Pending", live.count()),
                ("查验或补料|Action required", q.filter(state__in=["held", "query"]).count()),
                ("已逾期|Overdue", live.filter(entry__due__lt=timezone.localdate()).count()),
            ]
        )

    def extra(self, f):
        return {}

    def events(self, f):
        return []

    def display(self, f):
        e, p = f.entry, f.profile
        notes = [
            note(
                "请核实当地授权及外部原件。复核通过或下载交接材料不会递交申报。|Verify local authorization and originals. Approval or download does not submit the filing."
            )
        ]
        if f.state in handoff.DRAFTS:
            try:
                if f.payload:
                    handoff.verify(f)
                else:
                    rules.check(e, p, f.revision)
            except APIException as exc:
                notes.append(
                    note(
                        [
                            str(exc.detail),
                            "Reconcile the current declaration, documents and rule edition.",
                        ],
                        "warning",
                    )
                )
        return page(
            group(
                "申报交接|Filing",
                [
                    ("单票|Shipment", external(e.shipment, "shipments")),
                    ("申报|Declaration", link(e, ENTRIES)),
                    ("版本|Revision", f.revision.revision),
                    ("规则|Rule", link(p, rules.PROFILES, "code")),
                    ("规则版本|Edition", p.edition),
                    ("申报渠道|Channel", label(rules.CHANNELS[p.channel])),
                    ("办理机构|System", p.authority),
                    ("接收方|Recipient", p.recipient),
                    (
                        "补充单证|Additional documents",
                        " · ".join(rules.DOCS[x["kind"]].split("|")[0] for x in p.documents),
                    ),
                    ("适用日期|Applicable", str(e.applicable_on)),
                    ("期限|Due", str(e.due)),
                    ("回执号|Reference", f.authority_ref),
                    ("已递交|Submitted", stamp(f.submitted_at)),
                    ("放行|Released", stamp(f.released_at)),
                    ("清关|Cleared", stamp(f.cleared_at)),
                ],
            ),
            *self.events(f),
            *local_table(f),
            group(
                "核实依据|Verification",
                [
                    ("经办|Preparer", f.author.user.username),
                    ("交接授权|Mandate", f.evidence),
                    ("核对人|Local data", f.editor.user.username),
                    ("核实|Verification", f.payload.get("verification", "")),
                    ("预填调整|Adjustments", f.payload.get("correction", "")),
                    ("复核人|Reviewer", f.reviewer.user.username if f.reviewer_id else ""),
                    ("复核时间|Reviewed", stamp(f.reviewed_at)),
                    ("结论|Decision", f.decision),
                    ("变动依据|Reason", f.change_reason),
                    ("SHA-256", f.digest),
                ],
            ),
            notes=notes,
            extra={
                "state": f.state,
                "digest": f.digest,
                "entry": e.pk,
                "revision": f.revision.revision,
                "local": f.payload.get("local"),
                "proposal": f.proposal,
                **self.extra(f),
            },
        )

    @command(
        "find", "匹配地区规则|Match filing rules", [SOURCE], create=True, preview=True, style="ai"
    )
    def find(self, obj, d):
        e = d["entry"]
        options = []
        for p in rules.candidates(e)[:20]:
            options.append(
                option(
                    p.code + " · " + p.edition,
                    p.authority,
                    dict(entry=e.pk, profile=p.pk),
                    [
                        group(
                            "适用范围|Applicability",
                            [
                                ("法域|Market", p.jurisdiction),
                                ("方向|Flow", label(FLOWS[p.flow])),
                                ("适用期间|Validity", f"{p.valid_from} – {p.valid_until}"),
                                ("交接对象|Recipient", p.recipient),
                                ("渠道|Channel", label(rules.CHANNELS[p.channel])),
                                ("本地字段数|Local fields", len(p.fields)),
                            ],
                        )
                    ],
                )
            )
        return suggestions(
            "new",
            options,
            "按申报法域、流向、方式和适用日核对。|Matched on jurisdiction, flow, mode and applicable date."
            if options
            else "请先核准适用的地区申报规则。|Approve an applicable regional filing rule.",
        )

    @command(
        "new",
        "准备交接|Prepare filing",
        [
            SOURCE,
            ref("profile", "地区规则|Regional rule", PROFILE),
            proof("交接授权|Channel mandate"),
        ],
        create=True,
        style="primary",
    )
    def new(self, obj, d):
        return handoff.begin(self, d["entry"], d["profile"], d)

    @command(
        "prefill",
        "预填地区资料|Prefill local details",
        preview=True,
        style="ai",
        when=lambda f: f.state == "draft",
    )
    def prefill(self, f, d):
        rules.check(f.entry, f.profile, f.revision)
        return preparation.preview(f)

    def local_fields(self, f):
        return preparation.fields(f)

    @command(
        "complete",
        "核对并送审|Submit local details",
        "local_fields",
        when=lambda f: f.state == "draft",
        style="primary",
    )
    def complete(self, f, d):
        handoff.complete(self, f, d)

    @command(
        "review",
        "复核交接|Review filing",
        [choice("decision", "结论|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda f: f.state == "review",
        style="primary",
    )
    def review(self, f, d):
        handoff.review(self, f, d)

    @command(
        "abandon",
        "撤回交接|Recall filing",
        [proof()],
        when=lambda f: f.state in handoff.DRAFTS and (f.state != "approved" or available(f)),
        style="danger",
    )
    def abandon(self, f, d):
        handoff.discard(self.req, f, d["evidence"])
