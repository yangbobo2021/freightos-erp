# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Fit caller-supplied routes into disjoint vessel and quay intervals."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from math import ceil
from zoneinfo import ZoneInfo

from django.core import signing
from django.db.models import Q
from rest_framework.exceptions import ValidationError

from ..boards.base import note, option, suggestions, table
from ..boards.forms import choice, code, count, instant, lines, ref, validate
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure, qty
from . import common as c
from . import fleet, quays
from .models import RiverCall, RiverVoyage, RiverWindow

SALT = "river.terminal.v1"
MAX_WINDOWS = 1024
MAX_PREFIX = 160
MAX_EDGES = 60000
POLICIES = {
    "finish": "最早完成|Finish earliest",
    "idle": "最少等待|Least idle time",
    "margin": "泊位余量|Berth margin",
}
INTENT = [
    code("voyage", "航次号|Voyage no.", 70),
    ref("formation", "船组合同|Formation", c.FORMATION),
    instant("earliest", "可开始|Earliest start"),
    instant("latest", "最晚完成|Finish by"),
    choice("policy", "优先目标|Priority", POLICIES, default="finish"),
    count("buffer", "每站预留分钟|Extra minutes per call", 0, 720, default=0),
    lines(
        "stops",
        "挂靠要求|Requested calls",
        [
            ref("terminal", "码头|Terminal", c.TERMINAL),
            count("sail", "上站至此分钟|Minutes from previous", 0, 43200, default=0),
            count("moves", "箱装卸次数|Container moves", 0, 100000, default=0),
            qty("loose", "其他货装卸 kg|Other cargo kg", 0, default=0),
        ],
        lo=2,
        hi=24,
        hint="首站航行填零。中间站可重复，装和卸分别计入。|Start with zero transit time. Enter both loads and discharges.",
    ),
    lines(
        "paths",
        "可改序区间|Additional legs",
        [
            count("a", "原站序起点|From row", 1, 24),
            count("b", "原站序终点|To row", 1, 24),
            count("minutes", "区间分钟|Minutes", 1, 43200),
        ],
        lo=0,
        hi=120,
        hint="按原行号补充允许的单向区间，首末站保持不变。留空按原序。|Optional directed links by original row number. First and last stay fixed.",
    ),
]


def gaps(first, last, blocked):
    for start, end in sorted(blocked):
        if end <= first:
            continue
        if start >= last:
            break
        if start > first:
            yield first, start
        first = max(first, end)
    if first < last:
        yield first, last


def graph(d):
    rows = d["stops"]
    links = {}
    for i, row in enumerate(rows):
        t = row["terminal"]
        c.valid_terminal(t)
        ensure(row["moves"] or row["loose"], "每次挂靠应填写作业量。")
        ensure(not row["moves"] or "box" in t.services, t.code + " · 码头无箱业务。")
        if not i:
            ensure(not row["sail"], "首站航行时间应为零。")
        else:
            ensure(row["sail"] and rows[i - 1]["terminal"] != t, "相邻站不能相同，请给出区间时间。")
            links[i - 1, i] = row["sail"]
    for entry in d["paths"]:
        a, b = entry["a"] - 1, entry["b"] - 1
        ensure(
            0 <= a < len(rows) - 1
            and 0 < b < len(rows)
            and rows[a]["terminal"] != rows[b]["terminal"]
            and (a, b) not in links,
            "补充区间重复、指向同一码头或超出范围。",
        )
        links[a, b] = entry["minutes"]
    return links


@dataclass(frozen=True)
class Visit:
    step: int
    window: RiverWindow
    start: datetime
    end: datetime
    limit: datetime
    sail: int
    idle: int

    def token(self):
        return [
            self.step,
            self.window.pk,
            self.window.version,
            self.window.terminal.version,
            self.start,
            self.end,
            self.limit,
            self.sail,
            self.idle,
        ]


def rank(path, policy):
    end = path[-1].end
    wait = sum(x.idle for x in path)
    slack = min(x.limit - x.end for x in path)
    if policy == "margin":
        return -slack, end, wait
    if policy == "idle":
        return wait, end, -slack
    return end, wait, -slack


def compress(path):
    """Shift earlier visits towards the last one without switching a booked interval."""
    result = list(path)
    for i in range(len(path) - 2, -1, -1):
        visit, nxt = result[i : i + 2]
        end = min(visit.limit, nxt.start - timedelta(minutes=nxt.sail))
        result[i] = replace(visit, end=end, start=visit.start + (end - visit.end))
    for i in range(1, len(path)):
        wait = (result[i].start - result[i - 1].end).total_seconds() / 60 - result[i].sail
        result[i] = replace(result[i], idle=ceil(wait))
    return tuple(result)


