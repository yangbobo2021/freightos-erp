# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One permission to disclose one prior declaration to a named recipient."""

from zoneinfo import ZoneInfo

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..airports import airports
from ..billing.identity import key
from ..boards.base import group, label, link, option, suggestions, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import Lookup, choice, count, day, instant, proof, ref, text
from ..boards.freight import canonical_digest, ensure
from ..models import Document, Role
from . import one_record as wire
from .common import CONTROL
from .models import AirDisclosure

SLUG = "air-declarations"
VIEW = (*CONTROL, Role.AUDITOR)
STATES = {
    "review": "待复核|In review",
    "ready": "待传递|Approved",
    "sent": "待回执|Awaiting receipt",
    "accepted": "已收妥|Accepted",
    "returned": "待补正|Changes requested",
    "invalid": "资料失效|Source changed",
    "cancelled": "已撤回|Withdrawn",
}
GATES = {
    "record": "只跟踪交接|Record only",
    "receive": "收运前确认收妥|Acceptance required before handover",
    "depart": "起飞前确认收妥|Acceptance required before departure",
}
DUTIES = {
    "review": "复核航空交接原件",
    "ready": "核对航空材料交接",
    "sent": "跟进航空材料回执",
    "returned": "核实航空材料退补",
    "invalid": "复查航空材料变更",
}
REPLACE = ("returned", "invalid")
ORIGINALS = Lookup(
    Document,
    ("number", "filename", "shipment__number", "shipment__hbl", "shipment__consol__mbl"),
    lambda doc: (
        f"{doc.shipment.number} · {doc.shipment.hbl or doc.shipment.consol.mbl} · {doc.number} · {doc.filename}"
    ),
    lambda q, req, file: (
        q.filter(
            reviewed_by__isnull=False,
            archived_reason="",
            kind="other",
            shipment__airhouses__file=file,
            shipment__airhouses__released_at=None,
        )
        .exclude(shipment__stage="undelivered")
        .select_related("shipment__consol")
        .defer("data")
    ),
)
INPUTS = [
    ref("original", "本档案已复核声明原件|Reviewed declaration in this file", ORIGINALS),
    text("recipient", "指定接收方|Authorized recipient", 160),
    text("channel", "约定传递渠道|Agreed channel", 120),
    day("deadline", "回执跟进日|Follow-up date"),
    choice("gate", "约定的回执条件|Acknowledgement condition", GATES, default="record"),
]
COMMIT = [
    count("original", "原件记录|Original record", 1, 2**63 - 1, readonly=True),
    text("snapshot", "来源版本|Source revision", 64, readonly=True),
    *INPUTS[1:],
    text("declaration_id", "原声明对象标识|Existing declaration IRI", 600),
    text("issuer_id", "原声明签发机构对象标识|Issuing entity IRI", 600),
    text("waybill_id", "适用分单或直单对象标识|House or direct waybill IRI", 600),
    text("shipment_id", "本票托运对象标识|Shipment IRI", 600),
    text(
        "master_id",
        "拼单主单对象标识，直单留空|Master waybill IRI for consolidation only",
        600,
        False,
    ),
    choice(
        "status", "原件所载状态代码|Status code from original", {k: k for k in sorted(wire.CODES)}
    ),
    instant("issued_on", "声明实际出具时间|Original issued at"),
    proof("已核实数据、接收方及授权依据|Source, recipient and disclosure authority", "authority"),
]
FETCH = (
    "house__file__waybill",
    "house__file__consol",
    "house__shipment",
    "house__credential",
    "credential",
    "prepared__user",
    "reviewer__user",
    "original",
)


def station_day(origin, when=None):
    if not origin:
        return timezone.localdate(when)
    return timezone.localdate(when, timezone=ZoneInfo(airports()[origin[-3:]]["time_zone"]))


def local_day(job, when=None):
    return station_day(job.origin, when)


def original_file(job, kind, filename, data):
    """Accept just the agreed single-consignment profile at document intake."""
    from ..files import MAX_TEXT, read_file
    from .guards import canonical

    ensure(
        job.mode == "air" and job.consol_id and kind == "other" and (job.direct or job.hbl),
        "请在已登记直单或主分单的航空单票中按其他单证上传 JSON-LD。",
    )
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("请上传不超过六万字符的完整 UTF-8 声明原件。") from exc
    ensure(
        0 < len(raw) <= MAX_TEXT and "\x00" not in raw,
        "请上传不超过六万字符的完整 UTF-8 声明原件。",
    )
    values = wire.extract(raw, canonical(job.consol.mbl), "" if job.direct else job.hbl)
    ensure(values, "请核实单票声明原件的 JSON-LD 内容。")
    return read_file(filename, data, declaration=True)


