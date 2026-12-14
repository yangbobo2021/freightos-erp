# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A reviewed exception for a verified zero outturn. Never create a receipt."""

import hashlib
import json
from datetime import datetime

from django.utils import timezone

from ..access import LEADS, record_event, require
from ..boards.freight import ensure
from ..models import Stage
from ..movement import reached
from . import outturn


def zero(basis):
    # A hub may have recorded an earlier partial transfer. Use its last physical tally.
    if not basis["sources"] or basis["maximum"] != 0:
        return False
    for source in basis["sources"]:
        if source["max"] != 0 or source["min"] != 0 or not source["rows"]:
            return False
        rows = source["rows"][-1:] if source["kind"] == "hub" else source["rows"]
        if any(line["received"] or line.get("damaged") or line.get("recovered") for line in rows):
            return False
    return True


def custody(r):
    job = r.shipment
    outturn.current(r)
    ensure(
        zero(r.basis) and not outturn.investigating(job), "请确认逐单点收均已核实且确无可交货物。"
    )
    ensure(
        reached(job, Stage.ARRIVED) and job.milestones.filter(stage=Stage.ARRIVED).exists(),
        "请先核实运输实际到达与点收记录。",
    )
    ensure(
        not outturn.destination(job) and not job.milestones.filter(stage=Stage.DELIVERED).exists(),
        "末端委托未撤销或已有签收，不可办理未交付结案。",
    )
    if job.mode == "air":
        from ..air.guards import linked

        house = linked(job)
        ensure(
            house
            and house.file.state == "reconciled"
            and not house.released_at
            and not house.incidents.filter(state="open").exists()
            and any(x["kind"] == "air" for x in r.basis["sources"]),
            "请先核对航空拆单及分单放货状态。",
        )
    if job.mode in ("ocean", "river", "multimodal"):
        ensure(
            not job.sea_parts.filter(active=True).exists()
            or any(x["kind"] == "sea" for x in r.basis["sources"]),
            "请先核对海运装载单元和本票的点收差异。",
        )


def financial_key(job):
    data = [
        job.workspace.fee_policy,
        list(job.charges.order_by("pk").values_list("pk", "version", "state")),
        list(job.fee_bases.order_by("pk").values_list("pk", "version", "state")),
    ]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def requirements(r, day):
    from ..transport import settlement_checks, stage_checks, verify_day

    job = r.shipment
    yield "delivery", lambda: custody(r)
    yield "day", lambda: verify_day(job, day)
    # Keep the same closeout checks, including optional modules and documented
    # customs obligations. An airline release would attest to a physical handoff.
    yield from stage_checks(job, Stage.CLOSED, day, without_delivery=True)
    yield from settlement_checks(job, variance=r)

    def account():
        ensure(
            not job.charges.filter(postings__effective_on__gt=day).exists(),
            "未交付结案不能早于本票最后一笔账务变动。",
        )
        ensure(not job.fee_bases.filter(state="pending").exists(), "请先完成计费依据的复核。")
        if r.state == "review":
            ensure(
                financial_key(job) == r.contents.get("financial_key"),
                "收付或计费依据已变化，请退回重新核实。",
            )

    yield "feecheck", account


def checks(r, day):
    for _, check in requirements(r, day):
        check()


def application(r, d):
    agreed = d["agreed_at"]
    ensure(
        datetime.fromisoformat(r.basis["latest"]) <= agreed <= timezone.now(),
        "请核对点收处置与客户授权的时间。",
    )
    checks(r, timezone.localdate())
    return dict(
        d, agreed_at=agreed.isoformat(), packages=0, financial_key=financial_key(r.shipment)
    )


def approve(board, r, d):
    from ..transport import write_stage

    req = board.req
    require(req, LEADS)
    job = r.shipment
    day = timezone.localdate(d["at"])
    checks(r, day)
    board.change(
        r,
        "undelivered",
        d["evidence"],
        state="undelivered",
        reviewer=req.member,
        verified=d["at"],
        history=outturn.track(req, r, "undelivered", d["evidence"], effective=d["at"].isoformat()),
    )
    milestone = write_stage(req, job, Stage.UNDELIVERED, day, r.number)
    if job.mode == "air":
        from ..air.guards import finish_handovers, linked

        house = linked(job)
        finish_handovers(house.file)
        record_event(
            req,
            house.file,
            "no_delivery",
            shipment=job.number,
            house=house.label,
            authority=r.number,
        )
    record_event(req, r, "closed_without_delivery", job=job.number, milestone=milestone.pk)
