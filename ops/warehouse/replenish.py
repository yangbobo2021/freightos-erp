# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Pull replenishment for forward picking locations using net stock and actual picks."""

from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone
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
    route,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.duties import request_action, resolve_action
from ..boards.forms import code, count, flag, instant, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, ensure, qty
from ..fulfilment.allocation import sort_key
from ..fulfilment.models import PickScan
from ..supply.catalog import PRODUCTS, check_units
from . import common as c
from . import ledger
from .identifiers import scan_stock
from .models import PickFace, RestockMove, StockPosition
from .slotting import max_units

SLUG = "pick-faces"
SOURCE = "replenish"
TERMS = ("contract__owner", "contract__warehouse", "product", "bin__warehouse")


def available(r):
    return sum(
        (
            p.available
            for p in r.bin.positions.filter(
                lot__contract=r.contract, lot__product=r.product, state="active"
            ).select_related(*c.ACTIVE)
            if c.usable(p)
        ),
        Decimal(0),
    )


def forecast(r):
    """28 complete business days, plus current-day picks as a demand floor."""
    house = r.contract.warehouse
    today = c.today(house)
    start = timezone.datetime.combine(
        today - timedelta(days=28), timezone.datetime.min.time(), tzinfo=ZoneInfo(house.zone)
    )
    q = PickScan.objects.filter(
        workspace=r.workspace,
        step__claim__position__bin=r.bin,
        step__claim__demand__product=r.product,
        step__wave__contract=r.contract,
        reversal=None,
        event__at__gte=start,
    )
    days = [Decimal(0)] * 29
    for at, n in q.values_list("event__at", "quantity"):
        i = (today - c.today(house, at)).days
        if 0 <= i < len(days):
            days[i] += n
    smooth = Decimal(0)
    for n in days[:0:-1]:
        smooth = (smooth * 4 + n) / 5
    daily = max(smooth, days[0])
    step = (
        r.product.multiple if r.cases else Decimal(1 if r.product.tracking == "serial" else "0.001")
    )
    units = (daily * r.cover / step).to_integral_value(rounding=ROUND_CEILING) * step
    threshold = min(r.target, max(r.minimum, units))
    return threshold, dict(
        today=num(days[0]),
        month=num(sum(days[1:])),
        daily=num(smooth.quantize(Decimal("0.001"))),
        cover=r.cover,
        predicted=num(units),
    )


def status(r):
    n = available(r)
    threshold, history = forecast(r)
    due = r.state == "active" and n < r.target and n <= threshold
    return dict(
        available=num(n),
        threshold=num(threshold),
        target=num(r.target),
        due=due,
        need=num(max(Decimal(0), r.target - n)) if due else "0",
        history=history,
    )


def notify(board, r):
    path = route(SLUG, r.pk)
    if r.state == "active" and status(r)["due"]:
        request_action(
            board.req,
            path,
            SOURCE,
            f"{r.contract.warehouse.code} · {r.bin.code} · {r.product.sku} 补货核对",
        )
    else:
        resolve_action(board.req, path, SOURCE, "已补足或策略停用")


def flush(board):
    sites = getattr(board, "face_bins", set())
    products = getattr(board, "face_products", set())
    if not sites and not products:
        return
    q = PickFace.objects.filter(workspace=board.ws, state="active").filter(
        Q(bin_id__in=sites) | Q(product_id__in=products)
    )
    for face in q.select_related(*TERMS):
        notify(board, face)