def parties(h, when):
    from .files import verify_party

    ensure(h.credential_id and h.reviewed_at, "请在航空档案中复核运单并核实适用的托运人资质。")
    verify_party(h, local_day(h.shipment, when))


def numbers(h):
    return h.file.waybill.code, "" if h.shipment.direct else h.label


def identity(name):
    return canonical_digest(key(name))


def original_info(file, h, doc, when=None):
    j = h.shipment
    parties(h, when)
    ensure(
        file.pk == h.file_id
        and file.state != "cancelled"
        and j.pk == doc.shipment_id
        and doc.reviewed_by_id
        and doc.kind == "other"
        and not doc.archived_reason,
        "请按本票核实有效的已复核声明原件。",
    )
    c = h.credential
    master, house = numbers(h)
    return {
        "document": [doc.pk, doc.version, doc.number, doc.checksum, doc.reviewed_by_id],
        "credential": [
            c.pk,
            c.version,
            c.number,
            c.reference,
            c.issuer,
            str(c.valid_from),
            str(c.valid_until),
        ],
        "job": [j.pk, j.number, j.shipper, j.customer_id, j.origin, j.destination, j.direction],
        "waybill": [
            h.pk,
            master,
            house,
            h.reviewed_at.isoformat(),
            h.pieces,
            str(h.weight),
            str(h.volume),
        ],
        "format": wire.PROFILE,
    }


def check(file, doc, d):
    h = file.houses.select_related("file__waybill", "shipment", "credential").get(
        shipment=doc.shipment
    )
    basis = original_info(file, h, doc)
    previous = h.disclosures.filter(identity=identity(d["recipient"])).order_by("-edition").first()
    if previous and previous.active:
        ensure(previous.state in REPLACE, "该接收方已有在办或已收妥的交接，请从原记录核实。")
        strength = {"record": 0, "depart": 1, "receive": 2}
        ensure(
            strength[d["gate"]] >= strength[previous.gate],
            "更正不能放宽原有的交接条件，请先核实书面撤回。",
        )
    imported = wire.extract(doc.text, *numbers(h))
    supplied = dict(
        recipient=d["recipient"], channel=d["channel"], gate=d["gate"], deadline=str(d["deadline"])
    )
    snapshot = canonical_digest(
        basis, imported, supplied, [previous.pk, previous.version] if previous else []
    )
    return h, basis, previous, imported, supplied, snapshot


def preview(file, d):
    doc = d["original"]
    h, basis, previous, imported, settings, digest = check(file, doc, d)
    master, house = numbers(h)
    header = group(
        "原件及适用范围|Source and scope",
        [
            ("原件|Source", doc.number + " · " + doc.filename),
            ("校验值|SHA-256", doc.checksum),
            ("单票|Job", h.shipment.number),
            ("主单|Master", master),
            ("分单|House", house or label("直单|Direct")),
            ("托运人|Shipper", h.shipment.shipper),
            ("资质|Credential", h.credential.number + " · " + h.credential.reference),
            ("资质限期|Valid through", h.credential.valid_until),
            ("指定接收方|Recipient", d["recipient"]),
            ("约定|Condition", label(GATES[d["gate"]])),
            ("旧交接|Earlier transfer", previous.number if previous else None),
            ("数据模型|Model", basis["format"]),
        ],
    )
    message = (
        "已从电子原件核对运单关系，请核实来源与接收授权。|Waybill links match this electronic source. Confirm disclosure authority."
        if imported
        else "逐项对照已签发的声明和伙伴约定填写。不会从资质推断声明。|Use the original issued declaration and partner agreement. Credentials alone cannot supply a declaration."
    )
    return suggestions(
        "prepare-proof",
        [
            option(
                "核实航空声明及接收方|Review the declaration and recipient",
                message,
                dict(original=doc.pk, snapshot=digest, **settings, **(imported or {})),
                [header],
            )
        ],
        "只传递运单、托运、声明引用、出具时间、签发机构引用及原件状态代码。请确认接收方有权查看。|Limited to waybill and shipment links, declaration and issuer references, issue time and recorded code. Verify the recipient's access.",
    )


