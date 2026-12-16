#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit GLM training check. Each mode has a fixed budget and an isolated dataset."""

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


def exercise(client, workspace, *, agenda=False, planning=False, enquiries=False, guidance=False):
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

    enabled = submit("team", {"action": "ai", "active": True, "provider": PROVIDER})
    if planning or enquiries or guidance:
        office = next(row for row in enabled["workspaces"] if row["id"] == workspace)
        if guidance:
            return check_guidance(workspace, submit, office["chat_scope"])
        if enquiries:
            return check_enquiries(workspace, submit, office["chat_scope"])
        return check_plan(workspace, submit, office["chat_scope"])
    if agenda:
        return check_agenda(workspace, submit, question)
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
    return dict(
        provider=PROVIDER,
        model=MODEL,
        verified_replies=2,
        synthetic_shipments=2,
        filtered_air_exports=1,
        observations=observations(workspace, 2),
    )


def check_guidance(workspace, submit, grant):
    """One fixed, content-free product question. No customer or historical prompt is attached."""
    from ops.models import Enquiry, Quote, Shipment
    from ops.semantics.rfq import MEANINGS, STEPS

    def empty():
        return not any(
            model.objects.filter(workspace_id=workspace).exists()
            for model in (Enquiry, Quote, Shipment)
        )

    if not empty():
        raise CheckFailed("需要没有询价、报价和单票的隔离机构。")
    turn = submit(
        "assist",
        dict(
            question="客户询价中“待询运价”，“待核对”是什么意思？",
            lang="zh",
            mode=PROVIDER,
            chat_scope=grant,
            work=dict(
                agent={"version": 1},
                scope="view",
                view=dict(kind="inbox", route="/rfqs"),
                fallback=False,
            ),
        ),
    )
    calls = turn.get("model_calls", [])
    agent = turn.get("agent", {})
    proof = turn.get("proof", {})
    terms = proof.get("definitions", [])
    if (
        turn.get("mode") != PROVIDER
        or turn.get("degraded")
        or len(calls) != 1
        or any(
            calls[0].get(k) != v
            for k, v in dict(
                status="returned",
                model=MODEL,
                provider=PROVIDER,
                scope="context",
                purpose="assistant_tools",
            ).items()
        )
        or agent.get("tool") != "explain_business"
        or [step["tool"] for step in agent.get("steps", [])] != ["explain_business"]
        or [term["key"] for term in terms] != ["rfq.source", "rfq.review"]
        or any(
            term.get("meaning") != MEANINGS[stage].split("|")[0]
            or term.get("step") != STEPS[stage].split("|")[0]
            or term.get("to") != "/rfqs?stage=" + stage
            for term, stage in zip(terms, ("source", "review"), strict=True)
        )
        or "rfq" in proof
        or "interaction" in turn
        or not empty()
    ):
        raise CheckFailed("未核实唯一的指定模型回执和两项业务说明。")
    return dict(
        provider=PROVIDER,
        model=MODEL,
        scenario="guidance-v1",
        mode=turn["mode"],
        proposed=agent.get("proposed", []),
        executed=agent["tool"],
        definitions=[term["key"] for term in terms],
        business_records=0,
        degraded=False,
        observations=observations(workspace, 1),
    )


