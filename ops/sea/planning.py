# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capacity planning uses cargo totals and working commitments, never a box count alone."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Q

from ..access import Conflict, record_event, revise
from ..boards.base import external, note, option, suggestions, table
from ..boards.forms import Lookup
from ..boards.freight import amount_text as fmt
from ..boards.freight import digest, ensure, rounded
from ..contracts.space import verify_consol
from ..models import Shipment, Stage
from ..movement import CONTAINERS, LANE_FIELDS
from .models import SeaPart

EXCEPTIONS = ("cut", "due", "unknown", "quoted")
REASONS = {
    "quoted": "与报价承运人不同|Different quoted carrier",
    "incomplete": "缺件重体或品名|Missing package, weight, volume or commodity",
    "condition": "货类或箱型不符|Different class or equipment",
    "cut": "备货晚于截点|Ready past cutoff",
    "due": "预计晚于交期|Arrival after commitment",
    "unknown": "备货日待确认|Ready date missing",
    "capacity": "超出剩余空间|Insufficient capacity",
    "direct": "直单独占|Direct bill requires exclusive use",
    "linked": "其他业务已占用|Already linked",
    "carrier": "配额承运人或期间不符|Carrier contract mismatch",
}
STRATEGY = {
    "due": "按交期优先|Earliest commitment",
    "space": "按综合装载率|Highest combined utilization",
    "houses": "按可合并票数|Most shipments",
}


@dataclass(frozen=True)
class Load:
    slots: int = 0
    pieces: int = 0
    weight: Decimal = Decimal(0)
    volume: Decimal = Decimal(0)

    def __add__(self, other):
        return Load(*(a + b for a, b in zip(self.values(), other.values(), strict=True)))

    def values(self):
        return self.slots, self.pieces, self.weight, self.volume

    def payload(self):
        return dict(
            slots=self.slots, packages=self.pieces, weight=fmt(self.weight), volume=fmt(self.volume)
        )

    def fits(self, r):
        return (
            self.slots <= r.slots
            and self.weight <= r.max_weight * r.slots
            and self.volume <= r.max_volume * r.slots
        )

    def ratio(self, r):
        return self.weight / (r.max_weight * r.slots), self.volume / (r.max_volume * r.slots)

    def density(self):
        return fmt(rounded(self.weight / self.volume, 1)) if self.volume else ""


def measure(j):
    return Load(
        j.quantity if getattr(j, "equipment", None) in CONTAINERS else 0,
        j.packages or 0,
        j.weight or Decimal(0),
        j.volume or Decimal(0),
    )


def total(jobs):
    return sum((measure(j) for j in jobs), Load())


def current(r):
    return list(
        r.parts.filter(active=True)
        .select_related("shipment__customer", "shipment__quote")
        .prefetch_related("shipment__order_batches", "shipment__allotments__quota__pool")
        .order_by("pk")
    )


def due(j):
    dates = [d.deadline for d in j.order_batches.all() if d.state != "void" and d.deadline]
    if j.quote_id and (requested := j.quote.timing.get("requested")):
        dates.append(date.fromisoformat(requested))
    return min(dates, default=None)


def format_load(x, r):
    w, v = x.ratio(r)
    return f"{x.pieces} pcs · {fmt(x.weight)} kg ({w:.1%}) · {fmt(x.volume)} m³ ({v:.1%}) · {x.density()} kg/m³"


def condition(r, j):
    if not j.packages or not j.weight or j.volume is None or not j.goods or not j.customer.active:
        return "incomplete"
    if r.service != "loose" and not j.volume:
        return "incomplete"
    if not matches(r, j):
        return "condition"
    for entry in j.allotments.all():
        if entry.state == "held":
            p = entry.quota.pool
            if (
                r.consol.carrier.casefold() != p.carrier.casefold()
                or not p.start <= r.consol.etd <= p.end
            ):
                return "carrier"
    return next(variances(r, j), "")


def variances(r, j):
    if j.quote_id and j.quote.carrier and j.quote.carrier.casefold() != r.consol.carrier.casefold():
        yield "quoted"
    if not j.ready_on:
        yield "unknown"
    elif j.ready_on > (r.consol.cutoff or r.consol.etd):
        yield "cut"
    if (deadline := due(j)) and deadline < r.consol.eta:
        yield "due"


