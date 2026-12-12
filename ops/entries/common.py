# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import Lookup
from ..boards.freight import ensure
from ..models import CargoLine, Document
from .models import Entry, TradeInvoice

ENTRIES = "entries"
KINDS = {
    "standard": "标准申报|Standard",
    "pre": "提前申报|Pre-lodged",
    "simplified": "简化申报|Simplified",
    "supplement": "补充申报|Supplementary",
    "temporary": "暂时进出境|Temporary movement",
    "return": "复运进出境|Re-import or re-export",
    "warehouse": "仓储监管|Customs warehousing",
    "processing": "加工贸易|Processing",
}
AGENCY = {
    "self": "自行申报|Self",
    "direct": "直接代理|Direct representation",
    "indirect": "间接代理|Indirect representation",
    "other": "其他授权|Other mandate",
}
VALUATION = {
    "transaction": "成交价格|Transaction value",
    "identical": "相同货物|Identical goods",
    "similar": "类似货物|Similar goods",
    "deductive": "倒扣|Deductive",
    "computed": "计算|Computed",
    "fallback": "其他合理基础|Fallback",
    "export": "出口作价|Export value",
}
STATES = {
    "draft": "准备中|Preparing",
    "review": "待复核|Review",
    "correction": "待更正|Correction",
    "approved": "待递交|Approved for filing",
    "sent": "已递交|Submitted",
    "accepted": "已受理|Accepted",
    "query": "待补料|More information",
    "held": "待查验|Hold",
    "released": "已放行|Released",
    "void": "已取消|Void",
}
REVISION_STATES = {
    **STATES,
    "recalled": "已撤回|Recalled",
    "rejected": "复核退回|Returned",
    "replaced": "已更正|Replaced",
    "refused": "外部退回|Refused",
}
HEADER_KEYS = (
    "procedure",
    "kind",
    "office",
    "declarant",
    "declarant_id_code",
    "party",
    "party_id_code",
    "representation",
    "incoterm",
    "named_place",
    "transport",
    "previous",
    "applicable_on",
    "due",
    "partial",
)
ITEM_KEYS = (
    "position",
    "description",
    "quantity",
    "unit",
    "price",
    "packages",
    "net",
    "gross",
    "procedure",
    "additional",
    "method",
    "valuation",
    "preference",
)

DOCUMENT = Lookup(
    Document,
    ("number", "filename"),
    lambda x: x.number + " · " + x.filename,
    lambda q, req, e: q.filter(
        shipment_id=e.shipment_id, kind="invoice", archived_reason="", reviewed_by__isnull=False
    ).defer("data"),
)
CARGO = Lookup(
    CargoLine,
    ("sku", "goods", "lot", "country"),
    lambda x: f"{x.sku} · {x.goods} · {x.country} · {x.lot} · {x.weight} kg",
    lambda q, req, e: q.filter(shipment_id=e.shipment_id, void_reason=""),
)
ACTIVE = Lookup(
    TradeInvoice,
    ("reference", "document__filename"),
    lambda x: x.reference + " · " + x.currency,
    lambda q, req, e: q.filter(entry=e, void_reason=""),
)
ENTRY = Lookup(
    Entry,
    ("number", "shipment__number", "transport", "party", "authority_ref"),
    lambda x: x.number + " · " + x.shipment.number + " · " + x.jurisdiction,
    lambda q, req, obj: q.exclude(state="void").select_related("shipment"),
)


def editable(e):
    return e.state in ("draft", "correction")


def detail_path(e):
    return route(ENTRIES, e.pk)


def todo(req, e):
    code = "customs-entry"
    path = detail_path(e)
    resolve_action(req, path, code, e.state)
    if e.state in ("released", "void"):
        return
    request_action(
        req,
        path,
        code,
        f"{e.shipment.number} · 申报{STATES[e.state].split('|')[0]}",
        "请由关务核实申报资料与实际回执。",
        shipment=e.shipment,
        owner=e.editor if editable(e) else None,
        due=e.due,
        urgent=e.state in ("correction", "query", "held"),
    )


def check_header(job, jurisdiction, flow, d):
    actual = job.origin[:2] if flow == "export" else job.destination[:2]
    ensure(job.direction != "domestic", "境内业务请使用相应监管记录。")
    ensure(
        actual == jurisdiction or job.direction in ("cross_trade", "transit"),
        "请核查法域与单票起讫地。",
    )
    if d["kind"] in ("supplement", "return"):
        ensure(d["previous"], "请提供原申报或前序单据编号。")
    if d["representation"] == "self":
        ensure(d["party_id_code"] == d["declarant_id_code"], "自行申报的注册编号不一致。")
