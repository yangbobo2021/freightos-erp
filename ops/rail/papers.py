# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rail consignment facts, applicability evidence and prior accepted examples."""

from collections import Counter
from types import SimpleNamespace

from ..boards.base import group, link, note, option, suggestions, table
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..planning import seal
from ..recall import neighbours
from . import common as c
from .models import RailCall, RailIncidentHop, RailLoad, RailNote, RailStation

PROFILES = {
    "cn": "中国境内|China domestic",
    "cim": "CIM",
    "smgs": "SMGS",
    "joint": "CIM/SMGS 共同运单|Common CIM/SMGS",
    "na": "北美承运约定|North American instructions",
    "local": "其他当地约定|Other local terms",
}
MEDIUM = {"paper": "纸质|Paper", "electronic": "电子|Electronic"}
STATES = {
    "draft": "待核对|Draft",
    "verified": "已核对|Reviewed",
    "accepted": "已签认|Accepted",
    "rejected": "已退回|Rejected",
    "void": "已撤销|Withdrawn",
}
LIVE = ("draft", "verified", "accepted")
CIM = {"cim", "joint"}
SMGS = {"smgs", "joint"}
PURPOSE = "rail-consignment"
PROPOSALS = ("consignor_address", "consignee_address", "carrier_address")


def call_fact(s):
    return dict(
        key=s.pk,
        place=s.place,
        network=s.network,
        name=s.name,
        code=s.code,
        yard=s.yard,
        operator=s.operator.name,
    )


def dimensions(r, selection):
    return dict(
        plan=r.plans.get(state__in=("active", "moving")).pk,
        first=selection["first"],
        last=selection["last"],
        lots=sorted(v.pk for v in c.picked(selection["lots"], "lot")),
        prior=selection["prior"].pk if selection["prior"] else None,
        replaces=selection["replaces"].pk if selection["replaces"] else None,
        boundary=selection["boundary"].pk if selection["boundary"] else None,
        profile=selection["profile"],
    )


