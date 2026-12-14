# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared checks used by generic job, planning and professional workflows."""

from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Stage
from ..movement import LANE_FIELDS
from .bill_control import require_papers
from .instructions import PROTECTED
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
        if r.bills.filter(part=None, state__in=PROTECTED).exists():
            ensure(attrs.get("mbl", c.mbl) == c.mbl, "已核稿，请先核对主单更正依据。")
        if r.partner_space:
            ensure(attrs.get("mbl", c.mbl) == c.mbl, "主单已有代理清单，请保留原单号。")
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
    if r.partner_space or r.bills.filter(part__shipment=job, state__in=PROTECTED).exists():
        fields += ["hbl", "shipper", "consignee"]
    for k in fields:
        ensure(
            k not in attrs or attrs[k] == getattr(job, k), "海运订舱已锁定此项，请先处理订舱变更。"
        )


def guard_step(job, target, day, *, pending_call=None):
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

    if target in (Stage.LOADED, Stage.DEPARTED, Stage.ARRIVED, Stage.DELIVERED, Stage.CLOSED):
        verify_physical(job, r, target, day, pending_call=pending_call)


def verify_physical(job, r, target, day, *, pending_call=None):
    from django.utils import timezone

    from ..liner.space import guard_job
    from .loads import last, live_units, validate_total
    from .models import SeaClaim
    from .planning import current

    guard_job(r, target, day)
    units = list(validate_total(job))
    ensure(units, "请先记录实际装载单元。")
    call = (
        r.voyage_events.filter(stage=target).first()
        if target in (Stage.DEPARTED, Stage.ARRIVED)
        else None
    )
    if pending_call is not None:
        # A dry run for this one vessel event, never an exception for a manual job update.
        ensure(
            not call
            and target in (Stage.DEPARTED, Stage.ARRIVED)
            and pending_call.stage == target
            and pending_call.booking_id == r.pk
            and pending_call.workspace_id == r.workspace_id,
            "单票日期与实船动态不一致。",
        )
        call = pending_call
    if call:
        ensure(day == timezone.localdate(call.at), "单票日期与实船动态不一致。")
    if target == Stage.DEPARTED and r.state == "confirmed":
        for p in current(r):
            validate_total(p.shipment)
        ensure(
            not live_units(r).exclude(state="aboard").exists(),
            "请先在全部在用装载单元完成装船登记。",
        )
    for u in units:
        status = {
            Stage.LOADED: ("sealed", "gated", "aboard"),
            Stage.DEPARTED: ("aboard",),
            Stage.ARRIVED: ("aboard", "landed", "out", "stripped", "returned")
            if call
            else ("landed", "out", "stripped", "returned"),
            Stage.DELIVERED: ("out", "stripped", "returned")
            if r.service == "fcl"
            else ("stripped", "returned"),
            Stage.CLOSED: ("returned",),
        }[target]
        if target in (Stage.DELIVERED, Stage.CLOSED):
            from .collection import verify_delivery

            verify_delivery(u, day)
        if target == Stage.CLOSED:
            ensure(
                not u.assessments.exclude(state__in=("posted", "void")).exists(),
                localized("{0} · 尚有未完成的费用核对。", u.code),
            )
        ensure(u.state in status, localized("{0} · 请先核对装箱、装卸、点收或还箱进度。", u.code))
        stage = {
            Stage.LOADED: "origin" if u.advised_equipment else "sealed",
            Stage.DEPARTED: "aboard",
            Stage.ARRIVED: "aboard" if call else "landed",
            Stage.DELIVERED: "out" if r.service == "fcl" else "stripped",
            Stage.CLOSED: "stripped" if r.service == "loose" else "returned",
        }[target]
        occurred = last(u, stage)
        if call:
            off = last(u, "landed")
            ensure(
                occurred and occurred.at <= call.at and (not off or off.at >= call.at),
                "实船动态与装卸时间冲突。",
            )
        ensure(
            occurred and (not day or timezone.localdate(occurred.at) <= day), "单票日期早于箱动态。"
        )
    if target == Stage.DEPARTED:
        require_papers(r, job)
    if target in (Stage.DELIVERED, Stage.CLOSED):
        require_papers(r, job, kind="job", day=day if target == Stage.DELIVERED else None)
        ensure(
            not SeaClaim.objects.filter(item__part__shipment=job, state="open").exists(),
            "请先解决点收差异。",
        )


def protect_cargo(job):
    ensure(
        not job.sea_parts.filter(active=True, loads__voided="").exists(),
        "已有海运装箱记录，请按实际作业先撤销装入。",
    )


def protect_container(box, ws, code=None):
    from .models import SeaUnit

    q = SeaUnit.objects.filter(workspace=ws).exclude(state__in=("void", "returned"))
    if box:
        ensure(not q.filter(container=box).exists(), "请在海运装拆箱记录中管理封志和还箱。")
    if code:
        ensure(not q.filter(code=code).exists(), "该箱号正在海运装拆业务中使用。")


def on_schedule(req, c):
    r = on_master(c)
    if r:
        notice(req, r, "集运船期变更 · " + c.number)


def on_loading(req, job):
    r = for_job(job)
    if r and changed(r):
        notice(req, r, "实际装载变化 · " + job.number)