def matches(r, j):
    if j.category != r.category or (r.customer_id and r.customer_id != j.customer_id):
        return False
    if any(getattr(j, k) != getattr(r.consol, k) for k in LANE_FIELDS):
        return False
    if j.equipment != ("LCL" if r.service == "lcl" else r.equipment):
        return False
    if r.service == "fcl":
        if (j.weight or 0) > j.quantity * r.max_weight or (
            j.volume or 0
        ) > j.quantity * r.max_volume:
            return False
    return True


def eligible(q, req, r):
    q = (
        q.filter(
            stage=Stage.DRAFT,
            customer__active=True,
            **{k: getattr(r.consol, k) for k in LANE_FIELDS},
        )
        .filter(Q(consol_id=None) | Q(consol_id=r.consol_id))
        .exclude(sea_parts__active=True)
        .exclude(airhouses__file__state="open")
        .select_related("customer", "quote")
        .prefetch_related("order_batches", "allotments__quota__pool")
    )
    return q.filter(customer_id=r.customer_id) if r.customer_id else q


CHOICES = Lookup(
    Shipment,
    ("number", "customer_name", "reference", "hbl", "goods"),
    lambda j: f"{j.number} · {j.customer_name} · {j.equipment} · {j.goods}",
    eligible,
)


def signature(r, jobs):
    return digest(
        r.pk,
        r.version,
        r.consol.version,
        sorted((j.pk, j.version, j.customer.version, due(j), measure(j).payload()) for j in jobs),
    )


def summary(jobs, *, attached=False):
    return table(
        "已关联单票|Attached jobs" if attached else "拟订舱清单|Proposed shipments",
        [
            "单票|Shipment",
            "客户|Customer",
            "货物|Goods",
            "件数|Packages",
            "毛重 kg|Gross kg",
            "体积 m³|Volume",
            "备货|Ready",
            "交付|Due",
        ],
        [
            [
                external(j, "shipments"),
                j.customer_name,
                j.goods,
                j.packages,
                fmt(j.weight),
                fmt(j.volume),
                j.ready_on,
                due(j),
            ]
            for j in jobs
        ],
    )


def ordered(ready, r, how):
    def rank(j):
        w, v = measure(j).ratio(r)
        end = due(j) or date.max
        ready = j.ready_on or date.max
        return {
            "due": (end, ready, -max(w, v), j.pk),
            "space": (-max(w, v), end, j.pk),
            "houses": (w + v, end, j.pk),
        }[how]

    return sorted(ready, key=rank)


def exclusive(r, selection, j):
    if j.direct and (
        selection or r.consol.shipments.exclude(stage=Stage.CANCELLED).exclude(pk=j.pk).exists()
    ):
        return True
    return any(used.direct for used in selection)


def combinations(r, jobs, pool, limit):
    """Try distinct seed orders, then fill the residual capacity with compatible consignments."""
    initial = total(jobs)
    output = {}
    for how in STRATEGY:
        lineup = ordered(pool, r, how)
        priority = {item.pk: i for i, item in enumerate(ordered(pool, r, "due"))}

        def value(combo):
            if not combo:
                return (-1,)
            weight, cube = total([*jobs, *combo]).ratio(r)
            if how == "due":
                return (len(pool) - min(priority[j.pk] for j in combo), len(combo), weight + cube)
            if how == "space":
                return (weight + cube, len(combo), -abs(weight - cube))
            return (len(combo), weight + cube)

        possibilities = []
        for start in range(min(24, len(lineup))):
            used = initial
            selected = []
            for j in [lineup[start], *lineup[:start], *lineup[start + 1 :]]:
                projected = used + measure(j)
                if not projected.fits(r) or (j.direct and (jobs or selected)):
                    continue
                selected.append(j)
                used = projected
                if len(selected) >= limit or j.direct:
                    break
            if selected:
                possibilities.append(selected)
        if possibilities:
            best = max(possibilities, key=value)
            key = tuple(sorted(j.pk for j in best))
            if key not in output:
                output[key] = (how, best)
    return list(output.values())


