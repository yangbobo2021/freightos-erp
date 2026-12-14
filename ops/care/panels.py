# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.base import external, group, label, note, page, stamp, state, table
from ..boards.duties import live
from ..boards.forms import pair
from ..money import formatted
from . import flow, offers, papers
from .models import ENDED

PLAN_STATES = {
    "review": "待复核|In review",
    "ready": "已批准|Approved",
    "returned": "已退补|Returned",
    "sent": "已交付|Sent",
    "accepted": "客户接受|Accepted",
    "superseded": "已取代|Superseded",
    "declined": "客户拒绝|Declined",
    "fulfilled": "履约完成|Fulfilled",
    "void": "已撤回|Withdrawn",
}


def person(m):
    return (m.user.get_full_name() or m.user.get_username()) if m else "—"


def public_sections(p):
    return [
        group(
            "服务确认|Service offer",
            [
                ("客户|Customer", p["customer"]),
                ("单票|Shipment", p["shipment"]),
                ("服务范围|Scope", p["scope"]),
                ("有效期至|Valid to", p["valid_until"]),
                (
                    "价格条件|Terms",
                    label(
                        "原约定内|Included"
                        if p["included"]
                        else "单独计价|Separate charge"
                        if p["lines"]
                        else "客户无额外费用|No customer charge"
                    ),
                ),
            ],
        ),
        table(
            "客户费用|Customer charges",
            ["项目|Item", "币种|Currency", "金额|Amount"],
            [[v["item"], v["currency"], v["sell"]] for v in p["lines"]],
            "无额外收费|No extra charge",
        ),
        table(
            "合计|Total",
            ["币种|Currency", "金额|Amount"],
            [[v["currency"], v["sell"]] for v in p["totals"]],
            "无额外收费|No extra charge",
        ),
    ]


def customer_copy(c, v):
    return dict(
        title=pair("追加服务确认稿|Additional service offer"),
        code=f"{c.number} R{v.revision}",
        sections=public_sections(v.public),
        footer=pair(
            "请按本版编号确认服务范围和价格。|Please confirm the scope and price against this revision."
        ),
    )


def finance(c, sections, extra, prints):
    plans = list(c.plans.select_related("author__user", "reviewer__user").order_by("-revision"))
    if not plans:
        return
    v = plans[0]
    sections.append(
        group(
            "最新服务方案|Latest service plan",
            [
                ("修订|Revision", v.revision),
                ("进度|Status", state(v.state, PLAN_STATES)),
                ("内部核价依据|Internal pricing basis", v.internal),
                ("编制|Prepared by", person(v.author)),
                ("复核|Reviewed by", person(v.reviewer)),
                ("复核意见|Decision", v.review),
                ("收件人|Recipient", v.sent_to),
                ("发出凭据|Sent evidence", v.delivery),
                ("客户反馈|Reply", v.decision),
            ],
        )
    )
    sections.extend(public_sections(v.public))
    sections.append(
        table(
            "内部收支|Internal totals",
            ["币种|Currency", "应收|Sell", "应付|Buy", "毛利|Margin"],
            [[s[k] for k in ("currency", "sell", "buy", "margin")] for s in offers.totals(v.costs)],
            "原约定已包含|Included in existing scope",
        )
    )
    sections.append(
        table(
            "历次核价|Pricing history",
            [
                "修订|Rev",
                "状态|Status",
                "服务|Scope",
                "项目|Item",
                "供应商|Supplier",
                "币种|Currency",
                "应收|Sell",
                "成本|Buy",
                "有效至|Until",
            ],
            [
                [
                    plan.revision,
                    state(plan.state, PLAN_STATES),
                    plan.scope,
                    r.get("item", "—"),
                    (r.get("provider") or {}).get("name", "—"),
                    r.get("currency", ""),
                    r.get("sell", ""),
                    r.get("buy", ""),
                    plan.expiry,
                ]
                for plan in plans
                for r in plan.costs or [{}]
            ],
        )
    )
    postings = []
    for line in v.charges.select_related("charge").order_by("position", "side"):
        fee = line.charge
        postings.append(
            [
                external(fee, "charges"),
                fee.item,
                fee.party,
                fee.direction,
                fee.currency,
                formatted(fee.amount, fee.currency),
                fee.invoice,
            ]
        )
    if postings:
        sections.append(
            table(
                "费用来源|Charge trail",
                [
                    "费用|Charge",
                    "项目|Item",
                    "往来单位|Party",
                    "收付|Side",
                    "币种|Currency",
                    "金额|Amount",
                    "账单号|Invoice",
                ],
                postings,
            )
        )
    if v.state in ("ready", "sent") and v.expiry >= timezone.localdate():
        prints.append(customer_copy(c, v))
    extra.update(
        plan=dict(revision=v.revision, state=v.state, public=v.public, rows=v.costs),
        charges=list(v.charges.values_list("charge_id", flat=True)),
    )


