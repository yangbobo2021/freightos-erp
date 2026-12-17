# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Retrieve application-authorized CDS notices for one exact conversation."""

import re

import httpx
from django.db import transaction
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..facts.capture import host_write
from . import inbound, schemas, staging, transport


def read(client, path):
    try:
        response = client.get(path)
        ensure(
            response.status_code == 200, f"通知接口返回 HTTP {response.status_code}，请先核对渠道。"
        )
        return response.content
    except httpx.HTTPError as exc:
        raise ValidationError("通知获取中断。已登记的编号会保留，重试将按会话核对。") from exc


def references(xml, conversation):
    root = schemas.parse(xml)
    expected = "/notifications/conversationId/" + conversation
    ensure(
        root.tag == "resource" and root.get("href", "").rstrip("/") == expected,
        "通知清单的会话不符。",
    )
    found = {}
    for link in root.findall("link"):
        if link.get("rel") != "notification":
            continue
        match = re.fullmatch(
            r"/notifications/(pulled|unpulled)/([0-9A-Fa-f-]{36})", link.get("href", "")
        )
        ensure(match, "通知链接格式异常。")
        ident = transport.conversation_id(match[2])
        ensure(ident and ident not in found, "通知编号缺失或重复。")
        found[ident] = match[1]
    return found


@transaction.atomic
def identify(target, environment):
    board, m = transport.locked(*target)
    ensure(
        m.state == "sent"
        and transport.conversation_id(m.conversation)
        and environment == m.environment == staging.environment(board.ws),
        "请核实会话和环境。",
    )
    token = transport.authorization(m, pull=True)
    return m.conversation, token


@transaction.atomic
def reserve(target, conversation, queue, limit):
    board, m = transport.locked(*target)
    ensure(m.state == "sent" and conversation == m.conversation, "传输会话已变化。")
    with host_write(board.req, "pull_cds/reserve"):
        existing = dict(m.notices.filter(source="pull").values_list("reference", "state"))
        pending = []
        for identifier, stage in queue.items():
            if identifier not in existing:
                inbound.begin(board, m, identifier, "pull")
            elif existing[identifier] != "fetching":
                continue
            if len(pending) < limit:
                pending.append((identifier, stage))
    return pending


@transaction.atomic
def save(target, conversation, identifier, data):
    board, m = transport.locked(*target)
    ensure(m.state == "sent" and conversation == m.conversation, "传输会话已变化。")
    n = m.notices.get(reference=identifier, source="pull")
    if n.state == "fetching":
        with host_write(board.req, "pull_cds/receive"):
            inbound.store(board, n, data)
        return n.state
    return "existing"


def fetch(target, environment, limit):
    ensure(1 <= limit <= 200, "每轮拉取 1 到 200 份原文。")
    conversation, token = identify(target, environment)
    stored = errors = 0
    with httpx.Client(
        timeout=30,
        trust_env=False,
        follow_redirects=False,
        base_url=transport.ENDPOINTS[environment],
        headers={"Accept": "application/vnd.hmrc.1.0+xml", "Authorization": "Bearer " + token},
    ) as client:
        listing = read(client, "/notifications/conversationId/" + conversation)
        rows = reserve(target, conversation, references(listing, conversation), limit)
        for identifier, stage in rows:
            raw = read(client, "/notifications/" + stage + "/" + identifier)
            result = save(target, conversation, identifier, raw)
            stored += result != "existing"
            errors += result == "exception"
    return stored, errors
