# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recompute suggested actions from the shipment at the point of confirmation."""

import hashlib
import json
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .access import Conflict
from .air.timetable import facts
from .care.attention import covered_documents
from .carriage import outturn
from .checks import discrepancies
from .models import Stage
from .movement import CONTAINERS, Mode, next_step


def selected_issue(actions, codes):
    """An analysis row can refer to several batches. Keep the selected evidence per leg."""
    for code in codes:
        for action in actions:
            if action["code"] == code or (
                code == "air-proof" and action["code"].startswith("air-proof-")
            ):
                return action
    return None


def followups(job):
    if job.stage in Stage.terminal():
        return []
    today = timezone.localdate()
    tasks = {
        t.source: t.pk
        for t in job.tasks.all()
        if not t.completed_at and t.source.startswith("issue-")
    }
    result = []

    def add(code, zh, en, tab, detail, *, due=None, urgent=False, managed=None, revision=None):
        deadline = max(today, due or today)
        evidence = job.number + " · " + detail
        basis = [job.pk, job.version, code, evidence, deadline.isoformat()]
        if revision is not None:
            basis.append(revision)
        token = json.dumps(basis, ensure_ascii=False)
        result.append(
            {
                "code": code,
                "shipment": job.pk,
                "number": job.number,
                "owner": job.owner_id,
                "title": [zh, en],
                "notes": evidence[:950],
                "tab": tab,
                "due_on": deadline.isoformat(),
                "priority": "high" if urgent or (due and due <= today) else "normal",
                "key": hashlib.sha256(token.encode()).hexdigest(),
                "task": managed or tasks.get("issue-" + code),
            }
        )

    issues = discrepancies(job)
    docs = [d for d in job.documents.all() if not d.archived_reason and not d.reviewed_by_id]
    stage = job.stage
    upcoming = next_step(job)
    voyage = job.consol
    water = job.mode in (Mode.OCEAN, Mode.RIVER)
    air = facts(job)
    cutoff = air["cutoff"] if air else voyage.cutoff if voyage else None
    eta = air["eta"] if air else voyage.eta if voyage else None
    etd = air["etd"] if air else voyage.etd if voyage else None
    service = (
        " / ".join(" → ".join(h["code"] for h in b["flights"]) for b in air["batches"])
        if air
        else f"{voyage.vessel} {voyage.voyage}"
        if voyage
        else ""
    )
    if issues:
        detail = " / ".join(
            issue["field"]
            + " · "
            + ", ".join(v["source"] + " " + v["value"] for v in issue["values"])
            for issue in issues
        )
        add(
            "conflict",
            "核对单证差异并联系出单人",
            "Resolve conflicting documents",
            "documents",
            detail,
            urgent=True,
        )
    receipt_due = False
    if air:
        for batch in air["batches"]:
            if not (gap := batch.get("proof")):
                continue
            receipt_due = True
            add(
                f"air-proof-{gap['kind']}-{gap['hop']}",
                *gap["title"],
                "overview",
                f"{air['number']} · {air['label']} · {batch['number']} · {batch['pieces']} pcs"
                f" · #{gap['sequence']} {gap['code']} · {gap['airport']} · {gap['at']}",
                urgent=True,
                revision=gap["revision"],
            )
    if (
        stage in (Stage.BOOKED, Stage.LOADED)
        and not receipt_due
        and job.direction != "import"
        and cutoff
        and cutoff <= today + timedelta(days=2)
    ):
        add(
            "cutoff",
            "确认截关前的装箱和放行安排"
            if water and job.equipment in CONTAINERS
            else "核实截运前的配载与放行",
            "Check loading and release before cut-off",
            "overview",
            f"{voyage.number} · {service} · Cut-off {cutoff}",
            due=cutoff,
        )
    if stage == Stage.DRAFT:
        detail = (
            job.origin + " → " + job.destination + " · " + str(job.quantity) + " × " + job.equipment
        )
        if air and air["phase"] != "confirmed":
            add(
                "booking",
                "核实未确认的空运舱位",
                "Check unconfirmed air space",
                "overview",
                f"{air['number']} · {air['confirmed']}/{air['pieces']} · {service}",
                due=job.ready_on,
            )
        elif not voyage or not job.booking:
            add(
                "booking",
                "核对进口预报和主运单"
                if job.direction == "import"
                else "落实舱位，补充班次和订舱确认号",
                "Verify pre-alert and master"
                if job.direction == "import"
                else "Secure space, link the service and record the booking",
                "overview",
                detail,
                due=job.ready_on,
            )
        else:
            add(
                "booking",
                "核对并登记进口预报" if job.direction == "import" else "核对并登记订舱结果",
                "Verify and record the pre-alert"
                if job.direction == "import"
                else "Verify and record the booking",
                "overview",
                detail + " · " + job.booking,
            )
    active = [box for box in job.containers.all() if not box.returned]
    if stage == Stage.BOOKED and job.equipment in CONTAINERS and len(active) != job.quantity:
        add(
            "equipment",
            "补齐在用货柜信息",
            "Complete container assignment",
            "containers",
            f"{len(active)} / {job.quantity} × {job.equipment}",
            due=cutoff,
        )
    if stage in (Stage.DRAFT, Stage.BOOKED):
        gaps = [
            field
            for field in ("goods", "packages", "weight", "volume")
            if getattr(job, field) in (None, "")
        ]
        if job.weight == 0:
            # Departure still requires positive weight. Zero is a reported measurement.
            gaps.append("weight = 0 kg")
        if gaps:
            add(
                "cargo",
                "向发货人核实货物资料" if job.weight == 0 else "向发货人核实缺失货物资料",
                "Check declared cargo details with shipper"
                if job.weight == 0
                else "Confirm missing cargo details with shipper",
                "overview",
                ", ".join(gaps),
                due=cutoff,
            )
    if (stage == Stage.LOADED or upcoming == Stage.DEPARTED) and not (
        (job.hbl or job.direct) and voyage and voyage.mbl
    ):
        house, master = (
            ("HAWB", "MAWB")
            if job.mode == Mode.AIR
            else ("HBL", "MBL")
            if water
            else ("House", "Master")
        )
        missing = f"{master} {(voyage.mbl if voyage else '') or '—'}"
        if not job.direct:
            missing = f"{house} {job.hbl or '—'} · " + missing
        add(
            "bills",
            "核对主单号" if job.direct else "核对分单和主单号",
            "Check master number" if job.direct else "Check house and master numbers",
            "overview",
            missing,
            due=etd,
        )
    if (
        (stage in (Stage.BOOKED, Stage.LOADED) or upcoming == Stage.DEPARTED)
        and not receipt_due
        and etd
        and etd < today
        and not any(m.stage == Stage.DEPARTED for m in job.milestones.all())
    ):
        add(
            "departure",
            "向承运人核对离港凭据" if water else "向承运人核对起运凭据",
            "Verify departure with the carrier",
            "overview",
            f"{service} · ETD {etd}",
            due=etd,
        )
    if stage == Stage.DEPARTED and not receipt_due and eta and eta <= today + timedelta(days=2):
        add(
            "arrival",
            "向目的地代理确认到达状态",
            "Confirm arrival with destination agent",
            "overview",
            f"{service} · ETA {eta}",
            due=eta,
        )
    if upcoming in (Stage.CLEARED, Stage.RELEASED) and stage == Stage.ARRIVED:
        add(
            "release",
            "核对目的地放行凭据",
            "Verify destination release",
            "documents",
            f"{job.destination} · {job.hbl or job.booking}",
        )
    if (scope := outturn.public(job)) and (not scope["released"] or scope["amend"]):
        target = scope["link"]
        if scope["amend"]:
            target = "/work/carrier-orders/" + str(outturn.destination(job).pk)
            title = ("按核准件数更正末端委托", "Amend the delivery order")
        elif scope["state"] == "review":
            title = ("由另一位主管核对交付范围", "Independent review of delivery scope")
        elif scope["maximum"] == 0:
            title = ("无可交货物，跟进短少处置", "No pieces available. Follow up the shortage")
        else:
            title = ("核对可交件数和客户授权", "Check the delivery count and customer authority")
        existing = next(
            (
                t.pk
                for t in job.tasks.all()
                if t.managed
                and not t.completed_at
                and t.work_link == target
                and t.source in (outturn.DUTY, "carrier-handoff")
            ),
            None,
        )
        add(
            "short-delivery",
            *title,
            "legs",
            f"{scope['number']} · {scope['released'] or '—'} / {scope['booked']}",
            urgent=True,
            managed=existing,
        )
    elif upcoming == Stage.DELIVERED:
        add(
            "pod",
            "跟进签收凭证",
            "Request proof of delivery",
            "documents",
            f"{job.destination} · {job.hbl}",
        )
    if stage == Stage.DELIVERED and active:
        add(
            "return",
            "确认还柜及设备交接单",
            "Confirm equipment return",
            "containers",
            ", ".join(b.code for b in active),
        )
    if docs and not issues and (covered := covered_documents(job)):
        docs = [d for d in docs if d.pk not in covered]
    if docs and not issues:
        add(
            "verify",
            "复核未确认单证",
            "Review pending documents",
            "documents",
            ", ".join(d.number for d in docs),
        )
    overdue = [
        c for c in job.charges.all() if c.state == "invoiced" and c.due_on and c.due_on < today
    ]
    if overdue:
        add(
            "settle",
            "核对逾期账单和收付进度",
            "Reconcile overdue invoices",
            "charges",
            ", ".join(f"{c.number} · {c.due_on}" for c in overdue),
            urgent=True,
        )
    if stage == Stage.DELIVERED:
        estimates = [c.number for c in job.charges.all() if c.state == "estimated"]
        if estimates:
            add(
                "estimates",
                "确认预估费用和实际账单",
                "Reconcile estimates with invoices",
                "charges",
                ", ".join(estimates),
            )
    return sorted(
        result, key=lambda row: (row["task"] is not None, row["priority"] != "high", row["due_on"])
    )


def resolve(job, key, commercial):
    if not isinstance(key, str) or len(key) != 64:
        raise ValidationError("请从业务页面选择建议。")
    item = next((suggestion for suggestion in followups(job) if suggestion["key"] == key), None)
    if not item or (not commercial and item["tab"] == "charges"):
        raise Conflict("业务依据已变化，请刷新并核对最新建议。")
    if item["task"]:
        raise Conflict("该建议已有未完成任务，请勿重复分派。")
    return item
