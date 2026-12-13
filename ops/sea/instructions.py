# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Collect master and house evidence. The signed originals remain with their issuers."""

import json
from hashlib import sha256

from django.utils import timezone

from ..access import OPERATIONS, Conflict, record_event, revise
from ..boards.base import Board, command, label, link, stamp, state, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import area, choice, count, proof, text
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure
from ..localization import message as localized
from ..models import Role, Stage
from .loads import validate_total
from .models import BillEntry, Instructions, OceanBill, Stuffing
from .planning import current, total
from .service import changed

MODES = {
    "waybill": "海运单|Sea waybill",
    "paper": "纸质提单|Paper B/L",
    "electronic": "电子提单|eBL",
}
PAYMENT = {"prepaid": "预付|Prepaid", "collect": "到付|Collect", "split": "分段|Split"}
BILLS = {
    "void": "已撤回|Withdrawn",
    "draft": "待确认资料|Draft",
    "sent": "待核稿|Review",
    "change": "待补正|Correction",
    "approved": "待签发凭据|Awaiting issue",
    "issued": "已登记签发|Issued",
    "surrendered": "已交回|Surrendered",
    "released": "已登记放货|Released",
}
ACTIONS = {
    "void": "撤回底稿|Withdrawn",
    "extend": "延长放货期限|Extension",
    "send": "报送补料|Sent",
    "receive": "进口预报|Received",
    "approve": "核稿确认|Approved",
    "return": "退回补正|Correction",
    "issue": "登记签发|Issue",
    "transfer": "权利交接|Transfer",
    "surrender": "交回|Surrender",
    "amend": "收回与改单|Voided for amendment",
    "release": "放货指令|Delivery order",
    "recall": "撤回放货|Release withdrawn",
}
AUTHORS = (*OPERATIONS, Role.SERVICE)
BILL_PATH = "ocean-bills"
PROTECTED = ("approved", "issued", "surrendered", "released")
CONTROLLED = ("issued", "surrendered", "released")


def title(b):
    return ("分单 " if b.part_id else "主单 ") + b.reference


def scope(b):
    return b.booking.parts.filter(active=True, **({"id": b.part_id} if b.part_id else {}))


def basis(r, p):
    c = r.consol
    rows = [p] if p else current(r)
    jobs = [i.shipment for i in rows]
    who = jobs[0] if p else r
    ref = who.hbl if p else c.mbl
    loads = (
        Stuffing.objects.filter(part__in=rows, voided="")
        .select_related("line", "unit", "part__shipment")
        .order_by("unit__code", "pk")
    )
    return {
        "reference": ref,
        "shipper": who.shipper,
        "consignee": who.consignee,
        "origin": c.origin,
        "destination": c.destination,
        "carrier": c.carrier,
        "vessel": c.vessel,
        "voyage": c.voyage,
        "booking": r.carrier_ref,
        "equipment": r.equipment,
        **(
            {"unit_types": {x.unit.code: x.unit.equipment for x in loads}}
            if r.partner_space
            else {}
        ),
        "total": total(jobs).payload(),
        "jobs": [
            dict(
                number=j.number,
                hbl=j.hbl if p else "",
                goods=j.goods,
                packages=j.packages,
                weight=fmt(j.weight),
                volume=fmt(j.volume),
            )
            for j in jobs
        ],
        "contents": [
            dict(
                key=x.pk,
                code=x.unit.code,
                seal=x.unit.seal,
                job=x.part.shipment.number,
                marks=x.marks,
                packages=x.packages,
                product=x.line.sku if x.line else "",
                goods=x.line.goods if x.line else x.part.shipment.goods,
                package_type=x.line.package_type if x.line else "",
                weight=fmt(x.weight),
                volume=fmt(x.volume),
            )
            for x in loads
        ],
    }


def validate_facts(r, p, facts):
    ensure(r.state in ("confirmed", "moving", "received"), "请先取得舱位确认并核对订舱状态。")
    ensure(not p or (p.active and not p.shipment.direct), "直单或已解除关联的单票不制分单。")
    ensure(
        facts["reference"] and facts["shipper"] and facts["consignee"],
        "请先补齐对应的提单号、发货人及收货人。",
    )
    ensure(r.state != "confirmed" or not changed(r), "请先核对变更后的订舱资料。")
    for i in [p] if p else current(r):
        j = i.shipment
        ensure(j.stage != Stage.CANCELLED, "单票已结束。")
        ensure(
            not validate_total(j).filter(state__in=["void", "open"]).exists(),
            "待装货物不能提交最终补料。",
        )


