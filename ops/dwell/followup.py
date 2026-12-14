# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reflect current fee actions in the existing controlled work queue. No monetary detail."""

from datetime import date

from ..access import record_event, revise
from ..boards.duties import live, request_action, resolve_action
from .filing import current_deadline

CHECK = "fee-document"
VERIFY = "fee-verify"
CLAIM = "fee-claim"
TITLES = {CHECK: "跟进用箱原件差异", VERIFY: "独立复核用箱原件", CLAIM: "核实用箱异议答复"}
ACTIONS = {
    "inspect",
    "dispute",
    "resolve",
    "extend",
    "extend-window",
    "pass-notice",
    "void",
    "reopen",
    "post",
}


def work(a):
    if a.state == "disputed":
        claim = a.disputes.get(answered=None)
        return CLAIM, claim.reply_by, None
    if a.state != "approved" or a.regime == "contract":
        return None, None, None
    c = a.calculations.get(revision=a.revision)
    row = c.inspections.select_related("actor").first()
    if not row:
        return None, None, None
    through = current_deadline(c)
    by = date.fromisoformat(through) if through else row.received
    if row.held:
        return CHECK, by, row.actor
    return VERIFY, min(by, date.fromisoformat(row.document["due"])), None


def reflect(req, a):
    path = f"/work/container-fees/{a.pk}"
    action, due, owner = work(a)
    for kind, title in TITLES.items():
        if kind != action:
            resolve_action(req, path, kind, "核对单已转入下一步" if action else "本次跟进已结束")
            continue
        item = live(req, path, kind).first()
        if not item:
            request_action(req, path, kind, f"{title} · {a.number}", owner=owner, due=due)
        elif item.due_on != due:
            old = item.due_on
            revise(item, due_on=due)
            record_event(req, item, "work_required", source=kind, link=path, previous=old, due=due)
