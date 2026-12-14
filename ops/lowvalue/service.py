# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Atomic batch routing, per-parcel receipt history and independent release."""

import csv
import io
import json
from collections import Counter
from datetime import datetime

from django.db.models import F
from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import instant
from ..boards.freight import amount_text, canonical_digest, ensure
from ..controls.registers import independent
from ..money import formatted
from .assessment import REPLIES, assess, business, checksum, identity, records
from .models import ParcelBatch, ParcelItem, ParcelMessage, ParcelResponse
from .programs import BATCH

STATES = {
    "draft": "待核对|Review required",
    "approved": "已复核|Approved",
    "sent": "办理中|In progress",
    "attention": "待处理异常|Attention",
    "received": "待核放|Verify releases",
    "verified": "已核放|Verified",
    "rejected": "已退回|Rejected",
    "void": "撤回|Withdrawn",
}
ACTIONS = {
    "sent": "批量递交|Bulk filed",
    "filed": "常规递交|Full entry filed",
    "registered": "受理|Acknowledged",
    "query": "补料要求|Query",
    "answered": "已补充|Supplemented",
    "held": "暂停|Held",
    "refused": "驳回|Refused",
    "diverted": "转常规申报|Diverted",
    "released": "放行|Released",
}
ROWS = {"ready": "待递交|Pending", **ACTIONS}
CLOSED = ("void", "rejected")
IN_FLIGHT = ("approved", "sent", "attention", "received", "verified")
REPLY = ("registered", "query", "held", "refused", "diverted", "released")
NEXT = {
    "ready": ("filed", "sent"),
    "sent": REPLY,
    "filed": REPLY,
    "registered": REPLY[1:],
    "query": ("answered", "held", "refused", "diverted", "released"),
    "answered": REPLY,
    "held": ("answered", "query", "refused", "diverted", "released"),
    "refused": ("diverted", "filed"),
    "diverted": ("filed",),
    "released": ("held", "refused"),
}


def counts(r):
    return Counter(r.parcels.values_list("state", flat=True))


def task(board, r):
    url = route(BATCH, r.pk)
    resolve_action(board.req, url, "lowvalue", STATES[r.state].split("|")[0])
    if r.state not in (*CLOSED, "verified"):
        request_action(
            board.req,
            url,
            "lowvalue",
            r.number + " · 快件" + STATES[r.state].split("|")[0],
            f"{r.shipment.number} · {r.parcel_count} · {r.reference}",
            shipment=r.shipment,
            due=timezone.localdate(r.cutoff),
            urgent=r.cutoff <= timezone.now() or r.state == "attention",
        )


def create(board, d):
    basis = d.pop("basis")
    core, info, _, actual = assess(board, d)
    if basis and actual != basis:
        raise Conflict("清单、汇率、单票或其他批次已变，请重新评估。")
    ensure(
        not board.query()
        .exclude(state__in=CLOSED)
        .filter(reference__iexact=d["reference"])
        .exists(),
        "批次参考号已使用。",
    )
    r = board.add(ParcelBatch, "LVB", author=board.req.member, **d, **core)
    ParcelItem.objects.bulk_create(
        [
            ParcelItem(
                workspace=board.ws,
                batch=r,
                jurisdiction=r.program.jurisdiction,
                applicable_on=r.applicable_on,
                **row,
            )
            for row in info.values()
        ],
        batch_size=300,
    )
    task(board, r)
    return r


def check(r, historical=False):
    snapshot = business(r.shipment, r.program, r.rates, r.applicable_on, historical=historical)
    if canonical_digest(snapshot) != canonical_digest(r.snapshot):
        raise Conflict("关联单票、方案或汇率已变化，请复核办理依据。")


def plan_digest(r):
    facts = dict(
        reference=r.reference,
        filer=r.filer,
        office=r.office,
        applicable_on=r.applicable_on,
        cutoff=r.cutoff.isoformat(),
        sha256=r.sha256,
        snapshot=r.snapshot,
    )
    rows = [
        (
            x.identity,
            x.tracking,
            x.group_key,
            x.details,
            x.flags,
            x.adjustment,
            amount_text(x.gross),
            amount_text(x.value),
        )
        for x in r.parcels.all().iterator()
    ]
    return canonical_digest(facts, rows)


