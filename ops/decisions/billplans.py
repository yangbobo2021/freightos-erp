# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One decision per bill with party-wide collection context and exact, versioned ledger effects."""

from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import FINANCE, require
from ..billing import allocation, collection, collection_views, funds
from ..billing.models import FundsOrder, ReservedPayment
from ..billing.snapshot import line_data, totals
from ..billing.views import bill_query
from ..boards.forms import pair
from ..money import formatted
from ..portal.models import AdviceBill, StatementDelivery
from ..records import text_input
from . import comparables, gateway

TITLES = {
    "reconcile": "登记内部核对|Record reconciliation",
    "contact": "登记已联系客户|Record actual contact",
    "assign": "分派跟进人|Assign a collector",
    "wait": "登记下次核对时间|Schedule next check",
    "escalate": "登记催收升级|Record escalation",
    "promise": "登记客户付款承诺|Record customer promise",
    "close": "结束本次跟进|Close follow-up",
    "payment": "准备付款申请|Prepare payment request",
}


def resolve(req, pk):
    require(req, FINANCE)
    return get_object_or_404(bill_query(), workspace=req.workspace, pk=pk)


def collection_path(b):
    return "/collections?" + urlencode(dict(party=b.party, code=b.currency))


def client_reports(b):
    # Contact is account-wide. Any reported remittance for this party/currency needs checking first.
    return [
        dict(
            id=r.advice_id,
            number=r.advice.number,
            bill=r.bill.number,
            reference=r.advice.reference,
            amount=formatted(r.amount, b.currency),
            paid_on=str(r.advice.paid_on),
            version=r.advice.version,
        )
        for r in AdviceBill.objects.filter(
            Q(delivery__bill__party=b.party, delivery__bill__currency=b.currency)
            | Q(captured_bill__party=b.party, captured_bill__currency=b.currency),
            workspace=b.workspace,
            advice__workspace=b.workspace,
            advice__state="pending",
        )
        .select_related("delivery__bill", "captured_bill", "advice")
        .defer("advice__data", "advice__text", "advice__assessment", "advice__capture")
        .order_by("pk")
    ]


def advances(b):
    refund = FundsOrder.objects.filter(source_id=OuterRef("pk"), state__in=funds.ACTIVE)
    jobs = {r.charge.shipment_id for r in b.current_lines if r.charge.state == "invoiced"}
    return [
        dict(
            id=o.pk,
            number=o.number,
            version=o.version,
            shipment=o.shipment.number,
            remaining=formatted(o.remaining, b.currency),
            pending_refund=o.pending_refund,
        )
        for o in FundsOrder.objects.filter(
            workspace=b.workspace,
            kind="advance",
            direction=b.direction,
            shipment_id__in=jobs,
            party=b.party,
            currency=b.currency,
            state="available",
            remaining__gt=0,
        )
        .select_related("shipment")
        .annotate(pending_refund=Exists(refund))
        .order_by("pk")
    ]


def option(code, b, primary=True, **kw):
    return dict(
        key=code,
        code=code,
        type="finance",
        title=pair(TITLES[code]),
        reference=b.number,
        recommended=primary,
        **kw,
    )


def receivable(b, data):
    card, history, _ = collection.lookup(b.workspace, b.party, b.currency)
    today = timezone.localdate()
    intent = card["advice"]["action"]
    data["reports"] = client_reports(b)
    data["statements"] = [
        dict(id=d.statement_id, number=d.statement.number, version=d.version)
        for d in StatementDelivery.objects.filter(
            workspace=b.workspace,
            statement__party=b.party,
            statement__currency=b.currency,
            statement__direction="AR",
            status="issue",
        )
        .select_related("statement")
        .only("pk", "version", "statement__number")
        .order_by("pk")
    ]
    summary = {
        k: card[k]
        for k in (
            "overdue",
            "balance",
            "held",
            "current",
            "collectible",
            "count",
            "advice",
            "follow_on",
            "owner",
            "owner_name",
            "promise",
            "digest",
            "last",
        )
    }
    summary.update(to=collection_path(b), draft=None)
    data["account"] = summary
    if b.state not in ("issued", "held", "adjusting"):
        return
    allocation_check = data.get("gateway", {}).get("reason")
    concerns = bool(
        allocation_check
        or data["reports"]
        or data["statements"]
        or data["advances"]
        or b.state != "issued"
    )
    if concerns:
        data["block"] = (
            "reported"
            if data["reports"]
            else "statement"
            if data["statements"]
            else "advance"
            if data["advances"]
            else allocation_check or b.state
        )
        primary = "reconcile"
    elif not Decimal(data["bill"]["balance"]):
        if Decimal(card["balance"]) or not history or intent != "close":
            data["block"] = "settled"
            return
        primary = "close"
    elif b.due_on >= today and intent not in ("assign", "reconcile"):
        primary = "wait"
        data["block"] = "early"
    else:
        primary = intent if intent in TITLES else "wait"
        data["block"] = card["advice"]["reason"]
        if primary in ("contact", "escalate"):
            summary["draft"] = card["draft"]
    if not card["count"] and not history:
        return
    due = max(today, date.fromisoformat(card["follow_on"]) if card["follow_on"] else b.due_on)
    if primary in ("escalate", "reconcile", "assign"):
        due = today
    choices = [primary]
    if primary != "close":
        choices.extend(["reconcile", "assign"])
        if not concerns and b.due_on < today and Decimal(card["collectible"]):
            choices.append("escalate")
            if not card["promise"] or card["promise"]["state"] not in collection.ACTIVE:
                choices.extend(["contact", "promise"])
    data["actions"] = [option(k, b, k == primary, due_on=str(due)) for k in dict.fromkeys(choices)]