def suggest(board, r, d):
    jobs = [item.shipment for item in current(r)]
    q = eligible(Shipment.objects.filter(workspace=board.ws), board.req, r).order_by("id")
    if d["customer"]:
        q = q.filter(customer=d["customer"])
    candidates = list(q[:501])
    ensure(len(candidates) <= 500, "候选票数过多，请限定客户。")
    excluded = {}
    available = []
    baseline = total(jobs)
    associated = dict(r.consol.shipments.exclude(stage=Stage.CANCELLED).values_list("pk", "direct"))
    existing_direct = any(associated.values())
    for j in candidates:
        reason = condition(r, j)
        if not reason and not (baseline + measure(j)).fits(r):
            reason = "capacity"
        if not reason and (
            (existing_direct and j.pk not in associated)
            or (j.direct and (jobs or associated.keys() - {j.pk}))
        ):
            reason = "direct"
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
        else:
            available.append(j)
    options = []
    room = min(100 - len(jobs), d["limit"])
    ensure(room > 0, "本批最多 100 票。")
    for strategy, selection in combinations(r, jobs, available, room):
        result = total([*jobs, *selection])
        remain = f"{fmt(r.max_weight * r.slots - result.weight)} kg · {fmt(r.max_volume * r.slots - result.volume)} m³"
        options.append(
            option(
                STRATEGY[strategy],
                format_load(result, r),
                dict(
                    snapshot=signature(r, selection), items=[{"shipment": j.pk} for j in selection]
                ),
                [summary(selection)],
                [f"余量 {remain}", f"Free {remain}"],
            )
        )
    notes = [
        note([f"{REASONS[k].split('|')[0]} · {v}", f"{REASONS[k].split('|')[1]} · {v}"])
        for k, v in excluded.items()
    ]
    if not options:
        notes.insert(0, note("未找到符合条件的待发单票。|No eligible shipments found.", "warning"))
    return suggestions(
        "attach",
        options,
        "按交期、装载率和可合并票数分别试配。只展示不同组合，实际装箱后需再次校验。|Compare commitments, utilization and shipment count. Duplicates removed. Recheck against physical loads.",
        notes,
    )


def attach(board, r, d):
    previous = [s.shipment for s in current(r)]
    selected = [x["shipment"] for x in d["items"]]
    if d["snapshot"] and d["snapshot"] != signature(r, selected):
        raise Conflict("候选票、集运或交期发生变化，请重新预配。")
    ensure(
        len(previous) + len(selected) <= 100 and len({j.pk for j in selected}) == len(selected),
        "请核对票数及重复项。",
    )
    ensure(total(previous + selected).fits(r), "合计超过预订箱量、重量或体积。")
    ensure(
        not r.consol.shipments.filter(direct=True)
        .exclude(stage=Stage.CANCELLED)
        .exclude(pk__in=[j.pk for j in selected])
        .exists(),
        "集运已关联直单。",
    )
    for row in d["items"]:
        j = row["shipment"]
        from ..carriage.guards import active as carriages

        ensure(not carriages(j).filter(purpose="main").exists(), "整票干线已委托，请勿重复订舱。")
        ensure(not exclusive(r, previous, j), "直单必须独占集运。")
        reason = condition(r, j)
        if reason in EXCEPTIONS:
            ensure(d["variance"], "承运人、截点、交期或备货日有偏差，请提供经授权的例外说明。")
        elif reason:
            ensure(False, REASONS[reason].split("|")[0] + " · " + j.number)
        for draw in j.allotments.all():
            if draw.state == "held":
                verify_consol(draw.quota.pool, r.consol)
        linked = not j.consol_id
        board.add(
            SeaPart,
            booking=r,
            shipment=j,
            linked=linked,
            previous_ref=j.booking,
            party_ref=row["party_ref"],
            notes=d["evidence"],
        )
        revise(j, consol=r.consol)
        record_event(
            board.req,
            j,
            "sea_attach",
            booking=r.number,
            reference=row["party_ref"],
            variance=d["variance"],
        )
        previous.append(j)
