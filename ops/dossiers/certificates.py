# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, Conflict, require, revise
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
from ..boards.duties import request_action, resolve_action
from ..boards.forms import area, choice, day, instant, lines, pair, proof, ref, text
from ..boards.freight import JOBS, country, digest, ensure, lane
from ..freight import verify_cargo
from ..product import tracked
from ..records import ensure_open
from . import declaration
from .common import (
    AUTHORS,
    CERT_SLUG,
    CERTIFICATES,
    ORIGIN,
    PACK_SLUG,
    PAPERS,
    PROOFS,
    REVIEWERS,
    cargo,
    cert_path,
    chronological,
    fresh,
    mutable,
    shipment_facts,
    source,
)
from .models import Certificate, CertificateVersion

RESPONSES = {
    "issue": "已签发|Issued",
    "return": "要求补件|Changes required",
    "deny": "拒绝|Rejected",
}
REVIEW = {"accept": "通过|Approved", "return": "退补|Return for changes"}


def transition(board, c, state, evidence, **attrs):
    revise(c, state=state, **attrs)
    resolve_action(board.req, cert_path(c), "cert", evidence)
    if state not in ("verified", "revoked", "void"):
        request_action(
            board.req,
            cert_path(c),
            "cert",
            PAPERS[state].split("|")[0]
            + " · "
            + CERTIFICATES[c.kind].split("|")[0]
            + " "
            + c.number,
            c.authority,
            shipment=c.shipment,
            due=c.required_by,
            urgent=state == "change",
        )


def validate(c, v):
    ensure_open(c.shipment)
    if not fresh(c, v):
        raise Conflict("货项或单票与底稿不符。请退回修订。")


def rows(items):
    return table(
        "货项与证明依据|Covered goods",
        [
            "SKU",
            "品名|Description",
            "件数|Qty",
            "毛重 kg|Weight",
            "产地|Origin",
            "归类|HS",
            "批次|Lot",
            "发票与行号|Invoice line",
            "依据|Basis",
            "证明资料|Source",
        ],
        [
            [
                *(
                    x["goods"][k]
                    for k in ("sku", "goods", "packages", "weight", "country", "hs_code", "lot")
                ),
                x["invoice"],
                x["criterion"],
                x["evidence"],
            ]
            for x in items
        ],
    )


def sources(c):
    return {k: o for k, o in source(c.shipment).items() if not c.country or c.country == o.country}


def token(c):
    return digest(shipment_facts(c.shipment), [cargo(line) for line in sources(c).values()])


