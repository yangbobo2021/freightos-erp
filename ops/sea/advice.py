# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An origin partner's confirmation and manifest do not imply a local request or uplift."""

import base64
from hashlib import sha256

from django.http import Http404
from django.utils import timezone

from .. import manifest
from ..access import OPERATIONS, Conflict, record_event, require, revise
from ..billing.exposure import guard
from ..boards.base import external, group, label, note, option, stamp, suggestions, table
from ..boards.forms import (
    choice,
    code,
    day,
    instant,
    location,
    proof,
    ref,
    sheetfile,
    text,
    validate,
)
from ..boards.freight import DIRECTIONS, PARTIES, canonical_digest, ensure
from ..models import Consol, Container
from ..planning import SNAPSHOT, seal, unseal
from ..quantities import WEIGHT_ONLY_FIELDS, Amount
from . import cargo_list
from .models import Booking, OceanAdvice, SeaPart, SeaUnit, Stuffing
from .service import SERVICE, booking_data

PURPOSE = "ocean-advice"
LIMIT = 1_400_000
READ = [
    choice(
        "direction",
        "业务方向|Flow",
        {k: DIRECTIONS[k] for k in ("import", "cross_trade", "transit")},
        default="import",
    ),
    ref("partner", "起运代理或同行|Origin agent or co-loader", PARTIES),
    text("service_ref", "代理预报编号|Pre-alert reference", 120),
    instant("received", "收到预报|Pre-alert received"),
    code("mbl", "主提单号|Master bill", 48),
    text("carrier", "承运人|Carrier", 100),
    text("vessel", "船名|Vessel", 100),
    text("voyage", "航次|Voyage", 40),
    location("origin", "起运港|Port of loading"),
    location("destination", "目的港|Port of discharge"),
    day("etd", "计划开航日|Scheduled departure"),
    day("eta", "预计到港日|Expected arrival"),
    text("shipper", "主单发货人|Master shipper", 180),
    text("consignee", "主单收货人|Master consignee", 180),
    choice("service", "装载方式|Service", SERVICE, default="lcl"),
    *WEIGHT_ONLY_FIELDS,
    text("carrier_ref", "承运确认号|Carrier reference", 80),
    instant("at", "上游订舱确认时间|Original booking confirmed"),
    proof("订舱回执|Booking receipt", "confirmation"),
    sheetfile(
        "manifest",
        "逐箱清单 · XLSX / CSV|Cargo manifest · XLSX / CSV",
        LIMIT,
        template=cargo_list.TEMPLATE,
        hint="每行对应一个箱或批次内的一票货物。跨箱重复分单号，分行填实际件重体积。多条货物明细用 SKU 区分。|One house and item per unit per row. Split quantities by container. Use SKU for multiple cargo lines.",
    ),
]
CONFIRM = [
    SNAPSHOT,
    sheetfile("manifest", READ[-1].label, LIMIT, readonly=True),
    proof("核对原件、重复项及差异的依据|Source, duplicates and discrepancy review"),
]


def inspect(board, d):
    from ..transport import ConsolSerializer

    ensure(
        d["at"] <= d["received"] <= timezone.now(), "请按上游确认、收到预报的先后顺序登记实际时刻。"
    )
    ensure(
        not Booking.objects.filter(
            workspace=board.ws, service_ref__iexact=d["service_ref"]
        ).exists(),
        "该预报号已登记，请核对原记录。",
    )
    ensure(
        not Consol.objects.filter(workspace=board.ws, mbl=d["mbl"]).exists(),
        "主单已登记，请核对原记录。",
    )
    route = {k: d[k] for k in ("direction", "origin", "destination")}
    route["mode"] = "ocean"
    master = {**route, **{k: d[k] for k in ("mbl", "carrier", "vessel", "voyage", "etd", "eta")}}
    form = ConsolSerializer(data=master, context={"request": board.req})
    form.is_valid(raise_exception=True)
    checksum, lines, units = cargo_list.check(board, d, route)
    overlaps = []
    changes = []
    for row in lines:
        if row.overlaps:
            overlaps.append(row.waybill)
        j = row.job
        if j:
            if j.booking and j.booking != d["carrier_ref"]:
                changes.append(j.number)
            elif (
                j.ready_on
                and j.ready_on > d["etd"]
                or j.quote_id
                and (
                    j.quote.carrier.casefold() != d["carrier"].casefold()
                    or (j.quote.timing.get("requested") or "9999-12-31") < str(d["eta"])
                )
            ):
                changes.append(j.number)
    version = canonical_digest(
        board.ws.time_zone,
        d["partner"].version,
        master,
        checksum,
        [line.identity() for line in lines],
        [(u.container.pk, u.container.version) if u.container else None for u in units],
        changes,
    )
    return master, lines, units, checksum, version, overlaps, changes


