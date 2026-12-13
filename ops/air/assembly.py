# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Combine confirmed instructions into a carrier request without re-keying jobs."""

from copy import copy
from datetime import date, datetime, time, timedelta

from django.db.models import Prefetch
from django.utils import timezone

from ..access import Conflict, next_number, record_event
from ..boards.base import external, group, label, note, option, suggestions, table
from ..boards.forms import Lookup, area, code, count, flag, instant, lines, proof, ref, text
from ..freight import verify_cargo
from ..models import CargoLine, Shipment, Stage
from ..planning import SNAPSHOT, seal, unseal
from .common import DIRECTIONS, Amount, demand, lane, local_time
from .models import Flight, Waybill
from .planner import SCHEDULE, SEARCH, build, choices_for, feasible, itinerary_rows, revision
from .stock import Waybills

PURPOSE = "air-assembly"


def eligible(q, req, obj):
    return (
        q.filter(mode="air", stage=Stage.DRAFT, consol=None)
        .select_related("quote")
        .prefetch_related(Prefetch("cargo_lines", queryset=CargoLine.objects.order_by("pk")))
    )


READY = Lookup(
    Shipment,
    ("number", "reference", "hbl", "goods", "customer_name", "origin", "destination"),
    lambda j: (
        f"{j.number} · {j.customer_name} · {lane(j.origin, j.destination)} · {j.hbl or j.reference}"
    ),
    eligible,
)
AVAILABLE = Lookup(
    Waybill,
    ("carrier", "code", "supply"),
    lambda a: f"{a.code} · {a.carrier}",
    {"state": "available"},
)
SELECT = [
    lines(
        "jobs",
        "同一航线的空运单票|Air shipments on one lane",
        [
            ref("shipment", "单票|Shipment", READY),
            code("house", "分单号|HAWB", 48, False),
            count("pieces", "补缺件数|Missing pieces", required=False),
            flag("direct", "直单|Direct AWB"),
        ],
        hi=60,
        hint="原有单号、件数自动沿用。拼货每票须有分单号，直单请单独申请。|Existing house numbers and pieces carry over. Use one HAWB per job or a single direct shipment.",
    ),
    instant("earliest", "最早起飞|Earliest departure", False),
    instant("latest", "最晚到达|Latest arrival", False),
    *SEARCH[2:],
    SCHEDULE[0],
]
OPEN = [
    SNAPSHOT,
    text("carrier", "主单承运人|Issuing carrier", 100),
    ref("stock", "领用库存号码|Assign from AWB stock", AVAILABLE, False),
    text("external", "或填写外部主单号|Or use an external MAWB", 24, False),
    text("request_ref", "对外申请编号|Space request reference", 160),
    text("origin_agent", "起运代理|Origin agent", 160),
    text("destination_agent", "目的代理|Destination agent", 160),
    text("prealert", "委托或预报号|Instruction or pre-alert", 160),
    text("product", "运输产品|Product", 60, False),
    area("instructions", "操作备注|Handling remarks"),
    area(
        "deviation",
        "与时限或报价承运人不符时的核实依据|Evidence for a deadline or carrier change",
        300,
    ),
    proof("主单总数及申请核对依据|Master totals and request evidence"),
]


def deadline(j):
    if j.quote_id and (value := j.quote.timing.get("requested")):
        return date.fromisoformat(value)


def quoted_carriers(rows):
    return sorted(
        {r["shipment"].quote.carrier for r in rows if r["shipment"].quote_id}, key=str.casefold
    )


def first_ready(rows):
    return max((r["shipment"].ready_on for r in rows if r["shipment"].ready_on), default=None)


def job_parts(rows):
    target = rows[0]["shipment"]
    total = Amount()
    selected = set()
    labels = set()
    for r in rows:
        j = r["shipment"]
        demand(j.pk not in selected, "同一单票请只选一次。")
        selected.add(j.pk)
        demand(
            (j.origin, j.destination, j.direction)
            == (target.origin, target.destination, target.direction),
            "只能组合机场、方向相同的单票。",
        )
        demand(not j.hbl or not r["house"] or j.hbl == r["house"], f"{j.number} 分单号与单票不符。")
        demand(
            not j.packages or not r["pieces"] or j.packages == r["pieces"],
            f"{j.number} 件数与单票不符。",
        )
        r["direct"] = r["direct"] or j.direct
        r["house"] = r["house"] or j.hbl
        r["pieces"] = j.packages or r["pieces"]
        demand(
            r["pieces"] and j.weight and j.volume and j.goods,
            f"{j.number} 请先核实品名、件数、重量及体积。",
        )
        demand(
            (r["direct"] and len(rows) == 1 and not r["house"])
            or (not r["direct"] and r["house"] and r["house"] not in labels),
            "直单须独立且没有分单号，拼单须有不重复的分单号。",
        )
        labels.add(r["house"])
        check = copy(j)
        check.packages = r["pieces"]
        verify_cargo(check)
        total += Amount(r["pieces"], j.weight, j.volume)
    demand(
        total.pieces <= 100000000 and max(total.weight, total.volume) < 10**10,
        "汇总件重超出航空主单范围，请拆分办理。",
    )
    return total


