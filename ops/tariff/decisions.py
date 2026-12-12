# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned classification judgments and their per-lane applications."""

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..freight import editable
from ..models import Stage
from ..movement import REVIEWED, Category
from ..records import ensure_open
from .books import check_code
from .models import Classification, CodeBinding
from .recommend import current, recommend, verify_profile

STATES = {
    "draft": "待核定|Pending",
    "active": "已核定|Approved",
    "rejected": "已退回|Rejected",
    "expired": "来源停用|Inactive source",
    "superseded": "已替换|Replaced",
    "withdrawn": "已撤销|Withdrawn",
}
KINDS = {
    "internal": "企业归类|Company review",
    "ruling": "正式裁定|Official ruling",
    "agent": "代理意见|Broker advice",
}
STATUS_SOURCE = "customs-code"


def path(c):
    return route("classifications", c.pk)


def ticket(x):
    return STATUS_SOURCE + "-" + str(x.pk)


def conditions(d):
    verify_profile(d)
    check_code(d["item"], d["jurisdiction"], d["flow"], d["valid_from"], d["valid_until"])
    ensure(d["valid_until"] >= timezone.localdate(), "新核定已失效。")
    if d["kind"] != "internal":
        ensure(d["reference"], "请核对裁定或代理意见的引用文号。")
    if d["category"] in REVIEWED or d["category"] == Category.BONDED:
        ensure(d["permits"], "请补充专项证照或主管部门复核依据。")


def open_decision(board, d):
    conditions(d)
    prior = current(d)
    token = d.pop("snapshot")
    if token:
        proposal, _, check = recommend(d)
        if check != token:
            raise Conflict("适用税则、商品或历史结论已变化，请重新评估。")
        top = proposal["ranking"][0]["id"] if proposal["ranking"] else None
        ensure(
            top is None or top == d["item"].pk or d["correction"], "请说明未采用首选税号的原因。"
        )
    else:
        proposal = {}
    if prior and prior.item.code != d["item"].code:
        ensure(d["correction"], "请说明替换原归类结果的依据。")
    return board.add(
        Classification, "CL", author=board.req.member, prior=prior, suggestion=proposal, **d
    )


def approve(board, c, d):
    ensure(c.author_id != board.req.member.pk, "请安排另一位人员复核。")
    if d["decision"] == "accept":
        attrs = {
            k: getattr(c, k)
            for k in (
                "owner",
                "product",
                "sku",
                "category",
                "origin",
                "item",
                "valid_from",
                "valid_until",
                "jurisdiction",
                "flow",
                "kind",
                "reference",
                "permits",
            )
        }
        conditions(attrs)
        prior = current(attrs)
        ensure(prior == c.prior, "在用归类已变动，请退回后重新核对。")
        ensure(c.valid_from <= timezone.localdate(), "请在生效日起核定。")
        if prior:
            withdraw(board.req, prior, "superseded", c.number)
    accepted = d["decision"] == "accept"
    revise(
        c,
        state="active" if accepted else "rejected",
        decision=d["evidence"],
        reviewer=board.req.member,
        approved_at=timezone.now() if accepted else None,
    )


def withdraw(req, c, status, reason):
    from ..entries.impact import on_binding

    revise(c, state=status, reason=reason)
    record_event(req, c, "retire", reason=reason, status=status)
    for x in (
        c.bindings.filter(superseded="")
        .exclude(cargo__shipment__stage__in=(Stage.CLOSED, Stage.CANCELLED))
        .select_related("cargo__shipment")
    ):
        on_binding(req, x)
        j = x.cargo.shipment
        request_action(
            req,
            path(c),
            ticket(x),
            j.number + " · 货项归类须重核",
            "请核实当前生效的归类，再更新货项关联。",
            shipment=j,
        )


def validate(c, owner, jurisdiction, flow, at, cargo=None):
    ensure(c.owner_id == owner.pk and c.owner.active, "归类与货主不符或客户已停用。")
    ensure(
        c.state == "active" and c.valid_from <= at <= c.valid_until, "归类未核定或不在核定有效期。"
    )
    ensure(not c.product_id or c.product.state == "active", "对应商品已停用。")
    check_code(c.item, jurisdiction, flow, at)
    if cargo:
        ensure(
            not cargo.void_reason and cargo.country == c.origin and cargo.category == c.category,
            "请核对货项、原产地与货类。",
        )
        ensure(not cargo.sku or c.sku == cargo.sku.upper(), "货项 SKU 与核定商品不一致。")


def pair_key(cargo, c):
    return CodeBinding.objects.filter(
        cargo=cargo,
        superseded="",
        classification__jurisdiction=c.jurisdiction,
        classification__flow=c.flow,
    )


def detach(req, x, reason):
    ensure_open(x.cargo.shipment)
    ensure(not x.superseded, "此关联已终止。")
    from ..entries.impact import on_binding

    revise(x, superseded=reason)
    on_binding(req, x)
    resolve_action(req, path(x.classification), ticket(x), reason)
    record_event(req, x, "end_binding", x.classification.number, reason=reason)


def bind(board, c, d):
    x = d["cargo"]
    job = x.shipment
    ensure_open(job)
    validate(c, job.customer, c.jurisdiction, c.flow, timezone.localdate(), x)
    prior = x.hs_code
    actual = job.destination[:2] if c.flow == "import" else job.origin[:2]
    if actual != c.jurisdiction:
        ensure(
            job.direction in ("transit", "cross_trade") and not d["copy"],
            "仅在过境或第三国业务中补充其他辖区绑定，且须保留原货项。",
        )
    for link in pair_key(x, c).select_related("cargo__shipment", "classification"):
        ensure(
            link.classification_id != c.pk or link.cargo_version != x.version, "已关联同版归类。"
        )
        detach(board.req, link, d["evidence"])
    if d["copy"] and prior != c.item.code:
        editable(job, True)
        revise(x, hs_code=c.item.code)
        record_event(board.req, x, "record_hs", job.number, previous=prior, classification=c.number)
    item = board.add(
        CodeBinding,
        classification=c,
        cargo=x,
        previous=prior,
        cargo_version=x.version,
        copied=d["copy"],
        actor=board.req.member,
        evidence=d["evidence"],
    )
    revise(job)
    record_event(board.req, job, "tariff", job.number, classification=c.number, binding=item.pk)
