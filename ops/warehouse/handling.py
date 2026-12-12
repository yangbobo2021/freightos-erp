# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A device message records a claim. Only a verified observed movement posts stock."""

import json
import re
import uuid
from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..dossiers.common import chronological
from ..models import Role
from . import common as c
from . import ledger
from .identifiers import scan_plate, scan_stock
from .models import (
    HandlingAttempt,
    HandlingJob,
    HandlingLine,
    HandlingReport,
    HandlingReview,
    StockPosition,
)

WORKERS = (*c.STORE, Role.HANDLER)
CHANNELS = "handling-channels"
JOBS = "handling-jobs"
KINDS = {
    "rf": "手持扫码|Handheld",
    "wcs": "仓控系统|Warehouse control",
    "sorter": "分拣线|Sorter",
    "robot": "搬运设备|Material handling equipment",
}
STATES = {
    "queued": "已排队|Queued",
    "sent": "待应答|Sent",
    "ack": "设备已接收|Acknowledged",
    "reported": "待实物核对|Verify on floor",
    "exception": "待查|Exception",
    "done": "已过账|Posted",
    "void": "已撤销|Voided",
}
MESSAGES = {
    "accepted": "已接收|Acknowledged",
    "rejected": "拒收|Rejected",
    "completed": "报告完成|Reported complete",
    "failed": "异常|Failure",
}
OUTCOMES = {
    "retry": "原位核实后重派|Requeue after verification",
    "void": "原位撤单|Verified cancellation",
    "confirm": "目标位核实|Verified at target",
}
KEYS = {"version", "command", "digest", "message", "job", "attempt", "channel", "at", "status"}
OBSERVED = {"source", "target", "quantity", "label"}


def tasks(board, r):
    path = route(JOBS, r.pk)
    resolve_action(board.req, path, "wh-handling", r.state)
    if r.active:
        step = {
            "queued": "手持实扫" if r.channel.kind == "rf" else "移交搬运指令",
            "ack": "跟进设备完成",
            "sent": "跟进设备接收",
            "reported": "核实到位",
            "exception": "独立核实搬运异常",
        }[r.state]
        request_action(
            board.req,
            path,
            "wh-handling",
            r.number + " · " + step,
            due=c.today(r.channel.warehouse, r.due),
            owner=r.worker if can_scan(r) else None,
            urgent=r.state == "exception" or r.priority == 1,
        )


def can_scan(r):
    return (r.channel.kind == "rf" and r.state == "queued") or r.state == "reported"


def items(r):
    return r.items.select_related(*("position__" + s for s in c.ACTIVE), "result").order_by("pk")


def held_stock(r, at):
    rows = list(items(r))
    ensure(r.active and r.target.expected_id == r.pk, "目标位预留失效。")
    for x in rows:
        ensure(
            c.usable(x.position, at, allow_reserved=True) and x.position.reserved >= x.quantity,
            "源物料已冻结、过期或可用状态变化，请核实。",
        )
    if r.plate:
        labels = StockPosition.objects.filter(workspace=r.workspace, state="active", plate=r.plate)
        ensure(
            {x.position_id: x.quantity for x in rows} == dict(labels.values_list("pk", "quantity")),
            "整托实物与任务不再一致。",
        )
    return rows


def available(channel, worker):
    ensure(
        channel.state == "active" and channel.warehouse.state == "open", "请核对仓库和作业通道。"
    )
    ensure(worker.active and worker.role in WORKERS, "请重新分配执行人。")


def create(board, d):
    channel = d["channel"]
    available(channel, d["worker"])
    p = d.pop("position")
    target = d["target"]
    cn = p.lot.contract
    now = timezone.now()
    ensure(d["due"] > now and c.in_scope(cn, d["due"]), "请核对时间与合同范围。")
    ensure(
        p.bin.warehouse_id == channel.warehouse_id == target.warehouse_id and target.pk != p.bin_id,
        "源位和目标位须在通道覆盖的同一仓库。",
    )
    ensure(not target.positions.filter(reserved__gt=0).exists(), "目标位存在预留实物。")
    ensure(
        target.usage in c.PICKABLE and target.state == "open" and not target.expected_id,
        "请核对目标位。",
    )
    if p.plate:
        sources = list(
            StockPosition.objects.filter(workspace=board.ws, plate=p.plate, state="active")
            .select_related(*c.ACTIVE)
            .order_by("pk")
        )
        ensure(
            any(x == p for x in sources) and sum(x.quantity for x in sources) == d["quantity"],
            "整托须核对全部库存的数量合计。",
        )
        chosen = [(x, x.quantity) for x in sources]
    else:
        chosen = [(p, d["quantity"])]
    current = ledger.load(target.positions)
    weight = current.weight
    for x, n in chosen:
        ensure(
            x.bin_id == p.bin_id
            and x.lot.contract_id == cn.pk
            and c.usable(x, now)
            and c.usable(x, d["due"])
            and n <= x.available,
            "请核对同位同货主、效期与可用实物。",
        )
        ledger.capacity(target, x.lot.product, n, current)
        current.add(x.lot.product, n)
    ensure(current.weight - weight <= channel.weight, "超过通道约定的单次载重。")
    r = board.add(
        HandlingJob, "MH", source=p.bin, contract=cn, plate=p.plate, author=board.req.member, **d
    )
    event = ledger.begin(board, cn, "allocate", now, r.evidence, JOBS, r)
    for x, n in chosen:
        board.add(HandlingLine, job=r, position=x, quantity=n)
        ledger.commit(board, event, x, n)
    revise(target, expected=r)
    tasks(board, r)
    return r