def payable(req, b, data):
    code = b.currency
    reserved = (
        ReservedPayment.objects.filter(
            workspace=req.workspace,
            active=True,
            charge_id__in=[line.charge_id for line in b.current_lines],
        )
        .select_related("order", "charge")
        .order_by("pk")
    )
    data["reserved"] = [
        dict(
            id=x.order_id,
            number=x.order.number,
            state=x.order.state,
            version=x.order.version,
            amount=formatted(x.amount, code),
            charge=x.charge.number,
        )
        for x in reserved
    ]
    if b.state != "issued":
        return
    if not Decimal(data["bill"]["balance"]):
        data["block"] = "settled"
    elif data["reserved"]:
        data["block"] = "reserved"
    elif data["advances"]:
        data["block"] = "advance"
    elif data.get("gateway", {}).get("reason"):
        data["block"] = data["gateway"]["reason"]
    elif sum(Decimal(x["balance"]) > 0 for x in data["lines"]) > 100:
        data["block"] = "split"
    else:
        selected = allocation.plan(req, [dict(id=b.pk, version=b.version)])
        when = max(b.due_on, timezone.localdate())
        data["allocation"] = selected
        data["actions"] = [option("payment", b, due_on=str(when))]
        data["block"] = (
            "variance" if any(Decimal(r["variance"]) for r in data["lines"]) else "payable"
        )


def analyze(req, b):
    require(req, FINANCE)
    rows = [line_data(r, b.currency, actual=b.state != "cancelled") for r in b.current_lines]
    lines = [
        {k: v for k, v in r.items() if k not in ("note", "reason", "payments", "shipment")}
        | dict(job=r["shipment"]["number"], job_id=r["shipment"]["id"])
        for r in rows
    ]
    summary = dict(
        id=b.pk,
        version=b.version,
        number=b.number,
        direction=b.direction,
        party=b.party,
        currency=b.currency,
        edition=b.edition,
        reference=b.reference,
        due_on=str(b.due_on),
        issue_on=str(b.issue_on),
        state=b.state,
        **totals(rows, b.currency),
    )
    data = dict(
        bill=summary,
        history=comparables.review(b),
        actions=[],
        facts={},
        block=b.state,
        lines=lines,
        advances=advances(b),
        reports=[],
        statements=[],
        reserved=[],
        account=None,
        allocation=None,
        notices=[
            dict(id=x.pk, event=x.event, day=str(x.occurred_on), due=x.due_on)
            for x in b.contacts.all()[:6]
        ],
        credits=[
            dict(id=x.pk, number=x.number, state=x.state, version=x.version)
            for x in b.credits.order_by("pk")
        ],
        document=b.supplier_link.source_id if hasattr(b, "supplier_link") else None,
    )
    if details := gateway.context(b):
        data["gateway"] = details
    if b.direction == "AR":
        receivable(b, data)
    else:
        payable(req, b, data)
    return f"{b.number} · {b.party} · {b.currency} {summary['balance']}", data


def apply(req, plan, choice, reason):
    require(req, FINANCE)
    evidence = text_input(req, "evidence", 300)
    data = plan.brief
    code = choice["code"]
    if len(reason) > 300:
        raise ValidationError("请将财务处理原因限制在 300 字以内。")
    if code == "payment":
        if not reason:
            raise ValidationError("请填写付款申请原因。")
        if req.data.get("verified") is not True:
            raise ValidationError("请核对账单、费用差额、余额和分摊，再确认提交。")
        selected = data["allocation"]
        payload = dict(
            items=selected["items"],
            amount=selected["amount"],
            bills=selected["bills"],
            reason=reason,
            evidence=evidence,
            planned_on=choice["due_on"],
        )
        return {"payout": funds.payment_request(req, payload=payload)}
    account = data["account"]
    payload = dict(
        kind=code,
        party=plan.bill.party,
        currency=plan.bill.currency,
        digest=account["digest"],
        owner=req.data.get("owner"),
        evidence=evidence,
        decision=reason,
    )
    if code != "close":
        payload["next_on"] = req.data.get("next_on")
    if code in ("contact", "promise"):
        if req.data.get("contacted") is not True:
            raise ValidationError("仅在确已联系对方时登记联系或承诺。")
        payload["channel"] = req.data.get("channel")
    if code == "promise":
        payload.update(pay_by=req.data.get("pay_by"), promised=req.data.get("promised"))
    if not reason and code != account["advice"]["action"]:
        raise ValidationError("请说明本次未采用整户建议的依据。")
    return {"collection": collection_views.record(req, payload=payload)}