def rotations(ws, set_, first, last, exclude=None):
    active = RiverVoyage.objects.filter(
        workspace=ws,
        formation__members__vessel_id__in=set_.members.values("vessel_id"),
        start__lt=last,
        end__gt=first,
    )
    if exclude:
        active = active.exclude(pk=exclude)
    return active.exclude(state__in=("void", "released")).distinct()


def availability(board, d):
    first, last = d["earliest"], d["latest"]
    ensure(first < last <= first + timedelta(days=93), "排程区间应在 93 天内。")
    s = d["formation"]
    boats = fleet.usable_set(s, s.start, s.end)
    unavailable = list(
        rotations(board.ws, s, first, last, d.get("exclude")).values_list("start", "end")[
            : MAX_WINDOWS + 1
        ]
    )
    ensure(len(unavailable) <= MAX_WINDOWS, "占用记录过多，请缩短排程区间。")
    available = list(gaps(first, last, unavailable))
    sites = {row["terminal"].pk for row in d["stops"]}
    windows = list(
        RiverWindow.objects.filter(
            workspace=board.ws,
            state="active",
            held=False,
            terminal_id__in=sites,
            start__lt=last,
            end__gt=first,
        )
        .select_related("terminal")
        .order_by("start", "id")[: MAX_WINDOWS + 1]
    )
    ensure(len(windows) <= MAX_WINDOWS, "候选窗口过多，请缩短时间范围。")
    blocked = defaultdict(list)
    visits = RiverCall.objects.filter(
        Q(held=True) | Q(state="departed"),
        workspace=board.ws,
        window_id__in=[w.pk for w in windows],
        start__lt=last,
        end__gt=first,
    )
    if d.get("exclude"):
        visits = visits.exclude(run_id=d["exclude"], state="accepted")
    for k, a, b in visits.values_list("window_id", "start", "end"):
        blocked[k].append((a, b))
    resources = defaultdict(list)
    for w in windows:
        for a, b in gaps(max(w.start, first), min(w.end, last), blocked[w.pk]):
            resources[w.terminal_id].append((a, b, w))
    return available, resources, [s.version, [(v.pk, v.version) for v in boats]], len(unavailable)


def candidates(board, d):
    links = graph(d)
    rows = d["stops"]
    s = d["formation"]
    policy = d["policy"]
    free, resources, versions, occupied = availability(board, d)
    options = defaultdict(list)
    for i, row in enumerate(rows):
        for start, end, w in resources[row["terminal"].pk]:
            length = quays.minutes(w, row["moves"], row["loose"])
            if not length:
                continue
            span = timedelta(minutes=length + d["buffer"])
            zone = ZoneInfo(w.terminal.zone)
            start = max(start, datetime.combine(s.start, time.min, zone))
            end = min(
                end,
                datetime.combine(s.end + timedelta(days=1), time.min, zone) - timedelta(minutes=1),
            )
            start, end = start.astimezone(UTC), end.astimezone(UTC)
            if span <= end - start:
                options[i].append((start, end, w, span))
    beam = [((), a, b) for a, b in free]
    truncated = False
    attempts = 0
    for depth in range(len(rows)):
        next_beam = []
        for path, first, last in beam:
            todo = set(range(len(rows))) - {v.step for v in path}
            steps = (
                [0]
                if not path
                else (sorted(todo - {len(rows) - 1}) if len(todo) > 1 else list(todo))
            )
            for step in steps:
                sail = links.get((path[-1].step, step)) if path else 0
                if sail is None:
                    continue
                when = path[-1].end + timedelta(minutes=sail) if path else first
                for a, b, w, span in options[step]:
                    attempts += 1
                    if attempts > MAX_EDGES:
                        truncated = True
                        break
                    start, end = max(a, when), min(b, last)
                    if start + span > end:
                        continue
                    if (
                        not s.start
                        <= c.local(w.terminal, start).date()
                        <= c.local(w.terminal, start + span).date()
                        <= s.end
                    ):
                        continue
                    idle = ceil((start - when).total_seconds() / 60) if path else 0
                    v = Visit(step, w, start, start + span, end, sail, idle)
                    next_beam.append(((*path, v), first, last))
                if attempts > MAX_EDGES:
                    break
            if attempts > MAX_EDGES:
                break
        truncated = truncated or len(next_beam) > MAX_PREFIX
        beam = sorted(next_beam, key=lambda t: rank(t[0], policy))[:MAX_PREFIX]
        if not beam:
            break
    choices = {}
    for path, _, _ in beam:
        for candidate in (path, compress(path)):
            key = canonical_digest(versions, [x.token() for x in candidate])
            choices[key] = candidate
    unique = {}
    for key, seq in sorted(choices.items(), key=lambda kv: rank(kv[1], policy)):
        signature = tuple((v.step, v.window.pk) for v in seq)
        unique.setdefault(signature, (key, seq))
    return (
        list(unique.values())[:5],
        truncated,
        occupied,
        [r["terminal"].code for i, r in enumerate(rows) if not options[i]],
    )


