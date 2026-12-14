# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Named invitations, independent identity verification and explicit account scope."""

import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import login
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    LEADS,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    revise,
    scoped,
)
from ..accounts import account, digest, normalize_login
from ..boards.freight import ensure
from ..models import Customer, Membership, Shipment, Workspace
from ..records import text_input
from .access import LIMITED, SCOPES, active, valid_customer
from .models import ClientAccess, ClientActivity, ClientInvite, ClientShipment


def check_customer(party):
    ensure(valid_customer(party), "请先核实未重复且在用的客户身份。")


def options(req, party):
    scope = s.ChoiceField(choices=("account", "selected")).run_validation(req.data.get("scope"))
    choices = s.ListField(
        child=s.ChoiceField(choices=SCOPES), min_length=1, max_length=len(SCOPES)
    ).run_validation(req.data.get("permissions"))
    selected = s.ListField(
        child=s.IntegerField(min_value=1, max_value=2**63 - 1), max_length=200
    ).run_validation(req.data.get("jobs", []))
    rights = sorted(set(choices))
    if scope == "selected":
        ensure(
            set(rights) <= LIMITED and "track" in rights and selected,
            "限定单票时须指定单票并授权查货。可选对应的文件、装载与服务。",
        )
    else:
        ensure(not selected, "请单独选择整户或指定单票。")
    if {"documents", "packing"}.intersection(rights):
        ensure("track" in rights, "文件交接或装载需要同时获准查货。")
    if "remit" in rights:
        ensure("billing" in rights, "付款通知需同时授权账单核对。")
    if "extras" in rights:
        ensure({"service", "track"}.issubset(rights), "追加服务需同时授权查货和一般服务。")
    until = s.DateField().run_validation(req.data.get("until"))
    ensure(until >= timezone.localdate(), "授权终止日期已过。")
    ids = list(
        Shipment.objects.filter(
            workspace=req.workspace, customer=party, pk__in=selected
        ).values_list("pk", flat=True)
    )
    ensure(len(ids) == len(selected), "请只选择属于这家客户的单票，每票只能选择一次。")
    return dict(permissions=rights, scope=scope, until=until), ids


def assign(req, a, ids):
    current = a.selected.filter(ended_at=None)
    for row in current.exclude(shipment_id__in=ids):
        revise(row, ended_by=req.member, ended_at=timezone.now())
    new = set(ids) - set(current.values_list("shipment_id", flat=True))
    for pk in sorted(new):
        ClientShipment.objects.create(
            workspace=req.workspace, access=a, shipment_id=pk, granted_by=req.member
        )


def audit(req, a, action, evidence):
    state = dict(
        permissions=a.permissions,
        scope=a.scope,
        customer=a.customer_id,
        contact=a.contact,
        username=a.username,
        state=a.state,
        until=str(a.until),
        version=a.version,
        shipments=list(
            a.selected.filter(ended_at=None)
            .order_by("shipment_id")
            .values_list("shipment_id", flat=True)
        ),
    )
    event = ClientActivity.objects.create(
        workspace=req.workspace,
        access=a,
        actor=req.user,
        action=action,
        evidence=evidence,
        snapshot=state,
    )
    record_event(req, a, "portal_" + action, activity=event.pk, authority=state)


def issue(a):
    token = secrets.token_urlsafe(32)
    ClientInvite.objects.update_or_create(
        access=a,
        defaults=dict(digest=digest(token), expires_at=timezone.now() + timedelta(hours=24)),
    )
    return token


def account_allowed(a):
    ensure(
        not Membership.objects.filter(
            workspace_id=a.workspace_id, user__username=a.username, active=True
        ).exists(),
        "本公司员工请使用独立的客户账号。",
    )


@transaction.atomic
def claim(req):
    code = digest(str(req.data.get("token", "")))
    invitations = ClientInvite.objects.filter(digest=code)
    workspace_id = invitations.values_list("access__workspace_id", flat=True).first()
    ensure(workspace_id, "客户邀请无效、已使用或已撤销。")
    ws = Workspace.objects.select_for_update().get(pk=workspace_id)
    entry = invitations.select_related("access__customer").filter(access__workspace=ws).first()
    ensure(entry and timezone.now() < entry.expires_at, "客户邀请已失效。")
    a = entry.access
    ensure(
        a.state == "invited" and a.until >= timezone.localdate(timezone=ZoneInfo(ws.time_zone)),
        "客户邀请已失效。",
    )
    check_customer(a.customer)
    account_allowed(a)
    logged = req.user.is_authenticated
    username = req.user.username if logged else normalize_login(req.data.get("username", ""))
    ensure(username == a.username, "请使用受邀的客户账号。")
    user = req.user if logged else account(req.data)
    if not logged:
        login(req, user)
    req.workspace = ws
    req.user = user
    entry.delete()
    revise(a, user=user, claimed_at=timezone.now(), state="pending")
    audit(req, a, "claim", "客户认领 · Claimed by named account")
    return a.pk


