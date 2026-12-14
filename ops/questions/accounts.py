# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Job share first. A bill total is displayed only when the user has selected that document."""

import re
from collections import defaultdict
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from ..access import COMMERCIAL, FINANCE, STAFF, require
from ..billing.payment_rules import OFFSET
from ..billing.views import bill_data, bill_query
from ..charge_sources import origin, with_sources
from ..ledger import received
from ..models import Charge, Role
from ..money import formatted
from ..opening import evidence
from . import projection

BILL = re.compile(r"(?<![A-Z0-9])(?:BI|VB)\d{7,20}(?![A-Z0-9])", re.I)
EXTERNAL = re.compile(
    r"""(?:账单|发票|bill|invoice)\s*(?:号|编号|number|ref(?:erence)?)?\s*[#：:]?\s*["“「]([^"”」]{1,100})["”」]""",
    re.I,
)
AR = re.compile(r"应收|收款|客户付款|回款|\b(?:ar|receivables?|inbound payments?)\b", re.I)
AP = re.compile(r"应付|供应商付款|承运商付款|\b(?:ap|payables?|supplier payments?)\b", re.I)
COUNT_PAYMENTS = re.compile(
    r"(?:已(?:经)?)?(?:收|付)(?:到|过|款|了|入|出|款了|到了)?(?:几|多少)笔|(?:收款|付款|收付|到账|流水)(?:笔数|次数)|"
    r"\b(?:how many (?:receipts?|payments?|remittances?|transfers?)|(?:payment|receipt|remittance|transfer) count)\b",
    re.I,
)
ACCOUNT = re.compile(
    r"账单|账款|收付|预估费|待开票|未开票|开账|欠款|未付|未结|未清|已付|已结|还欠|未收|核销|冲回|流水|到账|还差|分摊|欠多少|余额|账龄|收了多少|付了多少|账目|\b(?:bills?|invoices?|payments?|paid|balances?|outstanding|remittances?|reversals?|open items?|allocations?)\b",
    re.I,
)
MORE = re.compile(
    r"明细|来源|哪几票|哪几笔|展开|涉及|关联|对应|整张|\b(?:details?|sources?|related|which|show|more)\b",
    re.I,
)
MUTATION = re.compile(
    r"替我|帮我(?:提交|确认|审批|付款)|直接(?:提交|开票|审批|转账|付款)|^(?:please )?(?:send|approve|pay|transfer|post)\b",
    re.I,
)
DIRECTIONS = {"AR": ("应收", "AR"), "AP": ("应付", "AP")}
STATES = {
    "draft": ("草稿", "Draft"),
    "review": ("复核中", "In review"),
    "returned": ("退回", "Returned"),
    "cancelled": ("已撤销", "Cancelled"),
    "void": ("已冲销", "Reversed"),
    "issued": ("已开立", "Issued"),
    "held": ("有异议", "Disputed"),
    "adjusting": ("更正待审", "Credit pending"),
}


def money(amount, currency):
    return currency + " " + formatted(amount, currency)


def wants(text):
    return bool(
        ACCOUNT.search(text) or COUNT_PAYMENTS.search(text) or AR.search(text) or AP.search(text)
    )


def side(text):
    ar, ap = AR.search(text), AP.search(text)
    return ("AR" if ar else "AP") if bool(ar) != bool(ap) else ""


def choose(q, bills):
    t = q.t
    return q.result(
        t(
            "请先选择一张账单，下面的候选没有合并。",
            "Select one bill. The matches have not been combined.",
        ),
        t("选择账单", "Select bill"),
        rows=[
            dict(
                label=b.number,
                value=b.party,
                note=f"{b.reference} · {b.currency}",
                to=f"/bills/{b.pk}",
                ask=b.number + " " + projection.suggestion(q)
                if projection.interested(q)
                else b.number,
            )
            for b in bills[:8]
        ],
        notes=[
            t(
                "匹配超过八张，请改用系统编号。",
                "More than eight matches. Use an internal reference.",
            )
        ]
        if len(bills) > 8
        else [],
    )


def open_bill(q, refs, external):
    require(q.req, COMMERCIAL)
    query = bill_query().filter(workspace=q.ws)
    if external:
        if len(set(external)) != 1 or refs:
            raise ValidationError(
                q.t("请一次核对一个外部账单号。", "Check one external invoice reference at a time.")
            )
        query = query.filter(reference__iexact=external[0].strip())
    elif refs:
        query = query.filter(number__in=refs)
    else:
        query = query.filter(pk=q.prior["bill"])
    rows = list(query.order_by("-pk")[:9])
    if not rows or refs and len(rows) != len(refs):
        raise ValidationError(
            q.t("本机构未找到指定的全部账单。", "Not all requested bills could be found here.")
        )
    if len(rows) > 1:
        return choose(q, rows)
    if projection.interested(q):
        return projection.answer(q, rows[0])
    return bill(q, rows[0])


