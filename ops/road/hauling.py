# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Road entitlements and contract selection, separate from route planning costs."""

from decimal import ROUND_CEILING, Decimal, localcontext
from zoneinfo import ZoneInfo

from ..access import revise
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..money import cash, formatted, require_amount
from . import intake
from .models import RoadTariff

TARIFFS = "road-tariffs"
BILLS = "road-settlements"
SIDE = {
    "customer": "客户委托|Customer order",
    "carrier": "外协运次|Subcontracted trip",
    "driver": "签约司机|Contract driver",
}
DOCS = {
    "record": "已核实交接记录|Verified record",
    "signature": "签名|Signature",
    "photo": "影像|Photo",
    "both": "签名及影像|Signature and photo",
}
MEASURES = {
    "base": "整票或整趟|Order or trip",
    "km": "里程 km|Kilometres",
    "mile": "里程 mi|Miles",
    "shared": "按在车毛重分摊 km|Weight-shared km",
    "empty": "空驶 km|Empty km",
    "loaded": "载货 km|Laden km",
    "drive": "实驾分钟|Driving minutes",
    "elapsed": "运次历时分钟|Trip minutes",
    "pickup": "到站提货次数|Pickup visits",
    "drop": "交付到站次数|Delivery visits",
    "repeat": "追加重投次数|Redeliveries",
    "return": "回送次数|Returns",
    "wait": "各站等候分钟|Waiting per stop",
    "dwell": "各站在场分钟|On-site time per stop",
    "weight": "委托毛重 kg|Booked kg",
    "volume": "委托体积 m³|Booked m³",
    "pallet": "委托托盘位|Booked pallets",
    "pieces": "实交件数|Pieces delivered",
    "cold": "温控委托数|Temperature-controlled orders",
    "chassis": "指定底盘占用日|Assigned chassis days",
    "fuel": "基本运费百分比|Base haulage percent",
}
CLOCK = {
    "arrive": "实际到场|From arrival",
    "slot": "到场与约定窗口开始取晚|Later of arrival or slot",
}
PARTIAL = {"complete": "只计整分钟|Completed minutes", "start": "不足一分钟进位|Started minutes"}
DISTANCE = {"km", "mile", "shared", "loaded", "empty"}
LINEHAUL = {*DISTANCE, "base", "drive", "elapsed", "weight", "volume", "pallet", "pieces"}
ORDER_ONLY = {"shared", "chassis"}
RUN_ONLY = {"empty", "loaded", "elapsed"}
CHARGE_SIDES = {"customer": "AR", "carrier": "AP", "driver": "AP"}
ZERO = Decimal(0)
ONE = Decimal(1)


def validate_terms(d):
    ensure(d["start"] <= d["end"], "请核对费率起止日。")
    party = d["party"]
    fleet = d["fleet"]
    driver = d["driver"]
    side = d["side"]
    ensure(party.active, "合同方停用。")
    if side == "customer":
        ensure(not fleet and not driver, "对客费率仅需选择客户。")
    else:
        ensure(
            fleet and not d["kind"] and not d["category"],
            "整趟结算需指定车队且不限定单票货类或委托方式。",
        )
        if side == "carrier":
            ensure(
                not driver and fleet.kind == "contract" and party.pk == fleet.partner_id,
                "请核对外协车队和签约方。",
            )
        else:
            ensure(
                driver and fleet.kind == "own" and driver.fleet_id == fleet.pk,
                "请核对签约司机与自营车队，外协运次统一向承运商结算。",
            )
    require_amount(d["minimum"], d["currency"], positive=False)
    terms = d["terms"]
    ensure(len({x["code"] for x in terms}) == len(terms), "费项代码重复。")
    bases = {r["basis"] for r in terms}
    ensure(
        not bases.intersection(RUN_ONLY if side == "customer" else ORDER_ONLY),
        "计量口径不适用此合同。",
    )
    if side == "driver":
        ensure(
            bases <= {"base", "drive", "wait", "dwell", "pickup", "drop", "repeat", "return"},
            "请按司机本人的实驾时间或协议约定的随车服务结算。",
        )
    ensure(not ("wait" in bases and "dwell" in bases), "等候已含在场时长，请选择一种口径。")
    if len(bases & DISTANCE) > 1:
        ensure(bases & DISTANCE == {"loaded", "empty"}, "请勿重复计算相同里程。")
    ensure(
        "fuel" not in bases or any(x["basis"] in LINEHAUL and x["freight"] for x in terms),
        "附加百分比需要基础运费。",
    )
    ensure(
        len(terms) == len(bases) + max(0, sum(1 for x in terms if x["basis"] == "base") - 1),
        "同一计量口径请合并。",
    )
    for x in terms:
        rate = x["rate"]
        if x["basis"] not in ("wait", "dwell"):
            ensure(
                x["clock"] == "arrive" and x["partial"] == "complete",
                "仅站点等候或在场时间使用站点舍入设置。",
            )
        ensure((x["threshold"] is None) == (x["excess"] is None), "阶梯量和超额单价须成对设置。")
        for v in (x["floor"], x["cap"]):
            if v is not None:
                require_amount(v, d["currency"], positive=False)
        ensure(x["cap"] is None or x["cap"] >= x["floor"], "费项封顶低于最低收费。")
        if x["basis"] in ("fuel", "base"):
            ensure(
                x["step"] == 1 and not x["free"] and x["threshold"] is None,
                "固定费及百分比不支持阶梯。",
            )
        if x["basis"] == "fuel":
            ensure(rate <= 100, "请核对附加费百分比。")