def proposal(r):
    cn = r.contract
    c.applicable(cn)
    result = status(r)
    if not result["due"]:
        return result, None
    load = ledger.load(r.bin.positions)
    p = r.product
    chunk = p.multiple if r.cases else Decimal(1 if p.tracking == "serial" else "0.001")
    try:
        ledger.capacity(r.bin, p, chunk, load)
    except ValidationError:
        return result, None
    headroom = max_units(r.bin, load, p)
    choices = StockPosition.objects.filter(
        lot__contract=cn, lot__product=p, state="active", bin__usage="reserve"
    ).select_related(*c.ACTIVE)
    for pos in sorted(choices, key=lambda x: sort_key(x, cn.policy)):
        if not c.usable(pos):
            continue
        n = min(headroom, pos.available, Decimal(result["need"])) // chunk * chunk
        if n:
            result.update(
                source=pos.pk,
                lot=pos.lot.number,
                stock=pos.number,
                bin=pos.bin.code,
                plate=pos.plate,
                target_bin=r.bin.code,
                quantity=num(n),
                expiry=str(pos.lot.expiry or ""),
            )
            token = canonical_digest(
                r.pk,
                r.version,
                p.version,
                r.bin.version,
                cn.version,
                pos.version,
                pos.bin.version,
                pos.lot.version,
                headroom,
                result,
            )
            return result, token
    return result, None


def move(board, r, d):
    data, token = proposal(r)
    if not token or d["snapshot"] != token:
        raise Conflict("拣选位或储备位已变化，请重新计算。")
    p = ledger.current(board, data["source"])
    ensure(
        c.usable(p, d["at"])
        and p.bin.code == d["source"]
        and p.plate == d["from_plate"]
        and r.bin.code == d["target"],
        "请复核实物货位、托盘和状态。",
    )
    scan_stock(p, d["scan"])
    n = d["quantity"]
    ensure(
        n <= Decimal(data["quantity"]) and (not r.cases or n % r.product.multiple == 0),
        "超出可补数量或包装限制。",
    )
    ensure(n == Decimal(data["quantity"]) or d["reason"], "请注明调整依据。")
    event = ledger.begin(board, r.contract, "replenish", d["at"], d["evidence"], SLUG, r)
    dest = ledger.relocate(board, event, p, r.bin, n, plate=d["plate"])
    board.add(
        RestockMove,
        face=r,
        event=event,
        proposed=data,
        origin=p,
        destination=dest,
        scan=d["scan"],
        quantity=n,
        reason=d["reason"],
    )
    revise(r)


def active(r):
    return r.state == "active"


