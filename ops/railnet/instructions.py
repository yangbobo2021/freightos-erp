# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rail shipment instructions, functional acknowledgement and application advice."""

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from ..rail import common as c
from . import billing, x12
from .flow import digest
from .models import RailAdvice, RailInstruction, RailMailbox

ACCOUNTS = "rail-mailboxes"
ORDERS = "rail-instructions"
REPLIES = "rail-advice"
WAIT = ("sent", "attention")
PENDING = ("draft", "ready", *WAIT)
LIVE = (*PENDING, "accepted")
STATES = {
    "draft": "待复核|In review",
    "rejected": "已退回|Rejected internally",
    "ready": "可交出|Ready",
    "sent": "待回执|Awaiting replies",
    "attention": "需核实|Check response",
    "accepted": "指令已接受|Instruction accepted",
    "failed": "未接受|Declined",
    "void": "已撤回|Withdrawn",
}
REPLY_STATES = {
    "draft": STATES["draft"],
    "rejected": STATES["rejected"],
    "applied": "已核实|Verified",
}
DECISIONS = {
    "accept": "确认接受|Confirm acceptance",
    "decline": "确认未接受或取消|Confirmed refusal or cancellation",
}


def manage(board, obj, slug, text="", urgent=False):
    url = route(slug, obj.pk)
    resolve_action(board.req, url, "rail-edi", obj.state)
    if text:
        request_action(board.req, url, "rail-edi", obj.number + " · " + text, urgent=urgent)


def remind(board, r):
    text = {
        "draft": "复核 404 指令与授权",
        "ready": "核对 404 指令交出",
        "sent": "跟进 997 和 824 回执",
        "attention": "核实托运回复和异常处理",
    }
    manage(board, r, ORDERS, text.get(r.state, ""), r.state == "attention")


def create(board, d):
    account = board.add(RailMailbox, "RMB", author=board.req.member, **d)
    x12.validate(account)
    manage(board, account, ACCOUNTS, "复核北美铁路交换约定")
    return account


def approve(board, account, d):
    independent(board, account)
    ok = d["decision"] == "accept"
    if ok:
        ensure(account.carrier.active, "请核实伙伴。")
        x12.validate(account)
    revise(
        account,
        reviewer=board.req.member,
        decision=d["evidence"],
        state="active" if ok else "rejected",
    )
    manage(board, account, ACCOUNTS)


def retire(board, account, d):
    ensure(not account.instructions.filter(state__in=PENDING).exists(), "请先核对未决指令。")
    revise(account, state="retired", reason=d["evidence"])


def build(board, account, data, kind):
    generated = timezone.now()
    payload = billing.prepare(board, account, data, kind, generated)
    scope = x12.domain(account)
    pool = RailInstruction.objects.filter(workspace=board.ws, domain=scope)
    note = payload["note"]
    ensure(
        not pool.filter(interchange=payload["interchange"]).exists()
        and not pool.filter(batch=payload["batch"]).exists(),
        "请核实信封和功能组控制号，避免重复。",
    )
    related = note.instructions.filter(state__in=LIVE)
    ensure(
        not (
            related.filter(account__usage="P")
            if account.usage == "P"
            else related.filter(account=account)
        ).exists(),
        "该版已有同一约定或正式托运指令。",
    )
    r = board.add(
        RailInstruction,
        "RI4",
        account=account,
        domain=scope,
        author=board.req.member,
        checksum=digest(payload["original"]),
        **payload,
    )
    record_event(
        board.req,
        r,
        "prepare",
        checksum=r.checksum,
        reference=note.reference,
        profile=account.profile,
    )
    revise(note)
    remind(board, r)
    return ORDERS, r


def compare(r):
    x12.validate(r.account)
    check, summary = billing.render(
        r.account, r.note, r.terms, [r.interchange, r.batch, r.transaction], r.generated
    )
    ensure(
        check == r.original
        and digest(r.original) == r.checksum
        and r.domain == x12.domain(r.account)
        and all(r.summary.get(k) == v for k, v in summary.items()),
        "来源、指令或摘要已变化，请核对。",
    )


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        compare(r)
    revise(
        r, reviewer=board.req.member, decision=d["evidence"], state="ready" if ok else "rejected"
    )
    remind(board, r)


