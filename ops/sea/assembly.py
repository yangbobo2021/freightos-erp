# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Choose compatible instructions before creating either a consolidation or a booking."""

from collections import Counter

from rest_framework.exceptions import ValidationError

from .. import manifest
from ..access import Conflict, record_event
from ..boards.base import external, group, label, note, option, suggestions, table
from ..boards.forms import (
    Lookup,
    area,
    choice,
    count,
    day,
    flag,
    lines,
    number,
    proof,
    ref,
    text,
    validate,
)
from ..boards.freight import PARTIES, canonical_digest, ensure, lane
from ..commitments import due, shipment_dates
from ..freight import verify_cargo
from ..models import Consol, Shipment, Stage
from ..movement import CONTAINERS, LANE_FIELDS, WATER, Mode
from ..planning import SNAPSHOT, seal, unseal
from . import planning
from .models import Booking
from .service import RELATION, SERVICE

PURPOSE = "ocean-assembly"
WATER_MODES = (Mode.OCEAN, Mode.RIVER, Mode.MULTIMODAL)
SPACE = [
    count("slots", "约定箱位或批次数|Slots or lots", 1, 999, default=1),
    number("max_weight", "每箱或批次可用货重 kg|Payload per slot kg"),
    number("max_volume", "每箱或批次可用体积 m³|Usable volume per slot m³"),
]
REASONS = {
    **planning.REASONS,
    "lines": "货物明细需复核|Check cargo details",
}


def eligible(q, req, r):
    return (
        q.filter(
            stage=Stage.DRAFT,
            consol=None,
            customer__active=True,
            mode__in=WATER_MODES,
            equipment__in=WATER,
        )
        .exclude(sea_parts__active=True)
        .exclude(airhouses__file__state="open")
        .select_related("customer", "quote")
        .prefetch_related("cargo_lines", shipment_dates(req.workspace), "allotments__quota__pool")
    )


READY = Lookup(
    Shipment,
    ("number", "customer_name", "hbl", "goods", "reference", "origin", "destination"),
    lambda j: f"{j.number} · {j.customer_name} · {lane(j)} · {j.equipment} · {j.goods}",
    eligible,
)
SELECT = [
    lines(
        "jobs", "指定单票|Required shipments", [ref("shipment", "委托单票|Shipment", READY)], hi=100
    ),
    text("carrier", "承运人|Carrier", 100),
    text("vessel", "船名|Vessel", 100),
    text("voyage", "航次|Voyage", 40),
    day("cutoff", "截点|Cut-off", False),
    day("etd", "预计开航|ETD"),
    day("eta", "预计到港|ETA"),
    choice(
        "container",
        "拼箱实际箱型|Container for LCL",
        {
            "job": "沿用单票（整箱或非箱货）|Use shipment (FCL or loose)",
            **{code: code for code in CONTAINERS},
        },
        default="job",
    ),
    *SPACE,
    flag("suggest", "同时查找其他可拼单票|Suggest additional jobs", True),
    flag("dedicated", "限定首票客户|Dedicated to first customer"),
]

CONFIRM = [
    SNAPSHOT,
    text("service_ref", "委托参考号|Service request"),
    text("mbl", "主单号（如已分配）|Master bill if assigned", 48, False),
    choice("relation", "受理方式|Relationship", RELATION, default="carrier"),
    ref("partner", "同行或代理|Partner", PARTIES, False),
    text("shipper", "主单发货人|Master shipper", 180),
    text("consignee", "主单收货人|Master consignee", 180),
    area("notes", "作业说明|Instructions"),
    area("variance", "时限或承运人偏差的授权依据|Authority for schedule or carrier variance", 300),
    proof("委托与预配依据|Instructions and planning evidence"),
]