def bill(q, b):
    t = q.t
    data = bill_data(b)
    c = b.currency
    st = t(*STATES[b.state])
    head = f"{b.number} · {t(*DIRECTIONS[b.direction])} · {b.party} · {st}"

    def val(k):
        return c + " " + data[k]

    answer = [head]
    if b.state in ("issued", "adjusting", "held", "void"):
        answer.append(
            t(
                f"整张账单原额 {val('amount')}，累计更正 {val('credit')}，已核销 {val('paid')}，未结 {val('balance')}。",
                f"Whole bill · original {val('amount')}, credits {val('credit')}, applied {val('paid')}, outstanding {val('balance')}.",
            )
        )
    else:
        answer.append(
            t(
                f"此版单据金额为 {val('amount')}，不计入当前未结。",
                f"This edition shows {val('amount')} and is outside the open balance.",
            )
        )
    notes = [
        t("本版共", "This edition covers ")
        + str(data["jobs"])
        + t("票。到期日 ", " jobs. Due ")
        + str(b.due_on)
    ]
    if b.state in ("held", "adjusting"):
        notes.append(
            t(
                "暂停核销，请从原账单核实异议或更正。",
                "Settlement on hold. Check the dispute or adjustment on the original bill.",
            )
        )
    items = []
    payments = []
    receipts, offsets, reversals = set(), set(), set()
    for line in data["lines"]:
        j = line["shipment"]
        items.append(
            dict(
                label=j["number"] + " · " + line["item"],
                value=c + " " + line["balance"],
                note=line["number"]
                + " · "
                + t("原额 ", "Original ")
                + line["amount"]
                + " · "
                + t("核销 ", "Applied ")
                + line["paid"],
                to=f"/charges/{line['charge']}",
                ask=j["number"] + t(" 的收付情况", " payments"),
            )
        )
        for p in line["payments"]:
            movement = ("remittance", p["remittance"]) if p["remittance"] else ("payment", p["id"])
            bucket = (
                reversals
                if p["reversed_reason"]
                else offsets
                if p["reference"].startswith(OFFSET)
                else receipts
            )
            bucket.add(movement)
            label = (
                t("已冲回", "Reversed")
                if p["reversed_reason"]
                else t("内部抵扣", "Offset")
                if p["reference"].startswith(OFFSET)
                else t("已核销", "Applied")
            )
            note = f"{label} · {p['paid_on']} · {line['number']}"
            if share := p.get("bank_share"):
                note += (
                    t(" · 银行分摊 ", " · Bank share ") + share["currency"] + " " + share["amount"]
                )
            payments.append(
                dict(
                    label=p["reference"],
                    value=c + " " + p["amount"],
                    note=note,
                    to=f"/remittances/{p['remittance']}"
                    if p["remittance"]
                    else f"/charges/{line['charge']}",
                )
            )
    count = COUNT_PAYMENTS.search(q.text)
    if count:
        payment = t("收款", "receipts") if b.direction == "AR" else t("付款", "payments")
        active = receipts | offsets
        reversed_count = len(reversals - active)
        answer.append(
            t(
                f"有效{payment} {len(receipts)} 笔，另有有效抵扣 {len(offsets)} 笔，已冲回 {reversed_count} 笔。",
                f"Active {payment} {len(receipts)} · active offsets {len(offsets)} · reversed {reversed_count}.",
            )
        )
        notes.append(
            t(
                "按本张账单涉及的收付单去重。无收付单的直接核销单独计数。下方金额按费用分摊。",
                "Counted once per linked remittance, or individually for direct allocations. Amounts below are charge allocations.",
            )
        )
    if payments and (
        count or re.search(r"流水|冲回|到账|收付|payment|reversal|remittance", q.text, re.I)
    ):
        rows = [*payments, *items]
    else:
        rows = [*items, *payments]
    if q.req.member.role in (*FINANCE, Role.AUDITOR):
        from ..decisions import gateway

        if group := gateway.context(b):
            answer.append(gateway.explain(q, group, c))
            rows.insert(
                0,
                dict(
                    label=t("分润核对", "Allocation"),
                    value=group["number"],
                    note=t("调整记录及分方单据", "Changes and related bills"),
                    to=group["to"],
                ),
            )
    if len(rows) > 12:
        notes.append(
            t(
                "下列为部分明细，完整记录请打开账单。",
                "Selected lines only. See the bill for all items.",
            )
        )
    options = [
        t("核对流水和冲回", "Check payments and reversals"),
        *(
            []
            if count
            else [
                t("收了几笔？", "How many receipts?")
                if b.direction == "AR"
                else t("付了几笔？", "How many payments?")
            ]
        ),
        t("关联哪几票？", "Which shipments are included?"),
        *projection.prompt(q, b),
    ]
    return q.result(
        "\n".join(answer),
        b.number,
        scope=dict(bill=b.pk),
        to=f"/bills/{b.pk}",
        notes=notes,
        rows=rows[:12],
        options=options,
        plan=dict(bill=b.pk) if q.req.member.role in FINANCE and b.approved_at else None,
    )