def check_enquiries(workspace, submit, grant):
    """One external tool selection, one local follow-up. No uploads or commitments."""
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from ops.models import Quote, Shipment, Workspace
    from ops.rfq.models import RfqEvent, RfqFile

    zone = ZoneInfo(Workspace.objects.get(pk=workspace).time_zone)
    today = str(timezone.localdate(timezone=zone))
    paths = set()
    air_import = ""
    for lane in ("空运出口 PVG-FRA", "空运进口 FRA-PVG", "海运出口 CNSHA-NLRTM"):
        message = submit(
            "inbox",
            dict(subject="Fictional request " + lane, body="纸张样品，100 kg，需核对体积。"),
            create=True,
        )
        path = f"/rfqs/{message['id']}"
        if "进口" in lane:
            air_import = path
        paths.add(path)
    work = dict(agent={"version": 1}, scope="global", fallback=False)
    turn = submit(
        "assist",
        dict(
            question="今天收到的客户询价有哪些还没有人认领？",
            lang="zh",
            mode=PROVIDER,
            chat_scope=grant,
            work=work,
        ),
    )
    calls = turn.get("model_calls", [])
    if (
        turn.get("mode") != PROVIDER
        or turn.get("degraded")
        or turn.get("agent", {}).get("tool") != "get_enquiries"
        or len(calls) != 1
        or any(
            calls[0].get(k) != v
            for k, v in dict(
                status="returned", model=MODEL, provider=PROVIDER, scope="context"
            ).items()
        )
    ):
        raise CheckFailed("未取得指定模型选择询价查询的唯一回执。")
    filters = dict(from_on=today, through=today, scope="unowned")
    for index in range(2):
        if index:
            prior = turn["work"]
            turn = submit(
                "assist",
                dict(
                    question="只看空运进口",
                    lang="zh",
                    mode="local",
                    work=dict(agent={"version": 1}, thread=prior["uid"], carry=True),
                ),
                prior,
            )
            if turn.get("mode") != "local" or turn.get("model_calls") or turn.get("model_call"):
                raise CheckFailed("缩小询价范围未在本地完成。")
            filters.update(mode="air", direction="import")
            paths = {air_import}
        proof = turn.get("proof", {})
        report = proof.get("rfq", {})
        if (
            report.get("filters") != filters
            or report.get("total") != len(paths)
            or {r["to"] for r in proof.get("rows", [])} != paths
        ):
            raise CheckFailed("询价期间、认领范围或原始依据不一致。")
    if RfqFile.objects.filter(workspace_id=workspace, owner=None, version=1).count() != 3 or any(
        m.objects.filter(workspace_id=workspace).exists() for m in (RfqEvent, Quote, Shipment)
    ):
        raise CheckFailed("读取过程改变了虚构业务数据。")
    return dict(
        provider=PROVIDER,
        model=MODEL,
        verified_replies=1,
        tool="get_enquiries",
        office_day=today,
        synthetic_enquiries=3,
        unassigned=3,
        filtered_air_imports=1,
        unchanged=3,
        observations=observations(workspace, 1),
    )


def check_agenda(workspace, submit, question):
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from ops.models import Membership, Role

    owner = Membership.objects.select_related("workspace").get(
        workspace_id=workspace, role=Role.ADMIN
    )
    today = timezone.localdate(timezone=ZoneInfo(owner.workspace.time_zone))
    tasks = []
    for offset in (-1, 0, 1):
        task = submit(
            "tasks",
            dict(
                title=f"Fictional check {offset}",
                owner=owner.pk,
                due_on=str(today + timedelta(days=offset)),
            ),
            create=True,
        )
        tasks.append(task["number"])
    turn = question("今天有哪些任务需要我跟踪处理？", external=True)
    call = turn.get("model_call", {})
    if (
        turn.get("mode") != PROVIDER
        or call.get("status") != "returned"
        or call.get("scope") != "guidance"
        or call.get("model") != MODEL
        or call.get("provider") != PROVIDER
        or turn.get("degraded")
    ):
        raise CheckFailed("未取得有效的模型待办选择。")
    for window, expected in (("due", tasks[:2]), ("late", tasks[:1])):
        if window == "late":
            turn = question("只看已逾期的", turn["work"])
            if turn.get("mode") != "local" or "model_call" in turn:
                raise CheckFailed("逾期追问未在本地完成。")
        proof = turn.get("proof", {})
        facts = proof.get("agenda", {})
        if (
            facts.get("filters") != {"scope": "mine", "window": window}
            or facts.get("total") != len(expected)
            or facts.get("late") != 1
            or facts.get("today") != len(expected) - 1
            or [row["number"] for row in proof.get("rows", [])] != expected
        ):
            raise CheckFailed("待办范围或虚构任务不一致。")
    return dict(
        provider=PROVIDER,
        model=MODEL,
        verified_replies=1,
        synthetic_tasks=len(tasks),
        due=2,
        overdue=1,
        observations=observations(workspace, 1),
    )