def issue(board, r, d):
    available(r.channel, r.worker)
    now = timezone.now()
    lines = held_stock(r, now)
    key = uuid.uuid4()
    expires = now + timedelta(minutes=r.channel.minutes)
    command = dict(
        version="1.0",
        command=str(key),
        job=r.number,
        attempt=r.attempt,
        channel=r.channel.code,
        warehouse=r.channel.warehouse.code,
        source=r.source.code,
        target=r.target.code,
        plate=r.plate,
        priority=r.priority,
        quantity=num(r.quantity),
        issued=now.isoformat(),
        due=r.due.isoformat(),
        ack_by=expires.isoformat(),
        items=[
            dict(
                stock=x.position.number,
                sku=x.position.lot.product.sku,
                serial=x.position.lot.serial,
                batch=x.position.lot.batch,
                quantity=num(x.quantity),
                uom=x.position.lot.product.uom,
            )
            for x in lines
        ],
    )
    board.add(
        HandlingAttempt,
        job=r,
        seq=r.attempt,
        key=key,
        digest=canonical_digest(command),
        packet=command,
        sent=now,
        expires=expires,
        author=board.req.member,
        **d,
    )
    revise(r, state="sent", last_at=now)
    tasks(board, r)


def strict(pairs):
    data = dict(pairs)
    ensure(len(data) == len(pairs), "回执出现重复字段。")
    return data


def packet(raw):
    try:
        data = json.loads(raw, object_pairs_hook=strict)
        ensure(isinstance(data, dict) and data.get("version") == "1.0", "消息格式或版本不符。")
        ensure(
            isinstance(data.get("status"), str) and data["status"] in MESSAGES, "未识别的回执状态。"
        )
        keys = KEYS | OBSERVED if data["status"] == "completed" else KEYS
        ensure(
            set(data) == keys
            and type(data["attempt"]) is int
            and all(
                isinstance(data[k], str) and 0 < len(data[k]) <= 250 and "\x00" not in data[k]
                for k in keys - {"attempt"}
            ),
            "回执字段不完整或格式不符。",
        )
        ensure(re.fullmatch("[A-Za-z0-9_.-]{1,100}", data["message"]), "请使用唯一的回执编号。")
        when = parse_datetime(data["at"])
        ensure(
            when and timezone.is_aware(when) and 1900 <= when.year <= 9998,
            "请提供带时区的实际时间。",
        )
        data["at"].encode()
        json.dumps(data, ensure_ascii=False).encode()
        return data, when
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        from rest_framework.exceptions import ValidationError

        raise ValidationError("回执内容或时间格式有误。") from exc


def report(board, r, d):
    data, at = packet(d["packet"])
    prior = HandlingReport.objects.filter(workspace=board.ws, reference=data["message"]).first()
    if prior:
        raise Conflict("该回执已接收。" if prior.content == data else "该编号已对应其他回执。")
    ensure(r.state in ("sent", "ack"), "本指令不等待回执。")
    attempt = r.attempts.get(seq=r.attempt)
    ensure(
        data["command"] == str(attempt.key)
        and data["attempt"] == attempt.seq
        and data["job"] == r.number
        and data["channel"] == r.channel.code
        and data["digest"] == attempt.digest,
        "请核实设备通道、指令与版本。",
    )
    chronological(at, r.last_at)
    status = data["status"]
    ensure(
        status
        in (("accepted", "rejected", "failed") if r.state == "sent" else ("completed", "failed")),
        "回执次序不符。",
    )
    reason = ""
    if status == "completed":
        primary = items(r).first().position
        matches = (
            data["source"] == r.source.code
            and data["target"] == r.target.code
            and data["quantity"] == num(r.quantity)
            and data["label"] == (r.plate or primary.number)
        )
        state = "reported" if matches else "exception"
        if not matches:
            reason = "设备回报与原指令不一致"
    elif status == "accepted":
        state = "ack"
        if at > attempt.expires or timezone.now() > attempt.expires:
            state = "exception"
            reason = "应答超时，须核实设备当前状态"
    else:
        state = "exception"
        reason = d["evidence"]
    receipt = board.add(
        HandlingReport,
        attempt=attempt,
        reference=data["message"],
        status=status,
        actor=board.req.member,
        at=at,
        content=data,
        evidence=d["evidence"],
    )
    record_event(board.req, receipt, "equipment_message", status=status, job=r.number)
    revise(r, state=state, last_at=at, reason=reason)
    tasks(board, r)


