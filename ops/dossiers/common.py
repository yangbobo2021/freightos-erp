# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Snapshot business facts. Links always resolve inside the job's workspace."""

from django.utils import timezone

from ..access import LEADS, OPERATIONS, Conflict
from ..boards.forms import Lookup
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Document, Role, Stage
from .models import Certificate

AUTHORS = (*OPERATIONS, Role.CUSTOMS, Role.SERVICE)
REVIEWERS = (*LEADS, Role.CUSTOMS)
ORIGIN = ("origin", "preference")
CERTIFICATES = {
    "origin": "非优惠原产地证明|Non-preferential origin",
    "preference": "优惠原产地证明|Preferential origin",
    "inspection": "检验检疫证明|Inspection",
    "permit": "许可证|Permit",
    "insurance": "保险凭证|Insurance",
    "condition": "温控或专项证明|Special handling evidence",
    "quality": "质量证明|Quality",
    "regulated": "监管随附证明|Regulated goods evidence",
    "declaration": "危险货物声明|Dangerous goods declaration",
}
FILES = {
    "invoice": "商业发票|Commercial invoice",
    "packing": "装箱单|Packing list",
    "hbl": "分运单|House bill",
    "mbl": "主运单|Master bill",
    "booking": "订舱回执|Booking confirmation",
    "si": "托运指示|Shipping instructions",
    "pod": "签收单|Proof of delivery",
    "other": "其他证明|Other evidence",
}
PURPOSES = {**FILES, **CERTIFICATES}
LINES = {
    "missing": "缺件|Missing",
    "ready": "已备妥|Prepared",
    "sent": "待回执|Awaiting",
    "accepted": "收妥|Accepted",
    "returned": "退补|Returned",
}
DOSSIERS = {
    "collect": "集档中|Collecting",
    "review": "待复核|Review",
    "ready": "可交接|Ready",
    "sent": "等回执|Awaiting receipts",
    "change": "待补正|Corrections",
    "complete": "收妥|Accepted",
    "void": "已撤销|Cancelled",
}
PAPERS = {
    "draft": "待准备|Draft",
    "review": "待复核|Review",
    "ready": "待送审|Ready",
    "sent": "待答复|Filed",
    "change": "待补料|Changes",
    "recheck": "需核实处置|Disposition required",
    "received": "待验真|Check required",
    "verified": "已验真|Verified",
    "revoked": "已撤销|Revoked",
    "void": "已取消|Cancelled",
}
CERT_SLUG = "certificates"
PACK_SLUG = "dossiers"
GATES = {
    x.value: x.label
    for x in (
        Stage.BOOKED,
        Stage.LOADED,
        Stage.DEPARTED,
        Stage.CLEARED,
        Stage.ARRIVED,
        Stage.RELEASED,
        Stage.DELIVERED,
        Stage.CLOSED,
    )
}


def mutable(r):
    return r.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED)


def pack_path(r):
    return f"/work/{PACK_SLUG}/{r.pk}"


def cert_path(c):
    return f"/work/{CERT_SLUG}/{c.pk}"


def reviewed(q, req, r):
    return q.filter(shipment_id=r.shipment_id, archived_reason="", reviewed_by__isnull=False).only(
        "filename", "number", "version", "checksum", "shipment_id", "kind", "mime"
    )


PROOFS = Lookup(
    Document, ("number", "filename", "kind"), lambda d: d.number + " · " + d.filename, reviewed
)
ISSUED = Lookup(
    Certificate,
    ("number", "reference", "authority"),
    lambda c: c.number + " · " + c.reference + " · " + c.authority,
    lambda q, req, r: q.filter(shipment_id=r.shipment_id, state="verified"),
)


def shipment_facts(job):
    return {
        k: getattr(job, k)
        for k in (
            "number",
            "mode",
            "direction",
            "origin",
            "destination",
            "shipper",
            "consignee",
            "goods",
            "category",
            "customer_id",
            "packages",
            "incoterm",
        )
    } | {"weight": fmt(job.weight), "volume": fmt(job.volume)}


def cargo(item):
    return {
        k: getattr(item, k)
        for k in (
            "pk",
            "country",
            "category",
            "sku",
            "hs_code",
            "goods",
            "packages",
            "package_type",
            "lot",
            "serial",
            "clearance_ref",
        )
    } | {"weight": fmt(item.weight), "volume": fmt(item.volume)}


def source(j):
    return {str(x.pk): x for x in j.cargo_lines.filter(void_reason="").order_by("pk")}


def fresh(c, v=None, *, lines=None):
    v = v or c.versions.first()
    if not v:
        return True
    if v.facts["shipment"] != shipment_facts(c.shipment):
        return False
    if c.kind == "declaration":
        from .declaration import current

        return current(c, v)
    if lines is None:
        lines = source(c.shipment)
    return all((o := lines.get(str(x["goods"]["pk"]))) and x["goods"] == cargo(o) for x in v.items)


def verify(c, when):
    if not fresh(c):
        raise Conflict(localized("{0} · 当前货物与申请底稿不符，请办理补正。", c.number))
    ensure(
        c.state == "verified"
        and c.document_id
        and c.document.version == c.file_version
        and not c.document.archived_reason,
        localized("{0} · 请核对有效凭据及复核版本。", c.number),
    )
    ensure(
        c.effective <= when and (not c.expires or c.expires >= when),
        localized("{0} · 使用日期不在有效期内。", c.number),
    )


def chronological(t, after=None):
    ensure(t <= timezone.now() and (not after or t >= after), "请按实际发生顺序登记回执。")
