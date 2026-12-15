# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import json
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from . import product
from .continuity.gate import serving, unavailable
from .facts.capture import recording
from .foundation.models import Audit, Membership, Receipt, Role, Workspace
from .foundation.roles import COMMERCIAL as COMMERCIAL
from .foundation.roles import DESK as DESK
from .foundation.roles import FINANCE as FINANCE
from .foundation.roles import LEADS as LEADS
from .foundation.roles import OPERATIONS as OPERATIONS
from .foundation.roles import SALES as SALES
from .foundation.roles import STAFF as STAFF
from .localization import error_fields


class Conflict(APIException):
    status_code = 409
    default_detail = "记录已更新，请刷新后重试。"
    default_code = "conflict"


class Replay(Exception):
    def __init__(self, receipt):
        self.receipt = receipt


def exception_handler(exc, context):
    if isinstance(exc, Replay):
        return Response(exc.receipt.response, status=exc.receipt.status)
    if isinstance(exc, IntegrityError):
        response = Response({"detail": "记录重复或依赖已变更，请核对后重试。"}, status=409)
    else:
        response = drf_exception_handler(exc, context)
    if response is not None and response.status_code >= 400:
        response.data = error_fields(response.data)
    return response


def positive_id(value):
    try:
        ident = int(str(value))
    except (ValueError, TypeError):
        ident = 0
    if not 0 < ident < 2**63:
        raise ValidationError("无效的记录编号。")
    return ident


def record_event(request, obj, action, label="", **changes):
    return Audit.objects.create(
        workspace=request.workspace,
        user=request.user,
        action=action,
        resource=obj._meta.model_name,
        target=obj.pk,
        label=(label or getattr(obj, "number", "") or getattr(obj, "name", ""))[:240],
        changes=json.loads(JSONRenderer().render(changes)),
    )


def next_number(workspace, prefix):
    """Called with the workspace locked. The counter and record commit together."""
    workspace.sequence += 1
    workspace.save(update_fields=["sequence"])
    return f"{prefix}{timezone.localdate():%y}{workspace.sequence:05d}"


def revise(obj, **fields):
    for field, value in fields.items():
        setattr(obj, field, value)
    obj.version += 1
    obj.save()


def check_version(request, obj):
    if request.headers.get("If-Match", "").strip('"') != str(obj.version):
        raise Conflict()


def require(request, roles):
    if request.member.role not in roles:
        raise PermissionDenied("当前岗位无权执行此操作。")


def scoped(request, model, pk):
    return get_object_or_404(model, workspace=request.workspace, pk=positive_id(pk))


def fingerprint(request, identity=None):
    digest = hashlib.sha256(
        f"{identity or request.member.role} {request.method} {request.get_full_path()}".encode()
    )
    if request.content_type.startswith("multipart/form-data"):
        for name in sorted(request.POST):
            digest.update(json.dumps([name, request.POST.getlist(name)]).encode())
        for name, files in request.FILES.lists():
            for upload in files:
                digest.update(json.dumps([name, upload.name, upload.size]).encode())
                for chunk in upload.chunks():
                    digest.update(chunk)
                upload.seek(0)
    else:
        digest.update(json.dumps(request.data, sort_keys=True, separators=(",", ":")).encode())
    return digest.hexdigest()


STATION_BOARDS = {
    Role.DRIVER: ("driver-duties", "road-runs", "driver-statements"),
    Role.COUNTER: ("stock-counts",),
    Role.HANDLER: ("handling-jobs",),
    Role.GATE: ("yards", "yard-points", "yard-visits"),
}


class AtomicWork:
    """Share the unit of work but keep staff and client authority checks separate."""

    readonly_post = False
    receipt_model = Receipt

    def dispatch(self, request, *args, **kwargs):
        with timezone.override(None):
            return self._dispatch(request, *args, **kwargs)

    def _dispatch(self, request, *args, **kwargs):
        self.mutating = request.method not in SAFE_METHODS and not self.readonly_post
        if not self.mutating:
            return super().dispatch(request, *args, **kwargs)
        with transaction.atomic(), recording() as journal:
            if not serving(writer=True):
                return unavailable(request)
            response = super().dispatch(request, *args, **kwargs)
            if not 200 <= response.status_code < 300:
                transaction.set_rollback(True)
            elif getattr(self, "receipt", None) and not response.exception:
                self.receipt_model.objects.create(
                    **self.receipt,
                    response=json.loads(JSONRenderer().render(response.data)),
                    status=response.status_code,
                )
            if not transaction.get_rollback() and (operation := journal.finish(self.request)):
                response["X-Operation-ID"] = str(operation.uid)
            return response


class Scoped(AtomicWork):
    """Resolve membership on every request, serialize writes within one workspace."""

    write_roles = (Role.ADMIN,)
    commercial_only = False
    action_roles = {}
    use_receipts = True
    station_access = False
    staff_directory = False

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        workspace_id = positive_id(request.headers.get("X-Workspace"))
        allowed = Membership.objects.filter(
            workspace_id=workspace_id, user=request.user, active=True
        )
        if self.mutating:
            if not allowed.exists():
                raise PermissionDenied()
            request.workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
        member = allowed.select_related("workspace").first()
        if not member:
            raise PermissionDenied("无权使用该工作空间。")
        request.member = member
        product.check_role(member.workspace, member.role)
        if member.role == Role.HR and not (self.staff_directory and request.method in SAFE_METHODS):
            raise PermissionDenied("人事岗位仅可查看本机构团队名录。")
        product.check_access(member.workspace, self, kwargs.get("slug"))
        if limited := STATION_BOARDS.get(member.role):
            if not self.station_access or kwargs.get("slug") not in (None, *limited):
                raise PermissionDenied("该岗位仅可访问分派的现场作业。")
        timezone.activate(ZoneInfo(member.workspace.time_zone))
        request.commercial = member.role in COMMERCIAL
        if self.commercial_only:
            require(request, COMMERCIAL)
        if request.method not in SAFE_METHODS and not isinstance(request.data, dict):
            raise ValidationError("请提供有效的数据对象。")
        if not self.mutating:
            request.workspace = member.workspace
            return

        require(request, self.action_roles.get(getattr(self, "action", None), self.write_roles))
        key = request.headers.get("Idempotency-Key")
        if key and self.use_receipts:
            try:
                key = UUID(key)
            except ValueError as error:
                raise ValidationError("请求标识须为 UUID。") from error
            signature = fingerprint(request)
            previous = Receipt.objects.filter(membership=member, key=key).first()
            if previous:
                if previous.fingerprint != signature:
                    raise Conflict("同一请求标识已有其他操作。")
                raise Replay(previous)
            self.receipt = {"membership": member, "key": key, "fingerprint": signature}
