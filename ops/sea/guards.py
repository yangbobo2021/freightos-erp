# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared checks used by generic job, planning and professional workflows."""

from ..boards.freight import ensure
from ..models import Stage
from ..movement import LANE_FIELDS
from .models import RELEASED
from .service import changed, notice


def on_master(c):
    if c:
        return c.sea_bookings.exclude(state__in=RELEASED).first()


def for_job(job):
    if not job:
        return
    if job.mode not in ("ocean", "river", "multimodal"):
        return
    p = job.sea_parts.filter(active=True).select_related("booking__consol").first()
    return p.booking if p else None


def guard_master(c, attrs):
    if not c:
        return
    r = on_master(c)
    if r:
        for k in (*LANE_FIELDS, "carrier", "vessel", "voyage", "etd", "eta", "cutoff"):
            ensure(
                k not in attrs or attrs[k] == getattr(c, k),
                "集运已关联海运订舱。请按船期变更处理或撤回预配。",
            )


def protect(job, attrs):
    c = attrs.get("consol")
    if c and (not job or c.pk != job.consol_id):
        ensure(not on_master(c), "目标集运已启动海运订舱，请从订舱预配加入。")
    r = for_job(job)
    if not r:
        return
    fields = [
        "consol",
        "direct",
        "customer",
        *LANE_FIELDS,
        "equipment",
        "quantity",
        "category",
        "booking",
    ]
    if r.state not in ("draft", "change"):
        fields += ["weight", "packages", "volume", "goods", "ready_on"]
    for k in fields:
        ensure(
            k not in attrs or attrs[k] == getattr(job, k), "海运订舱已锁定此项，请先处理订舱变更。"
        )


def guard_step(job, target, day):
    r = for_job(job)
    if not r:
        if job.consol_id and target != Stage.CANCELLED:
            ensure(not on_master(job.consol), "请先在海运订舱中关联本票。")
        return
    ensure(target != Stage.CANCELLED, "请先在海运订舱中移出或取得撤销回执。")
    ensure(r.state in ("confirmed", "moving", "received"), "海运订舱尚未确认或正在变更。")
    ensure(job.booking == r.carrier_ref, "单票与订舱确认号不符。")
    if r.state == "confirmed":
        ensure(not changed(r), "船期或件重体积已改变，请先在海运订舱核对变更回执。")


def on_schedule(req, c):
    r = on_master(c)
    if r:
        notice(req, r, "集运船期变更 · " + c.number)


def on_loading(req, job):
    r = for_job(job)
    if r and changed(r):
        notice(req, r, "实际装载变化 · " + job.number)
