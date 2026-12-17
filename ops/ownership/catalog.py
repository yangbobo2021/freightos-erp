# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Sources that can independently require a person to take the next step."""

from dataclasses import dataclass
from functools import lru_cache

from django.apps import apps

from .. import product
from ..foundation.roles import DESK, FINANCE, LEADS, OPERATIONS, SALES, STAFF
from ..semantics.rfq import STEPS
from .boards import LIFECYCLES

WAIT = {
    **{k: STEPS[k] for k in ("waiting", "buying", "feedback")},
    "supplierbid": "等待供应商回价|Awaiting supplier reply",
    "quote": "等待客户反馈|Awaiting customer feedback",
    "payment": "等待承诺到账|Waiting for payment",
    "office": "等待接收机构回应|Waiting for receiving office",
}


def wait_label(reason):
    # Free-form reasons can contain a literal pipe, e.g. package references.
    return reason.split("|", 1) if reason in WAIT.values() else [reason, reason]


@dataclass(frozen=True)
class Source:
    label: str
    roles: tuple
    path: str
    states: str = ""
    board: str = ""
    review: str = ""
    excludes: str = ""
    group: str = "freight"

    def allowed(self, ws):
        return not self.board or product.available(ws, self.board)

    def tracked(self, ws):
        # Suspension revokes access, but does not finish work or reset its clock.
        if self.allowed(ws):
            return True
        from ..boards.base import BOARDS

        return product.tracked(ws, product.option(BOARDS[self.board]))


def finance(label, path, states, review="", excludes=""):
    return Source(label, FINANCE, path, states, review=review, excludes=excludes, group="money")


# Descriptions and paths are server-owned. Never use a URL or a role supplied by a model.
CORE = {
    "enquiry": Source("客户询价|Customer enquiry", SALES, "/rfqs/{pk}", group="sales"),
    "supplierbid": Source(
        "供应商询价|Supplier enquiry",
        SALES,
        "/rfqs/{enquiry_id}#suppliers",
        "pending",
        group="sales",
    ),
    "opportunity": Source(
        "销售机会|Opportunity", SALES, "/pipeline/{pk}", "lead qualified offered", group="sales"
    ),
    "quote": Source(
        "报价|Quotation",
        SALES,
        "/quotes/{pk}",
        "draft approved rejected",
        review="draft",
        group="sales",
    ),
    "shipment": Source("单票|Shipment", DESK, "/shipments/{pk}"),
    "consol": Source("集运|Consolidation", OPERATIONS, "/consols/{pk}"),
    "leg": Source("运输段|Transport leg", OPERATIONS, "/shipments/{shipment_id}?tab=legs"),
    "document": Source("单证核对|Document review", DESK, "/documents/{pk}", group="docs"),
    "task": Source("业务跟进|Follow-up", STAFF, "/tasks/{pk}", group="task"),
    "brief": Source("行动方案|Work plan", STAFF, "/studio/{pk}", "review", group="plan"),
    "carriernotice": Source("承运来件|Carrier notice", OPERATIONS, "/carrier-notices/{pk}", "open"),
    "openingbatch": Source(
        "期初资料|Opening batch",
        LEADS,
        "/opening-shipments/{pk}",
        "pending",
        review="pending",
        excludes="preparer",
    ),
    "openingreturn": finance(
        "期初转回|Opening return", "/opening-balances/{batch}", "pending", "pending", "preparer"
    ),
    "periodreview": Source(
        "账期复核|Period decision",
        LEADS,
        "/periods/{pk}",
        "pending",
        review="pending",
        excludes="applicant",
        group="money",
    ),
    "freightbill": finance(
        "业务账单|Freight bill",
        "/bills/{pk}",
        "draft returned review issued held adjusting",
        "review",
        "preparer",
    ),
    "billcredit": finance(
        "账单更正|Bill correction", "/bills/{bill_id}", "pending", "pending", "prepared"
    ),
    "suppliercorrection": finance(
        "供应商更正|Supplier credit", "/payables/{source_id}", "pending", "pending", "actor"
    ),
    "supplierpacket": finance("供应商对账|Supplier bill", "/payables/{pk}", ""),
    "fundsorder": finance(
        "资金申请|Payment order", "/funds/{pk}", "review approved", "review", "applicant"
    ),
    "creditcontrol": finance(
        "授信复核|Credit review", "/credit/{pk}", "review", "review", "applicant"
    ),
    "costaccrual": finance("成本预提|Cost accrual", "/accruals?charge={charge_id}", "open"),
    "receiptadvice": finance("收款来件|Receipt advice", "/receipts/{pk}", "pending"),
    "statementdelivery": finance("对账差异|Statement issue", "/statements/{statement_id}", "issue"),
    "feebasis": finance(
        "费用依据|Fee basis",
        "/shipments/{shipment_id}?tab=charges",
        "pending",
        "pending",
        "applicant",
    ),
    "collectionaction": finance("催收跟进|Collection follow-up", "/collections", ""),
    "charge": finance("费用与核销|Charge and settlement", "/charges/{pk}", "estimated invoiced"),
    "officetransfer": Source(
        "机构交接|Office transfer",
        DESK,
        "/handover/out/{pk}",
        "draft sent returned",
        review="draft",
        excludes="author",
    ),
}