def preview(board, d):
    master, lines, units, checksum, version, duplicates, changes = inspect(board, d)
    inputs = {k: v for k, v in board.req.data.items() if k != "manifest"}
    token = seal(board, None, PURPOSE, [inputs, version])
    notes = [
        note(
            "此处只登记上游订妥的预报。实际交接、开航、卸船及提货需另行核实。|Records the origin booking only. Verify physical events separately."
        )
    ]
    if duplicates:
        notes.append(
            note(
                "有相似单票，请先核实是否需要引用已有单票号。|Check similar shipments before creating new ones.",
                "warning",
            )
        )
    if changes:
        names = ", ".join(changes)
        notes.append(
            note(
                [
                    "请核对备货、交期、承运人或订舱号变化 · " + names,
                    "Check readiness, deadlines, carrier or booking changes · " + names,
                ],
                "warning",
            )
        )
    summary = group(
        "代理预报|Pre-alert",
        [
            ("主单|Master", master["mbl"]),
            ("代理|Partner", d["partner"].name),
            ("预报号|Reference", d["service_ref"]),
            ("航程|Route", master["origin"] + " → " + master["destination"]),
            ("运输|Voyage", master["vessel"] + " · " + master["voyage"]),
            ("计划|Schedule", str(master["etd"]) + " → " + str(master["eta"])),
            ("主单货量|Master totals", Amount.of(d).show()),
            ("承运确认号|Booking", d["carrier_ref"]),
            ("SHA-256", checksum),
        ],
    )
    shipments = table(
        "按运单核对|Waybills",
        ["运单|Bill", "单票|Shipment", "客户|Customer", "货量|Freight", "可能重复|Similar jobs"],
        [
            [
                line.waybill,
                external(line.job, "shipments") if line.job else label("新增|New"),
                line.client.name,
                line.amount.show(),
                ", ".join(line.overlaps),
            ]
            for line in lines
        ],
    )
    equipment = table(
        "按装载单元核对|Units",
        ["箱号或批次|Unit", "类型|Type", "封志|Seal", "运单|Bills", "货量|Freight"],
        [[u.code, u.equipment, u.seal, ", ".join(u.labels), u.amount.show()] for u in units],
    )
    added = sum(line.new for line in lines)
    n = len(lines) - added
    return suggestions(
        "import-advice",
        [
            option(
                [d["mbl"]] * 2,
                [f"复用 {n} 票 · 新增 {added} 票", f"Reuse {n} · Create {added} shipments"],
                dict(snapshot=token, manifest=d["manifest"]),
                [summary, shipments, equipment],
                "合计相符|Totals match",
            )
        ],
        [
            f"{len(lines)} 票 · {len(units)} 个装载单元",
            f"{len(lines)} shipments · {len(units)} units",
        ],
        notes,
    )


def common(values):
    items = set(values)
    return next(iter(items)) if len(items) == 1 else "MIXED"


def register_jobs(board, c, lines, d, evidence):
    results = []
    for line in lines:
        previous = line.job.booking if line.job else ""
        attrs = dict(line.values, consol=c.pk, booking=d["carrier_ref"])
        job = manifest.join(board, line.job, attrs, evidence, new=line.new)
        results.append((line, job, previous))
    guard(board.ws, [j for line, j, previous in results], "booking")
    return results


def write_units(board, r, d, units, parts):
    result = []
    for u in units:
        part = parts[u.labels[0]] if r.service == "fcl" else None
        box = u.container
        before = box.seal if box else ""
        if part:
            if box:
                if not box.seal:
                    revise(box, seal=u.seal)
            else:
                box = board.add(Container, shipment=part.shipment, code=u.code, seal=u.seal)
            record_event(
                board.req, box, "advised", u.code, booking=r.number, seal=u.seal, prior=before
            )
        saved = board.add(
            SeaUnit,
            "SU",
            booking=r,
            part=part,
            container=box,
            created_box=bool(box and not u.container),
            code=u.code,
            seal=u.seal,
            advised_equipment=u.equipment,
            state="advised",
            receipt=d["service_ref"],
        )
        for row in u.rows:
            item = board.add(
                Stuffing,
                part=parts[row.house],
                line=row.cargo,
                marks=row.marks,
                packages=row.amount.pieces,
                weight=row.amount.weight,
                volume=row.amount.volume,
                unit=saved,
                actor=board.req.member,
                at=d["received"],
                receipt=d["service_ref"],
            )
            result.append(
                dict(
                    row=row.position,
                    unit=saved.pk,
                    code=u.code,
                    item=item.pk,
                    prior_seal=before,
                    shipment=item.part.shipment_id,
                    house=row.house,
                )
            )
        record_event(
            board.req,
            saved,
            "advised",
            u.code,
            booking=r.number,
            reference=d["service_ref"],
            total=u.amount.payload(),
        )
    return result


