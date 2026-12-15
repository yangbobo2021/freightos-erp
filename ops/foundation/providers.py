# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve the configured recipient separately from the workspace and request grants."""

from django.conf import settings
from rest_framework.exceptions import PermissionDenied

from portfold import local_glm

EXTERNAL = ("openai", "bigmodel")


def model():
    return settings.GLM_MODEL if settings.AI_PROVIDER == "bigmodel" else settings.OPENAI_MODEL


def glm_key():
    if settings.AI_PROVIDER != "bigmodel" or settings.SANDBOX:
        return ""
    if not settings.LOCAL_GLM:
        return settings.GLM_API_KEY
    try:
        if path := local_glm.configured():
            return path.read_text(encoding="ascii").strip()
    except (ValueError, OSError):
        pass
    return ""


def configured():
    if settings.SANDBOX:
        return False
    if settings.AI_PROVIDER == "bigmodel":
        if settings.LOCAL_GLM:
            try:
                path = local_glm.configured()
                return bool(path and path.stat().st_size > 1)
            except (OSError, ValueError):
                return False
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


def session(workspace):
    ready = configured()
    visible = ready and (not settings.AI_TRAINING_ONLY or workspace.training)
    return {
        "provider": visible,
        "ai": visible and workspace.ai_enabled and workspace.ai_provider == settings.AI_PROVIDER,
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


def selected(request):
    remote = request.data.get("mode") in EXTERNAL
    if remote:
        check_recipient(request)
    return remote
