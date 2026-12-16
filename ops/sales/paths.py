# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Quote and conversion steps tied to the live publication and source version."""

from ..actions.guidance import Path
from ..foundation.fingerprints import digest
from ..models import Quote
from ..report_read import consistent_read
from .offers import describe

QUOTES = "报价管理|Quotes"
CURRENT = "当前版本有效，委托、价格和履约条件已核实。|Current version with verified instructions, price and service conditions."


def gate(path, quote, offer, day):
    sent = offer.get("release")
    key = path.command
    if key == "quotes.create":
        if quote.source_changed:
            return "请先核实最新委托。|Check the latest enquiry first."
        if (
            not sent
            or sent["status"] != "change"
            or sent["abandoned_at"]
            or offer.get("replacement")
        ):
            return "需要待改报且没有后续版本的报价。|Select a quote awaiting revision without a successor."
        return ""
    if key == "quotes.respond":
        if not sent or sent["status"] not in ("issued", "received") or quote.state != "approved":
            return "需要已出具且等待客户答复的报价。|Choose an issued quote awaiting the customer's reply."
        return ""
    if quote.source_changed:
        return "来件已变，请核实最新委托。|The enquiry has changed. Verify the latest instructions."
    if quote.valid_until < day:
        return "报价已过期，请先重新核价。|The quote expired. Review pricing first."
    if any(risk != "changed" for risk in offer["risks"]):
        return "请先在报价详情核实履约与价格风险。|Review the service and pricing risks on this quote first."
    if key == "quotes.review":
        if quote.state != "draft":
            return "只有当前草稿可审批。|Choose a current draft for approval."
    elif quote.state != "approved":
        return "需要已批准的报价。|Choose an approved quote."
    elif key == "quotes.issue" and sent:
        return (
            "此版出具已有记录，请核对客户反馈。|Issue already recorded. Check the customer's reply."
        )
    elif key == "quotes.accept" and sent and sent.get("booking"):
        return "已关联门户委托，请从查看订舱委托核实转单。|Open the linked booking request to verify conversion."
    return ""


@consistent_read
def quote(path, request, selected, now, en, prepare):
    obj = Quote.objects.filter(workspace=request.workspace, pk=selected).first()
    if not obj:
        return {}
    report = describe(obj)
    block = gate(path, obj, report, now.date())
    return dict(
        record=obj.number,
        version=obj.version,
        basis=digest([obj.version, report, block]),
        to=f"/quotes/{obj.pk}",
        issue=block.split("|")[en] if block else "",
    )


def step(key, title, steps, condition, effect, command, following=()):
    return Path(
        key,
        title,
        "/quotes",
        (QUOTES, *steps),
        condition,
        effect,
        command,
        "quotes",
        follows=following,
        inspect=quote,
        reference="Q",
    )


PATHS = (
    step(
        "offer.reprice",
        "按客户反馈改报|Reprice after customer feedback",
        ("客户要求改价的报价|Quote with a change request", "重新核价|Reprice"),
        "原报价待改报，尚未结束或生成替代版，委托仍为当前版。|Pending revision on current instructions with no successor and no closure.",
        "从原报价准备关联的新版本，重新核对价格和有效期并办理审批。|Prepare a linked revision, check prices and validity, and obtain approval again.",
        "quotes.create",
        ("offer.approve",),
    ),
    step(
        "offer.approve",
        "审批当前报价|Review quote draft",
        ("报价草稿|Quote draft", "批准报价|Approve quote", "审批意见|Review note"),
        CURRENT,
        "主管复核，亏损时必须说明。批准后仍需出具和确认成交。|A lead reviews and explains a loss. Issue and customer acceptance remain separate.",
        "quotes.review",
        ("offer.issue",),
    ),
    step(
        "offer.issue",
        "出具与登记报价|Issue a quote",
        (
            "已批准的报价|Approved quote",
            "打印客户报价|Print quote",
            "核实实际交付|Verify delivery",
            "登记出具报价|Record issue",
        ),
        "已批准、有效且未登记出具。|Approved, valid and not yet issued.",
        "登记实际渠道、收件人、凭据和下次跟进日，不代发邮件。门户发布另有确认。|Record channel, recipient, proof and follow-up. No email sent. Portal publication requires separate confirmation.",
        "quotes.issue",
        ("offer.response",),
    ),
    step(
        "offer.response",
        "登记客户反馈|Record customer response",
        ("已出具的报价|Issued quote", "登记客户反馈|Record customer response"),
        "已出具且等待答复，取得真实回复依据。|Awaiting a reply. Obtain the actual customer response.",
        "记录客户意见，客户同意后仍要核实成交转单。|Record feedback. After acceptance verify conversion separately.",
        "quotes.respond",
        ("offer.convert",),
    ),
    step(
        "offer.convert",
        "核实客户接受后转单|Verify acceptance and convert",
        (
            "已批准的报价|Approved quote",
            "确认成交并转单|Confirm & convert",
            "客户确认凭据|Customer confirmation",
        ),
        "客户有效、报价获批且未过期，有成交依据。如有门户委托，从查看订舱委托办理。|Active customer, valid approval and evidence of acceptance. Use the booking request when one exists.",
        "确认后创建唯一单票及收支预估，带入附件，其他同委托或机会报价会作废。|Creates one shipment, estimates and attachments. Other offers for that enquiry or opportunity are voided.",
        "quotes.accept",
    ),
)
SUGGESTIONS = {
    "rfq.approval": ("offer.approve",),
    "rfq.release": ("offer.issue",),
    "rfq.feedback": ("offer.response",),
    "rfq.accepted": ("offer.convert",),
    "quotes.convert": ("offer.convert",),
    "quotes.review": ("offer.approve",),
    "quotes.offer": ("offer.issue", "offer.response"),
}