def exception(board, r, d):
    if r.state == "sent" and d["timeout"]:
        ensure(r.attempts.get(seq=r.attempt).expires < timezone.now(), "应答期限未到。")
    else:
        ensure(not d["timeout"], "请根据当前现场异常记录。")
    revise(r, state="exception", reason=d["evidence"])
    board.add(
        HandlingReview,
        job=r,
        seq=r.attempt,
        outcome="exception",
        actor=board.req.member,
        evidence=d["evidence"],
    )
    tasks(board, r)


def release(board, r, d):
    ensure(r.target.expected_id == r.pk and r.active, "目标位预留失效。")
    event = ledger.begin(board, r.contract, "unreserve", timezone.now(), d["evidence"], JOBS, r)
    for line in items(r):
        ledger.commit(board, event, line.position, -line.quantity)
    revise(r.target, expected=None)
    revise(r, state="void", active=False, reason=d["evidence"])
    tasks(board, r)


def scanned(r, d, moved):
    ensure(
        d["job"] == r.number and d["source"] == r.source.code and d["quantity"] == r.quantity,
        "请核对指令、来源货位和实物数量。",
    )
    if moved:
        ensure(d["target"] == r.target.code, "目标货位不符。")
    if r.plate:
        scan_plate(d["scan"], r.plate)
    else:
        scan_stock(items(r).first().position, d["scan"])


def complete(board, r, d, *, supervised=False):
    if not supervised:
        ensure(board.req.member.pk == r.worker_id and can_scan(r), "请由指定人员核对到位。")
    at = timezone.now()
    scanned(r, d, True)
    detail = held_stock(r, at)
    event = ledger.begin(board, r.contract, "move", at, d["evidence"], JOBS, r)
    revise(r.target, expected=None)
    verification = {k: (num(v) if k == "quantity" else v) for k, v in d.items()}
    if r.plate.startswith("(00)") and r.channel.warehouse.gln and r.target.gln_extension:
        verification.update(
            gln=r.channel.warehouse.gln, extension=r.target.gln_extension, event_id=uuid.uuid4().urn
        )
    revise(r, event=event, active=False, state="done", last_at=at, verification=verification)
    for line in detail:
        p = ledger.current(board, line.position_id)
        ledger.post(board, event, p, -line.quantity, -line.quantity)
    for line in detail:
        p = ledger.current(board, line.position_id)
        ledger.target_bin(r.contract, r.target, p.lot.product, line.quantity, "free", r.plate)
        dest = ledger.position(board, event, p.lot, r.target, "free", r.plate)
        ledger.post(board, event, dest, line.quantity)
        ledger.adjust_lot(p.lot, event, ledger.ZERO)
        revise(line, result=dest)
    tasks(board, r)


def resolve(board, r, d):
    actor = board.req.member
    ensure(
        actor.pk not in (r.author_id, r.worker_id)
        and not r.reviews.filter(outcome="exception", seq=r.attempt, actor=actor).exists()
        and not r.attempts.filter(seq=r.attempt, reports__actor=actor).exists()
        and not r.attempts.filter(seq=r.attempt, author=actor).exists(),
        "请由未安排、未执行、未派发及未报告异常或回执的主管核实。",
    )
    outcome = d["outcome"]
    board.add(
        HandlingReview,
        job=r,
        seq=r.attempt,
        outcome=outcome,
        actor=actor,
        evidence=d["evidence"],
        note=r.reason,
    )
    if outcome == "confirm":
        complete(board, r, d, supervised=True)
        return
    ensure(not d["target"], "未移动时请勿填写目标扫描。")
    scanned(r, d, False)
    if outcome == "retry":
        available(r.channel, r.worker)
        held_stock(r, timezone.now())
        revise(r, state="queued", attempt=r.attempt + 1, reason="", last_at=None)
        tasks(board, r)
    else:
        release(board, r, d)
