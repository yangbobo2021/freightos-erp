#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit GLM training smoke test. At most two paid greetings, no saved business data."""

import argparse
import json
import logging
import os
import secrets
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
MODEL = "glm-5.3-flash"
PROVIDER = "bigmodel"


class CheckFailed(Exception):
    pass


def exercise(client, workspace):
    from ops.models import Audit

    def submit(path, body, previous=None, *, create=False):
        headers = {
            "HTTP_X_WORKSPACE": str(workspace),
            "HTTP_X_PORTFOLD_PROVIDER": PROVIDER,
            "HTTP_IDEMPOTENCY_KEY": str(uuid4()),
        }
        if previous:
            headers["HTTP_IF_MATCH"] = str(previous["version"])
        reply = client.post("/api/" + path + "/", body, format="json", **headers)
        if reply.status_code != (201 if create else 200):
            raise CheckFailed(f"{path} HTTP {reply.status_code}")
        return reply.json()

    def question(words, previous=None, *, external=False):
        return submit(
            "assist",
            {
                "question": words,
                "lang": "zh",
                "mode": PROVIDER if external else "local",
                "work": {"thread": previous["uid"]} if previous else {"scope": "global"},
            },
            previous,
        )

    submit("team", {"action": "ai", "active": True, "provider": PROVIDER})
    # There is no customer, shipment or financial record while either paid request runs.
    previous = None
    for text in ("你好", "我可以做什么？"):
        turn = question(text, previous, external=True)
        call = turn.get("model_call", {})
        if not (
            turn.get("mode") == PROVIDER
            and turn.get("answer")
            and turn.get("guidance", {}).get("options")
            and call.get("model") == MODEL
            and call.get("provider") == PROVIDER
            and call.get("status") == "returned"
            and call.get("scope") == "guidance"
        ):
            raise CheckFailed("未取得预期的模型对话及功能选项。")
        previous = turn["work"]
    buyer = submit("customers", {"name": "Fictional training shipper"}, create=True)
    for lane in (
        dict(mode="air", origin="CNPVG", destination="USLAX", equipment="LOOSE", weight="42"),
        dict(mode="ocean", origin="CNSHA", destination="NLRTM", equipment="20GP"),
    ):
        submit(
            "shipments",
            dict(customer=buyer["id"], quantity=1, direction="export", **lane),
            create=True,
        )
    volume = question("本月票量按运输方式", previous)
    filtered = question("只看空运出口", volume["work"])
    for turn, value in ((volume, "2"), (filtered, "1")):
        if (
            turn.get("mode") != "local"
            or "model_call" in turn
            or turn.get("proof", {}).get("report", {}).get("value") != value
        ):
            raise CheckFailed("虚构单票的本地查询未通过。")
    logs = Audit.objects.filter(workspace_id=workspace)
    completed = list(logs.filter(action="model_result").order_by("pk"))
    if (
        logs.filter(action="model_request").count() != 2
        or len(completed) != 2
        or any(
            row.changes.get("status") != "returned" or row.changes.get("served_model") != MODEL
            for row in completed
        )
    ):
        raise CheckFailed("调用记录不一致。")
    return dict(
        provider=PROVIDER,
        model=MODEL,
        verified_replies=2,
        synthetic_shipments=2,
        filtered_air_exports=1,
        observations=[
            dict(elapsed_ms=row.changes.get("elapsed_ms"), usage=row.changes.get("usage"))
            for row in completed
        ],
    )


def isolated():
    """Select a fresh memory-only database before importing the web application."""
    if os.environ.get("PORTFOLD_ENV") == "production" or os.environ.get("PORTFOLD_SANDBOX"):
        raise CheckFailed("请在开发用工作目录运行。")
    for key in tuple(os.environ):
        if key.startswith("PORTFOLD_"):
            del os.environ[key]
    os.environ.update(
        DJANGO_SETTINGS_MODULE="portfold.test_settings",
        PORTFOLD_ENV="local",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
        PORTFOLD_SECRET_KEY=secrets.token_urlsafe(64),
        PORTFOLD_HOSTS="testserver",
        PORTFOLD_AI_PROVIDER=PROVIDER,
        PORTFOLD_LOCAL_GLM="1",
        PORTFOLD_GLM_TRAINING_ONLY="1",
    )
    import django

    django.setup()
    from django.apps import apps
    from django.conf import settings
    from django.contrib.auth.models import User
    from django.core.management import call_command
    from django.db import connection
    from rest_framework.test import APIClient

    from ops.accounts import initialize
    from ops.foundation import providers
    from ops.models import Audit

    if (
        connection.vendor != "sqlite"
        or connection.settings_dict["NAME"] != ":memory:"
        or not settings.LOCAL_GLM
        or not settings.AI_TRAINING_ONLY
        or providers.model() != MODEL
    ):
        raise CheckFailed("无法确认隔离范围。")
    if not providers.configured():
        raise CheckFailed("本机尚未配置可读取的智谱标准测试密钥。未发起请求。")
    settings.MIGRATION_MODULES = {app.label: None for app in apps.get_app_configs()}
    call_command("migrate", run_syncdb=True, interactive=False, verbosity=0)
    operator = User.objects.create_user("synthetic-dispatcher")
    office = initialize("Fictional test office", operator, training=True)
    client = APIClient()
    client.force_login(operator)
    try:
        return exercise(client, office.pk)
    except CheckFailed as error:
        from ops.assistant import ProviderError

        events = Audit.objects.filter(action="model_result").order_by("-pk")
        last = events.first()
        reason = last and last.changes.get("failure")
        if reason:
            raise CheckFailed(str(ProviderError(reason).detail)) from None
        raise error
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="允许发送两次固定问题，可能产生费用")
    args = parser.parse_args()
    if not args.live:
        parser.error("须明确指定 --live 才会联系智谱标准服务。")
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    logging.disable(logging.CRITICAL)
    try:
        report = isolated()
    except CheckFailed as error:
        raise SystemExit(f"联调未通过。{error}") from None
    except Exception:
        raise SystemExit("联调异常终止。请检查本机运行环境。") from None
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    print("两次问答已由指定模型返回，虚构数据查询从两票筛至一票空运出口。")


if __name__ == "__main__":
    main()
