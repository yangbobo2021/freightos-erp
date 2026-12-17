# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import product, vision
from .access import Scoped, check_version, record_event, require, revise, scoped
from .foundation import providers
from .interaction.directory import shell
from .localization import message
from .models import Audit, Invitation, LoginAttempt, Membership, Role, Workspace


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def validate_secret(value, user):
    try:
        validate_password(value, user=user)
    except DjangoValidationError as error:
        raise ValidationError({"password": error.messages}) from error


def normalize_login(name):
    field = serializers.RegexField(r"^[a-z0-9_@.+-]{3,120}$")
    return field.run_validation(str(name).strip().lower())


def account(data):
    username = normalize_login(data.get("username", ""))
    display = serializers.CharField(max_length=70).run_validation(data.get("name", ""))
    password = serializers.CharField(max_length=256, trim_whitespace=False).run_validation(
        data.get("password", "")
    )
    user = User(username=username, first_name=display)
    validate_secret(password, user)
    user.set_password(password)
    user.save()
    return user


def initialize(company, owner, *, training=False):
    workspace = Workspace.objects.create(name=company, training=training)
    from .ownership.models import DutyRoster

    founder = Membership.objects.create(workspace=workspace, user=owner, role=Role.ADMIN)
    DutyRoster.objects.create(workspace=workspace, primary=founder)
    Audit.objects.create(
        workspace=workspace,
        user=owner,
        action="setup",
        resource="workspace",
        target=workspace.pk,
        label=company,
    )
    return workspace


def session_data(request):
    result = {
        "csrf": get_token(request),
        **({"sandbox": settings.SANDBOX} if settings.SANDBOX else {}),
        "user": None,
        "setup": settings.ALLOW_SETUP and not Workspace.objects.exists(),
    }
    if request.user.is_authenticated:
        from .portal.access import sessions

        result.update(
            portals=sessions(request.user),
            user={
                "id": request.user.pk,
                "name": request.user.first_name or request.user.username,
                "username": request.user.username,
            },
            workspaces=[
                {
                    "id": m.workspace_id,
                    "name": m.workspace.name,
                    "parent": m.workspace.parent_id,
                    "code": m.workspace.code,
                    "country": m.workspace.country,
                    "entity_type": m.workspace.entity_type,
                    "time_zone": m.workspace.time_zone,
                    "language": m.workspace.language,
                    "base_currency": m.workspace.base_currency,
                    "version": m.workspace.version,
                    "role": m.role,
                    "roles": product.roles(m.workspace),
                    "extensions": m.workspace.extensions,
                    "navigation": shell(m.workspace, m.role),
                    "training": m.workspace.training,
                    "payment_review": m.workspace.payment_review,
                    "fee_policy": m.workspace.fee_policy,
                    "vision": vision.enabled(),
                    "ai_local_setup": settings.LOCAL_GLM and m.role == Role.ADMIN,
                    **providers.session(m),
                }
                for m in request.user.membership_set.filter(active=True)
                .select_related("workspace")
                .order_by("id")
                if m.role in product.roles(m.workspace)
            ],
        )
    return result


