# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate references at every boundary, then build a stable filing snapshot."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Prefetch
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..boards.freight import amount_text, canonical_digest, ensure
from ..controls.service import guard as trade_check
from ..dossiers.common import cargo, shipment_facts, verify
from ..freight import verify_cargo
from ..money import formatted, require_amount
from ..movement import REVIEWED, Category
from ..tariff.decisions import validate as applicable
from .common import HEADER_KEYS, ITEM_KEYS, check_header
from .matching import bindings, used
from .models import EntryItem


def plain(x):
    if x is None:
        return None
    if isinstance(x, Decimal):
        return amount_text(x)
    if hasattr(x, "isoformat"):
        return x.isoformat()
    return x


def attrs(obj, keys):
    return {k: plain(getattr(obj, k)) for k in keys}


def active_invoices(e):
    items = EntryItem.objects.select_related(
        "cargo",
        "binding__classification__owner",
        "binding__classification__item__book",
        "binding__classification__product",
        "origin_proof__document",
        "permit__document",
    ).defer("origin_proof__document__data", "permit__document__data")
    return list(
        e.invoices.filter(void_reason="")
        .select_related("document", "author__user")
        .defer("document__data", "document__text")
        .prefetch_related(Prefetch("items", queryset=items))
    )


def validate_certificate(e, cargo, cert, origin, preference):
    if origin and preference:
        ensure(cert, "优惠待遇须有适用并经核验的原产地证明。")
    if not origin and (cargo.category in REVIEWED or cargo.category == Category.BONDED):
        ensure(cert, "专项货物须有对应许可、检验或监管凭据。")
    if not cert:
        return
    ensure(
        cert.shipment_id == e.shipment_id and cert.jurisdiction == e.jurisdiction,
        "请核实证明的关联单票和适用法域。",
    )
    if origin:
        ensure(
            cert.kind in ("origin", "preference") and cert.country == cargo.country,
            "请核对原产地证明类别和货物原产地。",
        )
        if preference:
            ensure(cert.kind == "preference", "请核对优惠原产地证明类型。")
    else:
        ensure(
            cert.kind in ("permit", "inspection", "regulated", "condition"),
            "请选择许可、检验或专项监管凭据。",
        )
    verify(cert, e.applicable_on)
    revision = cert.versions.first()
    ensure(
        revision and any(x["goods"]["pk"] == cargo.pk for x in revision.items),
        "凭据没有覆盖当前货项。",
    )


def check_item(e, g, binding, origin_proof, permit, preference, net, gross, method, valuation):
    ensure(g.shipment_id == e.shipment_id and not g.void_reason, "请核对当前货项。")
    ensure(
        binding and not binding.superseded and binding.cargo_id == g.pk,
        "请先为本票货项关联有效的本地归类。",
    )
    ensure(binding.cargo_version == g.version, "货项已有变动，请重新核实归类关联。")
    applicable(
        binding.classification, e.shipment.customer, e.jurisdiction, e.flow, e.applicable_on, g
    )
    ensure(net <= gross, "净重不能超过毛重。")
    ensure(e.flow != "import" or method != "export", "进口货物请核对估价方法。")
    if method not in ("transaction", "export"):
        ensure(valuation, "请提供估价方法适用依据。")
    validate_certificate(e, g, origin_proof, True, preference)
    validate_certificate(e, g, permit, False, preference)


def verify_items(e, d):
    verified = {b.cargo_id: b for b in bindings(e)}
    items = d["items"]
    ensure(len({x["position"] for x in items}) == len(items), "发票行号重复。")
    total = require_amount(d["total"], d["currency"])
    ensure(
        sum(require_amount(x["price"], d["currency"]) for x in items) == total,
        "发票逐项金额与发票总额不符。",
    )
    ensure(d["issued"] <= e.applicable_on, "发票日期晚于申报适用日。")
    active = used(e, d["replaced"])
    taken = set(active.exclude(invoice__entry=e).values_list("cargo_id", flat=True))
    allocated = defaultdict(lambda: [0, Decimal(0)])
    for pk, qty, gross in active.filter(invoice__entry=e).values_list(
        "cargo_id", "packages", "gross"
    ):
        allocated[pk][0] += qty
        allocated[pk][1] += gross
    for x in items:
        g = x["cargo"]
        ensure(g.pk not in taken, "已有其他同法域、同流向申报占用该货项。")
        x["binding"] = verified.get(g.pk)
        check_item(
            e,
            g,
            x["binding"],
            x["origin_proof"],
            x["permit"],
            x["preference"],
            x["net"],
            x["gross"],
            x["method"],
            x["valuation"],
        )
        allocated[g.pk][0] += x["packages"]
        allocated[g.pk][1] += x["gross"]
        ensure(
            allocated[g.pk][0] <= g.packages and allocated[g.pk][1] <= g.weight,
            "已分配件数或毛重超出货项。",
        )


def cert(c):
    if not c:
        return None
    return dict(
        id=c.pk,
        number=c.number,
        kind=c.kind,
        authority=c.authority,
        reference=c.reference,
        country=c.country,
        scheme=c.scheme,
        version=c.version,
        document=c.document.number,
        sha256=c.document.checksum,
        effective=str(c.effective),
        expires=plain(c.expires),
    )


