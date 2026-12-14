# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review the entire incoming advice, then bind its original sheet and carrier proof."""

import base64
from hashlib import sha256

from django.http import Http404
from django.utils import timezone

from .. import manifest
from ..access import OPERATIONS, Conflict, record_event, require
from ..boards.base import external, group, label, link, note, option, stamp, suggestions, table
from ..boards.forms import area, choice, proof, sheetfile, text, validate
from ..boards.freight import digest
from ..commitments import due
from ..models import Consol
from ..planning import SNAPSHOT, seal, unseal
from . import assembly, partner
from .common import DIRECTIONS, FIELDS, Amount, demand
from .guards import canonical
from .models import AirAdvice, AirBooking, Waybill
from .planner import SCHEDULE

PURPOSE = "air-advice"
LIMIT = 1_400_000
SOURCE = sheetfile(
    "manifest",
    "分单清单 · XLSX / CSV|Manifest · XLSX / CSV",
    LIMIT,
    template=tuple((zh, key) for key, zh in manifest.COLUMNS.items()),
    hint="已有单票填单票号、分单号、客户编号或全名、件数、毛重 kg 和体积 m³。新票补上发收货人、品名、货类、装载单元和数量。直单的运单类型填「直单」，分单号留空。|For existing jobs use shipment, hawb, customer ID or name, pieces, weight in kg and volume in m³. For new jobs also fill shipper, consignee, goods, category, equipment and quantity. Direct jobs use kind direct with no hawb.",
)
READ = [
    choice(
        "direction",
        "业务方向|Flow",
        {k: DIRECTIONS[k] for k in ("import", "transit", "cross_trade")},
        default="import",
    ),
    text("mawb", "外部主单号|Agent MAWB", 24),
    text("carrier", "主单承运人|Issuing carrier", 100),
    text("prealert", "代理预报编号|Pre-alert reference", 160),
    text("origin_agent", "起运代理|Origin agent", 160),
    text("destination_agent", "目的代理|Destination agent", 160),
    *FIELDS,
    SOURCE,
    partner.SECTORS,
    SCHEDULE[0],
    text("product", "运输产品|Product", 60, False),
    area("instructions", "内部操作备注|Handling notes"),
    proof("代理订舱确认回执|Agent booking confirmation", "confirmation"),
]
CONFIRM = [
    SNAPSHOT,
    sheetfile("manifest", SOURCE.label, LIMIT, readonly=True),
    proof("已核实原件及可能重复项的依据|Evidence of original and duplicate review"),
]


def inspect(board, d):
    code = canonical(d["mawb"])
    demand(
        not Consol.objects.filter(workspace=board.ws, mbl=code).exists()
        and not Waybill.objects.filter(workspace=board.ws, code=code).exists(),
        "主单号已登记，请查找原档案或核对号码来源。",
    )
    demand(
        not AirBooking.objects.filter(workspace=board.ws, request_ref=d["prealert"]).exists(),
        "该预报编号已关联订舱，请核对原记录。",
    )
    chain = partner.plan(board, d)
    route = dict(
        origin=chain[0].origin,
        destination=chain[-1].destination,
        direction=d["direction"],
        mode="air",
    )
    checksum, rows = manifest.reconcile(board, d, route, code)
    revision = digest(
        board.ws.time_zone, code, checksum, partner.snapshot(chain), [r.identity() for r in rows]
    )
    return code, route, chain, rows, checksum, revision


def preview(board, d):
    code, route, chain, rows, checksum, revision = inspect(board, d)
    inputs = {k: v for k, v in board.req.data.items() if k != "manifest"}
    token = seal(board, None, PURPOSE, [inputs, revision])
    attachments = table(
        "核对每行|Review each row",
        [
            "原行|Row",
            "运单|AWB",
            "客户|Customer",
            "业务|Job",
            "品名|Goods",
            "件重体积|Freight",
            "可能重复|Similar jobs",
        ],
        [
            [
                r.position,
                r.waybill,
                r.client.name,
                external(r.job, "shipments") if r.job else label("新建|New"),
                r.values.get("goods") or r.job.goods,
                r.amount.show(),
                ", ".join(r.overlaps),
            ]
            for r in rows
        ],
    )
    info = group(
        "预报|Pre-alert",
        [
            ("主单|MAWB", code),
            ("承运人|Issuing carrier", d["carrier"]),
            ("方向|Direction", label(DIRECTIONS[d["direction"]])),
            ("来源|From", d["origin_agent"]),
            ("目的代理|Destination agent", d["destination_agent"]),
            ("预报号|Reference", d["prealert"]),
            ("合计|Total", Amount.of(d).show()),
            ("SHA-256", checksum),
        ],
    )
    new = sum(r.new for r in rows)
    notes = [
        note(
            "代理订舱只作跟踪，不计入本公司舱位。实际收运、起飞、到货和放行仍需逐项核实。|Partner space is tracked separately. Verify acceptance, uplift, arrival and release from actual records."
        )
    ]
    if any(r.overlaps for r in rows):
        notes.append(
            note(
                "发现相似单票。请核实客户和货物，已有业务请在清单填入原单票号。|Check similar shipments. Enter the job number on the manifest to reuse a file.",
                "warning",
            )
        )
    first = chain[0]
    issues = []
    for row in rows:
        j = row.job
        if j and (
            j.ready_on
            and timezone.localdate(first.depart) < j.ready_on
            or due(j)
            and timezone.localdate(chain[-1].arrive) > due(j)
            or j.quote_id
            and j.quote.carrier.casefold() != d["carrier"].casefold()
        ):
            issues.append(j.number)
    if issues:
        names = ", ".join(issues)
        notes.append(
            note(
                [
                    "核实备货、时限或承运人变更 · " + names,
                    "Review readiness, due dates or carrier changes · " + names,
                ],
                "warning",
            )
        )
    return suggestions(
        "import-advice",
        [
            option(
                [code, code],
                [" · ".join(f.code for f in chain)] * 2,
                dict(snapshot=token, manifest=d["manifest"]),
                [info, attachments, partner.schedule(chain)],
                "总数一致|Totals match",
            )
        ],
        [
            f"复用 {len(rows) - new} 票，新增 {new} 票。核对来源后确认。",
            f"Reuse {len(rows) - new} and create {new} shipments. Confirm against the source.",
        ],
        notes,
    )