@method_decorator(csrf_protect, name="dispatch")
class Session(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(session_data(request))

    def post(self, request):
        if not isinstance(request.data, dict):
            raise ValidationError("请提交对象。")
        op = request.data.get("action")
        joined = None
        if op == "logout":
            logout(request)
        elif op == "login":
            error = self.sign_in(request)
            if error:
                return error
        elif op == "setup":
            self.first_run(request)
        elif op == "join":
            joined = dict(kind="workspace", id=self.join(request))
        elif op == "client_join":
            from .portal.grants import claim

            joined = dict(kind="portal", id=claim(request))
        elif op == "password" and request.user.is_authenticated:
            if not request.user.check_password(str(request.data.get("old", ""))):
                raise ValidationError("原密码错误。")
            password = serializers.CharField(max_length=256, trim_whitespace=False).run_validation(
                request.data.get("password")
            )
            validate_secret(password, request.user)
            request.user.set_password(password)
            request.user.save(update_fields=["password"])
            update_session_auth_hash(request, request.user)
        else:
            raise ValidationError("无效的账户操作。")
        data = session_data(request)
        if joined:
            data["joined"] = joined
        return Response(data)

    @transaction.atomic
    def sign_in(self, request):
        username = normalize_login(request.data.get("username", ""))
        password = serializers.CharField(max_length=256, trim_whitespace=False).run_validation(
            request.data.get("password")
        )
        address = request.META.get("REMOTE_ADDR", "")
        attempt, _ = LoginAttempt.objects.select_for_update().get_or_create(
            key=digest(f"{address}|{username}")
        )
        if attempt.updated_at < timezone.now() - timedelta(minutes=10):
            attempt.count = 0
        if attempt.count >= 8:
            return Response({"detail": message("尝试次数过多，十分钟后重试。")}, status=429)
        user = authenticate(request, username=username, password=password)
        if not user:
            attempt.count += 1
            attempt.save()
            return Response({"detail": message("用户名或密码不正确。")}, status=400)
        attempt.delete()
        login(request, user)

    @transaction.atomic
    def first_run(self, request):
        if not settings.ALLOW_SETUP or request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
            raise PermissionDenied("仅可在本机初始化。")
        # A unique row serializes concurrent first-run submissions, including on PostgreSQL.
        LoginAttempt.objects.select_for_update().get_or_create(key="initialization")
        if Workspace.objects.exists():
            raise PermissionDenied("该实例已完成初始化。")
        company = serializers.CharField(max_length=100).run_validation(request.data.get("company"))
        owner = account(request.data)
        initialize(company, owner)
        if request.data.get("training") is True:
            from .training import populate

            populate(initialize("港序 · 培训空间", owner, training=True), owner)
        login(request, owner)

    @transaction.atomic
    def join(self, request):
        token = digest(str(request.data.get("token", "")))
        invite = get_object_or_404(Invitation.objects.select_for_update(), digest=token)
        if invite.used_at or invite.expires_at <= timezone.now():
            raise ValidationError("该邀请已失效。")
        product.check_role(invite.workspace, invite.role)
        user = request.user if request.user.is_authenticated else account(request.data)
        if user.portal_access.filter(workspace=invite.workspace).exclude(state="revoked").exists():
            raise PermissionDenied("请先核实当前客户授权或使用独立的员工账号。")
        if Membership.objects.filter(workspace=invite.workspace, user=user, active=True).exists():
            raise ValidationError("你已是该空间的成员。")
        # Joining can restore an independent reviewer. Use the same workspace lock
        # and projection transaction as the administrative membership endpoint.
        from .facts.capture import recording

        request.workspace = Workspace.objects.select_for_update().get(pk=invite.workspace_id)
        with recording() as journal:
            member, created = Membership.objects.update_or_create(
                workspace=request.workspace,
                user=user,
                defaults={"active": True, "role": invite.role},
            )
            if not created:
                revise(member)
            invite.used_at = timezone.now()
            invite.save(update_fields=["used_at"])
            if not request.user.is_authenticated:
                login(request, user)
                request.user = user
            request.member = member
            record_event(request, member, "join", user.username, role=member.role)
            journal.finish(request)
            return member.workspace_id


class Team(Scoped, APIView):
    staff_directory = True
    use_receipts = False

    def get(self, request):
        members = (
            Membership.objects.filter(workspace=request.workspace)
            .select_related("user")
            .order_by("id")
        )
        if request.member.role != Role.ADMIN:
            members = members.filter(active=True, role__in=product.roles(request.workspace))
        if request.member.role == Role.HR:
            from .teamwork.directory import people

            return Response(people(request.workspace, members))
        return Response(
            [
                {
                    "id": m.pk,
                    "version": m.version,
                    "role": m.role,
                    "active": m.active,
                    "user": m.user_id,
                    "name": m.user.first_name or m.user.username,
                    "username": m.user.username,
                }
                for m in members
            ]
        )

    def post(self, request):
        op = request.data.get("action")
        if op == "fee_policy":
            from .billing.feecheck import POLICY
            from .records import text_input

            check_version(request, request.workspace)
            policy = serializers.ChoiceField(choices=tuple(POLICY)).run_validation(
                request.data.get("policy")
            )
            reason = text_input(request, "reason")
            previous = request.workspace.fee_policy
            revise(request.workspace, fee_policy=policy)
            record_event(
                request,
                request.workspace,
                "fee_policy",
                previous=previous,
                policy=policy,
                reason=reason,
            )
            return Response(session_data(request))
        if op == "payment_review":
            active = serializers.BooleanField().run_validation(request.data.get("active"))
            from .records import text_input

            reason = text_input(request, "reason")
            request.workspace.payment_review = active
            request.workspace.save(update_fields=["payment_review"])
            record_event(
                request, request.workspace, "payment_review", enabled=active, reason=reason
            )
            return Response(session_data(request))
        if op == "ai":
            active = serializers.BooleanField().run_validation(request.data.get("active"))
            if active and not providers.available(request.workspace):
                raise ValidationError("服务器尚未配置模型。")
            recipient = request.data.get("provider", "openai")
            if active and recipient != settings.AI_PROVIDER:
                raise PermissionDenied("模型服务商已改变，请刷新并重新核对发送范围。")
            if active:
                providers.check_recipient(request, approval=recipient)
            revise(request.workspace, ai_enabled=active, ai_provider=settings.AI_PROVIDER)
            record_event(
                request, request.workspace, "ai", enabled=active, provider=settings.AI_PROVIDER
            )
            return Response(session_data(request))
        if op == "invite":
            role = serializers.ChoiceField(choices=Role.choices).run_validation(
                request.data.get("role")
            )
            product.check_role(request.workspace, role)
            token = secrets.token_urlsafe(32)
            invite = Invitation.objects.create(
                workspace=request.workspace,
                digest=digest(token),
                role=role,
                expires_at=timezone.now() + timedelta(hours=24),
            )
            record_event(request, invite, "invite", role, expires=invite.expires_at)
            return Response({"token": token, "expires": invite.expires_at}, status=201)
        if op == "revoke":
            invite = scoped(request, Invitation, request.data.get("id"))
            invite.used_at = timezone.now()
            invite.save()
            record_event(request, invite, "revoke", invite.role)
            return Response({"ok": True})
        if op == "member":
            member = scoped(request, Membership, request.data.get("id"))
            if member.user_id == request.user.pk:
                raise ValidationError("无法修改自己的管理员权限。")
            if "If-Match" in request.headers:
                check_version(request, member)
            previous = {"active": member.active, "role": member.role}
            member.role = serializers.ChoiceField(choices=Role.choices).run_validation(
                request.data.get("role")
            )
            member.active = serializers.BooleanField().run_validation(request.data.get("active"))
            if member.active:
                product.check_role(request.workspace, member.role)
            revise(member)
            if previous["role"] == Role.GATE and (not member.active or member.role != Role.GATE):
                from .yard.resources import end_assignments

                end_assignments(request, member)
            record_event(
                request,
                member,
                "permission",
                member.user.username,
                before=previous,
                role=member.role,
                active=member.active,
            )
            return Response({"ok": True})
        raise ValidationError("未知操作。")


class Invites(Scoped, APIView):
    def get(self, request):
        require(request, [Role.ADMIN])
        return Response(
            Invitation.objects.filter(
                workspace=request.workspace, used_at=None, expires_at__gt=timezone.now()
            )
            .values("id", "role", "expires_at")
            .order_by("-id")
        )
