# SPDX-FileCopyrightText: 2026 yangbobo2021
"""All dates are local service dates. Committed dates never impersonate actual tracking."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure


def mask(raw):
    ensure(
        raw and set(raw) <= set("1234567") and len(raw) == len(set(raw)),
        "请用 1 至 7 分别表示周一至周日，不要重复。",
    )
    return "".join(sorted(raw))


def offset(day, days):
    try:
        return day + timedelta(days=days)
    except OverflowError as exc:
        raise ValidationError("日期超出可用日历。") from exc


class Days:
    def __init__(self, calendar):
        self.name = calendar.code
        self.version = calendar.version
        self.regular = set(calendar.weekdays)
        self.exceptions = {row.day: row.working for row in calendar.exceptions.all() if row.current}

    def working(self, day):
        if day in self.exceptions:
            return self.exceptions[day]
        return str(day.isoweekday()) in self.regular

    def reach(self, day, sign=1, allowed="1234567"):
        for _ in range(731):
            if str(day.isoweekday()) in allowed and self.working(day):
                return day
            day = offset(day, sign)
        raise ValidationError("两年内没有匹配的工作班次，请检查日历。")

    def work(self, day, n, sign=1):
        day = self.reach(day, sign)
        for _ in range(n):
            day = self.reach(offset(day, sign), sign)
        return day


class Route:
    def __init__(self, pool):
        self.pool = pool
        self.end = Days(pool.delivery)
        self.legs = [(leg, Days(leg.calendar)) for leg in pool.segments.all()]
        ensure(self.legs, "承运协议缺少运行段。")

    def today(self):
        return timezone.localdate(timezone=ZoneInfo(self.legs[0][0].calendar.zone))

    def forward(self, ready, *, departure=None, arrival=None, slots=None):
        cursor = ready
        schedule = []
        for leg, cal in self.legs:
            start = cal.reach(cursor)
            staged = cal.work(start, leg.preparation)
            if not schedule:
                staged = max(staged, self.pool.start, departure or self.pool.start)
            booked = slots[len(schedule)] if slots else None
            if booked:
                staged = max(staged, booked[0])
            depart = cal.reach(staged, 1, leg.weekdays)
            arrive = offset(depart, leg.transit)
            if booked:
                arrive = max(arrive, booked[1])
            schedule.append(
                dict(
                    origin=leg.origin,
                    destination=leg.destination,
                    mode=leg.mode,
                    service=leg.service,
                    start=start.isoformat(),
                    depart=depart.isoformat(),
                    arrive=arrive.isoformat(),
                    calendar=cal.name,
                    version=cal.version,
                )
            )
            cursor = arrive
        return self.end.work(max(cursor, arrival or cursor), self.pool.delivery_days), schedule

    def backward(self, deadline):
        cursor = self.end.work(deadline, self.pool.delivery_days, -1)
        final = []
        for leg, cal in reversed(self.legs):
            possible = offset(cursor, -leg.transit)
            if leg.seq == 1:
                possible = min(possible, self.pool.end)
            depart = cal.reach(possible, -1, leg.weekdays)
            if leg.seq == 1 and depart < self.pool.start:
                return None, []
            ready = cal.work(depart, leg.preparation, -1)
            final.append(
                dict(
                    ready=ready.isoformat(),
                    depart=depart.isoformat(),
                    arrive=offset(depart, leg.transit).isoformat(),
                )
            )
            cursor = ready
        return cursor, list(reversed(final))

    def plan(self, ready, deadline=None, *, fixed=None):
        if fixed:
            # A fixed sailing cannot move to match the contract's fastest weekly service.
            # The destination cannot process the shipment before the later of both ETAs.
            finish, schedule = self.forward(
                ready, departure=fixed.etd, arrival=fixed.eta, slots=getattr(fixed, "slots", None)
            )
            latest, reverse = None, []
        else:
            finish, schedule = self.forward(ready)
            latest, reverse = self.backward(deadline) if deadline else (None, [])
        departure = schedule[0]["depart"]
        return dict(
            ready=str(ready),
            departure=departure,
            arrival=str(finish),
            days=(finish - ready).days,
            within=departure <= str(self.pool.end),
            on_time=deadline is None or finish <= deadline,
            schedule=schedule,
            deadline=deadline.isoformat() if deadline else None,
            latest=str(latest) if latest else None,
            reverse=reverse,
            calendar=self.end.name,
            calendar_version=self.end.version,
        )


def route_query(pools):
    return pools.select_related("delivery").prefetch_related(
        "delivery__exceptions", "segments__calendar__exceptions"
    )
