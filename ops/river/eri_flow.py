# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from . import common as c
from . import eri_facts as f
from . import eri_xml as xml
from .models import RiverReport

BOARD = "river-eri"
STATES = {
    "draft": "待核对|Under review",
    "declined": "内部退回|Review declined",
    "approved": "待外部交付|Ready for handoff",
    "withdrawn": "未发撤回|Withdrawn",
    "sent": "待外部回执|Awaiting response",
    "accepted": "回执确认|Acknowledged",
    "rejected": "外部退回|Rejected externally",
    "superseded": "已被替换|Replaced",
    "cancelled": "已撤销|Cancelled",
}
CHANNEL_FIELDS = (*f.CHANNEL, "sender", "function")


def head(data):
    return {k: data[k] for k in CHANNEL_FIELDS}


def pending(board, r, source, title):
    request_action(
        board.req, route(BOARD, r.pk), source, r.number + " · " + r.run.voyage + " · " + title
    )


def resolve(board, r, source, evidence):
    resolve_action(board.req, route(BOARD, r.pk), source, evidence)


def basis(board, run, d):
    ensure(d["usage"] == "test" or not board.ws.training, "练习账套仅支持测试报文。")
    ensure(d["sender"] != d["receiver"], "请核对收发标识。")
    earlier, seq = f.sequence(run, d)
    info = f.collect(run, d, earlier)
    return (
        earlier,
        seq,
        info,
        canonical_digest(head(d), run.pk, earlier.pk if earlier else None, seq, info),
    )


def suggestion(board, run, d):
    from . import eri_schema as xsd

    xsd.schema(d["message"])
    earlier, _, facts, key = basis(board, run, d)
    prior = (
        earlier
        or RiverReport.objects.filter(
            workspace=board.ws,
            usage=d["usage"],
            message=d["message"],
            receiver=d["receiver"],
            sender=d["sender"],
            run__formation=run.formation,
            outcome="AP",
        )
        .exclude(function="1")
        .order_by("-received", "-pk")
        .first()
    )
    params = prior.params if prior else {}
    vals = {
        k: params[k]
        for k in ("name", "means", "scenario", "vessels", "length", "width", "tonnage")
        if k in params
    }
    slots = {x["box"]: x for x in params.get("boxes", [])}
    if "vessels" not in vals:
        vals["vessels"] = [dict(serial=x["serial"]) for x in facts["fleet"]]
    else:
        vals["vessels"] = [{k: v for k, v in x.items() if k != "draught"} for x in vals["vessels"]]
    vals["boxes"] = [
        dict(box=x["box"], iso=slots.get(x["box"], {}).get("iso", ""))
        for x in facts["lots"]
        if x["box"]
    ]
    return dict(**head(d), **vals, snapshot=key), facts, prior


def create(board, run, d):
    earlier, seq, facts, key = basis(board, run, d)
    cancel = d["function"] == "1"
    ensure(cancel or key == d["snapshot"], "航次、配载或报文版本已改变，请重新核对。")
    f.complete(facts, d)
    item = board.add(
        RiverReport,
        "ERI",
        run=run,
        author=board.req.member,
        sequence=seq,
        previous=earlier,
        common=earlier.common if earlier else run.number,
        **head(d),
        params={k: v for k, v in d.items() if k not in ("snapshot", "evidence")},
        generated=timezone.now().replace(microsecond=0),
        facts=facts,
        snapshot=key,
        evidence=d["evidence"],
    )
    raw = xml.build(item)
    revise(item, original=raw, checksum=xml.digest(raw))
    record_event(
        board.req,
        item,
        "eri_prepared",
        run=run.number,
        digest=item.checksum,
        previous=earlier.number if earlier else "",
    )
    pending(board, item, "eri-review", "复核 " + item.message.upper())
    return BOARD, item


def cancel(board, r, d):
    ensure(r.state == "accepted" and r.function != "1", "请核实当前生效件。")
    data = dict(r.params, **d)
    data["function"] = "1"
    return create(board, r.run, data)