def draft(board, d, jobs):
    first = jobs[0]
    ensure(len({j.pk for j in jobs}) == len(jobs), "请移除重复委托。")
    ensure(len(jobs) == 1 or not any(j.direct for j in jobs), "直单须单独预配。")
    ensure(
        d["etd"] <= d["eta"] and (not d["cutoff"] or d["cutoff"] <= d["etd"]),
        "请核对截点、开航与到港日期顺序。",
    )
    lane = {k: getattr(first, k) for k in LANE_FIELDS}
    c = Consol(
        workspace=board.ws,
        **lane,
        **{k: d[k] for k in ("carrier", "vessel", "voyage", "cutoff", "etd", "eta")},
    )
    service = (
        "lcl" if first.equipment == "LCL" else ("fcl" if first.equipment in CONTAINERS else "loose")
    )
    if service == "lcl":
        ensure(d["container"] in CONTAINERS, "拼箱请明确选择实际箱型。")
        equipment = d["container"]
    else:
        ensure(d["container"] in ("job", first.equipment), "整箱及非箱货请沿用单票装载方式。")
        equipment = first.equipment
    return Booking(
        workspace=board.ws,
        consol=c,
        service=service,
        equipment=equipment,
        category=first.category,
        customer=first.customer if d["dedicated"] else None,
        **{f.key: d[f.key] for f in SPACE},
    )


def review(r, j):
    reason = planning.condition(r, j)
    if reason and reason not in planning.EXCEPTIONS:
        return [reason]
    try:
        verify_cargo(j)
    except ValidationError:
        return ["lines"]
    return list(planning.variances(r, j))


def inspect(r, jobs):
    exceptions = []
    for j in jobs:
        for reason in review(r, j):
            ensure(reason in planning.EXCEPTIONS, f"{j.number} · " + REASONS[reason].split("|")[0])
            exceptions.append((j, reason))
    ensure(planning.total(jobs).fits(r), "指定单票合计超过箱位、重量或体积。")
    return exceptions


def candidates(board, r, jobs):
    room = 100 - len(jobs)
    if not room or jobs[0].direct:
        return [], {}
    pool = (
        READY.query(board.req, None)
        .filter(**{k: getattr(r.consol, k) for k in LANE_FIELDS})
        .exclude(pk__in=[j.pk for j in jobs])
    )
    if r.customer_id:
        pool = pool.filter(customer_id=r.customer_id)
    pool = pool.order_by("ready_on", "pk")
    if pool.count() > 500:
        return [], {"limit": 1}
    available = []
    skipped = Counter()
    base = planning.total(jobs)
    for j in pool:
        reasons = ["direct"] if j.direct else review(r, j)
        if not reasons and not (base + planning.measure(j)).fits(r):
            reasons.append("capacity")
        if reasons:
            skipped[reasons[0]] += 1
        else:
            available.append(j)
    return planning.combinations(r, jobs, available, room), skipped


def snapshot(board, jobs):
    return canonical_digest(
        board.req.member.role,
        [
            (
                j.pk,
                j.version,
                j.customer.version,
                j.quote.version if j.quote_id else None,
                due(j),
                sorted((c.pk, c.version) for c in j.cargo_lines.all()),
                sorted(
                    (a.pk, a.version, a.quota.version, a.quota.pool.version)
                    for a in j.allotments.all()
                ),
            )
            for j in jobs
        ],
    )


def proposal(board, r, core, extra, reasons, how):
    jobs = [*core, *extra]
    c = r.consol
    total = planning.total(jobs)
    token = seal(
        board, None, PURPOSE, [board.req.data, [j.pk for j in extra], snapshot(board, jobs)]
    )
    values = dict(snapshot=token)
    if core[0].direct:
        values.update(shipper=core[0].shipper, consignee=core[0].consignee)
    if len(core) == 1 and core[0].reference:
        values["service_ref"] = core[0].reference
    sections = [
        group(
            "拟建集运与订舱|Proposed consolidation",
            [
                ("航线|Lane", lane(c)),
                ("承运人|Carrier", c.carrier),
                ("船名航次|Sailing", f"{c.vessel} · {c.voyage}"),
                ("截点|Cut-off", c.cutoff),
                ("计划起讫|Planned transit", f"{c.etd} → {c.eta}"),
                ("方式|Service", label(SERVICE[r.service])),
                ("装载|Equipment", f"{r.slots} × {r.equipment}"),
                ("限定客户|Dedicated account", r.customer.name if r.customer_id else ""),
            ],
        ),
        table(
            "单票与承诺|Jobs and commitments",
            [
                "纳入方式|Source",
                "单票|Shipment",
                "客户|Customer",
                "委托参考|Reference",
                "货物|Goods",
                "件数|Packages",
                "毛重 kg|Gross kg",
                "体积 m³|Volume",
                "备货日|Ready",
                "交期|Due",
                "报价承运人|Quoted carrier",
            ],
            [
                [
                    label("指定|Required" if i < len(core) else "建议|Suggested"),
                    external(j, "shipments"),
                    j.customer_name,
                    j.reference,
                    j.goods,
                    j.packages,
                    str(j.weight),
                    str(j.volume),
                    j.ready_on,
                    due(j),
                    j.quote.carrier if j.quote_id else "",
                ]
                for i, j in enumerate(jobs)
            ],
        ),
    ]
    if reasons:
        sections.append(
            table(
                "须核实验收条件|Confirm exceptions",
                ["单票|Job", "原因|Reason"],
                [[j.number, label(REASONS[k], "warning")] for j, k in reasons],
            )
        )
    tag = [f"共 {len(jobs)} 票", f"{len(jobs)} jobs"]
    return option(how, planning.format_load(total, r), values, sections, tag)


