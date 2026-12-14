# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read explicit vessel events. An ETA and a house milestone are never an ATA."""

import re
from datetime import UTC, datetime

from django.db.models import Q
from django.utils import timezone

from ..models import Stage
from ..sea import progress
from ..sea.models import Booking
from ..sea.service import path
from . import reading, timing

# A complete field or a line from a port message, not free text that merely mentions an event.
AT = re.compile(
    r"^(?:(?:vessel|ship)\s+)?"
    r"(?:(?P<dep>ATD|actual (?:time of |vessel )?(?:departure|sailing)|实际(?:开航|离港|开船|启航))"
    r"|(?P<arr>ATA|actual (?:time of |vessel )?arrival|实际(?:到港|抵港)))"
    r"(?![A-Z])(?:日期时间|时间|时刻| time)?[\s:=-]*"
    r"(?:(?:at\s+)?[\[(]?(?P<port>[A-Z]{2}[A-Z0-9]{3})[\])]?(?![A-Z0-9])[\s:=-]*)?",
    re.I,
)
FRAGILE = re.compile(
    r"\b(?:estimate[ds]?|expected|provisional|scheduled|not|will|would|plan(?:ned)?|before|pending|ignore|proposed|draft|preliminary|correction)\b"
    r"|未到|未开|预计|预定|预估|计划|待核|暂定|尚无|请勿|作废|取消|更正前|备选|预报|[?？]",
    re.I,
)
PROVISIONAL = re.compile(
    r"\b(?:preliminary|provisional|draft|pending confirmation|not final|disregard|ignore|not actual|not yet|do not use|estimated only)\b"
    r"|尚未|待核实|仅供参考|暂定|未经确认|未开航|未离港|未到港|未抵港|作废|请忽略|请勿采用|草稿",
    re.I,
)
MAX_ROWS = 12


def fields(sections):
    candidates = []
    warnings = set()
    provisional = False
    for line, where in reading.current_lines(sections, warnings):
        found = AT.match(line)
        if not found:
            if PROVISIONAL.search(line):
                provisional = True
            continue
        if len(candidates) >= MAX_ROWS:
            return [], "many"
        stage = Stage.DEPARTED if found["dep"] else Stage.ARRIVED
        row = dict(
            **where,
            index=len(candidates),
            stage=stage,
            port=(found["port"] or "").upper(),
            instant="",
            local="",
            problem="",
        )
        candidates.append(row)
        text = line[found.end() :].strip().rstrip(".。,;，；").rstrip()
        stamp = timing.STAMP.fullmatch(text)
        if FRAGILE.search(line) or reading.tentative(line):
            row["problem"] = "uncertain"
        elif not stamp:
            row["problem"] = "format"
        else:
            fact = timing.read_match(stamp, "")
            if fact["problem"]:
                row["problem"] = fact["problem"]
                continue
            moment = datetime.fromisoformat(fact["time"])
            if moment.utcoffset() is None or fact["zone"].endswith(("-00:00", "-0000")):
                row["problem"] = "zone"
                continue
            row["instant"] = moment.isoformat()
            row["local"] = timezone.localtime(moment).isoformat()
            if moment > timezone.now():
                row["problem"] = "future"
    for stage in progress.VOYAGE:
        same = [r for r in candidates if r["stage"] == stage]
        stamps = {
            datetime.fromisoformat(r["instant"]).astimezone(UTC) for r in same if r["instant"]
        }
        ports = {r["port"] for r in same if r["port"]}
        if len(stamps) > 1 or len(ports) > 1 or any(r["problem"] for r in same):
            for row in same:
                row["problem"] = row["problem"] or "conflict"
    return candidates, "review" if candidates and provisional else ""


def identify(item, refs):
    # A recurring voyage, a house number or a guessed date is insufficient to register an event.
    keys = {
        key: {v["value"] for v in refs if v["key"] == key and not v["replacement"]}
        for key in ("master", "booking", "vessel", "voyage", "house", "unit")
    }
    if not (keys["master"] or keys["booking"]):
        return None, "identifier"
    if any(len(keys[key]) > 1 for key in ("master", "vessel", "voyage")) or any(
        r["replacement"] for r in refs
    ):
        return None, "references"
    ws = item.workspace_id
    rows = Booking.objects.filter(
        workspace_id=ws,
        consol__workspace_id=ws,
        consol__mode__in=progress.CALL_MODES,
        state__in=("confirmed", "moving", *progress.PROOF_ONLY),
    ).select_related("consol")
    for value in keys["master"]:
        rows = rows.filter(consol__mbl__iexact=value)
    for value in keys["booking"]:
        rows = rows.filter(
            Q(number__iexact=value) | Q(carrier_ref__iexact=value) | Q(service_ref__iexact=value)
        )
    for key in ("vessel", "voyage"):
        for value in keys[key]:
            rows = rows.filter(**{"consol__" + key + "__iexact": value})
    options = list(rows.order_by("pk")[:2])
    if len(options) != 1:
        return None, "ambiguous" if options else "unmatched"
    booking = options[0]
    if keys["house"]:
        houses = booking.parts.filter(
            active=True, workspace_id=ws, shipment__workspace_id=ws
        ).values_list("shipment__hbl", flat=True)
        if not keys["house"] <= {n.upper() for n in houses if n}:
            return None, "references"
    if keys["unit"]:
        units = (
            booking.units.filter(workspace_id=ws)
            .exclude(state="void")
            .values_list("code", flat=True)
        )
        if not keys["unit"] <= {n.upper() for n in units}:
            return None, "references"
    return booking, ""


def suggestion(item, facts):
    if item.mode != "ocean" or item.state != "open":
        return None
    choices, problem = fields(item.sections)
    if not choices and not problem:
        return None
    result = dict(
        rows=choices, problem=problem, booking=None, zone=timezone.get_current_timezone_name()
    )
    if problem:
        return result
    # Do not accept an event without the rest of its source or when the message is provisional.
    if {"cancel", "uncertain", "truncated", "many", "long", "unread"} & set(facts["warnings"]):
        return dict(result, problem="review")
    b, problem = identify(item, facts["refs"])
    if problem:
        return dict(result, problem=problem)
    c = b.consol
    registered = set(b.voyage_events.values_list("stage", flat=True))
    for row in choices:
        key = row["stage"]
        port = c.origin if key == Stage.DEPARTED else c.destination
        if key in registered:
            row["problem"] = "exists"
        elif row["port"] and row["port"] != port:
            row["problem"] = "port"
        elif not row["problem"] and not progress.allows(b, key):
            row["problem"] = "sequence"
    result["booking"] = dict(
        id=b.pk,
        version=b.version,
        number=b.number,
        path=path(b),
        carrier=c.carrier,
        reference=b.carrier_ref,
        mbl=c.mbl,
        vessel=c.vessel,
        voyage=c.voyage,
        origin=c.origin,
        destination=c.destination,
        consol=c.number,
        consol_id=c.pk,
        etd=str(c.etd),
        eta=str(c.eta),
        state=b.state,
    )
    return result
