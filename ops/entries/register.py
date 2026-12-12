# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import APIException

from ..access import LEADS, Conflict, revise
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
from ..boards.forms import choice, proof, ref
from ..boards.freight import amount_text, canonical_digest, lane
from ..controls.registers import REVIEW
from ..money import formatted
from ..records import ensure_open
from ..tariff.books import CustomsBoard
from ..tariff.parsing import FLOWS
from . import forms, impact, preview, service
from .common import ACTIVE, AGENCY, ENTRIES, KINDS, REVISION_STATES, STATES, VALUATION, editable
from .models import Entry
from .validation import ISSUES, active_invoices, balance, fresh


def headline(e):
    return group(
        "申报依据|Header",
        [
            ("单票|Shipment", external(e.shipment, "shipments")),
            ("路线|Route", lane(e.shipment)),
            ("法域|Jurisdiction", e.jurisdiction),
            ("方向|Flow", label(FLOWS[e.flow])),
            ("申报方式|Type", label(KINDS[e.kind])),
            ("程序码|Procedure", e.procedure),
            ("申报机构|Office", e.office),
            (
                "申报范围|Scope",
                label("部分货项|Selected lines" if e.partial else "全票|Whole shipment"),
            ),
            ("申报身份|Representation", label(AGENCY[e.representation])),
            ("申报人|Declarant", e.declarant + " · " + e.declarant_id_code),
            ("进出口商|Importer or exporter", e.party + " · " + e.party_id_code),
            ("成交条款|Delivery terms", e.incoterm + " · " + e.named_place),
            ("运输单证|Transport", e.transport),
            ("前序单证|Previous", e.previous),
            ("适用日|Effective date", str(e.applicable_on)),
            ("期限|Due", str(e.due)),
            ("核验依据|Evidence", e.evidence),
            ("更正或退回|Reason", e.change_reason),
            ("外部受理号|Official reference", e.authority_ref),
            ("放行时间|Release", stamp(e.released_at)),
            ("清关时间|Clearance", stamp(e.cleared_at)),
        ],
    )


def invoices(rows):
    return table(
        "商业发票|Commercial invoices",
        [
            "发票|Reference",
            "开票日|Issued",
            "单证|Document",
            "版本|Version",
            "币种|Currency",
            "金额|Value",
            "原件匹配|Assistance",
            "调整原因|Correction",
            "经办|By",
            "核实依据|Evidence",
        ],
        [
            [
                r.reference,
                str(r.issued),
                external(r.document, "documents"),
                r.file_version,
                r.currency,
                formatted(r.total, r.currency),
                label(
                    "有调整|Corrected"
                    if r.proposal.get("revised")
                    else "已辅助|Assisted"
                    if r.proposal
                    else "人工|Manual"
                ),
                r.correction,
                r.author.user.username,
                r.evidence,
            ]
            for r in rows
        ],
    )


def item_rows(rows):
    return table(
        "逐项核对|Goods items",
        [
            "发票|Reference",
            "行|Line",
            "SKU",
            "申报品名|Goods",
            "原产地|Origin",
            "核定编码|Code",
            "归类|Decision",
            "成交数量|Quantity",
            "件数|Packages",
            "净重 kg|Net kg",
            "毛重 kg|Gross kg",
            "本行金额|Line amount",
            "作价|Valuation",
            "程序码|Procedure",
            "附加码|Additional",
            "优惠码|Preference",
            "原产地证|Origin proof",
            "监管凭据|Permit",
            "估价依据|Basis",
        ],
        [
            [
                inv.reference,
                x.position,
                x.cargo.sku,
                x.description,
                x.cargo.country,
                x.binding.classification.item.code,
                link(x.binding.classification, "classifications"),
                amount_text(x.quantity) + " " + x.unit,
                x.packages,
                amount_text(x.net),
                amount_text(x.gross),
                inv.currency + " " + formatted(x.price, inv.currency),
                label(VALUATION[x.method]),
                x.procedure,
                x.additional,
                x.preference,
                link(x.origin_proof, "certificates") if x.origin_proof else "",
                link(x.permit, "certificates") if x.permit else "",
                x.valuation,
            ]
            for inv in rows
            for x in inv.items.all()
        ],
    )


def history(versions):
    return table(
        "历次申报底稿|Filing history",
        [
            "版本|Revision",
            "状态|Status",
            "提交人|Proposed",
            "签注|Evidence",
            "复核人|Reviewer",
            "时间|Decision time",
            "结论|Review",
            "撤回|Reason",
            "SHA-256",
        ],
        [
            [
                v.revision,
                state(v.status, REVISION_STATES),
                v.author.user.username,
                v.evidence,
                v.reviewer.user.username if v.reviewer else "",
                stamp(v.reviewed_at),
                v.review,
                v.end_reason,
                v.digest,
            ]
            for v in versions
        ],
    )