@register
class Certificates(Board):
    slug = CERT_SLUG
    module = "dossiers"
    title = "产地与随附证明|Certificates & permits"
    subtitle = (
        "按货项复核申请、退补、签发与有效期|Line-level basis, revisions, issuance and validity"
    )
    noun = "证明档案|Certificate"
    model = Certificate
    write = AUTHORS
    states = PAPERS
    columns = (
        "档案|File",
        "业务单|Shipment",
        "类别|Kind",
        "签发方|Issuer",
        "外部证号|Certificate",
        "要求日|Need by",
        "有效期至|Expiry",
        "状态|Status",
    )
    search = (
        "number",
        "shipment__number",
        "reference",
        "authority",
        "scheme",
        "applicant",
        "shipment__reference",
        "document__number",
    )
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "jurisdiction": "jurisdiction",
        "kind": "kind",
        "country": "country",
    }
    select = ("shipment", "confirmed__user")

    def query(self):
        q = super().query()
        return q if self.req.member.role in declaration.ACCESS else q.exclude(kind=declaration.KIND)

    def row(self, c):
        return [
            link(c, self.slug),
            external(c.shipment, "shipments"),
            label(CERTIFICATES[c.kind]),
            c.authority,
            c.reference,
            c.required_by,
            c.expires,
            state(c.state, self.states),
        ]

    def overview(self, q):
        today = timezone.localdate()
        return page(
            metrics=[
                ("需补件|Changes", q.filter(state="change").count()),
                ("待查验|Unverified", q.filter(state="received").count()),
                ("已到期|Expired", q.filter(state="verified", expires__lt=today).count()),
                (
                    "逾期未取得|Past due",
                    q.filter(required_by__lt=today)
                    .exclude(state__in=["verified", "void", "revoked"])
                    .count(),
                ),
            ]
        )

    def display(self, c):
        doc = c.document
        history = list(
            c.versions.select_related("author__user", "reviewer__user", "recorded_by__user")
        )
        v = history[0] if history else None
        valid = fresh(c, v)
        warnings = []
        if not valid:
            warnings.append(
                note(
                    "原件、版本、行程或货项已变化，请核实外部处置并补正。|Check source, edition, itinerary and cargo changes. Confirm any external action and correct."
                    if c.kind == declaration.KIND
                    else "现有货项或收发货人与底稿不符。请复核原证适用性。|Shipment facts changed. Recheck scope.",
                    "warning",
                )
            )
        if c.expires and c.expires < timezone.localdate():
            warnings.append(note("有效期已过。|Expired.", "warning"))
        facts = group(
            "申请及适用范围|Application",
            [
                ("业务单|Shipment", external(c.shipment, "shipments")),
                ("路线|Lane", lane(c.shipment)),
                ("类别|Kind", label(CERTIFICATES[c.kind])),
                ("申请方|Applicant", c.applicant),
                ("签发机构|Authority", c.authority),
                ("使用地|Jurisdiction", c.jurisdiction),
                ("特定原产地|Origin", c.country),
                ("适用规则或方案|Scheme", c.scheme),
                ("最迟取得日|Need by", c.required_by),
                ("版本|Revision", c.revision),
                ("备注|Remarks", v.remarks if v else ""),
            ],
        )
        evidence = group(
            "签发及验真|Issued evidence",
            [
                ("证号|Certificate", c.reference),
                ("签发日|Issued", c.issued),
                ("签署人|Signatory", c.signatory),
                ("起始日|From", c.effective),
                ("截止日|Through", c.expires),
                ("复核原件|Original", external(doc, "documents") if doc else ""),
                ("查验人|Verified by", c.confirmed.user.username if c.confirmed_id else ""),
                ("查验证据|Verification", v.validation if v else ""),
            ],
        )
        sheet = rows(v.items) if v else None
        special = v.facts.get("declaration") if v else None
        if special and c.state in ("sent", "received", "verified", "recheck") and not valid:
            warnings.append(
                note(
                    "请联系签发方及接收方核实处置结果。负责人登记撤销后另建申请。|Contact the issuer and recipients. A lead must record withdrawal before starting over.",
                    "danger",
                )
            )
        if c.kind == declaration.KIND and c.state in ("draft", "change"):
            warnings.append(
                note(
                    "请确认原件已复核且每个运输方式均有适用的授权资料。|Check that the original has been reviewed and every mode has authorized data.",
                    "info",
                    "/work/cargo-editions"
                    if self.req.member.role in declaration.references.INSPECT
                    else "",
                )
            )
        revisions = table(
            "申报历史|Application history",
            [
                "版本|Revision",
                "制单|Author",
                "依据|Basis",
                "复核人|Reviewer",
                "意见|Review",
                "申请时间|Filed at",
                "回执|Receipt",
                "申请号|Reference",
                "答复|Response",
                "时间|At",
                "经办人|Recorded by",
                "签发凭据|Evidence",
                "查验|Verification",
                "撤回|Withdrawal",
            ],
            [
                [
                    x.revision,
                    x.author.user.username,
                    x.authority,
                    x.reviewer.user.username if x.reviewer_id else "",
                    x.review,
                    stamp(x.requested),
                    x.receipt,
                    x.request_ref,
                    label(RESPONSES[x.decision]) if x.decision else "",
                    stamp(x.responded),
                    x.recorded_by.user.username if x.recorded_by_id else "",
                    x.outcome,
                    x.validation,
                    x.withdrawal,
                ]
                for x in history
            ],
        )
        used = table(
            "交单用途|Document packs",
            ["清单|Pack", "项目|Item", "交付对象|Recipient"],
            [
                [link(i.dossier, PACK_SLUG), i.name, i.dossier.recipient]
                for i in c.deliverables.select_related("dossier")
            ],
        )
        return page(
            facts,
            *([sheet] if not special else declaration.summary(special)),
            evidence,
            revisions,
            used,
            notes=warnings,
            extra={
                "state": c.state,
                "fresh": valid,
                "revision": c.revision,
                "items": v.items if v else [],
                "reference": c.reference,
                "document": c.document_id,
            },
            prints=(declaration.copies(c, v) if valid else [])
            if special
            else [
                dict(
                    title=pair("证明申请核对稿|Application working copy"),
                    code=f"{c.number} R{v.revision}",
                    sections=[facts, sheet],
                    footer=pair("仅供核对 · 不具发证效力|Working copy · Not a certificate"),
                )
            ]
            if v and valid and c.state not in ("void", "revoked")
            else [],
        )

    @command(
        "new",
        "建立证明申请|New application",
        [
            ref("shipment", "业务单|Shipment", JOBS),
            choice("kind", "证明类型|Kind", CERTIFICATES),
            text("applicant", "申请方|Applicant", 180),
            text("authority", "签发机构或授权主体|Issuing authority", 180),
            country("jurisdiction", "使用国家或地区|Destination jurisdiction"),
            country(required=False),
            text("scheme", "适用规则与版本依据|Scheme and rules version", 220),
            day("required_by", "要求日期|Need by"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        if d["kind"] == declaration.KIND:
            require(self.req, declaration.AUTHORS)
            ensure(not d["country"], "申报资料须覆盖全部相关货项，请留空原产地筛选。")
            ensure(
                not d["shipment"]
                .trade_certificates.filter(
                    kind=declaration.KIND, jurisdiction=d["jurisdiction"], state="recheck"
                )
                .exists(),
                "请先核实此前声明的对外处置结果并登记撤回。",
            )
            declaration.worksheet(
                Certificate(shipment=d["shipment"], jurisdiction=d["jurisdiction"])
            )
        ensure(d["kind"] not in ORIGIN or d["country"], "产地证明请明确原产地。")
        c = self.add(Certificate, "CE", **d)
        transition(self, c, "draft", d["scheme"])
        return c

    def edition_fields(self, c):
        return [
            choice(
                "revision",
                "制单版本|Working revision",
                {str(v): "R" + str(v) for v in c.versions.values_list("revision", flat=True)},
            )
        ]

    @command(
        "compare-revision",
        "查看声明历史|Inspect prior worksheet",
        "edition_fields",
        roles=declaration.ACCESS,
        when=lambda c: c.kind == declaration.KIND and c.revision > 0,
        preview=True,
    )
    def prior(self, c, d):
        version = c.versions.get(revision=int(d["revision"]))
        return suggestions(
            "",
            [
                option(
                    "历史核对记录|Historical worksheet",
                    c.number + " · R" + d["revision"],
                    {},
                    declaration.summary(version.facts["declaration"]),
                )
            ],
            "仅供追溯。请按当前有效版本办理。|For traceability. Use only current references for new work.",
        )

    @command(
        "source-change",
        "登记资料变动|Record changed evidence",
        [proof("变动来源与核实结果|Source change and verification")],
        roles=declaration.AUTHORS,
        when=lambda c: (
            c.kind == declaration.KIND
            and c.state in ("review", "ready", "sent", "received", "verified")
            and not fresh(c)
        ),
    )
    def flag(self, c, d):
        declaration.affected(self.req, self.query().filter(pk=c.pk), d["evidence"])
        c.refresh_from_db()

    def declare_fields(self, c):
        return declaration.fields(c)

    @command(
        "draft-declaration",
        "核对危险货物声明|Check dangerous goods declaration",
        "declare_fields",
        preview=True,
        style="ai",
        roles=declaration.AUTHORS,
        when=declaration.preparing,
        help="逐项核对原件与有权使用的资料。系统不会推断归类或签发声明。|Compare each source line to authorized references. The system does not assign classifications or issue declarations.",
    )
    def declare(self, c, d):
        return declaration.previews(c, d)

    def submission_fields(self, c):
        return declaration.fields(c, commit=True)

    @command(
        "prepare-declaration",
        "提交声明底稿|Submit working copy",
        "submission_fields",
        style="hidden",
        roles=declaration.AUTHORS,
        when=declaration.preparing,
    )
    def lodge(self, c, d):
        declaration.prepare(self, c, d)

    @command(
        "plan",
        "按货项整理|Prepare from cargo",
        [],
        preview=True,
        style="ai",
        when=lambda c: c.kind != declaration.KIND and c.state in ("draft", "change"),
    )
    def plan(self, c, d):
        eligible = sources(c)
        if not eligible:
            return suggestions(
                "prepare",
                [],
                notes=[note("没有与适用原产地相符的货项。|No matching cargo lines.", "warning")],
            )
        items = [dict(line=k, evidence=o.clearance_ref) for k, o in eligible.items()]
        return suggestions(
            "prepare",
            [
                option(
                    "按适用范围带入|Use matching cargo",
                    [f"{len(items)} 行 · {c.scheme}", f"{len(items)} lines · {c.scheme}"],
                    {"items": items, "snapshot": token(c)},
                    [
                        table(
                            "入选货项|Selected goods",
                            ["品名|Item", "产地|Origin", "HS", "批次|Lot"],
                            [[o.goods, o.country, o.hs_code, o.lot] for o in eligible.values()],
                        )
                    ],
                )
            ],
            "只整理本票明细。原产资格、归类和适用规则须由授权人员核实。|Uses cargo records only. Authorized review is required for origin, classification and applicable rules.",
        )

    def inputs(self, c):
        options = {
            k: f"{x.goods} · {x.sku} · {x.country} · {x.hs_code} · {x.lot}"
            for k, x in sources(c).items()
        }
        return [
            lines(
                "items",
                "申请货项|Application goods",
                [
                    choice("line", "本票货项|Cargo", options),
                    text("invoice", "发票及行号|Invoice and line", 140),
                    text("criterion", "资格或证明条件|Applicable criterion", 180),
                    proof("逐项依据|Evidence"),
                ],
                hi=max(1, len(options)),
            ),
            area("remarks", "申请说明|Remarks"),
            text("snapshot", "资料版本|Source version", 64, False, readonly=True),
            proof("委托与申请依据|Application authority"),
        ]

    @command(
        "prepare",
        "填制并送复核|Prepare for review",
        "inputs",
        when=lambda c: c.kind != declaration.KIND and c.state in ("draft", "change"),
        style="primary",
    )
    def prepare(self, c, d):
        ensure_open(c.shipment)
        if d["snapshot"] and d["snapshot"] != token(c):
            raise Conflict("货物或单票已有变化，请重新整理。")
        verify_cargo(c.shipment)
        available = sources(c)
        items = []
        for x in d["items"]:
            o = available.pop(x["line"], None)
            ensure(o, "不能重复选择同一货项。")
            ensure(c.kind not in ORIGIN or o.hs_code, "申请产地证明前请核对商品归类。")
            items.append(
                {
                    "goods": cargo(o),
                    "invoice": x["invoice"],
                    "criterion": x["criterion"],
                    "evidence": x["evidence"],
                }
            )
        v = self.add(
            CertificateVersion,
            certificate=c,
            revision=c.revision + 1,
            items=items,
            facts=dict(
                shipment=shipment_facts(c.shipment),
                country=c.country,
                scheme=c.scheme,
                applicant=c.applicant,
            ),
            author=self.req.member,
            remarks=d["remarks"],
            authority=d["evidence"],
        )
        transition(self, c, "review", d["evidence"], revision=v.revision)

    @command(
        "review",
        "独立复核|Independent review",
        [choice("decision", "决定|Decision", REVIEW), proof("复核意见|Decision evidence")],
        roles=REVIEWERS,
        when=lambda c: c.state == "review",
        style="primary",
    )
    def review(self, c, d):
        v = c.versions.first()
        ensure(v.author_id != self.req.member.pk, "请另一人复核。")
        approved = d["decision"] == "accept"
        if approved:
            validate(c, v)
        revise(v, reviewer=self.req.member, review=d["evidence"])
        transition(self, c, "ready" if approved else "change", d["evidence"])

    @command(
        "file",
        "登记实际申请|Record filing",
        [
            instant("at", "申请时间|Filed at"),
            text("reference", "申请回执编号|Filing reference"),
            proof("送达凭证|Proof of filing"),
        ],
        when=lambda c: c.state == "ready",
        style="primary",
    )
    def file(self, c, d):
        v = c.versions.first()
        validate(c, v)
        chronological(d["at"])
        ensure(not c.versions.filter(request_ref=d["reference"]).exists(), "请核对本次申请编号。")
        revise(v, requested=d["at"], request_ref=d["reference"], receipt=d["evidence"])
        transition(self, c, "sent", d["evidence"])

    def reply_fields(self, c):
        return [
            choice("decision", "答复|Response", RESPONSES),
            instant("at", "答复时间|Received at"),
            text("reference", "已签发证号|Issued reference", 140, False),
            text("signatory", "签署方|Signatory", 180, False),
            day("issued", "签发日|Issued", False),
            day("effective", "生效日|Effective", False),
            day("expires", "截止日|Through", False),
            ref("document", "本票已复核原件|Reviewed issued original", PROOFS, False),
            proof("答复凭据|Response evidence"),
        ]

    @command(
        "reply",
        "登记答复与签发|Record response",
        "reply_fields",
        when=lambda c: c.state == "sent",
        style="primary",
    )
    def reply(self, c, d):
        v = c.versions.first()
        chronological(d["at"], v.requested)
        issued = d["decision"] == "issue"
        data = {
            k: d[k]
            for k in ("reference", "issued", "effective", "expires", "signatory", "document")
        }
        if issued:
            validate(c, v)
            ensure(
                all(x for k, x in data.items() if k != "expires"),
                "签发必须提供证号、签发日、生效日、签署方及已复核的原件。",
            )
            ensure(
                d["issued"] <= timezone.localdate(d["at"])
                and (not d["expires"] or d["expires"] >= d["effective"]),
                "签发或有效日期不符。",
            )
            doc = d["document"]
            if c.kind == declaration.KIND:
                ensure(
                    doc.pk != v.source_document_id
                    and doc.checksum != v.facts["declaration"]["source"]["original"][3],
                    "请上传独立的实际签发原件，不能以申请依据替代。",
                )
            ensure(
                not doc.certificates.exclude(state__in=["revoked", "void"]).exists(),
                "该原件已关联在用证明。",
            )
            data["file_version"] = doc.version
        else:
            ensure(not any(data.values()), "退补和拒绝请勿填写已签发资料。")
        revise(
            v,
            responded=d["at"],
            recorded_by=self.req.member,
            decision=d["decision"],
            outcome=d["evidence"],
            response={
                k: (str(x.pk if k == "document" else x) if x else "") for k, x in data.items()
            },
        )
        transition(
            self, c, "received" if issued else "change", d["evidence"], **(data if issued else {})
        )

    @command(
        "confirm",
        "登记证书验真|Verify certificate",
        [proof("查验机构及可核实的结果|Verification channel and evidence")],
        roles=REVIEWERS,
        when=lambda c: c.state == "received",
        style="primary",
    )
    def confirm(self, c, d):
        v = c.versions.first()
        validate(c, v)
        ensure(v.recorded_by_id != self.req.member.pk, "请由另一人查验。")
        ensure(
            c.document.version == c.file_version and not c.document.archived_reason,
            "请核对最新版本的证明原件。",
        )
        revise(v, validation=d["evidence"])
        transition(self, c, "verified", d["evidence"], confirmed=self.req.member)

    @command(
        "withdraw",
        "撤销或终止|Revoke or cancel",
        [proof("撤销依据及外部确认|Revocation evidence")],
        roles=LEADS,
        when=lambda c: mutable(c) and c.state not in ("void", "revoked"),
        style="danger",
    )
    def withdraw(self, c, d):
        v = c.versions.first()
        if v:
            revise(v, withdrawal=d["evidence"])
        transition(self, c, "revoked" if c.document_id else "void", d["evidence"])
        from .service import invalidate

        if tracked(self.ws, "customs"):
            from ..entries.impact import on_certificate

            on_certificate(self.req, c)

        for packet in {
            x.dossier
            for x in c.deliverables.select_related("dossier")
            .exclude(state="void")
            .exclude(dossier__state="void")
        }:
            invalidate(
                self.req,
                packet,
                d["evidence"],
                set(c.deliverables.filter(dossier=packet).values_list("pk", flat=True)),
            )
