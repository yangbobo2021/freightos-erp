# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import asdict, dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, next_number, record_event, revise
from ..airports import airports
from ..boards.base import cell
from ..boards.forms import count, number
from ..models import Role, Task

GROUND = (*OPERATIONS, Role.WAREHOUSE, Role.DISPATCH)
PLANNING = (*OPERATIONS, Role.DISPATCH)
CONTROL = (*OPERATIONS, Role.CUSTOMS)
ACTIVE = ("requested", "confirmed", "travelling", "arrived")
CONFIRMED = ("confirmed", "travelling", "arrived")
BOOKING = {
    "requested": "待承运确认|Requested",
    "confirmed": "已确认|Confirmed",
    "travelling": "在途|Moving",
    "arrived": "已收齐|Reconciled",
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
DIMENSIONS = ("pieces", "weight", "volume")
FIELDS = (
    count("pieces", "件数|Pieces"),
    number("weight", "毛重 kg|Gross kg"),
    number("volume", "体积 m³|Volume m³"),
)


def demand(test, reason):
    if not test:
        raise ValidationError(reason)


@dataclass(frozen=True)
class Amount:
    pieces: int = 0
    weight: Decimal = Decimal(0)
    volume: Decimal = Decimal(0)

    @classmethod
    def of(cls, obj):
        return cls(*(obj[k] if isinstance(obj, dict) else getattr(obj, k) for k in DIMENSIONS))

    @classmethod
    def from_payload(cls, row):
        return cls(row["pieces"], Decimal(row["weight"]), Decimal(row["volume"]))

    @classmethod
    def total(cls, rows):
        return sum((cls.of(r) for r in rows), cls())

    def __add__(self, other):
        return Amount(
            self.pieces + other.pieces, self.weight + other.weight, self.volume + other.volume
        )

    def __sub__(self, other):
        return Amount(
            self.pieces - other.pieces, self.weight - other.weight, self.volume - other.volume
        )

    def fits(self, limit):
        return all(getattr(self, k) <= getattr(limit, k) for k in DIMENSIONS)

    def split(self, part):
        demand(part.fits(self), "超过剩余件数、毛重或体积。")
        rest = self - part
        demand(
            not rest.pieces
            and not rest.weight
            and not rest.volume
            or rest.pieces
            and rest.weight
            and rest.volume,
            "最后一份应恰好分完本票件重体积，每份均需为正。",
        )
        return rest

    def data(self):
        return asdict(self)

    def payload(self):
        return {"pieces": self.pieces, "weight": str(self.weight), "volume": str(self.volume)}

    def show(self):
        return f"{self.pieces} pcs · {self.weight:.3f} kg · {self.volume:.3f} m³"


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