def display(board, c):
    task = live(board.req, *papers.duty(c)).select_related("owner__user").first()
    sections = [
        group(
            "受理记录|Customer request",
            [
                ("客户|Customer", external(c.customer, "customers", "name")),
                ("来源|Channel", label(flow.CHANNEL[c.channel])),
                ("单票|Shipment", external(c.shipment, "shipments") if c.shipment_id else "—"),
                ("请求编号|Reference", c.reference),
                ("联系人|Contact", c.contact),
                ("类型|Type", label(flow.KIND[c.kind])),
                ("主题|Subject", c.subject),
                ("具体要求|Request", c.request),
                ("跟进期限|Due by", c.due_on),
                ("当前任务|Current task", external(task, "tasks") if task else "—"),
                ("当前负责人|Assigned", person(task.owner) if task else "—"),
                ("受理人|Opened by", c.contact if c.portal_id else person(c.created_by)),
                ("交付时间|Delivered", stamp(c.delivered_at)),
                ("结论时间|Resolved", stamp(c.resolved_at)),
            ],
        )
    ]
    extra = {
        "customer": c.customer_id,
        "shipment": c.shipment_id,
        "state": c.state,
        "revision": c.revision,
        "task": task and task.pk,
    }
    notes = []
    if c.state not in ENDED and c.due_on < timezone.localdate():
        notes.append(
            note(
                "已超过跟进期限，请先核实客户反馈。|Past due. Review the latest customer response.",
                "warning",
            )
        )
    if section := papers.section(board, c):
        sections.append(section)
    prints = []
    if board.req.commercial:
        finance(c, sections, extra, prints)
    elif (
        c.kind == "extra"
        and c.revision
        and c.state in ("working", "accepted", "delivered", "done", "disputed", "confirming")
    ):
        v = offers.current(c)
        sections.append(
            group(
                "已确认的执行范围|Approved work",
                [
                    ("服务范围|Scope", v.scope),
                    ("版本|Revision", v.revision),
                    ("确认时间|Accepted", stamp(v.approved_at)),
                ],
            )
        )
    history = c.history.select_related("actor__user", "portal", "attachment").defer(
        "attachment__data", "attachment__text"
    )
    if not board.req.commercial:
        history = history.filter(commercial=False)
    sections.append(
        table(
            "办理记录|Activity",
            [
                "时间|At",
                "人员|By",
                "行动|Action",
                "状态|Status",
                "凭据与说明|Evidence",
                "门户消息|Portal message",
                "单证|Document",
            ],
            [
                [
                    stamp(e.created_at),
                    e.portal.contact if e.portal_id else person(e.actor),
                    label(flow.EVENTS[e.kind]),
                    state(e.state, flow.STATES),
                    e.evidence,
                    e.message,
                    external(e.attachment, "documents") if e.attachment_id else "",
                ]
                for e in history
            ],
        )
    )
    return page(*sections, extra=extra, prints=prints, notes=notes)
