# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Paths and bounded observations supplied by the enquiry desk."""

from ..actions.guidance import Path
from ..report_read import consistent_read
from .detail import details
from .progress import records

ROOT = "客户询价|Enquiries"
DETAIL = "询价详情|Enquiry details"
PROCUREMENT = (ROOT, DETAIL, "采购询价与比选|Supplier requests & bids")
NEEDS = "在办，客户有效，已核对路线、品名、货类、装载单元及数量。|Open with active customer, verified route, goods, cargo type, packaging and quantity."
COMPARISON = "只在同服务、同币种内比较含采购附加费的总成本与预计到达。|Compare total costs including surcharges and projected arrival within one service and currency."


@consistent_read
def dossier(request, selected, now):
    item = records(request.workspace, details=True).filter(pk=selected).first()
    if not item:
        return {}
    row = details(request, item, now=now)
    if not row.get("basis"):
        return {}
    return {
        k: row[k]
        for k in ("id", "number", "version", "basis", "entry_blocks", "supplier_draft", "stage")
    }


def observe(path, request, selected, now, en, prepare):
    row = dossier(request, selected, now)
    if not row:
        return {}
    block = row["entry_blocks"].get(path.key.split(".")[-1])
    observation = dict(
        record=row["number"],
        version=row["version"],
        basis=row["basis"],
        stage=row["stage"],
        issue=block[en] if block else "",
        to=f"/rfqs/{row['id']}#" + path.anchor,
    )
    if prepare and path.key == "rfq.supplier" and not block:
        observation["document"] = row["supplier_draft"].get("en" if en else "zh", "")
    return observation


PATHS = (
    Path(
        "rfq.rates",
        "比选有效运价|Compare valid tariffs",
        "/rfqs",
        (
            ROOT,
            DETAIL,
            "对客报价|Customer offers",
            "创建报价|Create quote",
            "可用运价|Available rates",
        ),
        "在办，客户有效且已核对，不在等待补件或待改报。核对起讫地、方式、方向、货类和装载单元，有匹配时才显示可用运价。|Open and verified with active customer, no pending clarification or revision. Rates appear only for matching endpoints, mode, direction, cargo and equipment.",
        "选用运价只回填报价表单。核对计费基础、币种、有效期和附加费后另行提交。|Selecting a rate fills the form only. Review basis, currency, validity and surcharges before submitting.",
        "quotes.create",
        "inbox",
        "customer-offers",
        ("rfq.supplier",),
        observe,
        reference="E",
    ),
    Path(
        "rfq.supplier",
        "向供应商询价|Request supplier prices",
        "/rfqs",
        (
            *PROCUREMENT,
            "供应商询价草稿|Request draft for suppliers",
            "复制草稿|Copy draft",
            "人工核对并通过外部渠道发出|Review and send outside Portfold",
            "登记供应商询价|Log supplier request",
        ),
        NEEDS,
        "登记只记录已发生的联系，不会发信。已联系后填写供应商、服务范围、渠道、回复期限和凭据。|Logging only records an actual contact and sends no message. After contact, enter supplier, service, channel, response deadline and evidence.",
        "rfqs.source",
        "inbox",
        "suppliers",
        ("rfq.reply", "rfq.compare"),
        observe,
        reference="E",
    ),
    Path(
        "rfq.reply",
        "登记供应商回价|Record supplier reply",
        "/rfqs",
        (*PROCUREMENT, "等待回价的供应商记录|Pending request", "登记回价|Record supplier reply"),
        "供应商请求仍待答复，来件与本版需求匹配。|A pending request matching this version of the enquiry.",
        "按供应商凭据登记价格、附加费、时效及有效期，或记录拒绝原因。|Record rates, surcharges, transit and validity or a decline using supplier evidence.",
        "rfqs.bid",
        "inbox",
        "suppliers",
        ("rfq.compare",),
        observe,
        reference="E",
    ),
    Path(
        "rfq.compare",
        "比选供应商回价|Compare supplier bids",
        "/rfqs",
        (*PROCUREMENT, "辅助比选|Compare bids"),
        "已有供应商请求。|A supplier request exists.",
        COMPARISON,
        "rfqs.select",
        "inbox",
        "suppliers",
        ("rfq.select",),
        observe,
        reference="E",
    ),
    Path(
        "rfq.select",
        "采用回价|Use a supplier bid",
        "/rfqs",
        (*PROCUREMENT, "用回价起草报价|Quote from bid"),
        "需求版本匹配，回价有效并满足交期。|Valid response for this version, meeting delivery requirements.",
        "用所选回价准备报价，出具前仍需审批。|Prepare a quote from the bid. Approval is still required before issue.",
        "rfqs.select",
        "inbox",
        "suppliers",
        (),
        observe,
        reference="E",
    ),
)

SUGGESTIONS = {
    "rfq.source": ("rfq.rates", "rfq.supplier"),
    "rfq.buying": ("rfq.reply", "rfq.compare"),
    "rfq.price": ("rfq.compare", "rfq.select"),
}
