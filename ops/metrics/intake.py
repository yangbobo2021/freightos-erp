# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Confirmed office intake decisions with live, independently observed workflow states."""

from collections import defaultdict

from django.db.models import Exists, OuterRef, Sum
from django.utils import timezone

from ..access import LEADS
from ..dwell.models import PortInvoice
from ..models import Audit, Enquiry, Membership, Payment
from ..notices.models import CarrierCall, CarrierDecision, CarrierNotice, ProofPosting
from ..payables.models import SupplierCorrection, SupplierLink, SupplierPacket
from ..portal.models import ReceiptAdvice
from .definitions import Fact, Measure, Report, count, dim, distinct, extra, rate, who
from .query import chunks

ROUTES = {
    "inbox": ("enquiry", "inbox", "客户委托|Customer enquiry"),
    "air": ("carriernotice", "carrier-notices", "空运通知|Air notice"),
    "ocean": ("carriernotice", "carrier-notices", "水运通知|Ocean notice"),
    "pod": ("carriernotice", "carrier-notices", "签收回单|Proof of delivery"),
    "payable": ("supplierpacket", "payables", "供应商凭据|Supplier document"),
    "remit": ("receiptadvice", "receipts", "客户报付|Payment advice"),
}
MEDIA = {"eml": "邮件|Email", "paste": "粘贴原文|Pasted text", "file": "文件|File"}
DECISION = {
    "accepted": "按建议办理|As suggested",
    "changed": "人工改选|Overridden",
    "manual": "无建议人工选择|Manual, no suggestion",
}
PROGRESS = {
    "new": "委托待核|Enquiry pending",
    "reviewed": "委托已核|Enquiry checked",
    "quoted": "委托已报价|Enquiry quoted",
    "won": "委托已成交|Enquiry won",
    "archived": "委托已归档|Enquiry archived",
    "open": "承运通知待核|Notice pending",
    "more": "通知已执行部分事项，待续办|Notice partly applied, more to check",
    "posted": "承运通知已处理|Notice processed",
    "dismissed": "承运通知已关闭|Notice dismissed",
    "ap_new": "应付凭据待核|Payable pending",
    "ap_archived": "应付凭据已归档|Payable archived",
    "ap_compare": "已用于港口费用核对|Used for port cost review",
    "ap_draft": "应付草稿|Payable drafted",
    "ap_review": "应付待审批|Payable in review",
    "ap_returned": "应付已退回|Payable returned",
    "ap_issued": "应付已入账|Payable posted",
    "ap_held": "应付已暂停|Payable on hold",
    "ap_adjusting": "应付更正待核|Payable under adjustment",
    "ap_void": "应付已作废|Payable voided",
    "credit_pending": "贷项待审批|Credit in review",
    "credit_approved": "贷项已批准|Credit approved",
    "pending": "报付待核|Payment advice pending",
    "confirmed": "报付已全额核销|Payment fully allocated",
    "partial": "报付部分核销|Payment partly allocated",
    "reversed": "报付全额冲回|Payment reversed",
    "withdrawn": "报付已撤回|Advice withdrawn",
    "returned": "报付已退回|Advice returned",
    "unknown": "进度待核实|Status unavailable",
}
WAITING = {
    "new",
    "open",
    "more",
    "ap_new",
    "ap_draft",
    "ap_review",
    "ap_returned",
    "ap_held",
    "ap_adjusting",
    "credit_pending",
    "pending",
}


def receipts(ws, ids):
    notices = list(
        ReceiptAdvice.objects.filter(workspace=ws, pk__in=ids).only(
            "number", "state", "amount", "remittance_id"
        )
    )
    actual = dict(
        Payment.objects.filter(
            workspace=ws,
            remittance__workspace=ws,
            remittance_id__in=[a.remittance_id for a in notices if a.remittance_id],
            reversed_reason="",
        )
        .values_list("remittance_id")
        .annotate(Sum("amount"))
        .order_by()
    )
    for item in notices:
        yield item, item.effective_state(actual.get(item.remittance_id, 0)), []