def line_data(e, x):
    g = x.cargo
    check_item(
        e,
        g,
        x.binding,
        x.origin_proof,
        x.permit,
        x.preference,
        x.net,
        x.gross,
        x.method,
        x.valuation,
    )
    c = x.binding.classification
    b = c.item.book
    return dict(
        **attrs(x, ITEM_KEYS),
        id=x.pk,
        cargo_id=g.pk,
        sku=g.sku,
        category=g.category,
        package_type=g.package_type,
        origin=g.country,
        code=c.item.code,
        binding=x.binding_id,
        classification=c.number,
        decision=c.kind,
        ruling=c.reference,
        permits=c.permits,
        book=b.number,
        edition=b.edition,
        source=b.source,
        sha256=b.checksum,
        origin_proof=cert(x.origin_proof),
        permit=cert(x.permit),
    )


def invoice_data(e, inv):
    doc = inv.document
    ensure(
        doc.kind == "invoice"
        and not doc.archived_reason
        and doc.reviewed_by_id
        and doc.shipment_id == e.shipment_id
        and doc.version == inv.file_version,
        inv.reference + " · 发票原件或复核版本已变更，请替换。",
    )
    ensure(inv.issued <= e.applicable_on, "请核对发票日期与适用日。")
    lines = list(inv.items.all())
    ensure(
        lines
        and sum(require_amount(i.price, inv.currency) for i in lines)
        == require_amount(inv.total, inv.currency),
        "发票行金额与发票总额不符。",
    )
    return dict(
        id=inv.pk,
        reference=inv.reference,
        currency=inv.currency,
        total=formatted(inv.total, inv.currency),
        issued=str(inv.issued),
        document=dict(number=doc.number, version=doc.version, sha256=doc.checksum),
        correction=inv.correction,
        items=[line_data(e, x) for x in lines],
    )


def balance(e, invoices):
    totals = {}
    for inv in invoices:
        for x in inv.items.all():
            row = totals.setdefault(
                x.cargo_id,
                dict(
                    cargo=x.cargo,
                    packages=0,
                    gross=Decimal(0),
                    amounts=defaultdict(Decimal),
                    explanation=[],
                ),
            )
            row["packages"] += x.packages
            row["gross"] += x.gross
            row["amounts"][inv.currency] += x.price
            if inv.correction:
                row["explanation"].append(inv.correction)
    findings = []
    lines = list(e.shipment.cargo_lines.filter(void_reason="").order_by("pk"))
    for g in lines:
        total = totals.get(g.pk)
        name = g.sku or g.goods
        if not total:
            if not e.partial:
                findings.append([name, "missing"])
            continue
        if total["packages"] != g.packages or total["gross"] != g.weight:
            findings.append([name, "quantity"])
        if (
            g.value is not None
            and total["amounts"] != {g.currency: g.value}
            and not total["explanation"]
        ):
            findings.append([name, "value"])
    return totals, findings


ISSUES = {
    "missing": "缺少申报货项|Undeclared cargo",
    "quantity": "分配件重不符|Allocated packages or mass differ",
    "value": "货值或币种有差异，缺复核说明|Explain value or currency difference",
}


def shipment_snapshot(e):
    job = e.shipment
    return {
        **shipment_facts(job),
        "hbl": job.hbl,
        "mbl": job.consol.mbl if job.consol_id else "",
        "direct": job.direct,
    }


def capture(e, *, trade=True):
    job = e.shipment
    header = attrs(e, HEADER_KEYS)
    check_header(job, e.jurisdiction, e.flow, header)
    ensure(job.customer.active and job.shipper and job.consignee, "请核实客户、发货人与收货人。")
    verify_cargo(job)
    if trade:
        trade_check(job, day=e.applicable_on)
    invoices = active_invoices(e)
    ensure(invoices, "请至少核对一张商业发票。")
    totals, issues = balance(e, invoices)
    if issues:
        raise ValidationError([x + " · " + ISSUES[k].split("|")[0] for x, k in issues[:20]])
    ensure(
        not used(e).filter(cargo_id__in=totals).exclude(invoice__entry=e).exists(),
        "货项已用于其他申报。",
    )
    return dict(
        schema="portfold.entry.v1",
        number=e.number,
        jurisdiction=e.jurisdiction,
        flow=e.flow,
        shipment=shipment_snapshot(e),
        header=header,
        previous_reference=e.authority_ref,
        cargo=[
            {**cargo(totals[key]["cargo"]), **attrs(totals[key]["cargo"], ("currency", "value"))}
            for key in sorted(totals)
        ],
        invoices=[invoice_data(e, inv) for inv in invoices],
    )


def fresh(e, revision=None):
    revision = revision or e.versions.first()
    ensure(revision and revision.revision == e.revision, "请核对申报版本。")
    current = capture(e)
    if (
        canonical_digest(current) != revision.digest
        or canonical_digest(revision.payload) != revision.digest
    ):
        raise Conflict("申报底稿已变更，请重新核对并复核。")
    return revision