def submit(board, d):
    validate_terms(d)
    d["terms"] = [intake.references(x) for x in d["terms"]]
    scope = canonical_digest(
        *[
            intake.plain(d[k])
            for k in (
                "side",
                "fleet",
                "driver",
                "loading",
                "unloading",
                "kind",
                "category",
                "vehicle",
                "priority",
            )
        ],
        d["party"].pk if d["side"] == "customer" else None,
    )
    return board.add(RoadTariff, "HRT", scope=scope, author=board.req.member, **d)


def review(board, r, d):
    independent(board, r)
    ok = d["decision"] == "accept"
    if ok:
        ensure(
            r.party.active
            and (not r.fleet_id or r.fleet.state == "active")
            and (not r.driver_id or r.driver.state == "active"),
            "请复核合同方和履约状态。",
        )
        ensure(
            not RoadTariff.objects.filter(
                workspace=board.ws,
                scope=r.scope,
                state="active",
                start__lte=r.end,
                end__gte=r.start,
            ).exists(),
            "相同范围和优先级已有生效合同。",
        )
    revise(
        r, reviewer=board.req.member, decision=d["evidence"], state="active" if ok else "rejected"
    )


def choose(run, order=None, driver=None, *, at=None):
    shift = run.shift
    date = (
        (at or run.began or run.start)
        .astimezone(ZoneInfo(order.loading.zone if order else shift.fleet.zone))
        .date()
    )
    q = RoadTariff.objects.filter(
        workspace_id=run.workspace_id, state="active", start__lte=date, end__gte=date
    ).select_related("party", "driver", "fleet")
    if order:
        q = q.filter(side="customer", party_id=order.customer_id)
        a, b = order.loading_id, order.unloading_id
    else:
        q = q.filter(side="driver" if driver else "carrier", fleet_id=shift.fleet_id, driver=driver)
        a, b = run.origin_id, run.destination_id
    rated = []
    for card in q:
        dims = [(card.loading_id, a), (card.unloading_id, b), (card.vehicle, shift.power.kind)]
        if order:
            dims.extend([(card.kind, order.kind), (card.category, order.category)])
        if all(not k or k == target for k, target in dims):
            rated.append(((card.priority, sum(bool(k) for k, _ in dims)), card))
    ensure(rated, "未找到适用的已批准公路费率。")
    rated.sort(key=lambda x: x[0], reverse=True)
    ensure(len(rated) == 1 or rated[0][0] != rated[1][0], "有多个同优先级同精度合同，请先核实。")
    card = rated[0][1]
    ensure(card.party.active, "适用合同方已停用。")
    return card, date


def compute(card, metrics):
    currency = card.currency
    freight = ZERO
    total = ZERO
    lines = []
    for x in sorted(card.terms, key=lambda v: v["basis"] == "fuel"):
        basis = x["basis"]
        events = [("", freight)] if basis == "fuel" else metrics[basis]
        rate, free, step = [Decimal(x[k]) for k in ("rate", "free", "step")]
        for ref, raw in events:
            qty = Decimal(raw)
            with localcontext() as ctx:
                ctx.prec = 56
                if basis == "fuel":
                    units = qty / 100
                    amount = units * rate
                else:
                    units = (max(qty - free, ZERO) / step).to_integral_value(rounding=ROUND_CEILING)
                    amount = units * rate
                    if x["threshold"] and units > x["threshold"]:
                        amount += (units - x["threshold"]) * (Decimal(x["excess"]) - rate)
                if units:
                    amount = max(amount, Decimal(x["floor"]))
                    if x["cap"] is not None:
                        amount = min(amount, Decimal(x["cap"]))
                amount = require_amount(cash(amount, currency), currency, positive=False)
            if basis in LINEHAUL and x["freight"]:
                freight += amount
            total += amount
            lines.append(
                dict(
                    code=x["code"],
                    label=x["label"],
                    basis=basis,
                    ref=ref,
                    quantity=num(qty),
                    units=num(units),
                    amount=formatted(amount, currency),
                )
            )
    if total < card.minimum:
        lines.append(
            dict(
                code="MIN",
                label="合同保底",
                basis="base",
                ref="",
                quantity="",
                units="",
                amount=formatted(card.minimum - total, currency),
            )
        )
        total = card.minimum
    require_amount(total, currency, positive=False)
    return lines, total