def supplier_documents(ws, ids):
    # A cancelled draft releases the source for a later match. Never credit an old
    # bill just because a link to the original document still exists.
    bills = {
        link.source_id: link.bill
        for link in SupplierLink.objects.filter(
            workspace=ws,
            source_id__in=ids,
            bill__workspace=ws,
            bill__direction="AP",
        )
        .exclude(bill__state="cancelled")
        .select_related("bill")
        .only("source_id", "bill__state", "bill__number", "bill__approved_at")
        .order_by("pk")
    }
    credits = dict(
        SupplierCorrection.objects.filter(
            workspace=ws,
            source_id__in=ids,
            state__in=("pending", "approved"),
        ).values_list("source_id", "state")
    )
    comparisons = PortInvoice.objects.filter(
        workspace=ws,
        packet_id=OuterRef("pk"),
    ).exclude(calculation__assessment__state="void")
    for packet in (
        SupplierPacket.objects.filter(workspace=ws, pk__in=ids)
        .only("number", "archived_reason")
        .annotate(compared=Exists(comparisons))
    ):
        links = []
        if packet.archived_reason:
            state = "ap_archived"
        elif b := bills.get(packet.pk):
            state = "ap_" + b.state
            if b.state in ("issued", "held", "adjusting") and not b.approved_at:
                state = "unknown"
            links.append(extra("关联应付账单|Payable bill", b.number, f"/bills/{b.pk}"))
        elif packet.pk in credits:
            state = "credit_" + credits[packet.pk]
        elif packet.compared:
            state = "ap_compare"
        else:
            state = "ap_new"
        yield packet, state, links


def current(ws, resource, ids):
    if resource == "receiptadvice":
        yield from receipts(ws, ids)
    elif resource == "supplierpacket":
        yield from supplier_documents(ws, ids)
    elif resource == "enquiry":
        for item in Enquiry.objects.filter(workspace=ws, pk__in=ids).only("number", "state"):
            yield item, item.state, []
    elif resource == "carriernotice":
        actions = CarrierDecision.objects.filter(workspace=ws, notice_id=OuterRef("pk"))
        calls = CarrierCall.objects.filter(workspace=ws, notice_id=OuterRef("pk"))
        records = defaultdict(list)
        contributions = (
            ProofPosting.objects.filter(
                workspace=ws,
                notice_id__in=ids,
                event__workspace=ws,
                event__order__workspace=ws,
                event__order__shipment__workspace=ws,
                event__action="receive",
            )
            .order_by("id")
            .values(
                "notice_id",
                "reading_id",
                "decision__edits",
                "event__state",
                "event__order_id",
                "event__order__number",
                "event__order__purpose",
                "event__order__shipment_id",
            )
        )
        for proof in contributions:
            records[proof["notice_id"]].append(proof)
        for notice in (
            CarrierNotice.objects.filter(workspace=ws, pk__in=ids)
            .only("number", "state", "mode")
            .annotate(acted=Exists(actions) | Exists(calls))
        ):
            notice.proofs_received = records.get(notice.pk, [])
            notice.acted = notice.acted or bool(notice.proofs_received)
            orders = {
                e["event__order_id"]: e["event__order__number"] for e in notice.proofs_received
            }
            links = [
                extra("承运委托|Carrier order", number, f"/work/carrier-orders/{pk}")
                for pk, number in orders.items()
            ]
            yield notice, "more" if notice.acted and notice.state == "open" else notice.state, links


