# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build a reviewable order from source facts. Confirm against a fresh read."""

import json
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from rest_framework.exceptions import ValidationError

from ..access import LEADS, Conflict, revise
from ..boards.base import (
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, area, proof, ref, text, validate
from ..boards.freight import JOBS, PARTIES, canonical_digest, ensure
from ..boards.freight import amount_text as num
from ..fulfilment import packing, shipping
from ..fulfilment.models import Fulfilment
from ..models import Container, Enquiry
from . import cartage as op
from . import common as c
from . import places, reading
from .models import RoadAlias, RoadOrder

BATCHES = "road-batches"
ALIASES = "road-aliases"
ADDRESSES = {"loading": "提货|Pickup", "unloading": "交付|Delivery"}
OUT = Lookup(
    Fulfilment,
    ("number", "reference", "vehicle", "handover"),
    lambda x: f"{x.number} · {x.reference} · {x.vehicle}",
    lambda q, req, obj: q.filter(state__in=["ready", "sent"]),
)
MAIL = Lookup(
    Enquiry,
    ("subject", "number", "sender"),
    lambda x: x.number + " · " + x.subject,
    lambda q, req, obj: q.exclude(state="archived").defer("body", "original"),
)
INPUT = [
    ref("customer", "委托方|Customer", PARTIES),
    ref("mail", "业务来件|Received email", MAIL, False),
    area(
        "message",
        "粘贴原指令|Paste instructions",
        12000,
        hint="可按行填写委托号、提货点、提货时间、交付点、交付时间、件数、毛重和体积。时间示例 2027-03-18 08:00–11:30。|One field per line. Use pickup and delivery windows like 2027-03-18 08:00–11:30.",
    ),
    ref("shipment", "关联单票|Shipment", JOBS, False),
    ref("outbound", "仓库实装|Released warehouse order", OUT, False),
]
READ_ONLY = [
    area("basis", "来源|Source", 85000, True, readonly=True),
    text("snapshot", "核对标识|Review digest", 64, readonly=True),
]
CLOCKS = {"ready": "loading", "collect_by": "loading", "due_from": "unloading", "due": "unloading"}
STRATEGIES = {
    "code": "精确代码|Site ID",
    "exact": "名称或地址|Name or address",
    "similar": "相似地址|Similar address",
    "ambiguous": "多处匹配|Ambiguous",
    "conflict": "冲突|Conflict",
    "unknown": "未匹配|No match",
    "warehouse": "仓库关联|Warehouse link",
}


def plain(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, Decimal):
        return num(v)
    return getattr(v, "pk", v)


def known(k, v, field):
    if not v and v not in (0, False):
        return ""
    if field and field.options and v in field.options:
        return label(field.options[v])
    return v


def references(d):
    return {k: plain(x) for k, x in d.items()}


def read(board, d, fields):
    customer, mail, msg, shipment, out = (
        d[x] for x in ("customer", "mail", "message", "shipment", "outbound")
    )
    ensure(mail or msg or shipment or out, "请提供一项可追溯的委托来源。")
    ensure(not (mail and msg), "请选择已收来件或粘贴原文。")
    ensure(not mail or not mail.customer_id or mail.customer_id == customer.pk, "来件与客户不符。")
    if out:
        ensure(
            customer.pk == out.contract.owner_id
            and (not shipment or shipment.pk == out.shipment_id),
            "实装来源或单票不符。",
        )
        shipment = out.shipment
    if shipment:
        ensure(shipment.customer_id == customer.pk, "单票客户不符。")
    fingerprint = canonical_digest(
        "road",
        ("mail", mail.source_hash)
        if mail
        else ("message", reading.fold(msg))
        if msg
        else ("outbound", out.pk)
        if out
        else ("job", shipment.pk, customer.pk),
    )
    existing = (
        RoadOrder.objects.filter(workspace=board.ws, fingerprint=fingerprint)
        .exclude(state="void")
        .first()
    )
    if existing:
        raise Conflict("此来源已生成 " + existing.number + "，请在已有委托核对。")
    docs = []
    attachments = []
    additions = []
    if mail:
        docs = [("邮件主题", mail.subject), ("邮件正文", mail.body)]
        for x in mail.attachments.defer("data").order_by("pk"):
            attachments.append((x.pk, x.version, x.checksum, x.filename, canonical_digest(x.text)))
            if not x.text:
                additions.append(x.filename)
            else:
                docs.append((x.filename, x.text))
    if msg:
        docs = [("指令原文", msg)]
    sites = reading.Sites(customer)
    evidence = defaultdict(list)
    proposed = dict(customer=customer.pk)
    keys = {f.key: f for f in fields}
    issues = set()
    hints = {}
    traces = []
    sources = [(customer.number, customer.version), ("source", canonical_digest(docs, attachments))]

    def put(key, val, origin):
        evidence[key].append((plain(val), origin))

    def unique(key):
        values = list(dict.fromkeys(x for x, _ in evidence[key]))
        if len(values) != 1 or values[0] in (None, ""):
            issues.add(key)
            return ""
        return values[0]

    def trace(key, value, origin, status=""):
        traces.append(
            dict(
                key=key,
                value=str(value if value is not None else "")[:500],
                origin=str(origin)[:200],
                method=status,
            )
        )

    for title, body in docs:
        rejected = []
        for key, candidates in reading.scan(body, rejected).items():
            for candidate in candidates:
                put(key, candidate, title)
        for key, original in rejected:
            trace(key, original, title, "unknown")
    if mail:
        sources.append((mail.number, mail.version, mail.source_hash))
        if mail.reviewed_by_id:
            for k, v in mail.fields.items():
                if k in reading.KEYS:
                    put(k, v, mail.number + " · 已核实")
    if shipment:
        sources.append((shipment.number, shipment.version))
        proposed["shipment"] = shipment.pk
        for k in reading.KEYS:
            v = getattr(shipment, k)
            if v not in ("", None):
                put(k, v, shipment.number)
    if out:
        sources.append((out.number, out.version))
        proposed["outbound"] = out.pk
        if not evidence.get("reference"):
            put("reference", out.reference, out.number)
        for k, v in shipping.measures(list(packing.boxes(out))).items():
            put(k, v, out.number)
        products = list(out.items.filter(quantity__gt=0).select_related("product").order_by("pk"))
        for line in products:
            put("category", line.product.category, out.number)
        if not evidence.get("goods"):
            put(
                "goods",
                ", ".join(dict.fromkeys(x.product.name for x in products))[:200],
                out.number,
            )
        if "loading" not in evidence:
            matches = [
                x for x in sites.by_id.values() if x.warehouse_id == out.contract.warehouse_id
            ]
            if len(matches) == 1:
                put("loading", matches[0].code, out.number)
        if "unloading" not in evidence:
            put("unloading", out.address, out.number)
    if not evidence.get("reference") and shipment and shipment.reference:
        put("reference", shipment.reference, shipment.number)
    for key in ADDRESSES:
        if key not in evidence:
            continue
        value = unique(key)
        if value:
            if len(value) <= 200:
                hints[key] = value
            place, method, score = sites.resolve(key, value)
            trace(key, value, ", ".join(dict.fromkeys(x[1] for x in evidence[key])), method)
            if place:
                proposed[key] = place.pk
                sources.append((place.number, place.version))
                trace(
                    key,
                    place.code + " · " + place.name,
                    place.number,
                    str(score) + "%" if method == "similar" else method,
                )
            else:
                issues.add(key)
        else:
            for v, origin in evidence[key]:
                trace(key, v, origin, "conflict")
    for k, vals in evidence.items():
        if k in ADDRESSES or k not in keys:
            continue
        originals = list(vals)
        if k in CLOCKS:
            site = sites.by_id.get(proposed.get(CLOCKS[k]))
            vals[:] = [(reading.clock(str(v), site), title) for v, title in vals]
        if k in reading.MULTIPLE:
            vals[:] = [(reading.amount(str(v), k), title) for v, title in vals]
        value = unique(k)
        for (raw, origin), (v, _) in zip(originals, vals, strict=True):
            trace(
                k,
                raw if not v or k not in CLOCKS else str(raw) + " → " + str(v),
                origin,
                "conflict" if k in issues else "",
            )
        if not value:
            continue
        if k == "container":
            box = Container.objects.filter(
                workspace=board.ws, code=value.upper(), shipment=shipment, returned=False
            ).first()
            if box:
                sources.append((box.code, box.version))
                proposed.update(
                    container=box.pk,
                    configuration="container",
                    exclusive=True,
                    equipment=shipment.equipment,
                )
                unit = box.unit_records.exclude(state__in=["returned", "void"]).first()
                if unit:
                    proposed["tare"] = num(unit.tare)
                    trace("tare", num(unit.tare), unit.number)
            else:
                issues.add(k)
            continue
        try:
            confirmed = keys[k].validate(board.req, None, value)
        except ValidationError:
            issues.add(k)
            continue
        if k in CLOCKS and site:
            confirmed = confirmed.astimezone(ZoneInfo(site.zone))
        proposed[k] = plain(confirmed)
    if proposed.get("kind") in ("ftl", *op.DRAY):
        proposed["exclusive"] = True
    if "reference" in proposed:
        duplicate = (
            RoadOrder.objects.filter(customer=customer, reference__iexact=proposed["reference"])
            .exclude(state="void")
            .first()
        )
        if duplicate:
            raise Conflict("该客户委托号已有记录 " + duplicate.number + "。")
    if "category" not in proposed:
        proposed["category"] = ""
    required = [
        f.key
        for f in fields
        if f.required and f.key != "evidence" and proposed.get(f.key, f.default) in (None, "")
    ]
    unknown = sorted(set(required) | issues)
    report = dict(
        source="mail" if mail else "text" if msg else "outbound" if out else "shipment",
        fingerprint=fingerprint,
        traces=traces,
        addresses=hints,
        proposed=proposed,
        issues=sorted(issues),
        missing=unknown,
        sources=sources,
        unread=additions,
    )
    return report


def summary(report, fields):
    keys = {f.key: f for f in fields}
    return table(
        "来源与建议|Evidence",
        ["字段|Field", "识别值|Value", "来源|Source", "匹配|Match"],
        [
            [
                label(keys[x["key"]].label),
                known(x["key"], x["value"], keys[x["key"]]),
                x["origin"],
                label(STRATEGIES[x["method"]]) if x["method"] in STRATEGIES else x["method"],
            ]
            for x in report["traces"]
            if x["key"] in keys
        ],
    )


def preview(board, d, fields):
    report = read(board, d, fields)
    values = dict(
        report["proposed"],
        basis=json.dumps(references(d), ensure_ascii=False),
        snapshot=canonical_digest(report),
    )
    notes = []
    if report["unread"]:
        notes.append(
            note(
                [
                    "未读取附件 " + ", ".join(report["unread"]),
                    "Unread files " + ", ".join(report["unread"]),
                ],
                "warning",
            )
        )
    if report["issues"]:
        notes.append(
            note(
                "来源冲突、地点不确定或格式无法核实。请在建单前逐项确认。|Resolve conflicts, ambiguous locations or unsupported formats before creating the order.",
                "warning",
            )
        )
    keys = {f.key: f for f in fields}
    missing = table(
        "待补核|Confirm manually",
        ["字段|Field"],
        [[label(keys[k].label)] for k in report["missing"] if k in keys],
        "无缺失|No missing fields",
    )
    return suggestions(
        "adopt",
        [
            option(
                "核对提送委托|Review transport request",
                "逐项确认后才建立委托。|No order is created until confirmed.",
                values,
                [summary(report, fields), missing],
            )
        ],
        "地点按代码、受控别名和字符相似度匹配。未带时区的窗口按对应场所解释。|Matches IDs, authorised aliases and similar addresses. Unzoned times use site time.",
        notes,
    )


def adopt(board, d, fields):
    try:
        raw = json.loads(d.pop("basis"))
    except (ValueError, RecursionError):
        raise Conflict("请从识别结果重新核对。") from None
    data = validate(INPUT, board.req, None, raw)
    report = read(board, data, fields)
    if d.pop("snapshot") != canonical_digest(report):
        raise Conflict("指令、委托记录或匹配依据有变化，请重新核对。")
    ensure(d.pop("confirmed"), "请确认已核对来源、时间、地址和数量。")
    ensure(
        data["customer"] == d["customer"]
        and data["outbound"] == d["outbound"]
        and (data["shipment"] or (data["outbound"] and data["outbound"].shipment)) == d["shipment"],
        "请返回来源步骤更改客户、单票或仓库关联。",
    )
    changed_site = any(
        key in report["proposed"] and report["proposed"][key] != d[key].pk for key in ADDRESSES
    )
    if changed_site:
        ensure(d.get("resolution"), "场所已修改，请复核新场所当地时间并说明依据。")
    if report["issues"] or report["unread"]:
        ensure(d.get("resolution"), "请说明差异与未识别内容如何核定。")
    report["resolution"] = d.pop("resolution")
    before = report["proposed"]
    report["changes"] = {
        k: [v, plain(d[k])] for k, v in before.items() if str(plain(d.get(k))) != str(v)
    }
    d.update(mail=data["mail"], fingerprint=report["fingerprint"])
    return op.create(board, d, source=report)


def audit_source(board, r, fields):
    if not r.source or board.req.member.role not in c.INSPECT + (c.Role.OPS,):
        return []
    if r.batch_id:
        return [
            group(
                "批量来源|Batch input",
                [
                    ("批次|Batch", link(r.batch, BATCHES)),
                    ("行号|Row", r.source["row"]),
                    ("文件摘要|File digest", r.batch.digest),
                ],
            )
        ]
    keys = {x.key: x for x in fields}
    return [
        group(
            "核对记录|Intake review",
            [
                ("原始依据|Source", r.mail.number if r.mail_id else r.source["source"]),
                ("内容摘要|Fingerprint", r.fingerprint),
                ("差异处理|Resolution", r.source["resolution"]),
                ("未解析附件|Unread files", ", ".join(r.source["unread"])),
            ],
        ),
        summary(r.source, fields),
        table(
            "确认更正|Corrections",
            ["字段|Field", "建议|Proposed", "核实|Confirmed"],
            [
                [label(keys[key].label), str(old), str(new)]
                for key, (old, new) in r.source["changes"].items()
                if key in keys
            ],
        ),
        table(
            "地点记忆|Location aliases",
            ["编号|Code", "方向|Role", "原文|Source", "地点|Site", "状态|Status"],
            [
                [
                    link(x, ALIASES),
                    label(ADDRESSES[x.direction]),
                    x.alias,
                    places.addr(x.place),
                    state(x.state, Aliases.states),
                ]
                for x in r.aliases.select_related("place")
            ],
        ),
    ]


def teach(board, r, d):
    ensure(board.req.member.pk != r.author_id, "请由未确认该委托的主管核准地点记忆。")
    key = d["direction"]
    raw = r.source.get("addresses", {}).get(key)
    ensure(raw and d["alias"] == raw, "须逐字确认该方向的地点原文。")
    expected = getattr(r, key)
    ensure(expected.state == "active" and expected.code == d["code"], "请确认当前场所代码。")
    value = reading.fold(raw)
    ensure(2 <= len(value) <= 200, "地点别名长度应在 2 到 200 之间。")
    index = reading.Sites(r.customer)
    compact = reading.compact(raw)
    ensure(value not in index.ids and compact, "不能覆盖场所代码。")
    ensure(
        not index.named[compact] or expected.pk in index.named[compact],
        "该名称或地址已有不同场所，请先核对。",
    )
    alias = board.add(
        RoadAlias,
        "RA",
        order=r,
        direction=key,
        customer=r.customer,
        alias=raw,
        normalized=value,
        place=expected,
        actor=board.req.member,
        evidence=d["evidence"],
    )
    return ALIASES, alias


@register
class Aliases(c.RoadBoard):
    slug = ALIASES
    title = "客户地点记忆|Customer site aliases"
    subtitle = "从已核实的委托学习，按客户和取送方向生效。|Review learned site matches scoped by customer and pickup or delivery."
    noun = "地点记忆|Site alias"
    model = RoadAlias
    states = {"active": "生效|Active", "withdrawn": "已撤销|Withdrawn"}
    read = (*c.INSPECT, c.Role.OPS)
    write = LEADS
    search = ("number", "alias", "place__code", "place__name", "customer__name", "order__reference")
    filters = {"customer": "customer_id"}
    select = ("place", "customer", "order", "actor__user", "withdrawn_by__user")
    columns = ["编号|ID", "客户|Customer", "方向|Role", "识别文字|Alias", "场所|Site", "状态|State"]

    def row(self, r):
        return [
            link(r, self.slug),
            r.customer.name,
            label(ADDRESSES[r.direction]),
            r.alias,
            places.addr(r.place),
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "核准记录|Approval",
                [
                    ("客户|Customer", r.customer.name),
                    ("原始委托|Order", link(r.order, op.ORDERS)),
                    ("核定人|Reviewer", r.actor.user.username),
                    ("方向|Role", label(ADDRESSES[r.direction])),
                    ("原文|Alias", r.alias),
                    ("地点|Place", places.addr(r.place)),
                    ("依据|Evidence", r.evidence),
                    ("撤销人|Withdrawn by", r.withdrawn_by.user.username if r.withdrawn_by else ""),
                    ("撤销依据|Reason", r.reason),
                ],
            ),
            extra=dict(state=r.state),
        )

    @command(
        "revoke",
        "撤回记忆|Withdraw alias",
        [proof()],
        when=lambda r: r.state == "active",
        style="danger",
    )
    def revoke(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"], withdrawn_by=self.req.member)
