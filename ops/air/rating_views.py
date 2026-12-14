# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned commercial reviews, kept out of the operations and customer copies."""

from django.core import signing
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    COMMERCIAL,
    LEADS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    revise,
    scoped,
)
from ..boards.freight import canonical_digest
from ..models import Role
from ..records import text_input
from ..report_read import consistent_read
from . import rating, rating_basis
from .common import demand
from .models import AirChargeCheck, AirFile

EDIT = tuple(role for role in COMMERCIAL if role != Role.AUDITOR)
SALT = "air.charge.review.v1"


def airfile(request, pk):
    return scoped(request, AirFile.objects.select_related("consol", "waybill"), pk)


def history(file, scope):
    return (
        file.checks.filter(workspace_id=file.workspace_id, scope=scope["key"])
        .select_related("actor__user", "withdrawn_by__user")
        .order_by("-edition")
    )


def summary(item):
    return dict(
        id=item.pk,
        number=item.number,
        edition=item.edition,
        version=item.version,
        actor=item.actor.user.get_username(),
        created=item.created_at.isoformat(),
        withdrawn=item.withdrawn_at.isoformat() if item.withdrawn_at else None,
    )


def permit(member, item):
    return member.role in EDIT and (member.role in LEADS or member.pk == item.actor_id)


def detail(request, item, last, basis):
    delta = rating_basis.changes(item.basis, basis) if basis else []
    state = "current"
    if item.withdrawn_at:
        state = "withdrawn"
    elif item.pk != last.pk:
        state = "replaced"
    elif not basis:
        state = "cancelled"
    elif delta:
        state = "changed"
    return dict(
        **summary(item),
        status=state,
        changes=delta,
        withdrawn_by=item.withdrawn_by.user.get_username() if item.withdrawn_by_id else "",
        withdrawal=item.withdrawal,
        can_withdraw=state in ("current", "changed") and permit(request.member, item),
        evidence=item.evidence,
        explanation=item.explanation,
        terms=item.terms,
        basis=item.basis,
        result=item.result,
        paper=item.paper,
        digest=item.digest,
    )


def desk(request, file):
    params = request.query_params
    options = rating_basis.choices(file)
    scope = rating_basis.resolve(options, params.get("scope", "master"))
    basis = rating_basis.current(file, scope) if file.state != "cancelled" else None
    records = history(file, scope)
    last = records.first()
    record = scoped(request, records, params["record"]) if "record" in params else last
    page = s.IntegerField(min_value=1, max_value=1_000_000).run_validation(params.get("page", 1))
    offset = (page - 1) * 20
    return dict(
        file=file.number,
        version=file.version,
        mawb=file.waybill.code,
        editable=basis is not None and request.member.role in EDIT,
        options=options,
        scope=scope,
        basis=basis,
        signature=rating_basis.signature(file, basis, last),
        total=records.count(),
        page=page,
        latest=last and summary(last),
        history=[
            summary(r)
            for r in records.defer("terms", "result", "paper", "basis")[offset : offset + 20]
        ],
        record=record and detail(request, record, last, basis),
    )


def preview(request, file):
    check_version(request, file)
    demand(file.state != "cancelled", "已撤销的航空档案不能登记运单费用核对件。")
    scope = rating_basis.resolve(rating_basis.choices(file), request.data.get("scope"))
    basis = rating_basis.current(file, scope)
    last = history(file, scope).first()
    signature = rating_basis.signature(file, basis, last)
    if request.data.get("signature") != signature:
        raise Conflict("请基于最新的航班、报价或费用重新核对。")
    terms = rating.terms(request.data.get("terms"))
    result = rating.review(basis, terms)
    paper = rating.paper(basis, terms, result)
    digest = canonical_digest(basis, terms, result, paper)
    context = [
        request.member.pk,
        request.member.role,
        request.member.version,
        file.pk,
        file.version,
        signature,
        digest,
    ]
    comparison = dict(terms=terms, result=result, paper=paper, digest=digest)
    return scope, basis, last, context, comparison


def confirm(request, file):
    scope, basis, last, context, comparison = preview(request, file)
    token = text_input(request, "ticket", 2000)
    try:
        saved = signing.loads(token, salt=SALT, max_age=1200)
    except (signing.BadSignature, ValueError) as error:
        raise Conflict("本次运单费用核对已过期或被改动，请重新预览。") from error
    if context != saved:
        raise Conflict("本次运单费用核对已过期或被改动，请重新预览。")
    evidence = text_input(request, "evidence")
    explanation = text_input(request, "explanation", 600, False)
    demand(explanation or not (last or comparison["result"]["flags"]), "请说明运单差异或更正原因。")
    check = AirChargeCheck.objects.create(
        workspace=request.workspace,
        number=next_number(request.workspace, "AC"),
        file=file,
        house_id=scope["house"],
        scope=scope["key"],
        side=scope["side"],
        edition=last.edition + 1 if last else 1,
        actor=request.member,
        evidence=evidence,
        explanation=explanation,
        basis=basis,
        **comparison,
    )
    record_event(
        request,
        check,
        "check_air_charges",
        file=file.number,
        waybill=scope["label"],
        edition=check.edition,
        digest=check.digest,
        previous=last.number if last else "",
    )
    return summary(check)


class AirCharges(Scoped, APIView):
    commercial_only = True
    write_roles = EDIT

    @consistent_read
    def get(self, request, pk):
        return Response(desk(request, airfile(request, pk)))

    def post(self, request, pk):
        return Response(confirm(request, airfile(request, pk)), status=201)


class Preview(Scoped, APIView):
    commercial_only = True
    readonly_post = True

    @consistent_read
    def post(self, request, pk):
        require(request, EDIT)
        file = airfile(request, pk)
        scope, basis, last, context, comparison = preview(request, file)
        return Response(
            dict(
                **comparison,
                ticket=signing.dumps(context, salt=SALT),
                explain=bool(last or comparison["result"]["flags"]),
            )
        )


class Withdraw(Scoped, APIView):
    commercial_only = True
    write_roles = EDIT

    def post(self, request, pk, entry):
        file = airfile(request, pk)
        scope = rating_basis.resolve(rating_basis.choices(file), request.data.get("scope"))
        last = history(file, scope).first()
        if not last or last.pk != entry or last.withdrawn_at or file.state == "cancelled":
            raise Conflict("核对件已更新，请刷新后重新选择。")
        check_version(request, last)
        if not permit(request.member, last):
            raise PermissionDenied("仅原核对人或主管可撤回运单费用核对件。")
        evidence = text_input(request, "reason")
        revise(last, withdrawn_at=timezone.now(), withdrawal=evidence, withdrawn_by=request.member)
        record_event(
            request,
            last,
            "withdraw_air_check",
            file=file.number,
            edition=last.edition,
            reason=evidence,
        )
        return Response(summary(last))
