# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..charge_sources import issue, withdraw
from ..controls.registers import independent
from ..records import ensure_open
from . import reconcile
from .models import DutyNotice, NoticeEvent

NOTICES = "duty-notices"


def job(n):
    return n.run.revision.entry.shipment


def trace(board, n, kind, evidence):
    board.add(
        NoticeEvent, notice=n, actor=board.req.member, state=n.state, kind=kind, evidence=evidence
    )
    url = route(NOTICES, n.pk)
    resolve_action(board.req, url, "tax-bill", evidence)
    if n.state in ("void", "rejected"):
        resolve_action(board.req, url, "tax-filing", evidence)
    if n.state in ("draft", "active") or n.disputed:
        title = "税单异议" if n.disputed else "税单复核" if n.state == "draft" else "税单收付"
        request_action(
            board.req,
            url,
            "tax-bill",
            job(n).number + " · " + title,
            "请核实主管机关凭据和收付安排。",
            shipment=job(n),
            due=n.due,
            urgent=n.disputed or bool(n.difference),
        )


def create(board, d):
    token = d.pop("snapshot")
    run = d["run"]
    doc = d["document"]
    if token and reconcile.read(run, doc)[0]["snapshot"] != token:
        raise Conflict("估算或原件已有更新，请重新读取。")
    active = DutyNotice.objects.filter(workspace=board.ws, state__in=reconcile.OPEN)
    ensure(not active.filter(document=doc).exists(), "原件已经登记。")
    ensure(
        not active.filter(
            authority__iexact=d["authority"], reference__iexact=d["reference"]
        ).exists(),
        "税单号已登记。",
    )
    ensure(
        not active.filter(run__revision__entry=run.revision.entry).exists(),
        "本次申报已有税单，请先办理原单更正。",
    )
    result, alerts = reconcile.reconcile(d)
    d.pop("items")
    n = board.add(
        DutyNotice,
        "DN",
        file_version=doc.version,
        author=board.req.member,
        result=result,
        comparison=alerts,
        difference=d["total"] - run.duty,
        fingerprint="",
        **d,
    )
    n.fingerprint = reconcile.fingerprint(n)
    n.save(update_fields=["fingerprint"])
    trace(board, n, "new", n.evidence)
    return n


def valid(n):
    if n.state != "issued":
        reconcile.check(n.run, n.document)
    else:
        ensure(not n.document.archived_reason and n.document.reviewed_by_id, "请核对外部税单依据。")
    entry = n.run.revision.entry
    ensure(not entry.authority_ref or entry.authority_ref == n.entry_ref, "外部受理号和税单不符。")
    ensure(
        n.file_version == n.document.version and n.fingerprint == reconcile.fingerprint(n),
        "原件或税单版本已变化，请重新核对。",
    )


def review(board, n, d):
    independent(board, n)
    ok = d["decision"] == "accept"
    if ok:
        valid(n)
        if n.variance or any(x["shift"] for x in n.comparison):
            ensure(d["changes"], "请确认逐项核实了差额及历史偏差提示。")
    revise(
        n, state="active" if ok else "rejected", reviewer=board.req.member, decision=d["evidence"]
    )
    trace(board, n, "review", d["evidence"])


def post(board, n, d):
    valid(n)
    j = job(n)
    ensure_open(j)
    ensure(not n.disputed, "异议尚未解决。")
    ar = ap = None
    if n.method != "direct" and n.total > 0:
        ensure(
            d["invoice"] and d["recover_by"] and d["recover_by"] >= n.issued,
            "请提供追收单号及到期日。",
        )
        ensure(
            not j.charges.filter(direction="AR", invoice=d["invoice"])
            .exclude(state="void")
            .exists(),
            "追收单号重复。",
        )
        ap = issue(
            board,
            n,
            j,
            "AP",
            n.authority,
            "进口或出口税费 · " + n.number,
            n.currency,
            n.total,
            n.reference,
            n.due,
            pass_through=True,
        )
        ar = issue(
            board,
            n,
            j,
            "AR",
            j.customer_name,
            "代收税费 · " + n.number,
            n.currency,
            n.total,
            d["invoice"],
            d["recover_by"],
            pass_through=True,
        )
    else:
        ensure(not d["invoice"] and not d["recover_by"], "直付或零金额无需生成追收单。")
    revise(
        n,
        state="issued",
        recovery=ar,
        payable=ap,
        posted_by=board.req.member,
        received_at=timezone.now(),
        payer_proof=d["evidence"],
    )
    trace(board, n, "post", d["evidence"])


def dispute(board, n, d, held):
    ensure_open(job(n))
    if not held:
        valid(n)
    else:
        ensure(
            not n.moves.exclude(state__in=("void", "rejected")).exists(),
            "已关联监管运输，请先核实关联的完税依据。",
        )
    revise(n, disputed=held, dispute=d["evidence"] if held else "")
    trace(board, n, "dispute" if held else "resolve", d["evidence"])


def void(board, n, d):
    ensure_open(job(n))
    ensure(
        not n.moves.exclude(state__in=("void", "rejected")).exists(), "该税单已作为消费税运输依据。"
    )
    if n.payable_id:
        withdraw(board, n, n.payable, d["evidence"])
        withdraw(board, n, n.recovery, d["evidence"])
    revise(n, state="void", reason=d["evidence"], disputed=False)
    trace(board, n, "void", d["evidence"])


def exposure(n):
    from ..ledger import received

    if not n.payable_id or n.state != "issued":
        return Decimal(0), Decimal(0)
    return received(n.payable), received(n.recovery)
