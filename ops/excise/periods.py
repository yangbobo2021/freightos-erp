# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prepare excise reporting from verified movements, retaining amendments and cash evidence."""

from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, canonical_digest, ensure
from ..money import formatted, require_amount
from .models import ExciseMove, ExciseReturn
from .service import TERMINAL, paid_values

REPORTS = "excise-returns"
STATES = {
    "draft": "待复核|Review",
    "approved": "待申报|Ready",
    "submitted": "待答复|Submitted",
    "accepted": "待核销|Accepted",
    "returned": "退补|Returned",
    "settled": "已核销|Settled",
    "rejected": "复核退回|Rejected",
    "void": "已撤销|Void",
}
SCOPE = ("holder", "jurisdiction", "facility", "currency")
FIELDS = (*SCOPE, "start", "end", "due", "prior", "adjustment", "basis")


def summarize(ws, d, current=None):
    scope = {k: d[k] for k in SCOPE}
    first, last, cc = d["start"], d["end"], d["currency"]
    ensure(first <= last <= timezone.localdate() and d["due"] >= last, "请核对报告期间及期限。")
    prior = d["prior"]
    previous = (
        ExciseReturn.objects.filter(workspace=ws, **scope, start__lte=last, end__gte=first)
        .exclude(state__in=("void", "rejected"))
        .order_by("-pk")
    )
    if current:
        previous = previous.exclude(pk=current.pk)
    recent = previous.first()
    ensure(recent == prior, "请关联同一口径最近的退补或已结申报。")
    if recent:
        ensure(
            recent.state in ("returned", "settled")
            and recent.start == first
            and recent.end == last,
            "同一口径申报期间有重叠或已在办理。",
        )
    adjustment = require_amount(d["adjustment"], cc, positive=False)
    if prior or adjustment:
        ensure(d["basis"], "需补充更正或差额调整的核准依据。")
    recognized = previous.filter(state="settled").first()
    paid = Decimal(recognized.data["assessed"]) if recognized else Decimal(0)
    moves = ExciseMove.objects.filter(workspace=ws, **scope).order_by("pk")
    closed = (
        moves.filter(state="done", duty_date__range=(first, last))
        .select_related("shipment", "notice")
        .prefetch_related("lines__cargo")
    )
    rows = []
    ids = []
    gross = credits = Decimal(0)
    for move in closed:
        if move.notice_id:
            paid_values(move.notice, move.shipment, cc)
        ids.append(move.pk)
        for line in move.lines.all():
            rows.append(
                dict(
                    move=move.pk,
                    number=move.number,
                    version=move.version,
                    shipment=move.shipment.number,
                    arc=move.arc,
                    facility=move.facility,
                    kind=move.kind,
                    day=str(move.duty_date),
                    position=line.position,
                    product=line.product,
                    sku=line.cargo.sku,
                    unit=line.unit,
                    quantity=amount_text(line.quantity),
                    accepted=amount_text(line.accepted),
                    taxable=amount_text(line.taxable),
                    levy=formatted(line.levy, cc),
                    credit=formatted(line.credit, cc),
                    basis=line.basis,
                )
            )
            gross += line.levy
            credits += line.credit
    pending = [
        dict(id=r.pk, number=r.number, version=r.version, deadline=str(r.deadline), state=r.state)
        for r in moves.filter(planned__date__lte=last).exclude(state__in=TERMINAL)
    ]
    assessed = gross - credits + adjustment
    to_pay = assessed - paid
    result = dict(
        format="portfold.excise.v1",
        scope=scope,
        start=str(first),
        end=str(last),
        due=str(d["due"]),
        rows=rows,
        pending=pending,
        basis=d["basis"],
        prior=prior.number if prior else "",
        **{
            k: formatted(require_amount(x, cc, positive=False), cc)
            for k, x in dict(
                gross=gross,
                credits=credits,
                adjustment=adjustment,
                assessed=assessed,
                paid=paid,
                balance=to_pay,
            ).items()
        },
    )
    return result, canonical_digest(result), ids


def verify(r):
    _, digest, _ = summarize(r.workspace, {k: getattr(r, k) for k in FIELDS}, r)
    if r.digest != digest or canonical_digest(r.data) != digest:
        raise Conflict("期间数据或未结事项已更新，请刷新申报。")


def todo(board, r):
    url = route(REPORTS, r.pk)
    resolve_action(board.req, url, "excise-report", r.state)
    if r.state in ("draft", "approved", "submitted", "accepted", "returned"):
        request_action(
            board.req,
            url,
            "excise-report",
            r.number + " · 消费税" + STATES[r.state].split("|")[0],
            "请确认期间范围、主管机关答复和付款依据。",
            due=r.due,
        )


def draft(board, d):
    saved = d.pop("snapshot")
    data, token, ids = summarize(board.ws, d)
    if saved != token:
        raise Conflict("请按最新监管核销数据重新汇总。")
    r = board.add(
        ExciseReturn,
        "XR",
        author=board.req.member,
        data=data,
        digest=token,
        gross=Decimal(data["gross"]),
        credits=Decimal(data["credits"]),
        **d,
    )
    r.moves.set(ids)
    todo(board, r)
    return r


def change(board, r, state, **values):
    revise(r, state=state, **values)
    todo(board, r)
    if r.prior_id and state in ("submitted", "accepted", "settled"):
        resolve_action(board.req, route(REPORTS, r.prior_id), "excise-report", r.number)