def ingest(board, submitted):
    inputs, expected = unseal(board, None, PURPOSE, submitted["snapshot"])
    d = validate(READ, board.req, None, dict(inputs, manifest=submitted["manifest"]))
    code, route, chain, rows, checksum, revision = inspect(board, d)
    if expected != revision:
        raise Conflict("清单、客户、原单票或航班已变化，请重新核对。")
    evidence = submitted["evidence"]
    first = chain[0]
    partner.record(board, chain)
    total = Amount.of(d)
    c = assembly.create_master(
        board,
        dict(
            **route,
            carrier=d["carrier"],
            mbl=code,
            vessel=first.aircraft or first.carrier,
            voyage=first.code,
            etd=timezone.localdate(first.depart),
            eta=timezone.localdate(chain[-1].arrive),
        ),
        evidence=evidence,
    )
    ledger = []
    for line in rows:
        job = manifest.join(board, line.job, dict(line.values, consol=c.pk), evidence, new=line.new)
        ledger.append(
            dict(
                row=line.position,
                shipment=job.pk,
                number=job.number,
                new=line.new,
                customer=job.customer_id,
                waybill=line.waybill,
                checked=list(line.overlaps),
            )
        )
    file = board.open(
        None,
        dict(
            consol=c,
            **total.data(),
            **{
                k: d[k]
                for k in (
                    "prealert",
                    "origin_agent",
                    "destination_agent",
                    "product",
                    "instructions",
                )
            },
        ),
    )
    order = assembly.reserve(
        board, file, chain, total, d["min_transfer"], d["prealert"], d["confirmation"], partner=True
    )
    contents = d["manifest"]
    binary = contents.startswith("xlsx:")
    advice = board.add(
        AirAdvice,
        file=file,
        booking=order,
        actor=board.req.member,
        checksum=checksum,
        kind="xlsx" if binary else "csv",
        source=base64.b64decode(contents[5:], validate=True)
        if binary
        else contents.encode("utf-8"),
        rows=ledger,
        evidence=evidence,
        route=partner.snapshot(chain),
    )
    record_event(
        board.req,
        advice,
        "prealert",
        file.number,
        checksum=checksum,
        order=order.number,
        rows=len(rows),
        evidence=evidence,
    )
    return file


def original(file):
    return (
        AirAdvice.objects.filter(file=file)
        .defer("source")
        .select_related("actor__user", "booking")
        .first()
    )


def audit(advice):
    if not advice:
        return None
    return group(
        "收到的代理预报|Incoming pre-alert",
        [
            ("代理订舱|Partner booking", link(advice.booking, "air-bookings")),
            ("登记时间|Recorded", stamp(advice.created_at)),
            ("经办人|Registered by", advice.actor.user.username),
            ("新增单票|Created", sum(v["new"] for v in advice.rows)),
            ("复用单票|Existing", sum(not v["new"] for v in advice.rows)),
            ("原件|Source", advice.kind.upper()),
            ("SHA-256", advice.checksum),
            ("核实依据|Review", advice.evidence),
        ],
    )


def downloads(board, file):
    if board.req.member.role not in OPERATIONS:
        return {}
    if advice := original(file):
        return {"manifest": ("原预报清单|Original manifest", f"{file.number}-advice.{advice.kind}")}
    return {}


def download(board, file, key):
    require(board.req, OPERATIONS)
    if key != "manifest" or not (advice := original(file)):
        raise Http404
    data = bytes(advice.source)
    if sha256(data).hexdigest() != advice.checksum:
        raise Conflict("清单与登记摘要不符，请核对原件。")
    return data, (
        "text/csv;charset=utf-8"
        if advice.kind == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
