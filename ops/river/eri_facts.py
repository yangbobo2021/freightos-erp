# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Port submissions draw on the same calls, vessels and actual cargo as dispatch."""

import re

from django.db.models import Exists, OuterRef

from ..boards.freight import ensure
from ..movement import Category
from . import changes, fleet, orders, quays, rotations, variances
from . import common as c
from .models import RiverLoad, RiverRecovery, RiverVariance

VOY = "erivoy"
NOT = "erinot"
RSP = "erirsp"
MESSAGES = {VOY: "航次计划 ERIVOY|Voyage plan ERIVOY", NOT: "货物通报 ERINOT|Goods report ERINOT"}
USAGES = {"test": "测试|Test", "live": "正式|Live"}
FUNCTIONS = {"9": "新报|Original", "5": "变更|Replacement", "1": "取消|Cancellation"}
REASONS = {
    "CAM": "原申报错误|Mistake",
    "CAO": "运输取消|No transport",
    "CAV": "目的地改变|Destination changed",
    "CHD": "到达时间改变|Arrival time changed",
}
IN_FLIGHT = ("draft", "approved", "sent")
DIMS = ("length", "width", "draught", "tonnage")
CHANNEL = ("message", "section", "usage", "receiver")


def channel(data):
    return {k: data[k] for k in CHANNEL}


def sequence(run, data):
    items = run.reports.filter(**channel(data))
    ensure(not items.filter(state__in=IN_FLIGHT).exists(), "已有待审、待发或待回执报文。")
    previous = items.filter(state="accepted").first()
    ensure(not previous or previous.sender == data["sender"], "变更和取消需沿用原发件人。")
    ensure(
        (data["function"] == "9") == (previous is None),
        "请检查新报、变更或取消与当前生效报文的关系。",
    )
    return previous, items.count() + 1


def point(x):
    return dict(
        seq=x.seq,
        code=x.terminal.code,
        locode=x.terminal.place,
        ris=x.terminal.ris,
        visit=x.visit,
        start=x.start.isoformat(),
        end=x.end.isoformat(),
        arrived=x.arrived.isoformat() if x.arrived else "",
        departed=x.departed.isoformat() if x.departed else "",
    )


def goods(run, section, prior):
    rows = (
        RiverLoad.objects.filter(
            active=True, hop__run=run, hop__first__seq__lte=section, hop__last__seq__gt=section
        )
        .select_related(
            "vessel",
            "hop__first__terminal",
            "hop__last__terminal",
            "lot__order__shipment",
            "lot__owner",
            "lot__box",
        )
        .annotate(
            disrupted=Exists(
                RiverRecovery.objects.filter(
                    order_id=OuterRef("lot__order_id"), state__in=["draft", "active"]
                )
            ),
            disputed=Exists(
                RiverVariance.objects.filter(
                    load__lot_id=OuterRef("lot_id"), state__in=["draft", "active"]
                )
            ),
        )
        .order_by("lot_id")[:100]
    )
    numbers = dict(prior.facts["sequences"]) if prior else {}
    latest = max(numbers.values(), default=0)
    result = []
    for load in rows:
        x = load.lot
        order = x.order
        j = order.shipment
        ensure(not load.disrupted and not load.disputed, "请先解决待审货差与改配。")
        ensure(
            order.state in ("planned", "moving")
            and load.state in ("reserved", "loaded")
            and order.operator_id == run.formation.operator_id,
            "配载已失效。",
        )
        ensure(
            not ({Category.HAZARDOUS, Category.LIQUID, Category.SPECIAL} & set(x.categories))
            and order.service != "liquid",
            "此通报模板不覆盖危险品、液体及其他专项申报。",
        )
        orders.check_unit(x)
        if str(x.pk) not in numbers:
            latest += 1
            numbers[str(x.pk)] = latest
        desc = "EMPTY CONTAINER" if not j else j.goods
        ensure(desc and len(desc) <= 70, "请核实不超过 70 字符的货物描述。")
        pcs, kg, seal = variances.actual(x)
        cargo = kg - x.tare - x.extras
        ensure(all(k == int(k) for k in (kg, cargo)), "ERI 仅接受整公斤，请先核对原始重量。")
        ensure(pcs or not j, "全损货批不可作为在运货物申报。")
        result.append(
            dict(
                seq=numbers[str(x.pk)],
                mark=x.mark,
                order=order.number,
                cargo=desc,
                original=x.pk,
                booking=order.booking,
                kg=int(kg),
                contents=int(cargo),
                pieces=pcs,
                seal=seal,
                equipment=x.equipment,
                box=x.code,
                vessel=load.vessel.serial,
                pickup=point(load.hop.first),
                drop=point(load.hop.last),
            )
        )
    ensure(
        1 <= len(result) <= 99 and latest <= 9999, "此航段须有 1 至 99 项有效配载，并核实批次序号。"
    )
    return sorted(result, key=lambda x: x["seq"]), numbers


