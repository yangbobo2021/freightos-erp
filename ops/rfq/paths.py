# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Paths and bounded observations supplied by the enquiry desk."""

from ..actions.guidance import Path
from ..foundation.fingerprints import digest
from ..models import Enquiry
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
        to=f"/rfqs/{row['id']}" + (f"#{path.anchor}" if path.anchor else ""),
    )
    if prepare and path.draft and not block:
        observation["document"] = row["supplier_draft"].get("en" if en else "zh", "")
    if block and row["stage"] in ("review", "supplement"):
        observation["to"] = f"/inbox/{row['id']}"
    return observation


@consistent_read
def source(path, request, selected, now, en, prepare):
    item = Enquiry.objects.filter(workspace=request.workspace, pk=selected).first()
    if not item:
        return {}
    return dict(
        record=item.number,
        version=item.version,
        to=f"/inbox/{item.pk}",
        basis=digest([item.version, item.edition, item.state]),
        issue=("The enquiry is closed." if en else "询价已结束。")
        if item.state in ("won", "archived")
        else "",
    )


PATHS = (
    Path(
        "rfq.verify",
        "核对客户来件与补件|Verify an enquiry and amendments",
        "/inbox",
        (
            "委托收件箱|Inbox",
            "委托原文|Original message",
            "识别与复核|Extract & review",
            "确认复核|Confirm review",
        ),
        "核对委托与最新补件、客户、起讫地、货量和时限，逐项解决差异。|Check the current message, amendments, customer, routing, quantities and deadlines. Resolve discrepancies.",
        "保存本版核对结果与原件依据，仍须另行报价。|Save this review with original evidence. A quote is a separate step.",
        "inbox.review",
        "inbox",
        follows=("rfq.rates", "rfq.supplier"),
        inspect=source,
        reference="E",
    ),
    Path(
        "rfq.follow",
        "跟进客户与补充资料|Follow up with the customer",
        "/rfqs",
        (ROOT, DETAIL, "登记跟进|Log follow-up"),
        "询价在办，按实际联系或内部跟进记录凭据。客户补件用登记补件。|Open enquiry. Record actual contact or an internal follow-up. Use Add reply for additional material.",
        "记录渠道、凭据及跟进计划。补件后须核对最新委托。|Record channel, evidence and follow-up plan. Review new material separately.",
        "rfqs.contact",
        "inbox",
        follows=("rfq.verify",),
        inspect=observe,
        reference="E",
    ),
    Path(
        "rfq.end",
        "登记询价流失|Record an enquiry loss",
        "/rfqs",
        (ROOT, DETAIL, "登记流失|Record loss"),
        "在办询价，当前经办人有权处理，已核实客户结论和相关报价。|Open and assigned or authorised. Verify the customer decision and related quotes.",
        "保留原因和记录，核实受影响的有效报价后方可结束跟进。|Record the reason and review affected active offers before closing.",
        "rfqs.loss",
        "inbox",
    ),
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
        preview_only=True,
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
        draft="根据所选询价准备给供应商的询价邮件或消息草稿，可编辑，不外发也不登记。|Prepare an editable supplier RFQ email or message from the selected enquiry. No transmission or contact log.",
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
        observation="compare_bids",
        preview_only=True,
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
    "rfq.review": ("rfq.verify",),
    "rfq.supplement": ("rfq.verify",),
    "rfq.waiting": ("rfq.follow", "rfq.verify"),
    "rfq.revise": ("offer.reprice",),
    "rfq.declined": ("rfq.follow", "rfq.end"),
    "rfq.expired": ("rfq.follow", "rfq.end"),
    "rfq.source": ("rfq.rates", "rfq.supplier"),
    "rfq.buying": ("rfq.reply", "rfq.compare"),
    "rfq.price": ("rfq.compare", "rfq.select"),
}