def review(board, r, d):
    independent(board, r)
    ensure(
        not r.parcels.filter(adjusted_by=board.req.member).exists(), "请由未调整分流的主管审核。"
    )
    accepted = d["decision"] == "accept"
    if accepted:
        check(r)
        ensure(checksum(r.original) == r.sha256, "原始文件校验失败。")
        ensure(
            r.parcels.count() == r.parcel_count
            and not r.parcels.filter(treatment="bulk").exclude(flags=[]).exists(),
            "请复核分流明细。",
        )
    else:
        r.parcels.update(entered=False, version=F("version") + 1, updated_at=timezone.now())
    revise(
        r,
        reviewer=board.req.member,
        decision=d["evidence"],
        state="approved" if accepted else "rejected",
        digest=plan_digest(r),
    )
    task(board, r)


def divert(board, x, d):
    r = x.batch
    ensure(r.state == "draft" and x.treatment == "bulk", "只可在复核前转常规处理。")
    grouped = list(r.parcels.filter(group_key=x.group_key, treatment="bulk"))
    for row in grouped:
        row.treatment = "full"
        row.flags = [*row.flags, "operator"]
        row.adjustment = d["evidence"]
        row.adjusted_by = board.req.member
        row.version += 1
        row.updated_at = timezone.now()
    ParcelItem.objects.bulk_update(
        grouped,
        ["treatment", "flags", "adjustment", "adjusted_by", "version", "updated_at"],
        batch_size=200,
    )
    revise(r)
    record_event(
        board.req, r, "routed", evidence=d["evidence"], tracking=x.tracking, count=len(grouped)
    )
    x.refresh_from_db()


def exchange(r, key):
    if key == "source":
        data = dict(
            file=r.original,
            sha256=r.sha256,
            receipts=[
                dict(message=m.identifier, file=m.original, sha256=m.sha256)
                for m in r.messages.all()
            ],
        )
    else:
        check(r, historical=True)
        ensure(plan_digest(r) == r.digest, "批次复核依据不一致。")
        parcels = [
            {
                **{k: v for k, v in x.details.items() if k != "review"},
                "gross": amount_text(x.gross),
                "value": formatted(x.value, r.program.currency),
                "flags": x.flags,
            }
            for x in r.parcels.filter(treatment=key)
        ]
        data = dict(
            purpose="portfold.parcels.handover.v1",
            batch=r.reference,
            office=r.office,
            program=r.program.code,
            edition=r.program.edition,
            jurisdiction=r.program.jurisdiction,
            treatment=key,
            filer=r.filer,
            shipment=r.shipment.number,
            master=r.snapshot["shipment"]["master"],
            house=r.snapshot["shipment"]["hbl"],
            date=str(r.applicable_on),
            currency=r.program.currency,
            parcels=parcels,
            count=len(parcels),
            sha256=r.digest,
            source=r.sha256,
        )
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode(), "application/json"


def next_state(row, k, at, explanation, r, now):
    ensure(k in NEXT[row.state], "回执不符合当前包裹状态。" + row.tracking)
    ensure(
        (not row.last_at or at >= row.last_at) and at <= now,
        "请核对回执的先后顺序和实际时间。" + row.tracking,
    )
    if k in ("sent", "filed"):
        ensure(
            (k == "filed") == (row.treatment == "full"), "报送方式与已核实分流不符。" + row.tracking
        )
        ensure(at <= r.cutoff or explanation, "逾期报送须注明核实依据。")
    if k in ("diverted", "answered"):
        ensure(explanation, "转常规或补料须记录说明。")
    if k == "diverted":
        ensure(row.treatment == "bulk", "已属于常规申报，请核对。")
        row.treatment = "full"


