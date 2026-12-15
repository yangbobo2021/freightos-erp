# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Signed read scopes for analytic reports and follow-up questions."""

from django.core import signing

SALT = "portfold.question.v1"


def principal(req):
    return [req.workspace.pk, req.member.pk, req.user.pk, req.member.role]


def token(req, scope):
    return signing.dumps(dict(actor=principal(req), scope=scope), salt=SALT, compress=True)


def report_token(req, result):
    detail = result["selection"]
    focused = bool(detail.get("segment") or detail.get("slice") or detail["include"] != "all")
    # Only the headline report is shared. Detail selection is scoped to the records table.
    return token(
        req,
        dict(query=result["scope"], digest="" if focused else result["digest"], focused=focused),
    )