def collect(run, data, previous):
    voy = data["message"] == VOY
    seq = data["section"]
    if data["function"] == "1":
        return previous.facts
    changes.open_run(run)
    ensure(run.state in ("booked", "moving"), "请核实已确认的在用航次。")
    calls = list(rotations.current(run))
    ensure(
        1 <= seq < len(calls) and (not voy or seq == 1),
        "航次计划从第 1 站开始，货物通报填写航段起站序号。",
    )
    ensure(voy or calls[seq - 1].state in ("accepted", "arrived"), "请核实尚未离泊的通报航段。")
    ensure(len(run.voyage) <= 17, "ERI 航次号不超过 17 位。")
    for x in calls:
        if x.state != "departed":
            quays.available(x.window)
        if voy:
            ensure(
                re.fullmatch("[A-Z0-9]{20}", x.terminal.ris)
                and x.terminal.ris.startswith(x.terminal.place),
                f"{x.terminal.code} · 请核实与港口匹配的 20 位 ISRS 代码。",
            )
    boats = fleet.usable_set(
        run.formation,
        c.local(calls[0].terminal, run.start).date(),
        c.local(calls[-1].terminal, run.end).date(),
    )
    ensure(len(boats) <= (19 if voy else 15), "请核实报文船组数量。")
    ensure(
        all(v.scheme == "eni" and len(v.name) <= 35 for v in boats),
        "本模板要求每艘船有 ENI 和不超过 35 字符的船名。",
    )
    lots, numbers = ([], {}) if voy else goods(run, seq, previous)
    return dict(
        voyage=run.voyage,
        lead=run.formation.lead.serial,
        revision=run.revision,
        fleet=[
            dict(serial=v.serial, name=v.name, flag=v.flag, propulsion=v.kind != "lighter")
            for v in boats
        ],
        calls=[point(x) for x in calls],
        lots=lots,
        sequences=numbers,
    )


def complete(facts, d):
    voy = d["message"] == VOY
    ensure(d["sender"] != d["receiver"], "收发标识不能相同。")
    ensure((d["usage"] == "test") == bool(d["scenario"]), "请仅为测试报文填写约定的场景编号。")
    cancel = d["function"] == "1" and not voy
    ensure(
        cancel == bool(d["reason_code"]) == bool(d["reason_text"]),
        "仅在取消货物通报时填写原因代码与说明。",
    )
    ensure(re.fullmatch("[0-9]{4}", d["means"]), "请核对运输工具类型的四位代码。")
    units = d["vessels"]
    ensure(
        [v["serial"] for v in units] == [v["serial"] for v in facts["fleet"]],
        "请按船组登记顺序核对所有 ENI。",
    )
    for unit in units:
        ensure(re.fullmatch("[0-9]{4}", unit["kind"]), "请核对逐船类型的四位代码。")
    for row in [d, *units]:
        if voy:
            ensure(all(row[k] is None for k in DIMS), "航次计划模板不使用尺寸，请将尺寸留空。")
        else:
            ensure(all(row[k] is not None for k in DIMS), "请填写船组和逐船的尺寸、吃水与载量。")
    boxes = {x["box"] for x in facts["lots"] if x["box"]}
    ensure(
        len(boxes) == len(d["boxes"]) and boxes == {x["box"] for x in d["boxes"]},
        "请逐箱核对箱型和配载位置。",
    )
    used = set()
    for unit in d["boxes"]:
        item = next(x for x in facts["lots"] if x["box"] == unit["box"])
        slot = (item["vessel"], unit["slot"])
        ensure(
            re.fullmatch("[A-Z0-9]{4}", unit["iso"])
            and re.fullmatch("[0-9]{7}", unit["slot"])
            and slot not in used,
            "请核实四位 ISO 箱型和船内唯一的七位箱位。",
        )
        used.add(slot)
