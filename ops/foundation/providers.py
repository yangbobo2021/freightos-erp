# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve the configured recipient separately from the workspace and request grants."""

from django.conf import settings
from rest_framework.exceptions import PermissionDenied

from .fingerprints import digest
from .roles import STAFF

EXTERNAL = ("openai", "bigmodel")


def model():
    return settings.GLM_MODEL if settings.AI_PROVIDER == "bigmodel" else settings.OPENAI_MODEL


def glm_key():
    if settings.AI_PROVIDER != "bigmodel" or settings.SANDBOX:
        return ""
    return settings.LOCAL_GLM_READ() if settings.LOCAL_GLM else settings.GLM_API_KEY


def configured():
    if settings.SANDBOX:
        return False
    if settings.AI_PROVIDER == "bigmodel":
        if settings.LOCAL_GLM:
            return settings.LOCAL_GLM_AVAILABLE()
        return bool(settings.GLM_API_KEY)
    return settings.AI_PROVIDER == "openai" and bool(settings.OPENAI_API_KEY)


def available(workspace):
    return configured() and (not settings.AI_TRAINING_ONLY or workspace.training)


def enabled(workspace):
    return (
        available(workspace)
        and workspace.ai_enabled
        and workspace.ai_provider == settings.AI_PROVIDER
    )


def chat_scope(member):
    """A version stamp for a browser preference. It grants no access."""
    return digest(
        [
            member.user_id,
            member.pk,
            member.role,
            member.version,
            member.workspace_id,
            member.workspace.created_at,
            member.workspace.version,
            settings.AI_PROVIDER,
            model(),
        ]
    )


def session(member):
    workspace = member.workspace
    ready = configured()
    visible = ready and (not settings.AI_TRAINING_ONLY or workspace.training)
    active = visible and workspace.ai_enabled and workspace.ai_provider == settings.AI_PROVIDER
    return {
        "provider": visible,
        "ai": active,
        "chat_scope": chat_scope(member) if active and member.role in STAFF else "",
        "model": model() if ready else "",
        "ai_provider": settings.AI_PROVIDER if ready else "",
        "ai_training_only": settings.AI_TRAINING_ONLY and ready,
        "ai_reconfirm": workspace.ai_enabled and workspace.ai_provider != settings.AI_PROVIDER,
    }


def check_recipient(request, *, approval=None):
    """An old client that only consented to OpenAI cannot implicitly opt in to GLM."""
    mode = approval or request.data.get("mode")
    expected = request.headers.get("X-Portfold-Provider")
    if (
        (mode in EXTERNAL and mode != settings.AI_PROVIDER)
        or (expected is not None and expected != settings.AI_PROVIDER)
        or (mode not in EXTERNAL and expected is None and settings.AI_PROVIDER != "openai")
    ):
        raise PermissionDenied("模型服务商已改变，请刷新并重新核对发送范围。")
    if "chat_scope" in request.data and request.data["chat_scope"] != chat_scope(request.member):
        raise PermissionDenied("问答授权或模型已改变，请刷新后重新选择处理方式。")


def selected(request):
    remote = request.data.get("mode") in EXTERNAL
    if remote:
        check_recipient(request)
    return remote