def context(board, r):
    return [board.ws.pk, board.req.member.pk, r.pk if r else 0, r.version if r else 0]


def inputs(d):
    return dict(
        voyage=d["voyage"],
        formation=d["formation"].pk,
        earliest=d["earliest"].isoformat(),
        latest=d["latest"].isoformat(),
        buffer=d["buffer"],
        policy=d["policy"],
        paths=d["paths"],
        stops=[dict(x, terminal=x["terminal"].pk, loose=num(x["loose"])) for x in d["stops"]],
    )


def preview(board, r, d):
    if r:
        ensure(
            r.voyage == d["voyage"] and r.formation == d["formation"],
            "改约请保留原航次和船组，换船先注销再新建。",
        )
    found, truncated, occupied, missing = candidates(board, d)
    options = []
    for key, path in found:
        snapshot = signing.dumps([context(board, r), inputs(d), key], salt=SALT, compress=True)
        wait = sum(v.idle for v in path)
        slack = min(int((v.limit - v.end).total_seconds() // 60) for v in path)
        title = " → ".join(v.window.terminal.code for v in path)
        options.append(
            option(
                [title, title],
                [
                    f"等待 {wait} 分钟 · 最小窗口余量 {slack} 分钟",
                    f"Wait {wait} min · minimum berth margin {slack} min",
                ],
                dict(snapshot=snapshot),
                [
                    table(
                        "当地排程|Local schedule",
                        [
                            "原序|Row",
                            "码头|Terminal",
                            "泊位|Berth",
                            "开始|Start",
                            "结束|Finish",
                            "航行 min|Sail min",
                            "等待 min|Wait min",
                            "箱次|Moves",
                            "非箱 kg|Other kg",
                        ],
                        [
                            [
                                x.step + 1,
                                c.terminal(x.window.terminal),
                                x.window.berth,
                                c.here(x.window.terminal, x.start),
                                c.here(x.window.terminal, x.end),
                                x.sail,
                                x.idle,
                                d["stops"][x.step]["moves"],
                                num(d["stops"][x.step]["loose"]),
                            ]
                            for x in path
                        ],
                    )
                ],
                tag=POLICIES[d["policy"]] if not options else "备选|Alternative",
            )
        )
    notes = [
        note(
            "使用来单提供的区间时长和码头吞吐，等待从首站作业开始计算。尚未对外预约。|Based on supplied transit and throughput. Wait excludes time before the first call. No external request has been sent."
        )
    ]
    if truncated:
        notes.append(
            note(
                "搜索达到上限，未穷举全部方案。请缩短区间或减少改序。|Search truncated. Shorten the horizon or limit flexible legs.",
                "warning",
            )
        )
    if missing:
        sites = " / ".join(missing)
        notes.append(
            note(
                [
                    sites + " · 没有满足吞吐和缓冲的空档。",
                    sites + " · No free slot meets handling and buffer requirements.",
                ],
                "warning",
            )
        )
    elif not options:
        notes.append(
            note(
                "无法衔接。请核查船组占用、合同日期、航行时间与最晚完成。|Check vessel conflicts, contract dates, transit times and deadline.",
                "warning",
            )
        )
    return suggestions(
        "amend" if r else "new",
        options,
        [
            f"已避开 {occupied} 个重叠航次，最多展示五个组合。",
            f"Avoided {occupied} competing voyages. Up to five combinations.",
        ],
        notes,
    )


def recover(board, r, token):
    try:
        ctx, values, wanted = signing.loads(token, salt=SALT, max_age=1800)
    except signing.BadSignature as exc:
        raise ValidationError("方案已过期或不匹配，请重新测算。") from exc
    ensure(ctx == context(board, r), "该方案不属于本次业务。")
    d = validate(INTENT, board.req, r, values)
    found, _, _, _ = candidates(board, d)
    for key, path in found:
        if key == wanted:
            return d, path
    raise ValidationError("窗口、可用船舶或排程已更改，请重新测算。")
