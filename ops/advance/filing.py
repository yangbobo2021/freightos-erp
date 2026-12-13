# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An approved revision is an immutable hand-off, not an official submission."""

import json

from django.utils import timezone

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from .catalog import REPORTS
from .guards import current, snapshot
from .models import ReportAction, ReportEdition, ReportPart

STATES = {
    "draft": "待核对|Draft",
    "review": "待独立复核|In review",
    "approved": "待报送|Approved",
    "sent": "办理中|In progress",
    "held": "暂停或补充|Attention",
    "refused": "退回|Refused",
    "accepted": "待核验回执|All accepted",
    "completed": "已核实|Verified",
    "declined": "未通过|Declined",
    "superseded": "已替代|Superseded",
    "void": "已撤回|Withdrawn",
}
SCOPES = {
    "combined": "完整报送|Single",
    "master": "主单|Master",
    "house": "分单|House",
    "closure": "结束消息|Close",
}
EVENTS = {
    "sent": "已递交|Sent",
    "registered": "已登记|Registered",
    "query": "要求补充|Request for information",
    "held": "暂停|On hold",
    "answered": "已补充|Answered",
    "accepted": "肯定回执|Accepted",
    "refused": "拒绝|Refused",
}
PART_STATES = {"ready": "待递交|Ready", **EVENTS}
REPLIES = ["registered", "query", "held", "accepted", "refused"]
TRANSITIONS = {
    "ready": ["sent"],
    "sent": REPLIES,
    "registered": REPLIES[1:],
    "query": ["answered", "held", "refused", "accepted"],
    "held": ["answered", "query", "refused", "accepted"],
    "answered": REPLIES,
    "accepted": ["held", "query", "refused"],
    "refused": [],
}
ACTIVE = ("approved", "sent", "held", "accepted", "completed", "refused")


def task(board, r):
    path = route(REPORTS, r.pk)
    resolve_action(board.req, path, "advance", STATES[r.state].split("|")[0])
    if r.state in ("review", "draft", "void"):
        resolve_action(board.req, path, "advance-change", STATES[r.state].split("|")[0])
    if r.state not in ["completed", "void"]:
        request_action(
            board.req,
            path,
            "advance",
            f"{r.number} · 舱单{STATES[r.state].split('|')[0]}",
            f"{r.policy.code} · {r.consol.number} · {r.cutoff.isoformat()}",
            due=timezone.localdate(r.cutoff),
            urgent=r.cutoff <= timezone.now() or r.state in ("held", "refused"),
        )


def submit(board, r, d):
    data = snapshot(r)
    rev = board.add(
        ReportEdition,
        report=r,
        edition=r.edition + 1,
        author=board.req.member,
        evidence=d["evidence"],
        payload=data,
        digest=canonical_digest(data),
    )

    def part(scope, source, bill, pk=None):
        return ReportPart(
            workspace=board.ws,
            revision=rev,
            scope=scope,
            bill=bill,
            shipment_id=pk,
            filer=source["filer"],
            identifier=source["identifier"],
        )

    m = data["master"]["mbl"]
    if r.policy.reporting == "combined" or data["houses"][0]["direct"]:
        parts = [part("combined", data["header"], m)]
    else:
        parts = [part("master", data["header"], m)]
        parts.extend(part("house", h, h["bill"], h["shipment"]) for h in data["houses"])
        if r.policy.reporting == "closure":
            parts.append(part("closure", data["header"], m))
    ReportPart.objects.bulk_create(parts)
    revise(r, edition=rev.edition, state=rev.state)
    task(board, r)


def review(board, r, d):
    v = r.versions.first()
    independent(board, v)
    ensure(r.editor != board.req.member, "资料最后经办人不得复核本人编辑内容。")
    if d["decision"] == "accept":
        current(r)
        state = "approved"
    else:
        state = "declined"
    revise(
        v,
        reviewer=board.req.member,
        reviewed_at=timezone.now(),
        decision=d["evidence"],
        state=state,
    )
    revise(r, state="draft" if state == "declined" else state)
    task(board, r)


