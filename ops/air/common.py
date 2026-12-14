# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import OPERATIONS, next_number, record_event, revise
from ..airports import airports
from ..boards.base import cell
from ..models import Role, Task
from ..quantities import FIELDS as FIELDS
from ..quantities import Amount as Amount
from ..quantities import demand as demand

GROUND = (*OPERATIONS, Role.WAREHOUSE, Role.DISPATCH)
PLANNING = (*OPERATIONS, Role.DISPATCH)
CONTROL = (*OPERATIONS, Role.CUSTOMS)
ACTIVE = ("requested", "confirmed", "travelling", "arrived")
CONFIRMED = ("confirmed", "travelling", "arrived")
BOOKING = {
    "requested": "待承运确认|Requested",
    "confirmed": "已确认|Confirmed",
    "travelling": "在途|Moving",
    "arrived": "到货已核对|Arrival reconciled",
    "rejected": "被拒绝|Declined",
    "cancelled": "已取消|Cancelled",
}
SEGMENT = {
    "planned": "待收运|Planned",
    "accepted": "已收运|Accepted",
    "departed": "已起飞|Departed",
    "arrived": "待核对|At terminal",
    "completed": "已交接|Received",
}
INCIDENTS = {
    "offload": "短装|Short shipped",
    "short": "少到|Short landed",
    "damage": "货损|Damage",
    "irregular": "交接异常|Irregularity",
    "extra": "多到|Overage",
}
DIRECTIONS = {
    "export": "出口|Export",
    "import": "进口|Import",
    "transit": "过境|Transit",
    "cross_trade": "第三国|Cross trade",
    "domestic": "境内|Domestic",
}


def lane(origin, destination):
    return f"{origin[-3:]} → {destination[-3:]}"


def local_time(instant, code):
    zone = airports().get(code[-3:], {}).get("time_zone") or "UTC"
    local = instant.astimezone(ZoneInfo(zone))
    return f"{local:%Y-%m-%d %H:%M %z}"


def clock(instant, code):
    return cell(
        local_time(instant, code), hint=code[-3:] + " · " + airports()[code[-3:]]["time_zone"]
    )


def task(req, job, title, notes, source):
    owner = (
        job.owner if job.owner_id and job.owner.active and job.owner.role in GROUND else req.member
    )
    event = Task.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "T"),
        shipment=job,
        title=title[:150],
        notes=notes[:1000],
        owner=owner,
        priority="high",
        due_on=timezone.localdate(),
        source=source,
        managed=True,
        work_link="/work/air-bookings/" + source.split("-")[1]
        if source.startswith("flight-")
        else "",
    )
    record_event(req, event, "assign", shipment=job.number, source=source, owner=owner.pk)
    return event


def complete(req, event, resolution):
    if not event.completed_at:
        revise(event, completed_at=timezone.now(), resolution=resolution)
        record_event(req, event, "done", resolution=resolution)