def verify(r):
    ensure(r.checksum == xml.digest(r.original), "原报文摘要不符。")
    if r.response:
        ensure(r.digest == xml.digest(r.response), "回执原文摘要不符。")


def current(r):
    verify(r)
    previous = r.run.reports.filter(**f.channel(r.params), state="accepted").first()
    ensure(previous == r.previous, "原生效报文已变更。")
    facts = f.collect(r.run, r.params, r.previous)
    ensure(
        facts == r.facts
        and r.snapshot
        == canonical_digest(head(r.params), r.run_id, r.previous_id, r.sequence, facts),
        "申报依据已变更，请退回或撤稿后重新准备。",
    )
    f.complete(facts, r.params)
    ensure(xml.build(r) == r.original, "报文与已核资料不一致。")


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        current(r)
    revise(
        r,
        state="approved" if ok else "declined",
        reviewer=board.req.member,
        decision=d["evidence"],
        reviewed=timezone.now().replace(microsecond=0),
    )
    resolve(board, r, "eri-review", d["evidence"])
    if ok:
        pending(board, r, "eri-send", "办理外部交付并核实凭据")


def withdraw(board, r, d):
    revise(r, state="withdrawn", reason=d["evidence"])
    for source in ("eri-send", "eri-review"):
        resolve(board, r, source, d["evidence"])


def sent(board, r, d):
    current(r)
    c.actual(d["at"], r.reviewed)
    ensure(d["checksum"].lower() == r.checksum, "实际交付文件与核准稿摘要不符。")
    ensure(
        not RiverReport.objects.filter(
            workspace=board.ws, receiver=r.receiver, usage=r.usage, reference=d["reference"]
        ).exists(),
        "该交付凭证已登记。",
    )
    revise(
        r,
        state="sent",
        sent=d["at"],
        sent_by=board.req.member,
        reference=d["reference"],
        dispatch=d["evidence"],
    )
    resolve(board, r, "eri-send", d["evidence"])
    pending(board, r, "eri-reply", "核对接收方回执")


def receive(board, r, d):
    verify(r)
    c.actual(d["at"], r.sent)
    if r.message == f.NOT:
        receipt, outcome, details = xml.receipt(r, d)
    else:
        receipt, outcome, details = d["reference"], d["outcome"], dict(party=d["party"])
        ensure(
            d["correlates"] == r.number and d["receiver"] == r.receiver and d["usage"] == r.usage,
            "回执与航次计划不匹配。",
        )
    ensure(
        not RiverReport.objects.filter(
            workspace=board.ws, usage=r.usage, receiver=r.receiver, receipt=receipt
        ).exists(),
        "该回执已使用。",
    )
    ok = outcome == "AP"
    cancel = r.function == "1"
    if r.previous_id and ok:
        ensure(r.previous.state == "accepted", "前件已失效。")
        revise(r.previous, state="cancelled" if cancel else "superseded")
        record_event(board.req, r.previous, "eri_superseded", replacement=r.number, cancel=cancel)
    raw = d.get("response", "")
    revise(
        r,
        state=("cancelled" if cancel else "accepted") if ok else "rejected",
        received_by=board.req.member,
        received=d["at"],
        receipt=receipt,
        outcome=outcome,
        details=details,
        response=raw,
        digest=xml.digest(raw) if raw else "",
        resolution=d["evidence"],
    )
    resolve(board, r, "eri-reply", d["evidence"])
    if ok:
        for prior in r.run.reports.filter(**f.channel(r.params), state="rejected"):
            resolve(board, prior, "eri-return", r.number)
    else:
        pending(board, r, "eri-return", "核查退回原因与更正")
    record_event(
        board.req,
        r.run,
        "eri_reply",
        message=r.number,
        receipt=receipt,
        outcome=outcome,
        usage=r.usage,
    )