def observations(ws, q):
    events = (
        Audit.objects.filter(workspace=ws, action="route_inbound", **q.window("created_at", True))
        .order_by("created_at", "pk")
        .iterator(chunk_size=300)
    )
    for batch in chunks(events):
        actors = {
            m.user_id: m
            for m in Membership.objects.select_related("user")
            .filter(workspace=ws, user_id__in={e.user_id for e in batch})
            .only("user__username")
        }
        by_type = defaultdict(set)
        for event in batch:
            by_type[event.resource].add(event.target)
        work = {
            (resource, item.pk): (item, state, links)
            for resource, ids in by_type.items()
            for item, state, links in current(ws, resource, ids)
        }
        for event in batch:
            log = event.changes
            route = log.get("selected")
            key = event.resource, event.target
            if route not in ROUTES or event.resource != ROUTES[route][0] or key not in work:
                continue
            item, state, links = work[key]
            if state not in PROGRESS:
                state = "unknown"
            yield observation(event, route, actors.get(event.user_id), item, state, links)


def observation(event, route, actor, item, state, links):
    log = event.changes
    suggested = log.get("suggested")
    medium = log.get("medium")
    offered = suggested in ROUTES
    decision = "manual" if not offered else "accepted" if suggested == route else "changed"
    now = item.mode if event.resource == "carriernotice" else route
    flags = set(log.get("warnings", ()))
    dims = dict(
        intake_route=dim(route, ROUTES[route][2]),
        intake_current=dim(now, ROUTES[now][2]),
        intake_hint=dim(suggested, ROUTES[suggested][2])
        if offered
        else dim("unassigned", "无明确建议|No suggestion"),
        selection=dim(decision, DECISION[decision]),
        intake_progress=dim(state, PROGRESS[state]),
        intake_medium=dim(medium, MEDIA.get(medium)),
        owner=who(actor),
        engine=dim(log.get("version_used")),
    )
    received = getattr(item, "proofs_received", ())
    completed = [row for row in received if row["event__state"] == "done"]
    values = dict(
        proofs=len(received),
        assisted=sum(row["reading_id"] is not None for row in received),
        corrected=sum(bool(row["decision__edits"]) for row in received),
        handovers=[row["event__order_id"] for row in completed] or None,
        deliveries=[
            row["event__order__shipment_id"]
            for row in completed
            if row["event__order__purpose"] == "last"
        ]
        or None,
        originals=[log["source"]] if log.get("source") else None,
        offered=offered,
        adopted=decision == "accepted",
        changed=decision == "changed",
        manual=decision == "manual",
        adoption=(decision == "accepted") if offered else None,
        conflicts="conflict" in flags,
        qualifiers="qualifier" in flags,
        waiting=state in WAITING,
        enquiries=state in ("reviewed", "quoted", "won"),
        notices=route in ("air", "ocean", "pod") and item.acted,
        rerouted=route != now,
        posted=state in ("ap_issued", "ap_adjusting", "ap_held"),
        credited=state == "credit_approved",
        allocated=state == "confirmed",
        partial=state == "partial",
        reversed=state == "reversed",
    )
    return Fact(
        timezone.localdate(event.created_at),
        item.number,
        f"/{ROUTES[route][1]}/{item.pk}",
        dims,
        values,
        links,
        " · ".join(x[1] for x in links),
    )


