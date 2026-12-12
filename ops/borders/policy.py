# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit, tenant-reviewed rules. Never infer official clearance from a route."""

import re

from django.db.models import Q
from django.utils import timezone

from ..access import Conflict
from ..boards.freight import canonical_digest, ensure
from ..entries.validation import attrs, fresh
from ..movement import Direction
from ..records import ensure_open
from .models import BorderProfile

PROFILES = "border-profiles"
FILINGS = "filings"
RETIRED = ("abandoned", "refused", "cancelled", "replaced", "returned")
CHANNELS = {
    "broker": "代理交接|Broker hand-off",
    "portal": "授权门户|Authorized portal",
    "offline": "线下提交|In person",
    "gateway": "授权接口|Authorized gateway",
}
LEVELS = {"header": "申报表头|Header", "item": "逐个商品行|Goods item"}
CONDITIONS = {
    "always": "必填|Always",
    "optional": "选填|Optional",
    "permit": "有许可|Permit provided",
    "preference": "申报优惠|Preference requested",
}
TYPES = {
    "code": "代码|Uppercase code",
    "text": "文字|Text",
    "country": "国家地区|Country or region",
    "date": "日期|Date",
    "quantity": "正数|Positive quantity",
    "digits": "数字串|Digits",
}
DOCS = {
    "packing": "装箱单|Packing list",
    "hbl": "分运单|House bill",
    "mbl": "主运单|Master bill",
    "booking": "订舱单|Booking",
    "si": "托运单|Instructions",
    "other": "其他证明|Supporting document",
}
BASE = {"history": "往票核验结果|Prior confirmed values", "procedure": "程序码|Procedure"}
HEADER = {
    "party_id_code": "进出口商标识|Trader ID",
    "declarant_id_code": "申报人标识|Declarant ID",
    "office": "机构|Office",
    "transport": "运输单证|Transport document",
    "entry": "申报编号|Declaration number",
    "incoterm": "成交条款|Incoterm",
    "named_place": "指定地点|Named place",
    "origin": "发运国|Departure country",
    "destination": "目的国|Destination country",
}
LINES = {
    "code": "归类编码|Tariff code",
    "additional": "附加码|Additional codes",
    "permit": "许可证|License",
    "preference": "优惠码|Preference",
    "country": "原产地|Origin",
    "quantity": "成交数量|Quantity",
    "unit": "成交单位|Unit",
    "invoice": "发票号|Invoice reference",
    "sku": "货号|SKU",
}
SOURCES = {**BASE, **HEADER, **LINES}
SCALARS = (
    "code",
    "edition",
    "jurisdiction",
    "flow",
    "mode",
    "channel",
    "authority",
    "recipient",
    "source",
    "valid_from",
    "valid_until",
    "mandatory",
    "code_digits",
)


def specification(profile):
    return {**attrs(profile, SCALARS), "fields": profile.fields, "documents": profile.documents}


def token(profile):
    return canonical_digest(specification(profile))


def choices(field):
    return [s.strip() for s in field["allowed"].split(",")] if field["allowed"] else []


def validate(d):
    ensure(d["valid_from"] <= d["valid_until"], "适用日期倒置。")
    ensure(d["code_digits"] == 0 or 6 <= d["code_digits"] <= 16, "商品编码长度请填 6 到 16 或 0。")
    keys = set()
    labels = set()
    for f in d["fields"]:
        k = f["key"]
        ensure(
            re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", k) and k not in keys,
            "请以字母开头并使用唯一的字母、数字或下划线字段代码。",
        )
        keys.add(k)
        for name in ("zh", "en"):
            alias = f["scope"], name, f[name].casefold()
            ensure(
                "|" not in f[name] and alias not in labels, "请使用同层级唯一且不含竖线的字段标题。"
            )
            labels.add(alias)
        header = f["scope"] == "header"
        if header:
            ensure(f["condition"] in ("always", "optional"), "表头不适用商品行条件。")
        ensure(
            not f["source"] or f["source"] in BASE or f["source"] in (HEADER if header else LINES),
            "请选择适用层级的预填来源。",
        )
        if f["allowed"]:
            opts = choices(f)
            ensure(
                f["kind"] == "code"
                and len(opts) == len(set(opts))
                and all(x and len(x) <= f["length"] and "|" not in x for x in opts),
                "受控值只适用于代码，须唯一且在长度限制内。",
            )
    ensure(len({r["kind"] for r in d["documents"]}) == len(d["documents"]), "重复的必备单证类型。")


def candidates(e):
    return BorderProfile.objects.filter(
        Q(mode="") | Q(mode=e.shipment.mode),
        workspace=e.workspace_id,
        state="active",
        jurisdiction=e.jurisdiction,
        flow=e.flow,
        valid_from__lte=e.applicable_on,
        valid_until__gte=e.applicable_on,
    ).order_by("-mode", "-mandatory", "-valid_from", "code")


def check(e, p, v):
    ensure_open(e.shipment)
    ensure(
        e.state == "approved"
        and v
        and v.status == "approved"
        and e.revision == v.revision
        and v.entry_id == e.pk,
        "请使用当前已批准的申报版本。",
    )
    ensure(
        candidates(e).filter(pk=p.pk).exists(), "规则未生效、已替代或与日期、法域、方向、方式不符。"
    )
    if p.digest != token(p):
        raise Conflict("区域规则摘要不一致。")
    fresh(e, v)
    if p.code_digits:
        for inv in v.payload["invoices"]:
            for line in inv["items"]:
                code = line["code"]
                ensure(
                    len(code) == p.code_digits and code.isascii() and code.isdigit(),
                    f"{inv['reference']} · {line['position']} · 请核对本地编码长度。",
                )


def require_coverage(job, scopes, flow, at):
    if job.direction == Direction.DOMESTIC:
        return
    applicable = timezone.localdate(at) if hasattr(at, "hour") else at or timezone.localdate()
    policies = BorderProfile.objects.filter(
        Q(mode="") | Q(mode=job.mode),
        workspace=job.workspace_id,
        state="active",
        mandatory=True,
        valid_from__lte=applicable,
    )
    for side, market in [("export", job.origin[:2]), ("import", job.destination[:2])]:
        if flow and side != flow:
            continue
        if job.direction in (Direction.IMPORT, Direction.EXPORT) and job.direction != side:
            continue
        if (side, market) not in scopes and policies.filter(
            flow=side, jurisdiction=market
        ).exists():
            raise Conflict(f"{market} · 此线路须先办理申报并核验放行。")
