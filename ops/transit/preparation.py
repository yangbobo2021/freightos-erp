# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate goods once for review and again at actual border milestones."""

from datetime import UTC
from statistics import median

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..boards.base import group, link, option, suggestions
from ..boards.forms import Lookup, area, choice, code, instant, lines, location, proof, ref, text
from ..boards.freight import JOBS, MODES, canonical_digest, currency, ensure, money
from ..dossiers.common import shipment_facts
from ..entries.validation import attrs
from ..freight import verify_cargo
from ..models import Stage
from ..money import formatted, require_amount
from .coverage import COVER, MOTION, PROGRAMS, applicable
from .models import Guarantee, TransitCargo, TransitMovement

PROCEDURES = {
    "ncts": {"T1", "T2", "T2F", "T-", "TIR"},
    "us": {"IT", "TE", "IE"},
    "cn": {"IMPORT", "EXPORT", "TRANSIT"},
    "tir": {"TIR"},
}
PROC_HINT = "NCTS · T1 / T2 / T2F / T- / TIR · US · IT / TE / IE · CN · IMPORT / EXPORT / TRANSIT"
ROUTE = [
    choice("program", "监管程序|Program", PROGRAMS),
    code("holder_code", "持有人标识|Holder ID", 80),
    choice("mode", "监管段方式|Movement mode", MODES),
    location("origin", "转关起点|Start"),
    location("destination", "转关讫点|End"),
    lines(
        "stops",
        "途中关区|Transit offices",
        [location("location", "地点|Location"), code("office", "关区编号|Office code")],
        lo=0,
        hi=49,
    ),
    instant("start", "预计启运|Scheduled departure"),
    instant("arrival_due", "限时到达|Arrival deadline"),
    currency(),
    money("amount", "需要占用的担保额|Required exposure"),
]
GUARANTEES = Lookup(
    Guarantee,
    ("reference", "number", "holder", "holder_code"),
    lambda g: f"{g.reference} · {g.holder} · {g.currency}",
    {"state": "active"},
)
OLD = Lookup(
    TransitMovement,
    ("number", "reference", "mrn"),
    lambda r: f"{r.number} · {r.reference}",
    {"state__in": ["rejected", "void"]},
)
FORM = [
    *ROUTE,
    ref("guarantee", "适用担保|Guarantee", GUARANTEES),
    ref("prior", "前次已撤回或退回记录|Earlier withdrawal or rejection", OLD, False),
    code("reference", "本地参考号 LRN|Local reference", 100),
    choice("phase", "转关区间|Transit coverage", MOTION),
    code("procedure", "申报类别|Procedure", 20, hint=PROC_HINT),
    code("departure_office", "启运关区|Departure office"),
    code("destination_office", "目的关区|Destination office"),
    text("carrier", "监管承运人|Carrier", 160),
    text("vehicle", "运输工具标识|Transport identity"),
    text("seals", "封识（如适用）|Seal references", 300, False),
    area("exemption", "免施封依据（如适用）|Seal exemption evidence", 300),
    text("predecessor", "前序单证或申报依据|Previous document", 160),
    lines(
        "loads",
        "受监管的整票货物|Consignments under transit",
        [ref("shipment", "运输单票|Shipment", JOBS)],
        hi=150,
    ),
    proof("核定金额依据|Exposure basis", "basis"),
    proof("委托和路线资料|Mandate and itinerary"),
]


def plan(board, d):
    require_amount(d["amount"], d["currency"])
    ensure(d["start"] < d["arrival_due"] and d["origin"] != d["destination"], "请核对转关区间。")
    pool = Guarantee.objects.filter(
        workspace=board.ws,
        holder_code=d["holder_code"],
        currency=d["currency"],
        state="active",
        program=d["program"],
    )
    history = TransitMovement.objects.filter(
        guarantee__in=pool,
        origin=d["origin"],
        destination=d["destination"],
        mode=d["mode"],
        state="closed",
        discharged_at__isnull=False,
        departed_at__isnull=False,
    )
    hours = [
        (end - start).total_seconds() / 3600
        for start, end in history.order_by("-discharged_at").values_list(
            "departed_at", "discharged_at"
        )[:100]
    ]
    threshold = median(hours) if hours else None
    options = []
    for g in pool:
        try:
            free = applicable(g, d)
        except ValidationError:
            continue
        remaining = free - d["amount"]
        days = (g.valid_until - timezone.localdate(d["start"])).days
        risk = threshold is not None and days * 24 < threshold
        details = [
            ("担保|Guarantee", link(g, COVER)),
            ("有效至|Valid until", g.valid_until),
            ("当前余额|Available", formatted(free, g.currency)),
            ("占用后|Remaining", formatted(remaining, g.currency)),
        ]
        if threshold is not None:
            details += [
                (
                    "同线路核销时长中位数|Median time to acquit",
                    f"{threshold:.1f} h · n={len(hours)}",
                )
            ]
        tag = "核实期限|Verify term" if risk else "可核对|Review"
        options.append(
            (
                (risk, remaining, g.valid_until, g.pk),
                option(
                    [g.reference + " · " + g.currency] * 2,
                    [g.issuer] * 2,
                    dict(d, guarantee=g.pk),
                    [group("担保测算|Exposure", details)],
                    tag,
                ),
            )
        )
    return suggestions(
        "new",
        [x[1] for x in sorted(options, key=lambda x: x[0])[:15]],
        "仅列满足条件的担保。先按历史周转时间提示临期，再优先占用余量较小的额度。复核时重新计算。|Eligible guarantees only. Check expiry against prior duration, then minimize unused headroom. Rechecked on review.",
    )