def log(req, action, **facts):
    return dict(event=action, by=req.member.user.username, at=timezone.now().isoformat(), **facts)


def path(r):
    return f"/work/{SLUG}/{r.pk}"


def assign(req, r):
    for state, title in DUTIES.items():
        source = "proof-" + state
        if not r.active or r.state != state:
            resolve_action(req, path(r), source, "交接进度已更新")
        else:
            request_action(
                req,
                path(r),
                source,
                f"{title} · {r.number}",
                shipment=r.house.shipment,
                due=r.deadline,
            )


def note_change(req, r, action, **changes):
    revise(r, log=[*r.log, log(req, action, **changes.pop("detail", {}))], **changes)
    assign(req, r)


def prepare(board, file, d):
    doc = ORIGINALS.query(board.req, file).filter(pk=d["original"]).first()
    if not doc:
        raise Conflict("声明原件已变化，请重新核对。")
    h, basis, previous, imported, settings, digest = check(file, doc, d)
    if d["snapshot"] != digest:
        raise Conflict("交接条件或来源已变更，请重新核对声明及接收方。")
    master, house = numbers(h)
    details = wire.details(d, not house)
    ensure(not imported or details == imported, "交接内容与已复核电子原件不符，请核对实际版本。")
    when = parse_datetime(details["issued_on"])
    ensure(when <= timezone.now(), "声明出具时间尚未发生。")
    parties(h, when)
    graph = wire.graph(master, house, details)
    if previous and previous.active:
        note_change(board.req, previous, "replaced", active=False)
    r = board.add(
        AirDisclosure,
        "AD",
        house=h,
        credential=h.credential,
        original=doc,
        prior=previous,
        edition=previous.edition + 1 if previous else 1,
        identity=identity(d["recipient"]),
        **dict(settings, deadline=d["deadline"]),
        authority=d["authority"],
        basis=basis,
        details=details,
        graph=graph,
        checksum=wire.checksum(graph),
        prepared=board.req.member,
        log=[log(board.req, "prepared", evidence=d["authority"])],
    )
    assign(board.req, r)
    record_event(
        board.req,
        r,
        "prepared",
        file=file.number,
        previous=previous.number if previous else "",
        checksum=r.checksum,
    )
    return SLUG, r


def usable(r, when=None):
    try:
        basis = original_info(r.house.file, r.house, r.original, when)
        return (
            r.active
            and basis == r.basis
            and wire.checksum(r.graph) == r.checksum
            and wire.graph(*numbers(r.house), r.details) == r.graph
        )
    except ValidationError:
        return False


def fresh(r):
    if not usable(r):
        raise Conflict("声明、运单或资质已变化，请复核最新原件。")


def invalidate(req, query, event, *, closed=False):
    for r in query.select_related("house__shipment").filter(active=True):
        if closed:
            note_change(req, r, event, active=False, state="cancelled")
        elif r.state != "invalid":
            note_change(req, r, event, state="invalid")
        else:
            continue
        record_event(req, r, "source_changed", source=event)


def guard(h, point, when):
    rows = (
        AirDisclosure.objects.filter(house=h, active=True)
        .exclude(gate="record")
        .select_related(*FETCH)
        .defer("original__data", "original__text")
    )
    for r in rows:
        if point != "depart" and r.gate != "receive":
            continue
        ensure(
            r.state == "accepted" and r.acknowledged and r.acknowledged <= when and usable(r, when),
            "请先核实约定的航空资料回执、来源版本和实际收妥时间。",
        )


def links(req, query):
    if req.member.role not in VIEW:
        return
    rows = list(query.select_related("house").order_by("-pk"))
    if rows:
        return table(
            "航空材料交接|Declaration exchange",
            [
                "交接单|Transfer",
                "运单|Waybill",
                "版次|Edition",
                "接收方|Recipient",
                "约定|Condition",
                "回执跟进|Due",
                "状态|State",
            ],
            [
                [
                    link(r, SLUG),
                    r.house.label,
                    r.edition,
                    r.recipient,
                    label(GATES[r.gate]),
                    r.deadline,
                    label(STATES[r.state], r.state) if r.active else label("历史|History"),
                ]
                for r in rows
            ],
        )