INTAKE = Report(
    "intake",
    "收件分办|Intake decisions",
    "按统一收件的登记日逐笔统计。仅含成功办理，不含预览和直接录入。分办决定保留原值，业务进度按当前事实更新。|One row per registration through unified intake. Excludes previews and direct entries. Original decisions with current workflow progress.",
    {"registered": "分办登记日|Registration date"},
    (
        "intake_route",
        "intake_current",
        "intake_hint",
        "selection",
        "intake_progress",
        "owner",
        "intake_medium",
        "engine",
    ),
    (
        count(
            "routed",
            "来件办理数|Intake registrations",
            "按成功登记的记录计。同一封邮件可分别登记多份供应商凭据。|One per confirmed registration. An email can contain several supplier documents.",
        ),
        distinct(
            "originals",
            "来件原件数|Unique intake sources",
            "在当前范围内按整封邮件、文件或所粘贴文字的原始内容去重，分组不可相加。|Distinct original email, file or pasted text in this scope. Group counts are not additive.",
        ),
        Measure("offered", "有明确建议的办理数|Registrations with a suggestion"),
        Measure("adopted", "按建议分办数|Accepted intake suggestions"),
        Measure("changed", "来件改选数|Intake overrides"),
        Measure("manual", "来件人工选择数|Intake without a suggestion"),
        rate(
            "adoption",
            "分办建议采纳率|Intake adoption rate",
            "按建议办理数除以有明确建议的办理数，含改选，不含无建议的人工选择。采纳不说明判断正确。|Accepted suggestions divided by registrations with a suggestion. Includes overrides, excludes manual decisions without a suggestion. Adoption does not establish correctness.",
        ),
        Measure("conflicts", "多用途来件办理数|Conflicting intake registrations"),
        Measure("qualifiers", "含待核实表述的办理数|Registrations with qualified wording"),
        Measure(
            "waiting",
            "待续办来件数|Open intake registrations",
            note="含待核委托、未办完通知、待匹配或待审批凭据、暂停及更正中账单和待核报付。冲回另列。|Unchecked enquiries, open notices, pending supplier documents and credits, held or adjusting bills and pending payment advice. Reversals are separate.",
        ),
        Measure(
            "enquiries",
            "来件已核委托数|Checked intake enquiries",
            note="当前为已核、已报价或已成交的委托，不含归档。|Currently checked, quoted or won. Excludes archived enquiries.",
        ),
        Measure(
            "rerouted",
            "承运通知改分差异数|Notices on a different desk",
            note="当前运输方式与登记时的办理用途不同。曾改分后又改回不计。|Current mode differs from the workflow chosen at registration. Excludes notices moved back to the original desk.",
        ),
        Measure(
            "notices",
            "来件已执行通知数|Intake notices acted on",
            note="至少执行一项变更、实船登记或凭单签收即计一次，部分执行的通知也计入待续办。|At least one applied change, actual port call or recorded receipt. Partly processed notices are also open.",
        ),
        Measure(
            "proofs",
            "来件已登签收凭单数|Receipts recorded from notices",
            note="同一来件可关联多份凭单。不含手工登记及仅预览。|Multiple receipts can belong to a notice. Excludes manual entries and previews.",
        ),
        Measure(
            "assisted",
            "采用模型读取的凭单数|Receipts using model readings",
            note="显式选用读取结果并已登记的凭单，包含核对后更正的记录。|Recorded receipts with an explicitly selected model reading, including corrected receipts.",
        ),
        Measure("corrected", "人工更正的签收凭单数|Receipts with corrections"),
        distinct(
            "handovers",
            "来件完成交接数|Handovers completed from notices",
            "仅计本次凭单使对应委托收齐的交接，跨记录按委托去重。|Distinct orders completed by these receipts.",
        ),
        distinct(
            "deliveries",
            "来件完成末端签收票数|Final deliveries from notices",
            "仅含凭单直接完成末端签收的单票。|Distinct jobs where these receipts completed final delivery.",
        ),
        Measure(
            "posted",
            "来件应付入账数|Intake payables posted",
            note="只含当前有实效的已审批账单，含暂停和更正中，不含取消或作废。|Approved payable bills including holds and pending adjustments. Excludes cancelled or void bills.",
        ),
        Measure("credited", "来件已批贷项数|Intake credits approved"),
        Measure(
            "allocated",
            "来件报付全额核销数|Intake payments fully allocated",
            note="按当前有效核销金额等于报付金额的报付记录计。|Notices with current active allocations equal to the advised amount.",
        ),
        Measure("partial", "来件报付部分核销数|Intake payments partly allocated"),
        Measure(
            "reversed",
            "来件报付全额冲回数|Intake payments reversed",
            note="已关联收款且现无有效核销金额的报付记录。|Linked payment notices with no remaining active allocation.",
        ),
    ),
    observations,
    "intake_route",
    "routed",
    commercial=True,
    roles=LEADS,
)
