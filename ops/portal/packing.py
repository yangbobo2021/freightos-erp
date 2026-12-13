# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A customer's load plan is independent of actual stuffed or flown cargo."""

from decimal import Decimal

from django.utils import timezone

from ..access import Conflict, next_number, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..loadsheet.manifest import normalized, total
from ..models import Stage
from ..records import text_input
from ..sales.presentation import checksum
from .models import ClientLoad

SLUG = "packing-plans"
OPEN = ("submitted", "change")
RESERVED = (*OPEN, "accepted")
STATES = {
    "draft": "草稿|Draft",
    "submitted": "待核收|In review",
    "accepted": "已核收|Accepted",
    "change": "待补正|Correction needed",
    "void": "已终止|Discontinued",
    "withdrawn": "已撤回|Withdrawn",
}
SCOPE = (
    "number",
    "mode",
    "direction",
    "origin",
    "destination",
    "equipment",
    "quantity",
    "category",
)


def brief(job):
    return {
        **{k: getattr(job, k) for k in SCOPE},
        "reference": job.reference,
        "packages": job.packages,
        "weight": str(job.weight) if job.weight is not None else None,
        "volume": str(job.volume) if job.volume is not None else None,
        "house": job.hbl if not job.direct else "",
        "direct": job.consol.mbl if job.direct and job.consol_id else "",
    }


def differences(job, manifest):
    base = brief(job)
    differences = [k for k in SCOPE if base[k] != manifest["shipment"][k]]
    for k in ("packages", "weight", "volume"):
        n = base[k]
        if n is None and k == "volume":
            n = "0"
        if n is None or Decimal(n) != Decimal(manifest["totals"][k]):
            differences.append(k)
    return differences


def plan(req, job):
    ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "本票已离开计划阶段。")
    lines = normalized(job, req.data.get("lines"))
    groups = {}
    for row in lines:
        groups.setdefault(row["unit"], []).append(row)
    # Preserve the sender's order for serialisation and label ranges.
    summary = [dict(unit=k, **total(groups[k])) for k in sorted(groups)]
    result = dict(
        reference=text_input(req, "reference", 120),
        note=text_input(req, "note", 600, False),
        shipment=brief(job),
        lines=lines,
        groups=summary,
        totals=total(lines),
    )
    return dict(manifest=result, checksum=checksum(result), differences=differences(job, result))


def checked(r):
    if not r.revision:
        return None
    v = r.editions.get(revision=r.revision)
    if checksum(v.manifest) != v.checksum:
        raise Conflict("装箱单校验失败，请联系货代。")
    return v


def active(r, v):
    return bool(
        r
        and r.state == "accepted"
        and v
        and not v.revoked_at
        and r.shipment.stage != Stage.CANCELLED
        and v.approved.get("shipment") == brief(r.shipment)
        and (
            not v.approved.get("created")
            or v.approved["created"]
            == [
                list(row)
                for row in r.shipment.cargo_lines.filter(void_reason="")
                .order_by("id")
                .values_list("id", "version")
            ]
        )
    )


def ensure_available(job):
    ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "本票已离开计划阶段。")


def follow(req, r):
    link = route(SLUG, r.pk)
    resolve_action(req, link, SLUG, r.number + " · " + STATES[r.state].split("|")[0])
    if r.state in OPEN:
        request_action(
            req,
            link,
            SLUG,
            ("核收客户装箱单" if r.state == "submitted" else "跟进装箱补正") + " · " + r.number,
            r.shipment.number + " · " + r.shipment.origin + " → " + r.shipment.destination,
            owner=r.owner,
            shipment=r.shipment,
            due=timezone.localdate(),
        )


def save(req, job, r, action):
    ensure_available(job)
    ensure(not r or r.state in ("draft", "change", "void", "withdrawn"), "请等待处理或联系货代。")
    facts = plan(req, job)
    if req.data.get("checksum") != facts["checksum"]:
        raise Conflict("装箱资料有变化，请重新核对。")
    if not r:
        r = ClientLoad.objects.create(
            workspace=req.workspace,
            shipment=job,
            access=req.portal,
            number=next_number(req.workspace, "PL"),
        )
    if action == "save":
        revise(
            r,
            state="change" if r.state == "change" else "draft",
            draft=facts["manifest"],
            closing_note="",
        )
    else:
        if job.client_loads.filter(state__in=RESERVED).exclude(pk=r.pk).exists():
            raise Conflict("本票已有其他生效或待核的装载方案。")
        if r.state == "change" and checked(r).checksum == facts["checksum"] and not r.reopening:
            raise Conflict("请按补正要求更正后再交。")
        revise(
            r, revision=r.revision + 1, state="submitted", draft={}, closing_note="", reopening=""
        )
        r.editions.create(
            workspace=req.workspace,
            revision=r.revision,
            manifest=facts["manifest"],
            checksum=facts["checksum"],
        )
        follow(req, r)
    record_event(
        req,
        r,
        "packing_" + action,
        access=r.access_id,
        revision=r.revision,
        digest=facts["checksum"],
    )
    return r


def end(req, r, kind, reason):
    ensure(r and r.state in OPEN, "此方案已办理。")
    if r.state == "submitted":
        v = checked(r)
        revise(
            v,
            result=kind,
            answer=reason,
            processed=timezone.now(),
            reviewer=getattr(req, "member", None),
        )
    revise(r, state=kind, closing_note=reason, draft={}, reopening="")
    record_event(req, r, "packing_" + kind, reason=reason, revision=r.revision)
    follow(req, r)


def guard(job, target):
    if target in (Stage.LOADED, Stage.DEPARTED, Stage.CLOSED, Stage.CANCELLED):
        ensure(not job.client_loads.filter(state__in=OPEN).exists(), "请先核收或终止客户装载方案。")


def protect(job, attrs):
    if "customer" in attrs and job.customer_id != attrs["customer"].pk:
        ensure(not job.client_loads.exists(), "本票已有客户装载资料，请保留委托方。")