def changes(versions):
    if len(versions) < 2:
        return None

    def flatten(v):
        d = v.payload
        fields = {
            **{"header." + k: val for k, val in d["header"].items()},
            **{"shipment." + k: val for k, val in d["shipment"].items()},
        }
        for inv in d["invoices"]:
            ref = inv["reference"]
            fields[ref] = (
                inv["currency"]
                + " "
                + inv["total"]
                + " · "
                + inv["issued"]
                + " · "
                + inv["document"]["number"]
            )
            for item in inv["items"]:
                for k in (
                    "sku",
                    "code",
                    "description",
                    "quantity",
                    "unit",
                    "price",
                    "net",
                    "gross",
                    "origin",
                    "packages",
                    "preference",
                    "procedure",
                    "additional",
                    "classification",
                    "method",
                ):
                    fields[f"{ref} / {item['position']} / {k}"] = item[k]
        return fields

    before, after = flatten(versions[1]), flatten(versions[0])
    differences = [
        [k, str(before.get(k, "")), str(after.get(k, ""))]
        for k in sorted(set(before) | set(after))
        if before.get(k) != after.get(k)
    ]
    return table(
        "最近两版主要字段差异|Main changes between the latest revisions",
        ["项目|Item", "上一版|Previous", "本版|Current"],
        differences[:250],
        "主要字段相同|No changes to key fields",
    )