def facts(j):
    verify_cargo(j)
    ensure(
        j.stage != Stage.CANCELLED
        and j.packages
        and j.weight
        and j.goods
        and j.shipper
        and j.consignee,
        "请核实单票状态、货名、收发货人、件数和毛重。",
    )
    goods = [
        attrs(
            x,
            "goods country hs_code packages package_type weight volume category sku lot serial".split(),
        )
        for x in j.cargo_lines.filter(void_reason="").order_by("pk")
    ]
    return dict(
        **shipment_facts(j),
        hbl=j.hbl,
        direct=j.direct,
        master=j.consol.mbl if j.consol_id else "",
        items=goods,
    )


def freeze(r, jobs):
    g = r.guarantee
    return dict(
        route=attrs(
            r,
            "reference phase mode procedure carrier vehicle origin destination departure_office destination_office stops seals exemption predecessor amount".split(),
        ),
        start=r.start.astimezone(UTC).isoformat(),
        arrival_due=r.arrival_due.astimezone(UTC).isoformat(),
        guarantee=attrs(g, "reference kind holder holder_code program currency".split()),
        loads=[facts(j) for j in jobs],
    )


def linked(r):
    return r.loads.select_related("shipment__consol")


def check(r):
    data = freeze(r, [x.shipment for x in linked(r)])
    if canonical_digest(data) != r.digest or canonical_digest(r.snapshot) != r.digest:
        raise Conflict(r.number + " · 运输基础与转关底稿有变化，请核实更正。")


def details(r):
    g = r.guarantee
    return dict(
        guarantee=g,
        program=g.program,
        holder_code=g.holder_code,
        currency=g.currency,
        amount=r.amount,
        mode=r.mode,
        start=r.start,
        arrival_due=r.arrival_due,
        origin=r.origin,
        destination=r.destination,
        stops=r.stops,
    )


def create(board, d):
    g = d["guarantee"]
    applicable(g, d)
    scheme = d.pop("program")
    d.pop("holder_code")
    d.pop("currency")
    jobs = [x["shipment"] for x in d.pop("loads")]
    ensure(
        d["origin"] != d["destination"] and d["departure_office"] != d["destination_office"],
        "请核对起讫关区及地点。",
    )
    ensure(scheme == "local" or d["procedure"] in PROCEDURES[scheme], "请核实申报类型。")
    ensure(bool(d["seals"]) != bool(d["exemption"]), "请提供封识或免施封的外部依据之一。")
    ensure(not board.query().filter(reference=d["reference"]).exists(), "本地参考号重复。")
    ensure(len(set(jobs)) == len(jobs), "同一单票重复关联。")
    for j in jobs:
        if d["phase"] == "whole":
            ensure(j.mode == d["mode"] or j.mode == "multimodal", "监管段方式与单票不匹配。")
            ensure(
                j.stage in (Stage.DRAFT, Stage.BOOKED, Stage.LOADED, Stage.CLEARED)
                and not j.milestones.filter(stage=Stage.DEPARTED).exists(),
                "主运输段已启运，请核实实际转关区间。",
            )
            ensure(
                (j.origin, j.destination) == (d["origin"], d["destination"]),
                "主运输段的单票起讫地点应相符。",
            )
        else:
            ensure(
                j.destination == d["origin"]
                and j.direction == "import"
                and j.stage not in (Stage.CLEARED, Stage.DELIVERED, *Stage.concluded()),
                "到达后转关须由进口到达地开始，且尚未核放。",
            )
    ensure(
        not TransitCargo.objects.filter(active=True, shipment__in=jobs).exists(),
        "已有单票处于监管转关中。",
    )
    if old := d["prior"]:
        ensure(
            not old.resubmissions.exclude(state__in=["void", "rejected"]).exists()
            and set(old.loads.values_list("shipment_id", flat=True)) == {j.pk for j in jobs},
            "请核实前序关联与货物范围。",
        )
    draft = TransitMovement(**d)
    snap = freeze(draft, jobs)
    r = board.add(
        TransitMovement,
        "TRN",
        author=board.req.member,
        snapshot=snap,
        digest=canonical_digest(snap),
        **d,
    )
    TransitCargo.objects.bulk_create(
        [
            TransitCargo(
                workspace=board.ws,
                movement=r,
                shipment=j,
                position=i,
                packages=j.packages,
                weight=j.weight,
            )
            for i, j in enumerate(jobs, 1)
        ]
    )
    return r
