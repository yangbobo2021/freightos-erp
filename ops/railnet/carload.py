# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Contract-specific input forms. No release or customs authority is presumed."""

from ..boards.base import command
from ..boards.forms import Lookup, choice, code, flag, number, proof, ref, text
from ..boards.freight import PARTIES
from ..planning import SNAPSHOT
from ..rail import common as c
from ..rail.models import RailNote
from . import billing, instructions, x12

SETUP = [
    ref("carrier", "签约承运人|Contracted carrier", PARTIES),
    choice("profile", "交换约定|Agreed profile", x12.PROFILES),
    choice("usage", "交换环境|Environment", x12.ENVS, default="T"),
    code("sender", "本方交换标识 ISA06|Sender ISA06", 15),
    choice(
        "qualifier",
        "标识限定码 ISA05|Qualifier",
        {"02": "02 · SCAC", "ZZ": "ZZ · 双方确认|ZZ · Mutually defined"},
    ),
    code("application", "应用代码 GS02|Application GS02", 12),
    choice("separator", "段终止符|Segment terminator", x12.SEPARATORS),
    c.ZONE,
    text("agreement", "现行伙伴约定与版本|Current agreement and edition", 140),
    proof("双方注册和授权依据|Registration and authorisation"),
]
NOTE = Lookup(
    RailNote,
    ("number", "reference", "plan__order__number"),
    lambda n: n.number + " · " + n.reference,
    lambda q, req, r: q.filter(issuer=r.carrier, state="verified", profile="na") if r else q.none(),
)


def location(key, zh, en):
    return [
        text(key + "_city", f"{zh}城市|{en} city", 19),
        code(key + "_region", f"{zh}州省代码|{en} state or province", 2),
        code(key + "_postal", f"{zh}邮编|{en} postal code", 10),
    ]


COMMON = [
    SNAPSHOT,
    code("interchange", "信封号 ISA13 · 9 位|Interchange control ISA13 · 9 digits", 9),
    code("batch", "功能组 GS06|Group control GS06", 9),
    code("transaction", "事务号 ST02 · 4 至 9 位|Transaction control ST02 · 4 to 9 digits", 9),
    *location("start", "发货方", "Shipper"),
    *location("end", "收货方", "Consignee"),
    text("contact", "托运联系人|Shipper contact", 60),
    text("phone", "十位电话|Ten-digit telephone", 10),
    text("seal", "封志号（跨境必填）|Seal, required across borders", 15, False),
]
SECTION = choice(
    "section",
    "Section 7 签署情况|Section 7",
    {"N": "N · 未签署|N · Not signed", "S": "S · 已签署|S · Signed"},
)
BNSF = [
    choice("payment", "结算条款|Payment", {"PP": "预付|Prepaid", "CC": "到付|Collect"}),
    choice(
        "price_kind",
        "定价依据类型|Price basis",
        {"CT": "CT · 合同|CT · Contract", "PR": "PR · 价格|PR · Price"},
    ),
    text("price", "定价依据编号|Price reference", 30),
    code("price_issuer", "价格发布方代码|Price issuer", 10),
]
CANADIAN = [
    text("email", "托运人邮箱|Shipper email", 80),
    code("pack", "三位包装代码|Three-character package code", 3),
    number("measurement", "体积 MEA · CR|Volume MEA · CR", places=4, lo="0.0001", required=False),
    number("density", "密度 MEA · KC|Density MEA · KC", places=4, lo="0.0001", required=False),
]
BORDER = [
    code("origin", "货物原产国代码|Country of origin", 2),
    code("hs", "已核实税则编码|Verified tariff code", 12),
    text("purchase", "采购单号|Purchase order", 30, False),
    text("broker", "目的国报关代理|Destination customs broker", 35),
    text("broker_address", "代理地址|Broker street", 35),
    *location("broker", "代理", "Broker"),
    text("broker_authority", "代理委托与核实凭证|Broker authorisation", 180),
    text("cross_proof", "原产地、编码与跨境依据|Origin, classification and border evidence", 220),
]
CROSSING = {
    "USCA": [
        choice(
            "filing", "已核美国出口凭据类型|Verified US export basis", {"ITN": "ITN", "CEN": "CEN"}
        ),
        text("export_ref", "备案或经核准的豁免引用|Filing or approved exemption reference", 30),
    ],
    "CAUS": [
        flag("same_importer", "已核收货人与进口人一致|Consignee confirmed as importer"),
        flag("proforma", "已确认适用形式发票 10 及约定代码 2|Pro forma 10 and code 2 confirmed"),
        text("agreement", "进口约定引用 WM|WM reference", 30, False),
        choice("currency", "发票币种|Invoice currency", {"CAD": "CAD", "USD": "USD"}),
        code("unit", "件数对应计量单位代码|Unit for the declared piece count", 2),
        number("value", "发票金额|Invoice value", lo="0.01", hi="999999.99", places=2),
    ],
}


def action(kind):
    def prepare(board, r, d):
        return instructions.build(board, r, d, kind)

    prepare.__name__ = "prepare_" + kind
    weight = (
        number("net_lb", "经核实净重 lb（磅）|Verified net weight lb", hi="99999999")
        if kind in ("USUS", "USCA")
        else number("net", "经核实净重 kg|Verified net weight kg", hi="99999999")
    )
    fields = [
        *COMMON,
        weight,
        text("scale", "托运人认证称重凭据|Shipper-certified scale record", 180),
    ]
    if kind == "bnsf" or kind in CROSSING:
        fields.append(SECTION)
    fields.extend(BNSF if kind == "bnsf" else CANADIAN)
    if kind in CROSSING:
        fields.extend([*BORDER, *CROSSING[kind]])
    if kind != "bnsf":
        fields.append(
            flag(
                "release",
                "有明确放车授权，确认预付、发货人付费与 M3 R 指令|Release authorised. Confirm prepayment, shipper as payer and M3 R",
            )
        )
    fields.extend([text("authority", "本次托运与约定权限|Shipment authority", 240), proof()])
    return command("prepare-" + kind, billing.ATTACH[kind], fields, when=billing.active)(prepare)
