# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Short-lived, reviewable proposals and bounded integer optimisation."""

from django.core import signing

from .boards.forms import text
from .boards.freight import ensure

SNAPSHOT = text("snapshot", "方案凭据|Proposal", 400000, readonly=True)


def context(board, obj):
    actor = [board.ws.pk, board.req.member.pk, board.slug]
    return actor + ([obj.pk, obj.version] if obj is not None else [None, None])


def seal(board, obj, purpose, data):
    return signing.dumps([context(board, obj), data], salt="plan:" + purpose, compress=True)


def unseal(board, obj, purpose, token):
    try:
        origin, data = signing.loads(token, salt="plan:" + purpose, max_age=1800)
    except (signing.BadSignature, ValueError):
        ensure(False, "建议已过期或内容有变，请重新计算。")
    ensure(origin == context(board, obj), "操作账号或原始单据已变，请重新计算。")
    return data


def milli(n):
    return int(n * 1000)


def optimize(model, *, limit=4.0, effort=1.5):
    """Return (solver, status). Absence of proof is distinct from infeasibility."""
    from ortools.sat.python import cp_model

    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = limit
    solver.parameters.max_deterministic_time = effort
    solver.parameters.random_seed = 137
    result = solver.solve(model)
    if result == cp_model.INFEASIBLE:
        return None, "infeasible"
    if result == cp_model.UNKNOWN:
        return None, "timeout"
    ensure(result in (cp_model.OPTIMAL, cp_model.FEASIBLE), "当前数据超出排程器范围，请缩小批次。")
    return solver, "optimal" if result == cp_model.OPTIMAL else "feasible"