def preview(board, d):
    core = [row["shipment"] for row in d["jobs"]]
    r = draft(board, d, core)
    reasons = inspect(r, core)
    alternatives, skipped = candidates(board, r, core) if d["suggest"] else ([], {})
    options = [
        proposal(board, r, core, extra, reasons, planning.STRATEGY[how])
        for how, extra in alternatives
    ]
    options.append(proposal(board, r, core, [], reasons, "仅按指定单票|Required jobs only"))
    notes = []
    for k, n in skipped.items():
        if k == "limit":
            notes.append(
                note(
                    "同线候选超过 500 票，未进行增配。请限定客户。|Over 500 candidates. Restrict by customer for additional suggestions.",
                    "warning",
                )
            )
            continue
        zh, en = REASONS[k].split("|")
        notes.append(note([f"未推荐 {n} 票 · {zh}", f"Skipped {n} · {en}"]))
    return suggestions(
        "assemble",
        options,
        "预配只建立草稿，并不向承运人申请或占用舱位。请核对实际装载能力及主单委托。|Creates a draft only. Verify actual capacity and master instructions. No carrier booking is requested or held.",
        notes,
    )


def assemble(board, d):
    raw, extra_ids, expected = unseal(board, None, PURPOSE, d["snapshot"])
    selected = validate(SELECT, board.req, None, raw)
    core = [row["shipment"] for row in selected["jobs"]]
    index = {j.pk: j for j in READY.query(board.req, None).filter(pk__in=extra_ids)}
    jobs = [*core, *[index[pk] for pk in extra_ids if pk in index]]
    if snapshot(board, jobs) != expected:
        raise Conflict("单票、配额、货物或成交资料已变化，请重新核对预配。")
    r = draft(board, selected, jobs)
    reasons = inspect(r, jobs)
    ensure(not reasons or d["variance"], "请填写交期、备货或承运人偏差的授权依据。")
    ensure(
        not Booking.objects.filter(workspace=board.ws, service_ref=d["service_ref"]).exists(),
        "该订舱委托参考号已使用。",
    )
    c = r.consol
    data = {k: getattr(c, k) for k in (*LANE_FIELDS, "carrier", "vessel", "voyage")}
    for k in ("cutoff", "etd", "eta"):
        data[k] = getattr(c, k).isoformat() if getattr(c, k) else None
    master = manifest.create_master(board, dict(data, mbl=d["mbl"]), evidence=d["evidence"])
    booking = board.new(
        None,
        dict(
            consol=master,
            customer=r.customer,
            service=r.service,
            equipment=r.equipment,
            category=r.category,
            **{k: selected[k] for k in ("slots", "max_weight", "max_volume")},
            **{
                k: d[k]
                for k in ("shipper", "consignee", "service_ref", "relation", "partner", "notes")
            },
            terms=d["evidence"],
        ),
    )
    planning.attach(
        board,
        booking,
        dict(
            items=[dict(shipment=j, party_ref=j.reference) for j in jobs],
            snapshot="",
            evidence=d["evidence"],
            variance=d["variance"],
        ),
    )
    record_event(
        board.req,
        booking,
        "ocean_assembly",
        booking.number,
        master=master.number,
        selected=[j.number for j in core],
        suggested=[j.number for j in jobs[len(core) :]],
        exceptions=[(j.number, k) for j, k in reasons],
        variance=d["variance"],
        evidence=d["evidence"],
    )
    return booking