def capture(rows):
    return [
        dict(
            id=j.pk,
            version=j.version,
            direct=r["direct"],
            pieces=r["pieces"],
            house=r["house"],
            quote=j.quote.version if j.quote_id else None,
            cargo=[[x.pk, x.version] for x in j.cargo_lines.all()],
        )
        for r in rows
        for j in (r["shipment"],)
    ]


def retrieve(board, saved):
    q = READY.query(board.req, None).filter(pk__in=[r["id"] for r in saved])
    index = {j.pk: j for j in q}
    rows = [
        dict(shipment=index[s["id"]], direct=s["direct"], pieces=s["pieces"], house=s["house"])
        for s in saved
        if s["id"] in index
    ]
    if capture(rows) != saved:
        raise Conflict("所选单票、货物或成交资料已变化，请重新配舱。")
    return rows


def house_table(rows):
    return table(
        "主单货物来源|Included shipments",
        [
            "单票|Shipment",
            "客户|Customer",
            "运单|AWB",
            "品名|Goods",
            "件重体积|Freight",
            "客户要求|Requested",
            "报价承运人|Quoted carrier",
        ],
        [
            [
                external(j, "shipments"),
                j.customer_name,
                r["house"] or label("直单|Direct"),
                j.goods,
                Amount(r["pieces"], j.weight, j.volume).show(),
                str(deadline(j) or ""),
                j.quote.carrier if j.quote_id else "",
            ]
            for r in rows
            for j in (r["shipment"],)
        ],
    )


def departure_window(d, ready):
    now = timezone.now()
    start = d["earliest"] or now
    if ready:
        start = max(start, timezone.make_aware(datetime.combine(ready, time.min)))
    return {
        **d,
        "recorded": False,
        "earliest": start,
        "latest": d["latest"] or start + timedelta(days=14),
    }


def propose(board, d):
    rows = d["jobs"]
    total = job_parts(rows)
    j = rows[0]["shipment"]
    ready = first_ready(rows)
    window = departure_window(d, ready)
    promised = min((day for r in rows if (day := deadline(r["shipment"]))), default=None)
    carriers = quoted_carriers(rows)
    names = {c.casefold() for c in carriers}

    def rank(chain):
        late = bool(promised and timezone.localdate(chain[-1].arrive) > promised)
        mismatch = bool(names and chain[0].carrier.casefold() not in names)
        return late, mismatch

    found, buffer, excluded = choices_for(
        board.ws, j.origin, j.destination, total, window, prefer=rank, ready=ready
    )
    picks = []
    base = dict(jobs=capture(rows), minutes=d["min_transfer"], zone=board.ws.time_zone)
    for i, chain in enumerate(found[:8]):
        current = chain[0].carrier
        arrive = timezone.localdate(chain[-1].arrive)
        late, other = rank(chain)
        margin = buffer(chain)
        payload = {**base, "ids": [f.pk for f in chain], "revision": revision(chain, None)}
        details = group(
            "全程核对|Full journey",
            [
                ("方向|Direction", label(DIRECTIONS[j.direction])),
                ("出发地点|Origin", j.origin),
                ("目的地点|Destination", j.destination),
                ("最晚备妥|Ready by", str(ready or "")),
                ("总计|Total", total.show()),
                ("到达业务日|Arrival date", str(arrive) + " · " + board.ws.time_zone),
                (
                    "最紧衔接余量|Least connection slack",
                    f"{margin} min" if margin is not None else "—",
                ),
            ],
        )
        reasons = []
        if late:
            reasons.append(("晚于客户要求", "After requested date"))
        if other or len(names) > 1:
            reasons.append(("核实主单承运人", "Verify issuing carrier"))
        if not reasons:
            reasons = [("优先方案", "Top match") if not i else ("可选", "Alternative")]
        picks.append(
            option(
                " → ".join(f.code for f in chain),
                [
                    f"{lane(j.origin, j.destination)} · {local_time(chain[-1].arrive, j.destination)} · {current}"
                ]
                * 2,
                {"snapshot": seal(board, None, PURPOSE, payload), "carrier": current},
                [details, itinerary_rows(chain), house_table(rows)],
                [" · ".join(r[k] for r in reasons) for k in range(2)],
            )
        )
    info = [
        f"{len(rows)} 票 · {total.show()}。优先满足时限和报价承运人，按所选偏好排序。可行 {len(found)} 条，展示 {len(picks)} 条。",
        f"{len(rows)} jobs · {total.show()}. Target date and quoted carrier first, then your preference. Showing {len(picks)} of {len(found)} feasible routes.",
    ]
    notes = []
    if not picks:
        notes = [
            note(
                [
                    f"当前窗口内，已截止 {excluded['cutoff']} 段、早于备妥 {excluded['ready']} 段、容量不足 {excluded['capacity']} 段。可调整时间或分开办理。",
                    f"Window excludes {excluded['cutoff']} closed, {excluded['ready']} before ready and {excluded['capacity']} below capacity. Adjust the window or split the shipment.",
                ],
                "warning",
            ),
            note("登记实际可用航班及舱位|Record available flights and space", to="/work/flights"),
        ]
    return suggestions("assemble", picks, info, notes)