def cover(r, scope, current=None):
    plan = r.plans.filter(pk=scope["plan"], state__in=("active", "moving")).first()
    ensure(plan, "原配载已变，请重新核实。")
    lo = scope["first"]
    hi = scope["last"] or plan.hops.count()
    profile = scope["profile"]
    ensure(1 <= lo <= hi <= plan.hops.count(), "请按配载分段顺序确认起止。")
    hops = list(
        plan.hops.filter(seq__range=(lo, hi)).select_related("train__carrier", "first", "last")
    )
    ids = scope["lots"] or list(r.lots.filter(reason="").values_list("pk", flat=True))
    ensure(len(ids) == len(set(ids)) and ids, "货批缺失或重复。")
    loads = list(
        RailLoad.objects.filter(hop__in=hops, lot_id__in=ids)
        .exclude(state="void")
        .select_related("slot__wagon__owner", "lot__box", "hop")
        .prefetch_related("lot__parts")
        .order_by("hop__seq", "slot__position", "lot__mark")
    )
    ensure(len(loads) == len(ids) * (hi - lo + 1), "配载明细与运单覆盖范围不符。")
    if current is None:
        ensure(all(x.state == "planned" for x in loads), "该段已开始执行。")
        ensure(
            not RailNote.objects.filter(
                plan=plan, coverage__active=True, coverage__load__in=loads
            ).exists(),
            "部分货批已由另一份运单覆盖。",
        )
    else:
        actual = set(current.coverage.filter(active=True).values_list("load_id", flat=True))
        ensure(actual == {x.pk for x in loads}, "运单覆盖已变化。")
    # A confirmed change of service is an addendum to the original contract.
    original = {}
    for item in (
        RailIncidentHop.objects.filter(hop__in=hops, issue__state="rerouted")
        .select_related("first", "last", "issue__train__carrier")
        .order_by("pk")
    ):
        original.setdefault(item.hop_id, item)
    for h in hops:
        if entry := original.get(h.pk):
            h.train, h.first, h.last = entry.issue.train, entry.first, entry.last
    points = {}
    for call in RailCall.objects.filter(train_id__in=[h.train_id for h in hops]).select_related(
        "station__operator"
    ):
        points[call.train_id, call.seq] = call.station
    sequence = []
    services = []
    for h in hops:
        stations = [points[h.train_id, i] for i in range(h.first.seq, h.last.seq + 1)]
        if sequence:
            ensure(sequence[-1] == stations[0], "铁路运单区间不连续。")
        sequence.extend(stations[1:] if sequence else stations)
        services.append(
            dict(
                seq=h.seq,
                train=h.train.number,
                service=h.train.service,
                carrier=h.train.carrier.name,
                carrier_id=h.train.carrier_id,
                origin=stations[0].code,
                destination=stations[-1].code,
                departure=c.here(stations[0], h.first.end),
                arrival=c.here(stations[-1], h.last.start),
            )
        )
    prior = plan.notes.filter(pk=scope["prior"], state="accepted").first()
    old = RailNote.objects.filter(
        pk=scope["replaces"], plan__order=r, state__in=("rejected", "void")
    ).first()
    ensure(not scope["replaces"] or old, "原单尚未解除。")
    if old and current is None:
        ensure(not hasattr(old, "replacement"), "该版已有后继，请从新版继续。")
    boundary = RailStation.objects.filter(workspace=r.workspace, pk=scope["boundary"]).first()
    if lo == 1:
        ensure(not scope["prior"], "首段无需重办前单。")
    else:
        ensure(
            prior and prior.last == lo - 1 and "interchange" in sequence[0].services,
            "请指定连续且已签认的前单和获准交接站。",
        )
        previously = set(prior.coverage.filter(active=True).values_list("load__lot_id", flat=True))
        ensure(set(ids) <= previously, "前单没有覆盖所选货批。")
    if profile == "joint":
        ensure(
            boundary and boundary in sequence[1:-1] and "interchange" in boundary.services,
            "共同运单须指定线路上可交接的中间转换站。",
        )
    else:
        ensure(not boundary, "仅共同运单在同一份运单内指定转换站。")
    countries = {s.place[:2] for s in sequence}
    ensure(profile != "cn" or countries == {"CN"}, "境内约定仅用于中国境内区段。")
    ensure(profile != "na" or countries <= {"US", "CA", "MX"}, "请核对北美所涉地区。")
    job = r.shipment
    ensure(job.shipper.strip() and job.consignee.strip(), "请先在单票核实收发货人。")
    cargo = {}
    wagons = []
    for x in loads:
        lot = x.lot
        w = x.slot.wagon
        ensure(not w.held and w.owner.active, "车皮已停用，请核对配载。")
        ensure(
            not lot.box_id or (not lot.box.returned and lot.box.seal == lot.seal),
            "请核实承运货柜及封志。",
        )
        if lot.pk not in cargo:
            for part in sorted(lot.parts.all(), key=lambda v: v.pk):
                cargo.setdefault(lot.pk, []).append(
                    dict(
                        part=part.pk,
                        mark=lot.mark,
                        goods=part.goods,
                        packing=part.packing,
                        pieces=part.packages,
                        kg=num(part.weight),
                        cube=num(part.volume),
                        category=part.category,
                    )
                )
        wagons.append(
            dict(
                load=x.pk,
                leg=x.hop.seq,
                mark=lot.mark,
                vehicle=w.serial,
                identity=w.identity,
                kind=w.kind,
                model=w.model,
                payload=num(w.payload),
                owner=w.owner.name,
                tenure=w.tenure,
                container=lot.box.code if lot.box_id else "",
                size=job.equipment if lot.box_id else "",
                tare=num(lot.tare),
                seal=lot.seal,
                kg=num(lot.gross),
            )
        )
    facts = dict(
        job=job.number,
        customer=job.customer_name,
        shipper=job.shipper,
        consignee=job.consignee,
        carrier=r.operator.name,
        order=r.number,
        booking=r.booking,
        plan=plan.number,
        requested=r.instructions,
        deadline=c.here(r.destination, r.deadline),
        scope=scope,
        first=lo,
        last=hi,
        origin=call_fact(sequence[0]),
        destination=call_fact(sequence[-1]),
        boundary=call_fact(boundary) if boundary else None,
        prior=prior.reference if prior else "",
        route=[call_fact(s) for s in sequence],
        services=services,
        cargo=[row for key in sorted(cargo) for row in cargo[key]],
        wagons=wagons,
    )
    return SimpleNamespace(
        plan=plan, prior=prior, old=old, boundary=boundary, loads=loads, facts=facts
    )


def query(facts, **attrs):
    return SimpleNamespace(
        subject=facts["shipper"] + " " + facts["consignee"],
        body=" ".join(
            [
                facts["origin"]["name"],
                facts["destination"]["name"],
                facts["carrier"],
                *(p["goods"] for p in facts["cargo"]),
            ]
        ),
        **attrs,
    )


