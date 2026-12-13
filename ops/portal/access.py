# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authenticated client endpoints cannot obtain employee roles or a sibling account."""

from uuid import UUID
from zoneinfo import ZoneInfo

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.views import APIView

from ..access import AtomicWork, Conflict, Replay, fingerprint, positive_id
from ..models import Membership, Shipment, Workspace
from .models import ClientAccess, ClientWrite

SCOPES = (
    "track",
    "documents",
    "packing",
    "quotes",
    "booking",
    "service",
    "extras",
    "billing",
    "remit",
)
LIMITED = {"track", "documents", "packing", "service", "extras"}


def valid_customer(party):
    return party.active and not party.duplicate_of_id and "customer" in party.relations


def active(a):
    return (
        a.state == "active"
        and a.verified_by_id
        and a.verified_at
        and a.user_id
        and a.workspace_id == a.customer.workspace_id
        and valid_customer(a.customer)
        and timezone.localdate(timezone=ZoneInfo(a.workspace.time_zone)) <= a.until
    )


def profile(a):
    return dict(
        id=a.pk,
        version=a.version,
        office=a.workspace.name,
        country=a.workspace.country,
        zone=a.workspace.time_zone,
        customer=a.customer.name,
        contact=a.contact,
        scope=a.scope,
        permissions=a.permissions,
        until=str(a.until),
        state=a.state,
        training=a.workspace.training,
    )


def sessions(user):
    internal = Membership.objects.filter(user=user, active=True).values("workspace_id")
    rows = (
        user.portal_access.filter(state__in=("active", "pending"), username=user.username)
        .exclude(workspace_id__in=internal)
        .select_related("workspace", "customer")
        .order_by("pk")
    )
    result = []
    for a in rows:
        if active(a):
            result.append(profile(a))
        elif (
            a.state == "pending"
            and valid_customer(a.customer)
            and timezone.localdate(timezone=ZoneInfo(a.workspace.time_zone)) <= a.until
        ):
            result.append(dict(profile(a), permissions=[]))
    return result


def permitted(request, scope):
    grant = request.portal
    return scope in grant.permissions and (grant.scope == "account" or scope in LIMITED)


def require(request, *scopes):
    if not all(permitted(request, s) for s in scopes):
        raise PermissionDenied("此客户账号未获该项授权。")


def jobs(request):
    require(request, "track")
    q = Shipment.objects.filter(workspace=request.workspace, customer=request.customer)
    if request.portal.scope == "selected":
        q = q.filter(
            portal_shares__access=request.portal,
            portal_shares__ended_at=None,
            portal_shares__workspace=request.workspace,
        )
    return q


def job(request, pk):
    return get_object_or_404(jobs(request), pk=positive_id(pk))


class ClientEndpoint(AtomicWork, APIView):
    receipt_model = ClientWrite
    scopes = ()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        key = request.headers.get("X-Client-Access")
        if not key:
            raise PermissionDenied("请先选择客户授权。")
        allowed = ClientAccess.objects.filter(
            pk=positive_id(key), user=request.user, username=request.user.username, state="active"
        )
        if self.mutating:
            ws = allowed.values_list("workspace_id", flat=True).first()
            if not ws:
                raise PermissionDenied("该客户授权已不可用。")
            Workspace.objects.select_for_update().get(pk=ws)
        a = allowed.select_related("workspace", "customer").first()
        if (
            not a
            or not active(a)
            or Membership.objects.filter(
                user=request.user, workspace_id=a.workspace_id, active=True
            ).exists()
        ):
            raise PermissionDenied("该客户授权已不可用。")
        request.portal = a
        request.workspace = a.workspace
        request.customer = a.customer
        timezone.activate(ZoneInfo(a.workspace.time_zone))
        require(request, *self.scopes)
        if request.method not in SAFE_METHODS and not isinstance(request.data, dict):
            raise ValidationError("请提交有效字段。")
        revision = request.headers.get("X-Client-Version")
        if (revision or self.mutating) and revision != str(a.version):
            raise Conflict("客户访问权限已更新，请刷新后重新确认。")
        if not self.mutating:
            return
        value = request.headers.get("Idempotency-Key")
        if not value:
            raise ValidationError("缺少操作标识。")
        try:
            identifier = UUID(value)
        except ValueError as error:
            raise ValidationError("操作标识应为 UUID。") from error
        signature = fingerprint(request, f"portal/{a.pk}/{a.version}")
        previous = ClientWrite.objects.filter(access=a, key=identifier).first()
        if previous:
            if previous.fingerprint != signature:
                raise Conflict("该标识已用于其他提交。")
            raise Replay(previous)
        self.receipt = dict(access=a, key=identifier, fingerprint=signature)
