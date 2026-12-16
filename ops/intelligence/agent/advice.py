# SPDX-FileCopyrightText: 2026 yangbobo2021
"""At most one advisory pass over anonymous counts. Every focus must have evidence."""

import re

from ...application.model_calls import invocation
from ...assistant import ProviderError, model_response
from ..guide import DANGEROUS

FOCUS = {
    "late": ("核对逾期原因并约定补救时间", "Check overdue causes and agree on recovery times"),
    "urgent": ("先核查紧急事项的原始凭据", "Verify evidence for urgent work first"),
    "away": (
        "提前核对可办项，确认剩余事项的接手人",
        "Finish early where possible and confirm cover",
    ),
    "overlap": ("核对同时到期的事项能否分工", "Check cover for coincident deadlines"),
    "today": ("按今天的实际时限检查进度", "Check progress against today's deadlines"),
    "future": ("提前确认后续截点和所需资料", "Confirm upcoming cutoffs and required evidence"),
    "none": ("向负责人确认缺失的时限", "Confirm missing deadlines with owners"),
}
INSTRUCTIONS = """You advise a freight forwarder on prioritizing open work.
Only the nonzero anonymous counts supplied here are verified. 'away' means work due on an assumed
day of absence, 'overlap' means deadlines at the same minute. These two counts can overlap other groups.
Choose one to three distinct focus keys from the supplied options in suggested priority order.
If away exists, include it. Do not postpone deadlines or imply a handover, leave, approval or action has happened.
In 'reason' give a brief practical recommendation in the requested language, one sentence, no numbers,
dates, identifiers, names, links, times or unverified facts. Return only the requested JSON."""
UNVERIFIED = re.compile(
    r"\d|已经|已转|已改|已办|已提|已完|已审|已安排|已交|已批|已通知|已发|已确认|"
    r"(?:周|星期)[一二三四五六日天]|(?:上|下)午|(?:明|后|昨)天|"
    r"\b(?:done|sent|assigned|transferred|completed|confirmed|approved|tomorrow|yesterday|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I,
)


def evidence(schedule):
    eligible = {k: n for k, n in schedule["blocks"].items() if k in FOCUS and n}
    if schedule["affected"]:
        eligible["away"] = schedule["affected"]
    if schedule["overlaps"]:
        eligible["overlap"] = sum(r["count"] for r in schedule["overlaps"])
    return {name: eligible[name] for name in FOCUS if name in eligible}


def check(reply, counts):
    if not isinstance(reply, dict) or set(reply) != {"focus", "reason"}:
        raise ProviderError(diagnostic="format")
    keys = reply["focus"]
    reason = reply["reason"]
    if (
        not isinstance(keys, list)
        or not 1 <= len(keys) <= 3
        or any(not isinstance(key, str) for key in keys)
        or len(set(keys)) != len(keys)
        or not isinstance(reason, str)
        or not 1 <= len(reason.strip()) <= 260
        or not reason.strip().isprintable()
    ):
        raise ProviderError(diagnostic="format")
    if any(key not in counts for key in keys) or "away" in counts and "away" not in keys:
        raise ProviderError(diagnostic="evidence")
    if DANGEROUS.search(reason) or UNVERIFIED.search(reason):
        raise ProviderError(diagnostic="conflict")


def consult(ctx, counts):
    payload = {"counts": counts, "options": {k: FOCUS[k][ctx.en] for k in counts}}
    schema = {
        "type": "object",
        "properties": {
            "focus": {"type": "array", "items": {"type": "string", "enum": list(counts)}},
            "reason": {"type": "string"},
        },
        "required": ["focus", "reason"],
        "additionalProperties": False,
    }
    with invocation(ctx.req, ctx.req.workspace, "work_priority", "plan_counts", verify=ctx.check):
        reply = model_response(
            INSTRUCTIONS + ("\nLanguage is English." if ctx.en else "\n请使用简体中文。"),
            payload,
            schema=schema,
        )
        check(reply, counts)
    return reply


def advise(ctx, answer, *, remote):
    schedule = answer.get("proof", {}).get("schedule")
    if not schedule or not (counts := evidence(schedule)):
        return
    focus = list(counts)[:3]
    reason = ""
    origin = "local"
    if remote and ctx.share and not schedule["team"] and not schedule.get("preparing"):
        try:
            decision = consult(ctx, counts)
        except ProviderError:
            if not ctx.fallback:
                raise
            answer.update(mode="local", degraded=True)
        else:
            focus, reason = decision["focus"], decision["reason"].strip()
            origin = "model"
    schedule["advice"] = dict(
        origin=origin,
        reason=reason,
        focus=[dict(key=k, count=counts[k], text=FOCUS[k][ctx.en]) for k in focus],
    )
