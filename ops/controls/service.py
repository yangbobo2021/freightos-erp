# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Re-evaluate material freight facts and list editions at the point of action."""

from datetime import timedelta

import rapidfuzz
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..hubs.models import Passage
from ..models import Stage
from ..movement import Mode
from ..records import ensure_open
from . import sources
from .models import PotentialMatch, Screening, ScreeningList, TradeControl

ACTIVE = ("draft", "submitted", "verified", "blocked", "recheck")
GATES = (Stage.LOADED, Stage.DEPARTED, Stage.CLEARED, Stage.RELEASED, Stage.DELIVERED)
ROLES = {
    "account": "客户|Customer",
    "shipper": "发货人|Shipper",
    "consignee": "收货人|Consignee",
    "carrier": "承运人|Carrier",
    "vessel": "运输工具|Conveyance",
    "agent": "代理|Agent",
    "owner": "受益所有人|Beneficial owner",
    "bank": "银行|Bank",
    "notify": "通知人|Notify party",
    "recipient": "交付对象|Recipient",
    "seller": "卖方|Seller",
    "buyer": "买方|Buyer",
    "other": "其他|Other",
}
EXTRA = {k: v for k, v in ROLES.items() if k not in ("account", "shipper", "consignee")}
METHOD = f"PF-name-1 · RapidFuzz {rapidfuzz.__version__}"
HIT_CAP = 250


def editions(ws, codes):
    if not codes:
        return []
    items = list(
        ScreeningList.objects.filter(
            workspace=ws,
            code__in=codes,
            state="active",
            review_by__gte=timezone.localdate(),
            as_of__lte=timezone.localdate(),
        ).order_by("code")
    )
    ensure({x.code for x in items} == set(codes), "所需名单未启用或已超过复核日期，请联系关务。")
    return items


def scope(job, *, proposed_cargo=None):
    q = TradeControl.objects.filter(workspace_id=job.workspace_id, state="active")
    for k, v in (
        ("origin", job.origin[:2]),
        ("destination", job.destination[:2]),
        ("mode", job.mode),
        ("direction", job.direction),
    ):
        q = q.filter(Q(**{k: ""}) | Q(**{k: v}))
    rules = list(q.order_by("code"))
    if not rules:
        return [], []
    cargo = (
        list(job.cargo_lines.filter(void_reason="").order_by("pk"))
        if proposed_cargo is None
        else proposed_cargo
    )
    cats = {job.category, *[c.category for c in cargo]}
    result = []
    for r in rules:
        if r.category and r.category not in cats:
            continue
        if r.hs:
            codes = [
                x.hs_code.replace(".", "").replace("-", "")
                for x in cargo
                if not r.category or r.category == x.category
            ]
            ensure(
                codes and all(x.isascii() and x.isdigit() and len(x) >= len(r.hs) for x in codes),
                "适用核查条件需要逐项商品编码，请补齐归类资料。",
            )
            if not any(c.startswith(r.hs) for c in codes):
                continue
        result.append(r)
    return result, cargo


def parties(job, extra):
    participants = []

    def add(kind, name, address=""):
        if name:
            participants.append({"role": kind, "name": name, "address": address})

    add("account", job.customer.name, job.customer.address)
    add("shipper", job.shipper)
    add("consignee", job.consignee)
    if job.consol_id:
        add("carrier", job.consol.carrier)
        add("vessel", job.consol.vessel)
    for leg in job.legs.filter(void_reason="").order_by("sequence"):
        add("carrier", leg.carrier)
    for p in (
        Passage.objects.filter(plan__shipment=job)
        .exclude(state="void")
        .select_related("run__start__agent", "run__end__agent")
        .order_by("id")
    ):
        for item in (p.run.start.agent, p.run.end.agent):
            add("agent", item.name, item.address)
    for h in job.airhouses.exclude(file__state="cancelled").select_related("file").order_by("pk"):
        add("agent", h.file.origin_agent)
        add("agent", h.file.destination_agent)
    for row in extra:
        add(row["role"], row["name"], row["address"])
    unique = {}
    for p in participants:
        unique[p["role"], p["name"], p["address"]] = p
    return list(unique.values())


def credential_check(job, c, today):
    ensure(
        job.mode == Mode.AIR
        and c.state == "verified"
        and c.valid_from <= today <= c.valid_until
        and c.customer_id == job.customer_id
        and (not c.origin or c.origin == job.origin)
        and c.shipper.casefold() == job.shipper.casefold(),
        "资质与当前客户、发货人、机场或有效期不符。",
    )
    for h in job.airhouses.exclude(file__state="cancelled"):
        ensure(h.credential_id == c.pk, "请先在航空档案引用同一托运人资质。")


