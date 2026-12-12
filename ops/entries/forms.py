# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.forms import choice, code, count, day, flag, lines, number, proof, ref, text
from ..boards.freight import INCOTERMS, JOBS, country, currency, money
from ..dossiers.common import ISSUED
from ..tariff.parsing import FLOWS
from .common import ACTIVE, AGENCY, CARGO, DOCUMENT, KINDS, VALUATION

SOURCE = [ref("shipment", "关联单票|Shipment", JOBS)]
IDENTITY = [
    *SOURCE,
    country("jurisdiction", "申报法域|Jurisdiction"),
    choice("flow", "方向|Flow", FLOWS),
]


def header(e=None):
    def val(k, default=None):
        return getattr(e, k, default)

    return [
        choice("kind", "申报方式|Declaration type", KINDS, default=val("kind", "standard")),
        code("procedure", "当地程序码|Local procedure", 32, default=val("procedure")),
        code("office", "海关机构代码|Customs office", 40, default=val("office")),
        choice("representation", "申报身份|Representation", AGENCY, default=val("representation")),
        text("declarant", "申报人|Declarant", 160, default=val("declarant")),
        code(
            "declarant_id_code", "申报人注册号|Declarant ID", 80, default=val("declarant_id_code")
        ),
        text("party", "进出口商|Importer or exporter", 180, default=val("party")),
        code(
            "party_id_code",
            "进出口商注册号|Importer or exporter ID",
            80,
            default=val("party_id_code"),
        ),
        choice("incoterm", "成交方式|Trade term", INCOTERMS, default=val("incoterm")),
        text("named_place", "指定地点|Named place", 160, default=val("named_place")),
        text("transport", "关联运单或运输单据|Transport document", 120, default=val("transport")),
        text("previous", "前序单证或申报号|Previous document", 160, False, default=val("previous")),
        day(
            "applicable_on",
            "申报适用日|Effective date",
            default=val("applicable_on", timezone.localdate()),
        ),
        day("due", "办理期限|Due", default=val("due")),
        flag("partial", "仅申报部分货项|Subset of cargo lines", default=val("partial", False)),
        proof("申报委托和资料依据|Mandate and evidence"),
    ]


def opening(board, obj):
    return [*IDENTITY, *header()]


def edits(board, obj):
    return header(obj)


READ = [
    ref("document", "已复核商业发票|Reviewed invoice", DOCUMENT),
    ref("replaced", "替换原记录|Replace prior invoice", ACTIVE, False),
]
ITEMS = [
    count("position", "原行号|Invoice line", hi=99999999),
    ref("cargo", "货项|Cargo line", CARGO),
    text("description", "申报品名|Declaration description", 240),
    number("quantity", "成交数量|Quantity"),
    code("unit", "单位|Unit", 12),
    money("price", "行总额|Line amount"),
    count(
        "packages",
        "件数|Packages",
        lo=0,
        hi=2147483647,
        hint="同包装分行时可填 0|Use zero for additional items in a shared package",
    ),
    number("net", "净重 kg|Net kg"),
    number("gross", "毛重 kg|Gross kg"),
    code("procedure", "程序码变更|Procedure override", 32, False),
    text("additional", "附加码|Additional codes", 180, False),
    choice("method", "作价依据|Valuation method", VALUATION, default="transaction"),
    text("valuation", "估价说明|Valuation evidence", 300, False),
    code("preference", "优惠待遇码|Preference code", 40, False),
    ref("origin_proof", "原产地证明|Origin evidence", ISSUED, False),
    ref("permit", "专项监管凭据|Regulated goods evidence", ISSUED, False),
]
INVOICE = [
    *READ,
    text("reference", "发票号|Invoice reference", 100),
    day("issued", "开票日|Issue date"),
    currency(),
    money("total", "发票总额|Invoice total"),
    lines("items", "商品行|Items", ITEMS, hi=200),
    text("correction", "差异及修正依据|Differences and adjustments", 300, False),
    text("snapshot", "匹配版本|Matching version", 64, False, readonly=True),
    proof("核对原件及商品依据|Invoice and goods verification"),
]