def exchange(r, key):
    v = current(r)
    p = v.parts.get(pk=int(key[1:]))
    f = v.payload
    out = {
        "purpose": "portfold.advance.handover.v1",
        "revision": v.edition,
        "scope": p.scope,
        "master": f["master"],
        "filing": {
            k: f["policy"][k]
            for k in ("jurisdiction", "scheme", "flow", "authority", "stage", "zone")
        },
        "header": {
            k: f["header"][k]
            for k in ("identifier", "reference", "filer", "office", "scheduled", "deadline")
        },
        "legs": [
            {k: v for k, v in x.items() if k not in ("reservation", "review")} for x in f["legs"]
        ],
    }
    if p.scope in ("combined", "master"):
        out["totals"] = {k: f["header"][k] for k in ("packages", "gross")}
    if p.scope in ("master", "closure"):
        out["references"] = [
            {k: v[k] for k in ("bill", "reference", "identifier", "link_key")} for v in f["houses"]
        ]
    if p.scope in ("combined", "house"):
        out["houses"] = [
            {k: value for k, value in h.items() if k != "shipment"}
            for h in f["houses"]
            if p.scope != "house" or h["shipment"] == p.shipment_id
        ]
    out["sha256"] = canonical_digest(out)
    return json.dumps(
        out, ensure_ascii=False, sort_keys=True, indent=2
    ).encode(), "application/json"


def receivable(r):
    return r.versions.first().parts.exclude(state="refused")


def event(board, r, d):
    v = r.versions.first()
    p = v.parts.get(pk=d.pop("part"))
    k, at = d["kind"], d["at"]
    ensure(k in TRANSITIONS[p.state], "请按当前回执状态办理。")
    prev = p.history.last()
    ensure(at <= timezone.now() and (not prev or prev.at <= at), "请核实本份消息的实际次序。")
    ensure(not p.history.filter(message=d["message"]).exists(), "同一份资料的消息不能重复登记。")
    if k in ("sent", "answered"):
        current(r)
    if k == "sent":
        ensure(
            (at <= r.cutoff and timezone.now() <= r.cutoff) or d["explanation"],
            "已过期限，请先核实实际报送和逾期处理依据。",
        )
        if p.scope == "closure":
            others = v.parts.exclude(pk=p.pk)
            ensure(
                not others.filter(sent=None).exists()
                and not others.filter(sent__gt=at).exists()
                and not others.filter(state__in=["held", "query", "refused"]).exists(),
                "请先核实主分单均已报送，且无待处置的异常。",
            )
    if k == "answered":
        ensure(d["explanation"], "请注明已补充的内容。")
    if k in ("sent", "accepted"):
        ensure(d["reference"], "请补入外部申报或回执编号。")
    board.add(ReportAction, part=p, actor=board.req.member, **d)
    revise(
        p,
        state=k,
        reference=d["reference"] or p.reference,
        sent=at if k == "sent" else p.sent,
        accepted=at if k == "accepted" else None,
    )
    states = set(v.parts.values_list("state", flat=True))
    status = (
        "refused"
        if "refused" in states
        else "held"
        if states & {"query", "held"}
        else "accepted"
        if states == {"accepted"}
        else "sent"
    )
    revise(v, state=status)
    revise(r, state=status, confirmed_by=None, permitted_at=None, confirmation="")
    task(board, r)


def confirm(board, r, d):
    v = current(r)
    ensure(
        not ReportAction.objects.filter(part__revision=v, actor=board.req.member).exists(),
        "请由未登记本版消息的同事独立核实。",
    )
    at = d["permitted_at"]
    ensure(
        at <= timezone.now() and all(p.accepted and p.accepted <= at for p in v.parts.all()),
        "实际允许时间须不早于全部肯定回执且不晚于当前。",
    )
    revise(
        v,
        state="completed",
        confirmation=[
            *v.confirmation,
            dict(
                actor=board.req.member.user.username,
                at=at.isoformat(),
                checked=timezone.now().isoformat(),
                evidence=d["evidence"],
            ),
        ],
    )
    revise(
        r, state=v.state, confirmed_by=board.req.member, permitted_at=at, confirmation=d["evidence"]
    )
    task(board, r)


def reopen(board, r, d, void):
    reason = d["evidence"]
    if r.edition and (v := r.versions.first()).state not in ("declined", "superseded"):
        revise(v, state="void" if void else "superseded", reason=reason)
    revise(
        r,
        state="void" if void else "draft",
        reason=reason,
        confirmed_by=None,
        permitted_at=None,
        confirmation="",
        editor=board.req.member,
    )
    task(board, r)