def apply(board, r, d):
    raw = d["original"]
    if not raw:
        raw = individual(r, d)
    msg = d["identifier"]
    ensure(not r.messages.filter(identifier=msg).exists(), "批次消息已登记。")
    parsed = list(records(raw, REPLIES))
    ensure(parsed, "请提供实际回执。")
    now = timezone.now()
    byid = {x.identity: x for x in r.parcels.all().iterator()}
    actions = []
    updated = []
    used = set()
    for n, x in parsed:
        key = identity(x["tracking"])
        ensure(key in byid and key not in used, f"第 {n} 行包裹重复或不属于本批。")
        used.add(key)
        row = byid[key]
        at = instant("at", "实际时间").validate(board.req, r, x["at"])
        k = x["action"]
        ensure(x["reference"] and len(x["reference"]) <= 120, f"第 {n} 行请核实外部参考号。")
        next_state(row, k, at, x["note"], r, now)
        actions.append(
            ParcelResponse(
                workspace=board.ws,
                parcel=row,
                kind=k,
                at=at,
                previous=row.state,
                reference=x["reference"],
                explanation=x["note"],
            )
        )
        row.state = k
        row.last_at = at
        row.reference = x["reference"]
        row.version += 1
        row.updated_at = now
        updated.append(row)
    if any(a.kind in ("sent", "filed", "answered") for a in actions):
        check(r, historical=True)
    message = board.add(
        ParcelMessage,
        batch=r,
        actor=board.req.member,
        identifier=msg,
        evidence=d["evidence"],
        original=raw,
        sha256=checksum(raw),
        size=len(actions),
    )
    for a in actions:
        a.message = message
    ParcelResponse.objects.bulk_create(actions, batch_size=400)
    ParcelItem.objects.bulk_update(
        updated,
        ["treatment", "state", "reference", "last_at", "version", "updated_at"],
        batch_size=200,
    )
    statuses = {x.state for x in byid.values()}
    result = (
        "received"
        if statuses == {"released"}
        else "attention"
        if statuses & {"query", "held", "refused", "diverted"}
        else "sent"
    )
    revise(r, state=result, verified_by=None, permission="", authorized_at=None)
    task(board, r)


def individual(r, d):
    ensure(
        d.get("action") and d.get("at") and d.get("reference"), "请提供实际事件、时间和外部编号。"
    )
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(REPLIES.split(","))
    if d["scope"] == "single":
        ensure(d["tracking"], "请输入追踪号。")
        tracking = [d["tracking"]]
    else:
        ensure(not d["tracking"], "批量登记时请留空单个追踪号。")
        tracking = list(
            r.parcels.filter(state="ready", treatment=d["scope"]).values_list("tracking", flat=True)
        )
        ensure(
            tracking and d["action"] in ("sent", "filed"), "批量登记只适用于该路径的待递交清单。"
        )
    for value in tracking:
        writer.writerow([value, d["action"], d["reference"], d["at"].isoformat(), d["note"]])
    return buf.getvalue()


def confirm(board, r, d):
    check(r, True)
    ensure(not r.messages.filter(actor=board.req.member).exists(), "核放人不能登记过本批消息。")
    ensure(r.digest == plan_digest(r), "复核清单已变化。")
    at = d["authorized_at"]
    ensure(
        at <= timezone.now()
        and not r.parcels.exclude(state="released").exists()
        and not r.parcels.filter(last_at__gt=at).exists(),
        "请核实所有包裹的放行及实际许可时间。",
    )
    checked = dict(
        actor=board.req.member.user.username,
        evidence=d["evidence"],
        checked=timezone.now().isoformat(),
        authorized=at.isoformat(),
    )
    revise(
        r,
        state="verified",
        verified_by=board.req.member,
        authorized_at=at,
        permission=d["evidence"],
        checks=[*r.checks, checked],
    )
    task(board, r)


def withdraw(board, r, d):
    ensure(
        r.shipment.stage not in ("released", "delivered", "closed", "undelivered")
        and r.author != board.req.member,
        "须由另一位主管在交付前核实撤回。",
    )
    r.parcels.update(entered=False, version=F("version") + 1, updated_at=timezone.now())
    revise(r, state="void", reason=d["evidence"])
    task(board, r)


def guard(job, flow=None, at=None, cancel=False):
    if flow == "export":
        return
    for r in job.parcel_batches.exclude(state__in=CLOSED).select_related(
        "program", "rates", "shipment__consol"
    ):
        ensure(not cancel, "请先核实并撤回在办包裹。")
        ensure(r.state == "verified" and r.authorized_at, r.number + " · 包裹尚未全部核放。")
        if at:
            permitted = (
                r.authorized_at if isinstance(at, datetime) else timezone.localdate(r.authorized_at)
            )
            ensure(permitted <= at, "该次作业早于包裹核放。")
        check(r, True)