def facts(job, extra, credential, selected=None):
    rules, cargo = selected if selected is not None else scope(job)
    ensure(rules, "该单票没有适用的启用条件。请先核对关务配置。")
    today = timezone.localdate()
    if any(r.require_parties for r in rules):
        ensure(job.shipper and job.consignee, "贸易核验需要完整的发货人及收货人。")
    ensure(all(r.through >= today for r in rules), "适用条件已过复核截止日。")
    ensure(credential or not any(r.air_proof for r in rules), "需要经复核的空运托运人资质。")
    if credential:
        credential_check(job, credential, today)
    thresholds = {}
    for r in rules:
        for code in r.sources:
            thresholds[code] = min(r.threshold, thresholds.get(code, 100))
    files = editions(job.workspace, thresholds)
    expiry = min(
        [
            today + timedelta(days=min(r.days for r in rules) - 1),
            *[r.through for r in rules],
            *[x.review_by for x in files],
            *([credential.valid_until] if credential else []),
        ]
    )
    f = {
        "rules": [
            {
                "id": r.pk,
                "number": r.number,
                "version": r.version,
                "name": r.name,
                "jurisdiction": r.jurisdiction,
                "measure": r.measure,
            }
            for r in rules
        ],
        "files": [
            {
                "id": x.pk,
                "number": x.number,
                "code": x.code,
                "edition": x.edition,
                "hash": x.checksum,
                "threshold": thresholds[x.code],
            }
            for x in files
        ],
        "credential": [credential.pk, credential.version, credential.reference]
        if credential
        else [],
        "parties": parties(job, extra),
        "extra": extra,
        "movement": [
            job.pk,
            job.customer_id,
            job.goods,
            job.category,
            job.origin,
            job.destination,
            job.direction,
            job.mode,
            job.consol_id,
        ],
        "cargo": [[c.pk, c.version, c.category, c.hs_code, c.country, c.goods] for c in cargo],
        "method": METHOD,
    }
    return f, expiry, files


def find(job, extra, credential):
    ensure_open(job)
    f, expiry, files = facts(job, extra, credential)
    rows = []
    for release, info in zip(files, f["files"], strict=True):
        for p in f["parties"]:
            for row in sources.lookup(release, p["name"], info["threshold"]):
                rows.append(dict(release_id=release.pk, party=p, **row))
                ensure(
                    len(rows) <= HIT_CAP,
                    "候选超过 250 项，不能截断复核。请核实完整名称及授权数据并联系主管。",
                )
    return f, expiry, rows, canonical_digest(f, expiry, rows)


def current(job):
    return job.screenings.filter(state__in=ACTIVE).select_related("credential").first()


def check_fresh(screening, selected=None):
    ensure(screening.expiry >= timezone.localdate(), "核验记录已到期，请重新核查。")
    latest, _, _ = facts(
        screening.shipment, screening.facts["extra"], screening.credential, selected
    )
    ensure(
        canonical_digest(latest) == screening.fingerprint,
        "名单、核查范围或业务资料有变更，请重新核查。",
    )


def guard(job, recipient=None, day=None):
    existing = current(job)
    if existing and existing.state == "blocked":
        raise ValidationError("关务已暂停该业务，请联系主管。")
    selected = scope(job)
    if not selected[0]:
        # A previously open review cannot silently clear itself on a route edit.
        ensure(not existing, "请先由关务确认是否解除此前的核查。")
        return
    ensure(existing and existing.state == "verified", "该单票需要关务完成贸易核验。")
    check_fresh(existing, selected)
    ensure(not any(r.measure == "stop" for r in selected[0]), "当前核查条件暂停办理。")
    if recipient:
        ensure(
            any(
                p["name"].strip().casefold() == recipient.strip().casefold()
                for p in existing.facts["parties"]
            ),
            "交付对象未纳入复核，请重新核查。",
        )
    if day and existing.credential_id:
        ensure(
            existing.credential.valid_from <= day <= existing.credential.valid_until,
            "交接日超出资质有效期。",
        )


def guard_step(job, target, day=None):
    if target in GATES:
        guard(job, day=day)


def path(r):
    return route("screenings", r.pk)


def refresh_task(req, r, complete=False):
    resolve_action(req, path(r), "screen", r.state)
    if not complete:
        request_action(
            req,
            path(r),
            "screen",
            r.shipment.number + " · 贸易核验待处理",
            "请由有权人员核对筛查范围及处理意见。",
            shipment=r.shipment,
            due=r.expiry,
        )


def create(board, d):
    job = d["shipment"]
    prior = current(job)
    if prior:
        ensure(
            prior.state not in ("blocked", "submitted"), "此核查正在审批或被暂停，须先处理原单。"
        )
        ensure(d.get("previous") == prior.pk, "原核验记录已发生变化，请重新核查。")
    f, expiry, rows, token = find(job, d["extra"], d["credential"])
    if d["snapshot"] != token:
        raise Conflict("核验资料已更新，请重新查找。")
    if prior:
        revise(prior, state="superseded", reason=d["evidence"])
        refresh_task(board.req, prior, True)
        record_event(board.req, prior, "superseded", job.number)
    r = board.add(
        Screening,
        "SC",
        shipment=job,
        author=board.req.member,
        evidence=d["evidence"],
        credential=d["credential"],
        expiry=expiry,
        facts=f,
        fingerprint=canonical_digest(f),
        count=len(rows),
        prior=prior,
    )
    r.controls.set([item["id"] for item in f["rules"]])
    r.editions.set([item["id"] for item in f["files"]])
    PotentialMatch.objects.bulk_create(
        [
            PotentialMatch(workspace=board.ws, screening=r, position=i, **x)
            for i, x in enumerate(rows, 1)
        ]
    )
    refresh_task(board.req, r)
    record_event(board.req, job, "screening", job.number, screening=r.number)
    return r


def reopen_affected(req, source):
    q = source.screenings.filter(
        workspace=req.workspace, state__in=("draft", "submitted", "verified")
    ).exclude(shipment__stage__in=(Stage.CLOSED, Stage.CANCELLED))
    for r in q.select_related("shipment").order_by("pk").iterator(chunk_size=200):
        prior = r.state
        revise(r, state="recheck")
        record_event(req, r, "recheck", r.number, source=source.number, prior=prior)
        refresh_task(req, r)