def withdraw(board, r, d):
    revise(r, state="void", reason=d["evidence"])
    remind(board, r)


def dispatch(board, r, d):
    compare(r)
    c.chronological(d["at"], r.generated)
    revise(
        r,
        state="sent",
        clerk=board.req.member,
        sent=d["at"],
        external=d["reference"],
        proof=d["evidence"],
    )
    remind(board, r)


def receive(board, r, d):
    c.chronological(d["received"], r.sent)
    data = x12.parse(r, d["original"], d["received"])
    ensure(
        not RailAdvice.objects.filter(
            workspace=board.ws, domain=r.domain, interchange=data["interchange"]
        ).exists(),
        "该回执控制号已经登记。",
    )
    ensure(
        not r.notices.filter(message=data["message"]).exclude(state="rejected").exists(),
        "本指令已有同类型回执，请先处理重复或冲突。",
    )
    doc = board.add(
        RailAdvice,
        "RAC",
        instruction=r,
        domain=r.domain,
        author=board.req.member,
        checksum=digest(d["original"]),
        **d,
        **data,
    )
    record_event(
        board.req, doc, "receive", checksum=doc.checksum, reference=r.number, kind=doc.message
    )
    manage(board, doc, REPLIES, "复核托运回复及真实性", True)
    return REPLIES, doc


def apply(board, doc, d):
    independent(board, doc)
    ok = d["decision"] == "accept"
    r = doc.instruction
    ensure(r.state in WAIT, "指令已经结案。")
    if ok:
        ensure(digest(doc.original) == doc.checksum and doc.domain == r.domain, "请核对回复摘要。")
        data = x12.parse(r, doc.original, doc.received)
        ensure(all(getattr(doc, k) == v for k, v in data.items()), "回执内容已变化。")
        if doc.message == "997":
            r.functional = doc.status
        else:
            r.outcome = doc.status
        flags = (r.functional, r.outcome)
        end = max(r.outcome_at or r.sent, doc.received)
        status = (
            "accepted"
            if flags == ("A", "TA")
            else "attention"
            if r.functional in ("E", "R") or r.outcome in ("TE", "TR")
            else "sent"
        )
        revise(r, state=status, outcome_at=end)
        record_event(
            board.req, r, "review_notice", notice=doc.number, result=doc.status, state=status
        )
        remind(board, r)
        if status == "accepted":
            revise(r.note)
    revise(
        doc,
        reviewer=board.req.member,
        decision=d["evidence"],
        state="applied" if ok else "rejected",
    )
    manage(board, doc, REPLIES)


def settle(board, r, d):
    independent(board, r)
    ensure(not r.notices.filter(state="draft").exists(), "请核对尚未处理的回复。")
    c.chronological(d["at"], r.outcome_at or r.sent)
    ok = d["decision"] == "accept"
    if ok:
        ensure(
            r.functional in ("A", "E")
            and (r.outcome in ("TA", "TE") or (r.account.profile == x12.BNSF and not r.outcome)),
            "缺少必要的回执或含明确拒绝，不能确认接受。",
        )
    record = dict(d, at=d["at"].isoformat(), actor=board.req.member.user.username)
    revise(r, state="accepted" if ok else "failed", outcome_at=d["at"], resolution=record)
    revise(r.note)
    remind(board, r)


def conclusion(n, at, accepting):
    records = n.instructions.filter(account__usage="P")
    ensure(not records.filter(state__in=PENDING).exists(), "请先核实或撤回未决的正式 404 指令。")
    sent = records.filter(sent__isnull=False).order_by("-pk").first()
    if sent:
        ensure(not accepting or sent.state == "accepted", "正式 404 尚未获接受。")
        ensure(sent.outcome_at and sent.outcome_at <= at, "签认或撤回时间早于正式指令处理结果。")
