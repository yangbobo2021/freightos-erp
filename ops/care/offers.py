# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A reviewed service plan has a deliberately small customer copy."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..billing.identity import key
from ..boards.freight import ensure
from ..directory.references import party
from ..models import Charge, Customer
from ..money import formatted, require_amount
from ..records import ensure_open
from .flow import move
from .models import ServicePlan, ServicePosting


def lines(data):
    seen = set()
    for entry in data:
        ccy, provider = entry["currency"], entry["provider"]
        buy, sell = (require_amount(entry[k], ccy, positive=False) for k in ("buy", "sell"))
        ensure(buy or sell, "请删除收支均为零的计价行。")
        ensure(bool(buy) == bool(provider), "有采购成本时请指定供应商，纯应收行无需供应商。")
        token = key(entry["item"]), ccy
        ensure(token not in seen, "同一币种和项目请合并或补充具体计费项目。")
        seen.add(token)
        yield dict(
            item=entry["item"],
            currency=ccy,
            sell=formatted(sell, ccy),
            buy=formatted(buy, ccy),
            provider=party(provider) if provider else None,
        )


def totals(rows):
    result = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for row in rows:
        amounts = result[row["currency"]]
        amounts[0] += Decimal(row["sell"])
        amounts[1] += Decimal(row["buy"])
    return [
        dict(
            currency=ccy,
            sell=formatted(s, ccy),
            buy=formatted(b, ccy),
            margin=formatted(s - b, ccy),
        )
        for ccy, (s, b) in sorted(result.items())
    ]


def submission(c, d, rows):
    job = c.shipment
    public = [{k: r[k] for k in ("item", "sell", "currency")} for r in rows if Decimal(r["sell"])]
    return dict(
        case=c.number,
        customer=job.customer_name,
        shipment=job.number,
        scope=d["scope"],
        included=d["included"],
        valid_until=str(d["expiry"]),
        revision=c.revision + 1,
        lines=public,
        totals=[
            dict(currency=r["currency"], sell=r["sell"]) for r in totals(public_as_cost(public))
        ],
    )


def public_as_cost(rows):
    return (dict(row, buy="0") for row in rows)


def prepare(board, c, d):
    ensure(c.kind == "extra" and c.shipment_id, "追加服务报价须先关联单票。")
    ensure_open(c.shipment)
    ensure(c.customer.active and c.shipment.customer_id == c.customer_id, "请核实单票客户。")
    ensure(d["expiry"] >= timezone.localdate(), "报价有效期已过。")
    ensure(
        d["included"] != bool(d["costs"]), "原约定已包含的服务请留空计费行，单独计价需提供明细。"
    )
    rows = list(lines(d["costs"]))
    client = c.shipment.directory.get("customer") or dict(
        party(c.customer), name=c.shipment.customer_name
    )
    v = board.add(
        ServicePlan,
        case=c,
        revision=c.revision + 1,
        scope=d["scope"],
        included=d["included"],
        expiry=d["expiry"],
        author=board.req.member,
        internal=d["evidence"],
        costs=rows,
        customer=dict(snapshot=client, current=c.customer.version),
        shipment={
            k: getattr(c.shipment, k)
            for k in (
                "number",
                "mode",
                "direction",
                "category",
                "origin",
                "destination",
                "equipment",
                "quantity",
            )
        },
        public=submission(c, d, rows),
    )
    move(
        board,
        c,
        "review",
        "price",
        v.internal,
        attrs=dict(revision=v.revision),
        commercial=True,
        revision=v.revision,
    )


def current(c):
    return c.plans.get(revision=c.revision)


def valid(c, v):
    ensure_open(c.shipment)
    ensure(v.expiry >= timezone.localdate(), "报价已过期，请改版后重新确认。")
    ensure(
        c.customer.active and c.customer_id == c.shipment.customer_id, "客户已停用或与单票不符。"
    )
    required = {
        row["provider"]["id"]: row["provider"]["version"] for row in v.costs if row["provider"]
    }
    required[c.customer_id] = v.customer["current"]
    versions = dict(
        Customer.objects.filter(
            workspace_id=c.workspace_id, pk__in=required, active=True
        ).values_list("pk", "version")
    )
    if versions != required or any(
        getattr(c.shipment, k) != value for k, value in v.shipment.items()
    ):
        raise Conflict("客户、供应商或运输条件已变更，请重新核价。")


def review(board, c, d):
    v = current(c)
    ensure(v.author_id != board.req.member.pk, "提交人不得复核本次报价。")
    approve = d["decision"] == "approve"
    if approve:
        valid(c, v)
    revise(
        v, state="ready" if approve else "returned", reviewer=board.req.member, review=d["evidence"]
    )
    move(
        board,
        c,
        "ready" if approve else "pricing",
        "review",
        d["evidence"],
        commercial=True,
        revision=v.revision,
    )


def deliver(board, c, d):
    v = current(c)
    valid(c, v)
    revise(v, state="sent", sent_at=timezone.now(), sent_to=d["recipient"], delivery=d["evidence"])
    move(board, c, "sent", "send", d["evidence"], commercial=True, revision=v.revision)


def change(board, c, d):
    v = current(c)
    revise(v, state="superseded", decision=d["evidence"])
    move(board, c, "pricing", "amend", d["evidence"], commercial=True, revision=v.revision)


def answer(board, c, d):
    v = current(c)
    ensure(v.state == "sent" and v.sent_at, "尚未登记对外提交凭据。")
    if str(d["revision"]) != str(v.revision):
        raise Conflict("客户确认的版本与最新发出版本不符。")
    state = {"accept": "accepted", "decline": "declined", "change": "pricing"}[d["decision"]]
    if state == "accepted":
        valid(c, v)
    revise(
        v,
        state="superseded" if state == "pricing" else state,
        decision=d["evidence"],
        approved_at=timezone.now() if state == "accepted" else None,
    )
    move(
        board,
        c,
        state,
        "answer",
        d["evidence"],
        commercial=True,
        revision=v.revision,
        message=d["evidence"] if c.portal_id else "",
        decision=d["decision"],
    )


def recognize(board, c):
    v = current(c)
    ensure(v.state == "accepted" and v.approved_at and v.reviewer_id, "缺少客户确认的服务版本。")
    ensure(c.shipment.customer_id == c.customer_id, "工单客户与单票不符。")
    for i, row in enumerate(v.costs, 1):
        for side, amount, profile in [
            ("AR", Decimal(row["sell"]), v.customer["snapshot"]),
            ("AP", Decimal(row["buy"]), row["provider"]),
        ]:
            if not amount:
                continue
            charge = board.add(
                Charge,
                side,
                shipment=c.shipment,
                direction=side,
                party=profile["name"],
                directory={"party": profile},
                item=row["item"],
                amount=require_amount(amount, row["currency"]),
                currency=row["currency"],
            )
            board.add(ServicePosting, plan=v, charge=charge, position=i, side=side)
            record_event(
                board.req,
                charge,
                "service_estimate",
                source=c.number,
                revision=v.revision,
                position=i,
            )
    revise(v, state="fulfilled")