def changes(data):
    rows = {}
    b = data["bill"]
    code = b["currency"]
    path = f"/bills/{b['id']}"

    def add(kind, ref, value, to, revision=None, alert=False):
        rows[kind + "-" + ref] = dict(
            kind=kind, ref=ref, value=pair(value), to=to, revision=revision, alert=alert
        )

    add(
        "billstate",
        b["number"],
        f"{b['state']} · {code} {b['balance']}",
        path,
        b["version"],
        b["state"] in ("held", "adjusting"),
    )
    for line in data["lines"]:
        add(
            "line",
            line["number"],
            f"{line['item']} · {code} {line['balance']}",
            f"/charges/{line['charge']}",
            line["version"],
        )
    if scope := data.get("gateway"):
        for x in scope["lines"]:
            add(
                "gateway",
                x["number"],
                f"{x['side']} · {code} {x['open']}",
                x["to"],
                x["version"],
                x["held"],
            )
        if p := scope["pending"]:
            add(
                "gateway_change",
                p["number"],
                f"{p['side']} · {code} {p['amount']}",
                scope["to"],
                p["version"],
                True,
            )
    for x in data["reserved"]:
        add(
            "order",
            x["number"] + " · " + x["charge"],
            f"{x['state']} · {code} {x['amount']}",
            f"/funds/{x['id']}",
            x["version"],
        )
    for x in data["advances"]:
        add(
            "advance",
            x["number"],
            f"{x['shipment']} · {code} {x['remaining']}",
            f"/funds/{x['id']}",
            x["version"],
            True,
        )
    for x in data["reports"]:
        add(
            "reported",
            x["number"] + " · " + x["bill"],
            f"{x['reference']} · {code} {x['amount']}",
            f"/receipts/{x['id']}",
            x["version"],
            True,
        )
    for x in data["statements"]:
        add(
            "statement",
            x["number"],
            "客户有异议|Client dispute",
            f"/statements/{x['id']}",
            x["version"],
            True,
        )
    if a := data["account"]:
        add(
            "account",
            b["party"],
            f"{code} {a['balance']} / {a['collectible']}",
            a["to"],
            a["digest"],
        )
        if p := a["promise"]:
            add(
                "promise",
                p["number"],
                f"{p['state']} · {code} {p['paid']} / {p['amount']} · {p['by']}",
                a["to"],
                alert=p["state"] in ("missed", "reconcile"),
            )
    return rows


def outcome(req, p):
    from ..models import Role

    require(req, (*FINANCE, Role.AUDITOR))
    b = get_object_or_404(bill_query(), workspace=req.workspace, pk=p.bill_id)
    current = totals(
        [line_data(r, b.currency, actual=b.state != "cancelled") for r in b.current_lines],
        b.currency,
    )
    result = dict(
        number=b.number,
        id=b.pk,
        currency=b.currency,
        version=b.version,
        state=b.state,
        paid=current["paid"],
        balance=current["balance"],
        credit=current["credit"],
        original=p.brief["bill"]["balance"],
        direction=b.direction,
        settled=b.state == "issued"
        and Decimal(current["current"]) > 0
        and not Decimal(current["balance"]),
    )
    if p.payout_id:
        o = p.payout
        result.update(
            output=dict(
                number=o.number,
                to=f"/funds/{o.pk}",
                state=o.state,
                version=o.version,
                amount=formatted(o.amount, o.currency),
                planned_on=o.planned_on,
            )
        )
    if p.collection_id:
        a = p.collection
        card, history, bank = collection.lookup(req.workspace, b.party, b.currency)
        proof = collection.result(a, card["items"], bank) if a.kind == "promise" else None
        result.update(
            output=dict(
                number=a.number,
                to=collection_path(b),
                state=a.kind,
                version=a.version,
                due=a.next_on,
                owner=a.owner.user.username,
                active=history[0].pk == a.pk,
            ),
            collectible=card["collectible"],
            promise=proof,
            account=card["balance"],
        )
    return result