EXCHANGE = {
    "arrivaltransfer": Source(
        "接收机构交接|Incoming office transfer", OPERATIONS, "/handover/in/{pk}", group="docs"
    ),
    "filetransfer": Source(
        "交接原件收档|File transfer originals", OPERATIONS, "/handover/in/{pk}", group="docs"
    ),
    "receipttransfer": Source(
        "交单回执登记|Record transfer receipts", OPERATIONS, "/handover/out/{pk}", group="docs"
    ),
    "progresstransfer": Source(
        "核对回传节点|Check reported progress", OPERATIONS, "/handover/out/{pk}", group="docs"
    ),
}


@lru_cache(maxsize=1)
def catalogue():
    from ..boards.views import BOARDS

    data = CORE | EXCHANGE
    data["fees"] = finance("签收后缺费核对|Delivery fee gaps", "/shipments/{pk}?tab=charges", "")
    for board in BOARDS.values():
        opened, _ = LIFECYCLES[board.model.__name__]
        if not opened:
            continue
        slug = board.slug
        group = {"air": "air", "sea": "sea", "docs": "docs"}.get(board.module, "freight")
        data[board.model._meta.model_name] = Source(
            board.noun or board.title,
            tuple(board.write),
            "/work/" + slug + "/{pk}",
            opened,
            board=slug,
            group=group,
        )
    return data


def model(name):
    return apps.get_model("ops", name)


def title(source):
    return catalogue()[source].label.split("|")


def stage_title(source, stage):
    from ..boards.base import BOARDS
    from ..models import Stage
    from ..semantics.rfq import STAGES

    if source == "task" and (stage == "follow" or stage.startswith("follow_")):
        from ..teamwork.access import TYPES

        origin = "manual" if stage == "follow" else stage.removeprefix("follow_")
        if origin in TYPES:
            return TYPES[origin].split("|")
    if source == "enquiry" and stage in STAGES:
        return STAGES[stage].split("|")
    if source == "shipment" and stage in Stage.values:
        return [str(Stage(stage).label), stage.replace("_", " ").title()]
    if slug := catalogue()[source].board:
        value = (BOARDS[slug].states or {}).get(stage)
        if value and isinstance(value, str) and "|" in value:
            return value.split("|")
    label = PHASES.get(stage)
    return label.split("|") if label else [stage.replace("_", " ").title()] * 2


PHASES = {
    "open": "在办|Open",
    "follow": "跟进|Follow up",
    "assigned": "已分派|Assigned",
    "pending": "待处理|Pending",
    "review": "待复核|Review",
    "approval": "待审批|Approval",
    "returned": "待修订|Returned",
    "draft": "草稿|Draft",
    "accepted": "已接受|Accepted",
    "waiting": "等待回复|Awaiting reply",
    "source": "待询价|Source rates",
    "rejected": "待改报|Reprice",
    "issued": "已出具|Issued",
    "held": "待处理异议|On hold",
    "approved": "已核准|Approved",
    "estimated": "预估|Estimated",
    "invoiced": "待核销|Awaiting settlement",
    "adjusting": "更正中|Adjustment",
    "change": "待更正|Change required",
    "issue": "待核对差异|Resolve discrepancy",
    "lead": "待确认|Lead",
    "qualified": "已确认|Qualified",
    "offered": "已报价|Offered",
    "sent": "等待接收|Awaiting receipt",
    "received": "已收件|Received",
    "planned": "计划中|Planned",
    "moving": "运输中|In transit",
    "departed": "已发运|Departed",
    "arrival": "核对到达|Verify arrival",
    "planned_departure": "核对出发|Verify departure",
    "booking": "订舱|Book",
    "transit": "运输中|In transit",
    "new": "待核实|Verify",
    "delivery": "待交付|Deliver",
    "ready": "待办理|Ready",
    "fee_gap": "核实缺费|Verify missing fees",
    "collect": "跟进催收|Follow up receivables",
    "promise": "跟进付款承诺|Check payment commitment",
    "recall": "收回失效移交|Recall invalid referral",
    "loaded": "已装载|Loaded",
    "verify": "待核对|Verify",
    "disputed": "异议处理中|Disputed",
}