def learn(r, facts):
    history = RailNote.objects.filter(
        workspace=r.workspace,
        issuer=r.operator,
        state="accepted",
        plan__order__shipment__customer_id=r.shipment.customer_id,
        profile=facts["scope"]["profile"],
    ).exclude(plan__order=r)
    prev = [
        query(b.facts, source=b)
        for b in history.order_by("-accepted_at", "-pk")[:200]
        if all(b.facts[k].casefold() == facts[k].casefold() for k in ("shipper", "consignee"))
    ]
    top = [
        (x.source, round(score, 4)) for x, score in neighbours(query(facts), prev) if score >= 0.73
    ][:5]
    proposed = {}
    if top:
        for k in PROPOSALS:
            values = Counter(n.terms[k] for n, _ in top if n.terms.get(k))
            if values:
                value, n = values.most_common(1)[0]
                if n * 2 > len(top):
                    proposed[k] = value
    if r.operator.address:
        proposed["carrier_address"] = r.operator.address
    return top, proposed


def base_evidence(r, scope):
    result = cover(r, scope)
    nearby, values = learn(r, result.facts)
    evidence = dict(history=[[n.number, score] for n, score in nearby], addresses=values)
    return result, nearby, evidence


def header(facts):
    return group(
        "来源和当事人|Source and parties",
        [
            ("单票|Shipment", facts["job"]),
            ("受理号|Booking", facts["booking"]),
            ("托运人|Consignor", facts["shipper"]),
            ("收货人|Consignee", facts["consignee"]),
            ("合同承运人|Contractual carrier", facts["carrier"]),
            ("发站|From", facts["origin"]["name"]),
            ("到站|To", facts["destination"]["name"]),
            ("重办前单|Earlier note", facts["prior"]),
            ("转换站|Transition", facts["boundary"]["name"] if facts["boundary"] else ""),
        ],
    )


def lists(facts, codes=None):
    codes = codes or {}
    return [
        table(
            "货物清单|Goods",
            [
                "标记|Mark",
                "货物|Goods",
                "编码|Code",
                "包装|Packaging",
                "件数|Packages",
                "毛重 kg|Weight kg",
                "体积 m³|Volume m³",
            ],
            [
                [
                    x["mark"],
                    x["goods"],
                    codes.get(str(x["part"]), ""),
                    x["packing"],
                    x["pieces"],
                    x["kg"],
                    x["cube"],
                ]
                for x in facts["cargo"]
            ],
        ),
        table(
            "车箱清单|Wagons and containers",
            [
                "段|Leg",
                "批次|Mark",
                "车号|Wagon",
                "车型|Model",
                "标载 kg|Payload kg",
                "所有人|Owner",
                "箱型|Size",
                "箱号|Box",
                "箱重 kg|Tare kg",
                "封志|Seal",
            ],
            [
                [
                    x["leg"],
                    x["mark"],
                    x["vehicle"],
                    x["model"],
                    x["payload"],
                    x["owner"],
                    x["size"],
                    x["container"],
                    x["tare"],
                    x["seal"],
                ]
                for x in facts["wagons"]
            ],
        ),
    ]


def suggest(board, r, d):
    scope = dimensions(r, d)
    result, nearby, evidence = base_evidence(r, scope)
    controls = seal(
        board, r, PURPOSE, dict(scope=scope, digest=canonical_digest(result.facts, evidence))
    )
    values = dict(snapshot=controls, **evidence["addresses"])
    details = [header(result.facts), *lists(result.facts)]
    if nearby:
        details.append(
            table(
                "参考过往签认|Previous accepted notes",
                ["运单|Note", "文本相似度|Text similarity"],
                [[link(x, c.NOTES), f"{score:.1%}"] for x, score in nearby],
            )
        )
    if scope["profile"] in SMGS | {"na"}:
        values["codes"] = [dict(part=x["part"]) for x in result.facts["cargo"]]
    return suggestions(
        "prepare-" + scope["profile"],
        [
            option(
                PROFILES[scope["profile"]],
                "按配载生成车箱及货物清单。请核实地址与适用范围。|Based on the allocation. Verify addresses and scope.",
                values,
                details,
            )
        ],
        "收发双方和客户相同时参考本公司已签认的相似运单。|Address hints use accepted notes for matching parties and customer.",
        [
            note(
                "不推定适用规则、货物编码或签章。请按承运合同和现行规定复核。|Verify legal scope, codes and signatures with the carrier."
            )
        ],
    )