@register
class Faces(c.StockBoard):
    model = PickFace
    slug = SLUG
    title = "拣选位补货|Pick face replenishment"
    noun = "补货策略|Replenishment rule"
    subtitle = "按可用量、近期实拣和整包装限制从储备位补货。|Refill pick bins from reserves using available balances and recent picks."
    states = {"active": "启用|Active", "closed": "停用|Retired"}
    columns = [
        "补货策略|Rule",
        "仓库|Warehouse",
        "货主|Owner",
        "拣选位|Bin",
        "SKU",
        "可用|Available",
        "下限|Floor",
        "目标|Target",
        "状态|State",
    ]
    select = TERMS
    search = (
        "number",
        "bin__code",
        "product__sku",
        "product__name",
        "contract__warehouse__code",
        "contract__owner__name",
    )
    filters = {
        "warehouse": "contract__warehouse_id",
        "customer": "contract__owner_id",
        "product": "product_id",
        "bin": "bin_id",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            c.at_bin(r.bin),
            c.product(r.product),
            num(available(r)),
            num(r.minimum),
            num(r.target),
            state(r.state, self.states),
        ]

    def display(self, r):
        facts = status(r)
        h = facts["history"]
        return page(
            group(
                "库存与策略|Pick face",
                [
                    ("仓库|Warehouse", c.at_site(r.contract.warehouse)),
                    ("货主|Owner", c.owner(r.contract)),
                    ("货位|Pick bin", c.at_bin(r.bin)),
                    ("商品|Product", c.product(r.product)),
                    ("单位|UOM", r.product.uom),
                    ("顺序|Rotation", label(c.POLICIES[r.contract.policy])),
                    ("整包装|Cases", "✓" if r.cases else "×"),
                    ("下限|Floor", num(r.minimum)),
                    ("覆盖天数|Days", r.cover),
                    ("过去 28 天|Last 28 days", h["month"]),
                    ("今日已拣|Today", h["today"]),
                    ("指数平滑日量|Smoothed per day", h["daily"]),
                    ("预计用量|Forecast", h["predicted"]),
                    ("依据|Policy evidence", r.evidence),
                    ("停用|Closure", r.reason),
                ],
            ),
            table(
                "补货历史|Restocks",
                [
                    "时间|Time",
                    "来源位|Source",
                    "批次|Lot",
                    "建议|Proposed",
                    "实际|Moved",
                    "调整依据|Reason",
                    "流水|Posting",
                ],
                [
                    [
                        stamp(x.event.at),
                        x.proposed["bin"],
                        c.lot_label(x.origin.lot),
                        x.proposed["quantity"],
                        num(x.quantity),
                        x.reason,
                        link(x.event, c.EVENTS),
                    ]
                    for x in r.moves.select_related("event", "origin__lot").order_by("-pk")
                ],
            ),
            notes=[
                note(
                    "已到补货点，请核实分配与储备位余量。|At reorder point. Check stock and reserve bins.",
                    "warning",
                )
            ]
            if facts["due"]
            else [],
            metrics=[
                ("可用|Free", facts["available"]),
                ("触发点|Trigger", facts["threshold"]),
                ("目标|Target", facts["target"]),
                ("待补|Refill", facts["need"]),
            ],
            extra=facts,
        )

    @command(
        "new",
        "设置补货策略|New pick face",
        [
            ref("contract", "仓储协议|Agreement", c.CONTRACTS),
            ref("product", "商品|Product", PRODUCTS),
            ref("bin", "拣选位|Pick bin", c.bins("pick")),
            qty("minimum", "低水位|Low watermark", 0),
            qty("target", "补足目标|Target"),
            count("cover", "需求覆盖天数|Demand days", 0, 90, default=1),
            flag("cases", "仅整包装|Whole packs"),
            proof(),
        ],
        roles=LEADS,
        create=True,
        style="primary",
    )
    def new(self, r, d):
        cn = d["contract"]
        c.applicable(cn)
        p = d["product"]
        b = d["bin"]
        ensure(p.owner_id == cn.owner_id and b.warehouse_id == cn.warehouse_id, "货主或仓库不符。")
        ensure(d["target"] > d["minimum"], "补足目标应高于低水位。")
        check_units(p, d["target"])
        check_units(p, d["minimum"])
        ensure(not d["cases"] or not d["target"] % p.multiple, "补足目标须为整包装。")
        ledger.capacity(b, p, d["target"], ledger.Load())
        rec = self.add(PickFace, "PF", **d)
        notify(self, rec)
        return rec

    @command("close", "停用策略|Retire", [proof()], roles=LEADS, when=active)
    def close(self, r, d):
        revise(r, state="closed", reason=d["evidence"])
        notify(self, r)

    @command("plan", "补货建议|Plan replenishment", preview=True, style="ai", when=active)
    def recommend(self, r, d):
        result, token = proposal(r)
        options = []
        if token:
            options.append(
                option(
                    f"{result['bin']} → {result['target_bin']} · {result['quantity']} {r.product.uom}",
                    f"{result['stock']} · {result['lot']} · {result['plate']} · {result['expiry']}",
                    dict(snapshot=token, quantity=result["quantity"]),
                )
            )
        reason = (
            "储备位可用量、包装倍数或库容不足。|No eligible reserve stock, pack or space."
            if result["due"]
            else "当前无需补货。|No refill needed."
        )
        return suggestions(
            "move",
            options,
            "比较最低水位与近期日量覆盖值，按合同顺序逐批建议，预留量不可挪用。|Trigger at the higher of demand coverage and the floor. Committed units stay reserved.",
            [] if options else [note(reason)],
        )

    @command(
        "move",
        "确认补货|Refill",
        [
            text("snapshot", "版本|Version", 64, readonly=True),
            code("source", "储备位|From bin", 60, scanner=True),
            text("from_plate", "来源托盘|Original plate", 80, False),
            text("scan", "货物实扫|Scan stock", 250, scanner=True),
            code("target", "拣选位|To bin", 60, scanner=True),
            qty(),
            c.PLATE,
            text("reason", "数量调整依据|Change reason", 300, False),
            instant("at", "实际时间|Time"),
            proof(),
        ],
        when=active,
    )
    def apply(self, r, d):
        move(self, r, d)
