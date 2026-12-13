# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A broker case adds a documentary condition to an existing transport milestone."""

from datetime import datetime

from django.utils import timezone

from ..boards.freight import canonical_digest, ensure
from ..dossiers import service as papers
from ..dossiers.common import cargo, shipment_facts, source
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Stage
from ..movement import Direction, reached
from .models import BrokerCase

SLUG = "broker-cases"
SIDE = {"export": "起运地出口|Origin export", "import": "目的地进口|Destination import"}
STATES = {
    "collect": "待交单|Collecting",
    "lodged": "已受理|Accepted for processing",
    "change": "待补正|Correction required",
    "hold": "暂停|On hold",
    "review": "放行待复核|Release pending review",
    "released": "已核实放行|Release verified",
    "void": "已撤销|Withdrawn",
}
RELEASES = {
    "review": STATES["review"],
    "released": STATES["released"],
    "rejected": "退回|Returned",
    "invalid": "已失效|No longer current",
}
ACTIONS = {
    "appoint": "委托|Appointed",
    "lodge": "受理回执|Filing receipt",
    "ask": "补件要求|More documents",
    "hold": "暂停|Hold",
    "resume": "恢复办理|Resumed",
    "release": "放行通知|Release notice",
    "approve": "放行复核|Release review",
    "reject": "退回放行资料|Returned for review",
    "invalidate": "资料变化|Evidence changed",
    "void": "委托撤销|Withdrawn",
    "post": "登记节点|Recorded milestone",
}


def target(j, side):
    if side == "export":
        return (
            Stage.DEPARTED
            if j.direction in (Direction.IMPORT, Direction.DOMESTIC)
            else Stage.CLEARED
        )
    if j.direction == Direction.IMPORT:
        return Stage.CLEARED
    return (
        Stage.RELEASED if j.direction in (Direction.CROSS, Direction.TRANSIT) else Stage.DELIVERED
    )


def gate(j, side):
    first = target(j, side)
    limit = Stage.DEPARTED if side == "export" else Stage.DELIVERED
    if not reached(j, first):
        return first
    if not reached(j, limit):
        return limit
    return Stage.CLOSED


def active(j):
    return BrokerCase.objects.filter(shipment=j).exclude(state="void")


def protect(j, attrs):
    keys = (
        "customer",
        "direction",
        "mode",
        "origin",
        "destination",
        "equipment",
        "quantity",
        "category",
    )
    if any(k in attrs and attrs[k] != getattr(j, k) for k in keys):
        ensure(not active(j).exists(), "报关委托已关联客户、货类和路线，变更前请处理原委托。")


def proof(doc, j):
    if not doc:
        return None
    ensure(
        doc.shipment_id == j.pk and doc.reviewed_by_id and not doc.archived_reason,
        "请核对本票有效的放行原件。",
    )
    return dict(id=doc.pk, version=doc.version, number=doc.number, checksum=doc.checksum)


def transport(j):
    return dict(
        house=j.hbl, master=j.consol.mbl if j.consol_id else "", direct=j.direct, booking=j.booking
    )


def description(j):
    return dict(
        shipment=shipment_facts(j),
        transport=transport(j),
        cargo=[dict(cargo(x), version=x.version) for x in source(j).values()],
    )


def documents(c, at):
    j = c.shipment
    ensure(j.packages and j.weight and j.goods, "请在单票中补齐品名和件重。")
    verify_cargo(j)
    bundles = []
    for b in c.bundles.select_related("dossier__shipment"):
        p = b.dossier
        ensure(
            p.state == "complete"
            and p.shipment_id == j.pk
            and p.recipient == c.identity["name"]
            and p.direction == "out"
            and p.purpose == "customs",
            localized("{0} · 报关行尚未收妥本票交单。", p.number),
        )
        h = papers.check(p, timezone.localdate(at))
        ensure(
            h and h.state == "complete" and h.reviewer_id and h.at and b.requested <= h.at <= at,
            "请核对委托及文件交接时刻。",
        )
        ensure(
            not p.items.exclude(state="void")
            .exclude(state="accepted", received_at__lte=at)
            .exists(),
            localized("{0} · 受理时间早于文件收妥回执。", p.number),
        )
        bundles.append(
            dict(
                id=p.pk,
                number=p.number,
                revision=p.revision,
                digest=canonical_digest(h.snapshot["contents"]),
                batch=h.pk,
            )
        )
    ensure(bundles, "缺少已收妥交单。")
    return dict(
        packets=bundles,
        **description(j),
        party=c.broker_id,
        side=c.side,
        country=c.country,
        office=c.office,
    )


def basis(c, at, doc):
    payload = documents(c, at)
    ensure(
        c.receipt and c.receipt.get("documents") == payload,
        "报关资料已发生变化，请重新核对受理回执。",
    )
    return dict(receipt=c.receipt, original=proof(doc, c.shipment))


def approved(c, at=None):
    prefix = c.number + " · "
    ensure(c.state == "released", localized("{0}尚未核实报关行放行依据。", prefix))
    r = c.releases.select_related("original").filter(revision=c.revision).first()
    ensure(
        r and r.state == "released" and r.reviewer_id and r.author_id != r.reviewer_id,
        localized("{0}请核实放行版本和复核人。", prefix),
    )
    if at:
        limit = r.at if isinstance(at, datetime) else timezone.localdate(r.at)
        ensure(limit <= at, localized("{0}本次操作早于实际放行。", prefix))
    ensure(
        r.basis == basis(c, r.at, r.original), localized("{0}放行依据已变化，应重新核实。", prefix)
    )
    return r


def check_movement(j, side=None, at=None):
    rows = active(j)
    if side:
        rows = rows.filter(side=side)
    for c in rows:
        c.shipment = j
        approved(c, at)


def guard_step(j, stage, day):
    if stage == Stage.CANCELLED:
        ensure(not active(j).exists(), "请先核实本票报关委托撤销依据。")
        return
    if stage not in (Stage.CLEARED, Stage.DEPARTED, Stage.DELIVERED, Stage.RELEASED, Stage.CLOSED):
        return
    for c in active(j):
        c.shipment = j
        if (
            c.gate == stage
            or reached(j, c.gate)
            or stage in (Stage.DELIVERED, Stage.CLOSED)
            or (c.side == "export" and stage == Stage.DEPARTED)
        ):
            approved(c, day)


def change_locked(c):
    return reached(c.shipment, Stage.DELIVERED if c.side == "import" else Stage.DEPARTED)
