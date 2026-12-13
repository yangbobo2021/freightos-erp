# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Planning windows are commercial availability provided by the terminal."""

from datetime import timedelta
from math import ceil

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from . import common as c
from .models import CURRENT, RiverWindow


def open_window(board, d):
    t = d["terminal"]
    c.valid_terminal(t)
    ensure(
        d["start"] < d["end"] <= d["start"] + timedelta(days=93), "请提供不超过 93 天的有效窗口。"
    )
    ensure(d["moves_hour"] or d["kg_hour"], "至少提供一种吞吐能力。")
    ensure(not d["moves_hour"] or "box" in t.services, "码头未核准集装箱。")
    ensure(
        not d["kg_hour"] or (set(t.services) & c.CARRIAGE.keys()) - {"box"}, "码头未核准非箱货。"
    )
    ensure(timedelta(minutes=d["setup"]) < d["end"] - d["start"], "准备时间已占满窗口。")
    ensure(
        not t.windows.filter(
            CURRENT, berth=d["berth"], start__lt=d["end"], end__gt=d["start"]
        ).exists(),
        "同一泊位已有交叠窗口。",
    )
    return board.add(RiverWindow, "IWQ", author=board.req.member, **d)


def review(board, w, d):
    independent(board, w)
    accept = d["decision"] == "accept"
    if accept:
        c.valid_terminal(w.terminal)
    revise(
        w,
        state="active" if accept else "rejected",
        reviewer=board.req.member,
        decision=d["evidence"],
    )


def available(w):
    c.valid_terminal(w.terminal)
    ensure(w.state == "active" and not w.held, w.berth + " · 泊位时段暂停或已停用。")


def pause(board, w, d):
    if w.held:
        c.valid_terminal(w.terminal)
    revise(w, held=not w.held)
    for call in w.calls.filter(held=True).select_related("run"):
        update(board, call.run)


def update(board, r):
    path = route(c.RUNS, r.pk)
    if r.calls.filter(held=True, window__held=True).exists():
        request_action(board.req, path, "river-window", r.voyage + " · 码头窗口暂停，请联系经营方")
    else:
        resolve_action(board.req, path, "river-window", "不再占用停用窗口")


def remove(w, d):
    ensure(not w.calls.filter(held=True).exists(), "该窗口仍有挂靠占用。")
    revise(w, state="withdrawn", reason=d["evidence"])


def minutes(w, moves, kg):
    if moves and not w.moves_hour or kg and not w.kg_hour:
        return None
    return (
        w.setup
        + (ceil(60 * moves / w.moves_hour) if moves else 0)
        + (ceil(60 * kg / w.kg_hour) if kg else 0)
    )