class Preparation(CustomsBoard):
    model = Entry
    slug = ENTRIES
    title = "进出口申报|Declarations"
    noun = "申报|Declaration"
    subtitle = "从本票发票和归类预填商品行，交叉核对后按版本复核及递交。|Align invoices and classifications, reconcile items and review each revision."
    states = STATES
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
        "jurisdiction": "jurisdiction",
        "flow": "flow",
    }
    search = (
        "number",
        "shipment__number",
        "shipment__customer_name",
        "party",
        "jurisdiction",
        "office",
        "authority_ref",
        "transport",
        "invoices__reference",
    )
    select = ("shipment__customer", "shipment__consol", "author__user", "editor__user")
    columns = [
        "编号|Entry",
        "单票|Shipment",
        "法域|Market",
        "方向|Flow",
        "进出口商|Party",
        "程序|Procedure",
        "期限|Due",
        "版本|Revision",
        "状态|Status",
    ]

    def row(self, e):
        return [
            link(e, self.slug),
            external(e.shipment, "shipments"),
            e.jurisdiction,
            label(FLOWS[e.flow]),
            e.party,
            e.procedure,
            str(e.due),
            e.revision,
            state(e.state, STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待复核|Review", q.filter(state="review").count()),
                (
                    "待更正及查验|Exceptions",
                    q.filter(state__in=["correction", "held", "query"]).count(),
                ),
                ("待递交|Ready", q.filter(state="approved").count()),
                (
                    "超过期限|Overdue",
                    q.exclude(state__in=["released", "void"])
                    .filter(due__lt=timezone.localdate())
                    .count(),
                ),
            ]
        )

    def exports(self, e):
        return {}

    def downloads(self, e):
        return {
            **{
                f"v{v.revision}": (
                    f"底稿 v{v.revision}|Working file v{v.revision}",
                    f"{e.number}-v{v.revision}.json",
                )
                for v in e.versions.only("revision")[:20]
            },
            **self.exports(e),
        }

    def download(self, e, key):
        v = e.versions.get(revision=int(key[1:]))
        if v.digest != canonical_digest(v.payload):
            raise Conflict("申报版本校验失败。")
        data = dict(
            purpose="Working record only. No customs clearance or submission implied.",
            revision=v.revision,
            sha256=v.digest,
            status=v.status,
            payload=v.payload,
        )
        return json.dumps(
            data, indent=2, ensure_ascii=False, sort_keys=True
        ).encode(), "application/json"

    def more(self, e):
        return []

    def display(self, e):
        rows = active_invoices(e)
        versions = list(e.versions.select_related("author__user", "reviewer__user")[:30])
        allocation, issues = balance(e, rows)
        alerts = [
            note(
                "独立复核通过后仍需实际递交并核验外部回执。|Independent review still requires filing and external response verification."
            )
        ]
        if impact.outstanding(e):
            alerts.append(
                note(
                    "申报依据已变化，请核对更正或放行后的外部确认。|Evidence changed. Reconcile sources or verify the post-release determination.",
                    "warning",
                )
            )
        if e.state not in ("void", "released"):
            if e.incoterm in ("FAS", "FOB", "CFR", "CIF") and e.shipment.mode not in (
                "ocean",
                "river",
                "multimodal",
            ):
                alerts.append(
                    note(
                        "请核实水运条款与实际运输方式。|Verify use of waterborne terms on this route.",
                        "warning",
                    )
                )
            if e.state in ("review", "approved"):
                try:
                    fresh(e, versions[0])
                except APIException as err:
                    alerts.append(
                        note(
                            [str(err.detail), "Evidence changed or blocked. Recall and reconcile."],
                            "warning",
                        )
                    )
            for inv in rows:
                if inv.file_version != inv.document.version or inv.document.archived_reason:
                    alerts.append(
                        note(
                            [
                                inv.reference + " 原件版本已变动。",
                                inv.reference + " · Source changed.",
                            ],
                            "warning",
                        )
                    )
            if e.partial:
                alerts.append(
                    note(
                        "分票放行前将核实同地区、同流向的全部申报及货项覆盖情况。|All split entries and cargo lines for this market and flow are checked before release."
                    )
                )
        amounts = defaultdict(Decimal)
        for inv in rows:
            amounts[inv.currency] += inv.total
        prior = e.invoices.exclude(void_reason="").order_by("-pk")
        return page(
            headline(e),
            *self.more(e),
            table(
                "差异待处理|Open discrepancies",
                ["货品|Item", "原因|Reason"],
                [[name, label(ISSUES[k], "warning")] for name, k in issues],
            )
            if issues
            else None,
            invoices(rows),
            item_rows(rows),
            table(
                "已替换或撤回的发票|Replaced or removed invoices",
                ["发票|Reference", "币种|Currency", "金额|Total", "依据|Reason"],
                [
                    [i.reference, i.currency, formatted(i.total, i.currency), i.void_reason]
                    for i in prior
                ],
            )
            if prior.exists()
            else None,
            changes(versions),
            history(versions),
            notes=alerts,
            metrics=[
                ("货项|Cargo lines", len(allocation)),
                ("发票|Invoices", len(rows)),
                ("差异|Issues", len(issues)),
                (
                    "按币合计|Total per currency",
                    " · ".join(k + " " + formatted(v, k) for k, v in amounts.items()),
                ),
            ],
            extra=dict(
                state=e.state,
                revision=e.revision,
                invoices=[
                    dict(
                        id=i.pk,
                        reference=i.reference,
                        total=formatted(i.total, i.currency),
                        assisted=bool(i.proposal),
                    )
                    for i in rows
                ],
                issues=issues,
                digests=[v.digest for v in versions],
            ),
        )

    @command(
        "postcheck",
        "核对放行后变更|Review post-release change",
        [
            proof(
                "主管机关确认原放行仍然适用的依据|Evidence the authority confirmed the existing release still applies"
            )
        ],
        roles=LEADS,
        when=lambda e: e.state == "released" and impact.outstanding(e),
    )
    def postcheck(self, e, d):
        ensure_open(e.shipment)
        impact.finish(self.req, e, d["evidence"])

    opening = forms.opening
    edits = forms.edits

    @command(
        "plan", "按单票准备|Plan from shipment", forms.SOURCE, create=True, preview=True, style="ai"
    )
    def plan(self, r, d):
        return preview.plan(d["shipment"])

    @command("new", "建立申报|New declaration", "opening", create=True, style="primary")
    def new(self, r, d):
        return service.begin(self, d)

    @command("edit", "修订表头|Revise header", "edits", when=editable)
    def edit(self, r, d):
        service.edit(self, r, d)

    @command(
        "align", "智能匹配发票|Align invoice", forms.READ, when=editable, preview=True, style="ai"
    )
    def align(self, r, d):
        return preview.align(r, d)

    @command(
        "invoice",
        "核对发票与商品行|Record invoice and goods",
        forms.INVOICE,
        when=editable,
        style="primary",
        help="同一货项可以分行。提交复核前须分配完所选货项的件数及毛重。|Items may share cargo. Allocate selected cargo in full before review.",
    )
    def invoice(self, r, d):
        service.save_bill(self, r, d)

    @command(
        "remove",
        "撤回发票|Remove invoice",
        [ref("invoice", "发票|Invoice", ACTIVE), proof()],
        when=lambda r: editable(r) and r.invoices.filter(void_reason="").exists(),
    )
    def remove(self, r, d):
        ensure_open(r.shipment)
        service.remove(self.req, d["invoice"], d["evidence"])
        revise(r, editor=self.req.member)

    @command(
        "submit",
        "提交申报复核|Submit for review",
        [proof("制单核查依据|Preparation checks")],
        when=lambda r: editable(r) and r.invoices.filter(void_reason="").exists(),
    )
    def submit(self, r, d):
        service.submit(self, r, d)

    @command(
        "review",
        "复核申报|Review declaration",
        [choice("decision", "决定|Decision", REVIEW), proof("复核依据|Review evidence")],
        roles=LEADS,
        when=lambda r: r.state == "review",
        style="primary",
    )
    def review(self, r, d):
        service.review(self, r, d)

    @command(
        "recall",
        "撤回更正|Recall for corrections",
        [proof()],
        when=lambda r: r.state in ("review", "approved"),
    )
    def recall(self, r, d):
        service.recall(self, r, d["evidence"])

    @command(
        "void",
        "取消申报准备|Cancel preparation",
        [proof()],
        roles=LEADS,
        when=lambda r: editable(r) and not r.authority_ref,
        style="danger",
    )
    def void(self, r, d):
        service.recall(self, r, d["evidence"], True)


@register
class Declarations(Preparation):
    def more(self, e):
        from ..borders.filings import related

        return related(e)