def checksum(basis, terms):
    return sha256(
        json.dumps(
            [basis, terms], sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def path(b):
    return f"/work/{BILL_PATH}/{b.pk}"


def follow(req, b, next_state, evidence, **attrs):
    revise(b, state=next_state, **attrs)
    resolve_action(req, path(b), "bl-follow", evidence)
    if next_state not in ("released", "void"):
        request_action(
            req,
            path(b),
            "bl-follow",
            {
                "draft": "复核补料或预报",
                "sent": "独立复核提单资料",
                "change": "修订提单资料",
                "approved": "核验签发回执",
                "issued": "复核收货人或交单手续",
                "surrendered": "核对放货或改单依据",
            }[next_state]
            + " · "
            + title(b),
            f"{b.booking.number} · R{b.revision}",
            shipment=b.part.shipment if b.part_id else None,
            due=(b.booking.consol.eta if next_state in CONTROLLED else b.booking.consol.etd),
            urgent=next_state == "change",
        )


def entry(board, b, action, d, **extra):
    previous = b.entries.order_by("-at", "-id").first()
    at = d["at"]
    ensure(
        at <= timezone.now() and (not previous or previous.at <= at),
        "事件时间应在上一凭据之后且不晚于当前。",
    )
    provider = b.provider or b.issuer
    item = board.add(
        BillEntry,
        bill=b,
        revision=b.revision,
        event=action,
        actor=board.req.member,
        at=at,
        source=provider,
        reference=d["reference"],
        evidence=d["evidence"],
        detail=extra,
    )
    record_event(
        board.req,
        item,
        "bl_" + action,
        b.reference,
        revision=b.revision,
        at=at,
        reference=item.reference,
        provider=provider,
        details=extra,
    )
    return item


def frozen(b):
    return b.instructions.get(revision=b.revision)


def intact(b):
    v = frozen(b)
    return v.basis == basis(b.booking, b.part) and v.checksum == checksum(v.basis, v.terms)


def verify(b):
    if not intact(b):
        raise Conflict(localized("{0} 与当前装运资料不符，请核对并保留新版本。", title(b)))
    validate_facts(b.booking, b.part, frozen(b).basis)


def fields(r, initial=None):
    defaults = initial or {}
    return [
        choice("kind", "运输单证|Document", MODES, default=defaults.get("kind")),
        text("issuer", "签发机构|Issuer", 180, default=defaults.get("issuer", r.consol.carrier)),
        text(
            "provider",
            "电子提单控制平台|Control platform for eBL",
            140,
            False,
            default=defaults.get("provider"),
        ),
        count(
            "original_count",
            "纸质正本份数，其余填 0|Paper originals, otherwise zero",
            0,
            99,
            default=defaults.get("original_count", 0),
        ),
        choice("freight", "运费支付|Freight", PAYMENT, default=defaults.get("freight")),
        text("notify", "通知人|Notify party", 180, default=defaults.get("notify")),
        text(
            "receipt",
            "收货地点|Place of receipt",
            180,
            default=defaults.get("receipt", r.consol.origin),
        ),
        text(
            "delivery",
            "交货地点|Place of delivery",
            180,
            default=defaults.get("delivery", r.consol.destination),
        ),
        text(
            "issue_place",
            "签发地点|Place of issue",
            180,
            default=defaults.get("issue_place", r.consol.origin),
        ),
        area(
            "clauses",
            "货描和运输条款|Description and clauses",
            2000,
            default=defaults.get("clauses"),
        ),
        proof("委托或修订依据|Authority or revision evidence"),
    ]


def prepare(board, r, p, d, b=None):
    facts = basis(r, p)
    validate_facts(r, p, facts)
    ensure(
        (d["kind"] == "paper") == bool(d["original_count"]),
        "纸质提单需填写实际正本份数，其他类型填零。",
    )
    ensure((d["kind"] == "electronic") == bool(d["provider"]), "仅电子提单需要填写真实控制平台。")
    ensure(d["freight"] != "split" or d["clauses"], "请注明运费分段责任。")
    terms = {k: v for k, v in d.items() if k != "evidence"}
    if not b:
        b = board.add(OceanBill, "BL", booking=r, part=p, reference=facts["reference"])
    else:
        ensure(not b.holder and not b.delivery_order, "请先确认原单已收回。")
    attrs = {k: d[k] for k in ("kind", "issuer", "provider", "original_count")}
    revision = b.revision + 1
    follow(
        board.req,
        b,
        "draft",
        d["evidence"],
        revision=revision,
        reference=facts["reference"],
        **attrs,
    )
    v = board.add(
        Instructions,
        revision=revision,
        bill=b,
        basis=facts,
        terms=terms,
        checksum=checksum(facts, terms),
        author=board.req.member,
        evidence=d["evidence"],
    )
    record_event(
        board.req,
        v,
        "draft",
        b.reference,
        revision=v.revision,
        checksum=v.checksum,
        source=d["evidence"],
    )
    return b


def needed(r, job=None):
    rows = {"master": "主单 · " + (r.consol.mbl or r.consol.number)}
    for p in current(r):
        j = p.shipment
        if not j.direct and (not job or job.pk == j.pk):
            rows[str(p.pk)] = "分单 · " + j.number + " " + j.hbl
    return rows


def existing(r):
    return {
        str(x.part_id or "master"): x
        for x in r.bills.select_related("part__shipment", "booking__consol").order_by("id")
    }


def paper_table(r):
    if r.state not in ("confirmed", "moving", "received", "closed"):
        return
    index = existing(r)
    return table(
        "主分单与交付|Transport documents",
        [
            "范围|Scope",
            "单号|Reference",
            "单证|Document",
            "版本|Revision",
            "状态|State",
            "放货指令|Order",
            "有效期|Expiry",
        ],
        [
            [
                description,
                link(b, BILL_PATH, "reference"),
                label(MODES[b.kind]),
                b.revision,
                state(b.state, BILLS),
                b.delivery_order,
                stamp(b.valid_until),
            ]
            if (b := index.get(key))
            else [description, "", "", "", label("待补料|Not prepared", "warning"), "", ""]
            for key, description in needed(r).items()
        ],
    )


def can_prepare(r):
    return (
        r.state in ("confirmed", "moving", "received")
        and r.bills.count() < 1 + r.parts.filter(active=True, shipment__direct=False).count()
    )


class ShippingPapers(Board):
    def scope_fields(self, r):
        used = existing(r)
        return [
            choice("scope", "范围|Scope", {k: v for k, v in needed(r).items() if k not in used}),
        ]

    def bill_fields(self, r):
        return [
            *self.scope_fields(r),
            *fields(r),
            text("snapshot", "建议版本|Suggestion version", 64, False, readonly=True),
        ]

    @command(
        "preflight",
        "比对单证与实装|Compare documents and loads",
        "scope_fields",
        roles=AUTHORS,
        when=can_prepare,
        preview=True,
        style="ai",
    )
    def preflight(self, r, d):
        from .bill_assist import preview

        return preview(
            r, None if d["scope"] == "master" else r.parts.get(pk=d["scope"], active=True)
        )

    @command(
        "draft-bill",
        "准备提单底稿|Prepare shipping instructions",
        "bill_fields",
        roles=AUTHORS,
        when=can_prepare,
        help="依据本次实装、箱封和单票准备补料。外部正本和电子控制权仍由签发机构与持有人管理。|Use the actual packing and seals. Originals and title are handled by external issuers and holders.",
    )
    def draft_bill(self, r, d):
        key = d.pop("scope")
        part = None if key == "master" else r.parts.get(pk=key, active=True)
        signature = d.pop("snapshot")
        if signature:
            from .bill_assist import analysis

            if analysis(r, part)[1]["snapshot"] != signature:
                raise Conflict("实际装载或建议依据已经改变，请重新比对。")
        b = prepare(self, r, part, d)
        if signature:
            record_event(
                self.req, b, "accept_suggestion", snapshot=signature, fields=frozen(b).terms
            )
        return BILL_PATH, b