def item(a, detail=False):
    invite = getattr(a, "invitation", None)
    status = a.state
    if status == "active" and not active(a):
        status = "expired"
    if a.state == "invited" and (not invite or timezone.now() >= invite.expires_at):
        status = "expired"
    if a.state != "revoked" and a.until < timezone.localdate():
        status = "expired"
    data = dict(
        id=a.pk,
        number=a.number,
        version=a.version,
        customer=a.customer_id,
        username=a.username,
        contact=a.contact,
        registered=a.user.first_name if a.user_id else "",
        created=a.created_at,
        claimed=a.claimed_at,
        verified=a.verified_at,
        revoked=a.revoked_at,
        until=a.until,
        scope=a.scope,
        permissions=a.permissions,
        expires=invite.expires_at if invite else None,
        status=status,
        state=a.state,
    )
    if detail:
        data.update(
            jobs=[
                dict(id=r.shipment_id, number=r.shipment.number)
                for r in a.selected.filter(ended_at=None).select_related("shipment")
            ],
            history=[
                dict(
                    action=e.action,
                    at=e.created_at,
                    by=e.actor.first_name or e.actor.username,
                    evidence=e.evidence,
                    scope=e.snapshot,
                )
                for e in a.history.select_related("actor")
            ],
        )
    return data


class ClientManagement(Scoped, APIView):
    write_roles = LEADS
    use_receipts = False

    def get(self, req, pk=None):
        require(req, LEADS)
        q = ClientAccess.objects.filter(workspace=req.workspace).select_related(
            "workspace", "user", "customer", "invitation"
        )
        if pk:
            return Response(item(get_object_or_404(q, pk=pk), True))
        customer = scoped(req, Customer, req.query_params.get("customer"))
        return Response(
            dict(
                customer=customer.name,
                eligible=valid_customer(customer),
                entries=[
                    item(a) for a in q.filter(customer=customer).order_by("-updated_at", "-pk")
                ],
            )
        )

    def post(self, req, pk=None):
        op = req.data.get("action")
        evidence = text_input(req, "evidence")
        token = None
        if pk is None:
            ensure(op == "invite", "请选择邀请操作。")
            party = scoped(req, Customer, req.data.get("customer"))
            check_customer(party)
            username = normalize_login(req.data.get("username", ""))
            attrs, ids = options(req, party)
            ensure(
                not ClientAccess.objects.filter(customer=party, username=username)
                .exclude(state="revoked")
                .exists(),
                "此账号已有记录，请在原授权更新或撤回。",
            )
            a = ClientAccess.objects.create(
                workspace=req.workspace,
                creator=req.member,
                customer=party,
                number=next_number(req.workspace, "CA"),
                contact=text_input(req, "contact", 90),
                username=username,
                **attrs,
            )
            account_allowed(a)
            assign(req, a, ids)
            token = issue(a)
        else:
            a = scoped(req, ClientAccess, pk)
            check_version(req, a)
            ensure(a.state != "revoked", "客户授权已收回。")
            if op == "revoke":
                ClientInvite.objects.filter(access=a).delete()
                assign(req, a, [])
                revise(a, state="revoked", revoked_at=timezone.now())
            else:
                check_customer(a.customer)
                account_allowed(a)
                if op == "resend":
                    ensure(
                        a.state == "invited" and a.until >= timezone.localdate(),
                        "请核实邀请和授权期限。",
                    )
                    token = issue(a)
                    revise(a)
                elif op == "activate":
                    ensure(
                        a.user_id
                        and a.user.is_active
                        and a.state == "pending"
                        and a.user.username == a.username
                        and a.until >= timezone.localdate(),
                        "请先核实客户账号认领及有效期。",
                    )
                    revise(a, state="active", verified_by=req.member, verified_at=timezone.now())
                elif op == "change":
                    attrs, ids = options(req, a.customer)
                    assign(req, a, ids)
                    revise(a, **attrs)
                else:
                    raise ValidationError("无效的授权操作。")
        audit(req, a, op, evidence)
        a.refresh_from_db()
        return Response(dict(item(a, True), token=token), status=201 if pk is None else 200)


def on_party(req, party):
    if valid_customer(party):
        return
    for a in party.portal_access.exclude(state="revoked"):
        ClientInvite.objects.filter(access=a).delete()
        assign(req, a, [])
        revise(a, state="revoked", revoked_at=timezone.now())
        audit(req, a, "revoke", "客户身份已停用 · Customer no longer eligible")