def ingest(board, submitted):
    inputs, expected = unseal(board, None, PURPOSE, submitted["snapshot"])
    d = validate(READ, board.req, None, dict(inputs, manifest=submitted["manifest"]))
    master, lines, units, checksum, version, overlap, changes = inspect(board, d)
    if expected != version:
        raise Conflict("清单、客户、箱号或单票资料已变化，请重新核对。")
    return save_advice(
        board, d, (master, lines, units, checksum, version, overlap, changes), submitted["evidence"]
    )


def save_advice(board, d, checked, evidence, *, office=False):
    master, lines, units, checksum, _, overlap, changes = checked
    c = manifest.create_master(board, master, evidence=evidence)
    jobs = register_jobs(board, c, lines, d, evidence)
    r = board.add(
        Booking,
        "SB",
        **{
            k: d[k]
            for k in ("shipper", "consignee", "service", "partner", "service_ref", "carrier_ref")
        },
        consol=c,
        partner_space=True,
        slots=len(units),
        relation="agent",
        terms=evidence,
        state="confirmed",
        response=d["confirmation"],
        responded_at=d["at"],
        category=common(j.category for line, j, prev in jobs),
        equipment=common(u.equipment for u in units),
    )
    parts = {}
    for line, j, previous in jobs:
        parts[line.waybill] = board.add(
            SeaPart,
            booking=r,
            shipment=j,
            linked=True,
            previous_ref=previous,
            party_ref=d["service_ref"],
            notes=evidence,
        )
    rows = write_units(board, r, d, units, parts)
    contents = d["manifest"]
    binary = contents.startswith("xlsx:")
    original = board.add(
        OceanAdvice,
        booking=r,
        actor=board.req.member,
        at=d["at"],
        received=d["received"],
        confirmation=d["confirmation"],
        snapshot=booking_data(r),
        checksum=checksum,
        kind="office" if office else "xlsx" if binary else "csv",
        source=base64.b64decode(contents[5:], validate=True) if binary else contents.encode(),
        rows=rows,
        evidence=evidence,
    )
    record_event(
        board.req,
        original,
        "partner_advice",
        r.number,
        reference=r.service_ref,
        checksum=checksum,
        changes=changes,
        duplicates=overlap,
        evidence=evidence,
        master=d["mbl"],
    )
    return r


def original(r):
    return OceanAdvice.objects.defer("source").select_related("actor__user").get(booking=r)


def panel(r):
    if not r.partner_space:
        return None
    o = original(r)
    return group(
        "代理预报依据|Origin pre-alert",
        [
            ("原始主单|Original master", o.snapshot["master"]),
            ("原确认号|Original booking", o.snapshot["reference"]),
            ("代理确认|Confirmation", o.confirmation),
            ("上游订舱确认|Booked", stamp(o.at)),
            ("收到预报|Received", stamp(o.received)),
            ("原船名航次|Original sailing", o.snapshot["vessel"] + " · " + o.snapshot["voyage"]),
            ("核对人|Reviewed by", o.actor.user.username),
            ("核对依据|Evidence", o.evidence),
            (
                "来源|Source",
                label(
                    "机构交接 · 本地映射清单|Office transfer · local mapping"
                    if o.kind == "office"
                    else "原始预报|Original manifest"
                ),
            ),
            ("清单行数|Source rows", len(o.rows)),
            ("SHA-256", o.checksum),
            ("撤销依据|Withdrawal", o.withdrawn),
        ],
    )


def downloads(board, r):
    if not r.partner_space or board.req.member.role not in OPERATIONS:
        return {}
    kind = original(r).kind
    if kind == "office":
        return {"manifest": ("本地映射清单|Local mapping", f"{r.number}-mapping.csv")}
    return {"manifest": ("原预报清单|Original manifest", f"{r.number}-manifest.{kind}")}


def download(board, r, key):
    require(board.req, OPERATIONS)
    if key != "manifest" or not r.partner_space:
        raise Http404
    o = OceanAdvice.objects.get(booking=r)
    binary = bytes(o.source)
    if sha256(binary).hexdigest() != o.checksum:
        raise Conflict("预报原件与登记摘要不符。")
    return (
        binary,
        "text/csv;charset=utf-8"
        if o.kind in ("csv", "office")
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