def recover_flights(board, ticket):
    index = (
        Flight.objects.filter(workspace=board.ws, pk__in=ticket["ids"])
        .prefetch_related("hops__booking")
        .in_bulk()
    )
    chain = [index[pk] for pk in ticket["ids"] if pk in index]
    if board.ws.time_zone != ticket["zone"] or revision(chain, None) != ticket["revision"]:
        raise Conflict("航班、余量或业务时区已变化，请重新核对。")
    return chain


def create_master(board, data, stock=None, evidence=""):
    from ..transport import ConsolSerializer

    form = ConsolSerializer(data=data, context={"request": board.req})
    form.is_valid(raise_exception=True)
    c = form.save(workspace=board.ws, number=next_number(board.ws, "M"))
    record_event(board.req, c, "create", source=board.slug, evidence=evidence)
    if stock:
        Waybills(board.req).issue(stock, dict(consol=c, evidence=evidence))
        record_event(board.req, stock, "issue", stock.code, consol=c.number, evidence=evidence)
    return c


def join(board, job, attrs, evidence, *, new=False):
    from ..transport import ShipmentSerializer

    form = ShipmentSerializer(job, data=attrs, partial=not new, context={"request": board.req})
    form.is_valid(raise_exception=True)
    result = (
        form.save(workspace=board.ws, number=next_number(board.ws, "S"), owner=board.req.member)
        if new
        else form.save(version=job.version + 1)
    )
    record_event(
        board.req,
        result,
        "air_assembly",
        source=board.slug,
        evidence=evidence,
        created=new,
        consol=result.consol.number,
        hbl=result.hbl,
        pieces=result.packages,
        direct=result.direct,
    )
    if new:
        from ..workflow import trigger

        trigger(board.req, result, timezone.localdate())
    return result


def reserve(board, file, chain, total, minutes, request_ref, confirmation="", *, partner=False):
    order = build(
        board,
        file,
        dict(
            allocations=[
                dict(house=h.pk, **Amount.of(h).data()) for h in file.houses.order_by("pk")
            ],
            flights=[dict(flight=f) for f in chain],
            snapshot=revision(chain, None),
            min_transfer=minutes,
            request_ref=request_ref,
            confirmation=confirmation,
            recorded=bool(confirmation),
        ),
        partner=partner,
    )
    demand(Amount.of(order) == total, "申请总量与主单不符。")
    return order


def assemble(board, d):
    ticket = unseal(board, None, PURPOSE, d["snapshot"])
    rows = retrieve(board, ticket["jobs"])
    j = rows[0]["shipment"]
    total = job_parts(rows)
    minutes = ticket["minutes"]
    chain = recover_flights(board, ticket)
    feasible(chain, j.origin, j.destination, total, minutes)
    first = chain[0]
    ready = first_ready(rows)
    demand(not ready or timezone.localdate(first.cutoff) >= ready, "首程截止早于备妥日期。")
    eta = timezone.localdate(chain[-1].arrive)
    late = any(deadline(r["shipment"]) and eta > deadline(r["shipment"]) for r in rows)
    changed = any(c.casefold() != d["carrier"].casefold() for c in quoted_carriers(rows))
    demand(
        not (late or changed) or d["deviation"],
        "晚于要求或变更主单承运人，须记录与客户核实的依据。",
    )
    demand(
        bool(d["stock"]) != bool(d["external"]), "请选择库存或输入外部号码，两种来源只能选一项。"
    )
    c = create_master(
        board,
        dict(
            mode="air",
            direction=j.direction,
            origin=j.origin,
            destination=j.destination,
            etd=timezone.localdate(first.depart),
            eta=eta,
            cutoff=timezone.localdate(first.cutoff),
            vessel=first.aircraft,
            voyage=first.code,
            carrier=d["carrier"],
            mbl=d["external"],
        ),
        d["stock"],
        d["evidence"],
    )
    for row in rows:
        join(
            board,
            row["shipment"],
            dict(consol=c.pk, hbl=row["house"], direct=row["direct"], packages=row["pieces"]),
            d["evidence"],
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
    order = reserve(board, file, chain, total, minutes, d["request_ref"])
    record_event(
        board.req,
        file,
        "assemble_request",
        evidence=d["evidence"],
        deviation=d["deviation"],
        order=order.number,
        flights=[f.number for f in chain],
        jobs=[r["shipment"].number for r in rows],
    )
    return file