def prior_amounts(q, job, side, paragraphs, notes, rows):
    """Separate original references from recognized local job activity."""
    if q.req.member.role not in evidence.READERS:
        return
    prior = evidence.prior(job, side, limit=6)
    if not prior["count"]:
        return
    t = q.t
    for data in prior["totals"]:
        label = t(*DIRECTIONS[data["direction"]])
        mask = t(
            "原业务号期初往来 · {side} {currency} · 有效转入 {carried}，接手后已核销 {applied}，未结 {open}，其中逾期 {late}，暂停 {held}。另有已转回 {returned}。",
            "Prior job reference · {side} {currency} · Net carried {carried}, applied since cutover {applied}, open {open}, overdue {late}, held {held}. Returned separately {returned}.",
        )
        paragraphs.append(mask.format(side=label, **data))
    notes.append(
        t(
            "按同一来源和交接日另列，未分摊至本票毛利。应收已核对客户，应付请核对供应商。原单及交接后的核销可在本票费用页查看。",
            "Same source and cutover date. Excluded from job margin. AR matches the customer. Verify AP suppliers. See Charges for source bills and subsequent applications.",
        )
    )
    for item in prior["results"]:
        label = t("已转回", "Returned") if not item["active"] else t("未结", "Open")
        code = item["currency"]
        rows.append(
            dict(
                label=t("期初", "Opening") + " · " + item["invoice"] + " · " + item["party"],
                value=money(item["remaining"], code),
                note=" · ".join([item["number"], t(*DIRECTIONS[item["direction"]]), label]),
                to="/charges/" + str(item["charge"]),
            )
        )
    if len(prior["results"]) < prior["count"]:
        count = prior["count"]
        notes.append(
            t(
                f"期初共 {count} 张，仅展示部分原单。",
                f"Showing a selection of {count} opening bills.",
            )
        )


def job_account(q, job, requested=""):
    require(q.req, COMMERCIAL)
    t = q.t
    rows = []
    groups = defaultdict(
        lambda: dict.fromkeys(["estimate", "invoiced", "paid", "open", "late", "held"], Decimal(0))
    )
    charges = (
        with_sources(
            Charge.objects.filter(workspace=q.ws, shipment=job).exclude(state="void"), q.ws
        )
        .prefetch_related("payments")
        .order_by("direction", "currency", "pk")
    )
    if requested:
        charges = charges.filter(direction=requested)
    for charge in charges:
        c = charge.currency
        identity = (charge.direction, c)
        group = groups[identity]
        source = origin(charge) or {}
        if charge.state == "estimated":
            group["estimate"] += charge.amount
            amount = charge.amount
            label = t("预估", "Estimate")
        else:
            paid = received(charge)
            amount = charge.amount - paid
            group["invoiced"] += charge.amount
            group["paid"] += paid
            group["open"] += amount
            if charge.due_on and charge.due_on < q.day:
                group["late"] += amount
            if source.get("held"):
                group["held"] += amount
            label = t("未结", "Open")
        bill_no = source.get("number") or ""
        name = bill_no or charge.invoice or charge.number
        rows.append(
            dict(
                label=name + " · " + charge.item,
                value=money(amount, c),
                note=f"{charge.number} · {t(*DIRECTIONS[charge.direction])} · {label}",
                to=source.get("link") or f"/charges/{charge.pk}",
                ask=bill_no if BILL.fullmatch(bill_no) else "",
            )
        )
    paragraphs = [job.number + " · " + job.customer_name]
    for (direction, code), record in sorted(groups.items()):
        amounts = {k: formatted(v, code) for k, v in record.items()}
        mask = t(
            "预估 {estimate}，已开立 {invoiced}，已核销 {paid}，未结 {open}，其中逾期 {late}，暂停 {held}。",
            "Estimated {estimate}, billed {invoiced}, applied {paid}, open {open}, overdue {late}, held {held}.",
        )
        paragraphs.append(f"{t(*DIRECTIONS[direction])} · {code} · " + mask.format(**amounts))
    if not groups:
        paragraphs.append(
            t(
                "本票在当前范围内没有直接分摊的有效费用。",
                "No active charges allocated directly to this job in the current scope.",
            )
        )
    notes = [
        t(
            "仅含本票分摊。逾期和暂停可能重叠，未结不等于可催收。",
            "This job's share only. Overdue and held can overlap. Outstanding is not necessarily collectible.",
        )
    ]
    if len(rows) > 10:
        notes.append(t(f"列出前 10 项，共 {len(rows)} 项。", f"First 10 of {len(rows)} charges."))
    sources = rows[:10]
    prior_amounts(q, job, requested, paragraphs, notes, sources)
    from ..billing.feecheck import SIGNED
    from ..models import Role

    checks = (
        [t("核对计费缺项", "Check billing gaps")]
        if q.req.member.role in (*FINANCE, Role.AUDITOR) and job.stage in SIGNED
        else []
    )
    return q.result(
        "\n".join(paragraphs),
        job.number,
        scope=dict(job=job.pk, side=requested),
        rows=sources,
        notes=notes,
        to=f"/shipments/{job.pk}?tab=charges",
        options=[
            t("只看应收", "Receivables only"),
            t("只看应付", "Payables only"),
            t("查看全部收付", "Show all payments"),
            *checks,
        ],
        plan=dict(shipment=job.pk) if q.req.member.role in STAFF else None,
    )