def check_plan(workspace, submit, grant):
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from ops.models import Membership, Role, Task

    owner = Membership.objects.select_related("workspace").get(
        workspace_id=workspace, role=Role.ADMIN
    )
    today = timezone.localdate(timezone=ZoneInfo(owner.workspace.time_zone))
    until = today + timedelta(days=2)
    for offset in (-1, 0, 1, 2, 3):
        submit(
            "tasks",
            dict(
                title=f"Synthetic check {offset}",
                owner=owner.pk,
                due_on=str(today + timedelta(days=offset)),
            ),
            create=True,
        )
    expected = {"scope": "mine", "from_on": str(today), "through": str(until)}
    previous = None
    for index, question in enumerate(
        (
            "未来三天我有哪些事情需要处理？帮我安排一下优先级。",
            "如果我周" + "一二三四五六日"[until.weekday()] + "请假呢？",
        )
    ):
        work = dict(
            agent={"version": 1, "share_counts": bool(index)}, scope="global", fallback=False
        )
        if previous:
            work["thread"] = previous["uid"]
        turn = submit(
            "assist",
            dict(question=question, lang="zh", mode=PROVIDER, chat_scope=grant, work=work),
            previous,
        )
        proof = turn.get("proof", {})
        plan = proof.get("schedule", {})
        summary = proof.get("agenda", {})
        calls = turn.get("model_calls", [])
        if (
            turn.get("mode") != PROVIDER
            or turn.get("degraded")
            or turn.get("agent", {}).get("tool") != "get_my_tasks"
            or summary.get("filters") != expected
            or summary.get("total") != 3
            or summary.get("date") != str(today)
            or plan.get("affected") != index
            or plan.get("away") != (str(until) if index else "")
            or plan.get("advice", {}).get("origin") != ("model" if index else "local")
            or [c.get("scope") for c in calls]
            != (["context_counts", "plan_counts"] if index else ["context"])
            or any(
                c.get("status") != "returned"
                or c.get("model") != MODEL
                or c.get("provider") != PROVIDER
                for c in calls
            )
        ):
            raise CheckFailed("工作计划、日期、休假影响或模型调用范围无法核实。")
        previous = turn["work"]
    if (
        Task.objects.filter(
            workspace_id=workspace, owner=owner, completed_at=None, version=1
        ).count()
        != 5
    ):
        raise CheckFailed("虚构任务发生了意外变更。")
    return dict(
        provider=PROVIDER,
        model=MODEL,
        verified_replies=2,
        office_day=str(today),
        planned=3,
        assumed_away=str(until),
        affected=1,
        unchanged=5,
        observations=observations(workspace, 3),
    )


def observations(workspace, expected):
    from ops.models import Audit

    logs = Audit.objects.filter(workspace_id=workspace)
    completed = list(logs.filter(action="model_result").order_by("pk"))
    if (
        logs.filter(action="model_request").count() != expected
        or len(completed) != expected
        or any(
            row.changes.get("status") != "returned" or row.changes.get("served_model") != MODEL
            for row in completed
        )
    ):
        raise CheckFailed("调用记录不一致。")
    return [
        dict(elapsed_ms=row.changes.get("elapsed_ms"), usage=row.changes.get("usage"))
        for row in completed
    ]


def isolated(*, agenda=False, planning=False, enquiries=False, guidance=False):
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
        return exercise(
            client,
            office.pk,
            agenda=agenda,
            planning=planning,
            enquiries=enquiries,
            guidance=guidance,
        )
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
    parser.add_argument(
        "--live", action="store_true", help="允许实调，默认发送两句固定问候，可能产生费用"
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--agenda", action="store_true", help="只实调一次个人待办问题，逾期追问在本地完成"
    )
    modes.add_argument(
        "--planning", action="store_true", help="虚构计划、请假假设和匿名计数建议，至多三次请求"
    )
    modes.add_argument(
        "--enquiries", action="store_true", help="只实调一次询价工具选择，再在本地追问空运进口"
    )
    modes.add_argument(
        "--guidance",
        action="store_true",
        help="只实调一次固定的询价阶段解释问题，临时培训机构无业务数据",
    )
    args = parser.parse_args()
    if not args.live:
        parser.error("须明确指定 --live 才会联系智谱标准服务。")
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    logging.disable(logging.CRITICAL)
    try:
        report = isolated(
            agenda=args.agenda,
            planning=args.planning,
            enquiries=args.enquiries,
            guidance=args.guidance,
        )
    except CheckFailed as error:
        raise SystemExit(f"联调未通过。{error}") from None
    except Exception:
        raise SystemExit("联调异常终止。请检查本机运行环境。") from None
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    if args.guidance:
        print(
            "指定模型已返回，系统核对了两个询价阶段的定义、下一步和入口。未读取询价清单或办理业务。"
        )
    elif args.enquiries:
        print("指定模型选择了询价查询。在本地从三份虚构询价筛至一份空运进口，未认领、报价或转单。")
    elif args.planning:
        print("已核对未来三天计划、请假假设和三次模型回执，五项虚构任务均未更改。")
    elif args.agenda:
        print("指定模型选择了个人待办查询。本机核对三项虚构任务，今天需跟进两项，其中一项已逾期。")
    else:
        print("两次问答已由指定模型返回，虚构数据查询从两票筛至一票空运出口。")


if __name__ == "__main__":
    main()
