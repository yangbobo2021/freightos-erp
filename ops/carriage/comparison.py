# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank dated offers using company evidence, without imputing quotations or exchange rates."""

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Count, F, Q
from django.utils import timezone

from ..billing.identity import key
from ..boards.base import group, label, option, stamp, suggestions
from ..boards.forms import choice, day, instant, lines, ref, text
from ..boards.freight import canonical_digest, currency, ensure, money
from ..exchange.boards import sheets
from ..exchange.service import convert, source
from ..localization import message as localized
from ..money import formatted, require_amount
from ..planning import seal
from ..records import ensure_open
from .models import CarrierOrder

PRIORITIES = {
    "price": "费用优先|Cost first",
    "time": "时效优先|Speed first",
    "reliability": "准时表现优先|Reliability first",
}
PURPOSE = "external-carriage-offer"


def fields(r):
    return [
        choice("objective", "选择偏好|Objective", PRIORITIES, default="price"),
        currency("target", "比较币种|Comparison currency", default="USD"),
        ref("sheet", "预算汇率表（跨币种必填）|Planning rates for FX", sheets("planning"), False),
        lines(
            "quotes",
            "整票单次服务报价|All-in offers for this order",
            [
                text("carrier", "承运人|Carrier", 100),
                text("service", "服务|Service", 120),
                text("quote", "报价依据编号|Quote reference", 120),
                currency(default="USD"),
                money("amount", "总成本|Total offered"),
                instant("eta", "承诺交付|Promised delivery"),
                day("expires", "报价有效至|Valid through"),
            ],
            hi=12,
            default=[dict(carrier=r.carrier, service=r.service, eta=r.due_at)],
        ),
    ]


def moment(r):
    stamp = r.history.filter(action="accept").values_list("at", flat=True).first()
    return stamp or timezone.now()


def fixed(r):
    return (
        r.state != "ready"
        or r.leg_id is not None
        or (r.purpose == "main" and r.shipment.consol_id is not None)
    )


def history(r, as_of, names):
    """Same mode & role for 365 days. Shrink sparse lane samples to other lanes, then peers."""
    if r.leg_id:
        lane = Q(leg__origin=r.leg.origin, leg__destination=r.leg.destination)
    else:
        lane = Q(shipment__origin=r.shipment.origin, shipment__destination=r.shipment.destination)
    delivered = Q(received_at__lte=F("due_at"))
    eligible = CarrierOrder.objects.filter(
        workspace=r.workspace,
        purpose=r.purpose,
        mode=r.mode,
        state="done",
        received_at__gte=as_of - timedelta(days=365),
        received_at__lt=as_of,
    ).exclude(shipment=r.shipment)
    groups = eligible.values("carrier").annotate(
        n=Count("id"),
        ok=Count("id", filter=delivered),
        incidents=Count("id", filter=Q(issues__gt=0)),
        lane=Count("id", filter=lane),
        ontime=Count("id", filter=lane & delivered),
    )
    overall = Counter()
    seen = {name: Counter() for name in names}
    for x in groups.iterator():
        name = key(x.pop("carrier"))
        overall.update(x)
        if name in seen:
            seen[name].update(x)
    result = {}
    # Pool the same company base rate for every provider. A leave-one-out
    # prior can reverse a comparison with only two single-job providers.
    peer = Decimal(overall["ok"] + 1) / (overall["n"] + 2)
    for name, v in seen.items():
        n = v["n"]
        prior = (v["ok"] - v["ontime"] + 4 * peer) / (n - v["lane"] + 4)
        rate = (v["ontime"] + 4 * prior) / (v["lane"] + 4)
        result[name] = dict(
            n=n,
            ok=v["ok"],
            incidents=v["incidents"],
            lane=v["lane"],
            ontime=v["ontime"],
            population=overall["n"],
            population_ontime=overall["ok"],
            predicted=str(round(rate * 100, 1)) if n else None,
        )
    return result


def ordered(row, objective):
    score = row["observed"]["predicted"]
    reliability = -Decimal(score) if score is not None else Decimal(1)
    price = Decimal(row["value"])
    eta = datetime.fromisoformat(row["eta"])
    factors = {
        "price": (price, eta, reliability),
        "time": (eta, price, reliability),
        "reliability": (reliability, price, eta),
    }
    return (row["late"], *factors[objective], row["position"])


def compute(r, d):
    j = r.shipment
    ensure_open(j)
    as_of = moment(r)
    day = timezone.localdate(as_of)
    history_by_name = history(r, as_of, {key(row["carrier"]) for row in d["quotes"]})
    rows = []
    refs = set()
    for i, row in enumerate(d["quotes"], 1):
        party = key(row["carrier"])
        ident = party, key(row["quote"])
        ensure(ident not in refs, localized("第 {0} 行 · 同一承运人的报价编号重复。", i))
        refs.add(ident)
        ensure(
            not fixed(r) or party == key(r.carrier),
            localized("第 {0} 行 · 已有承运约定，请核对指定承运人。", i),
        )
        ensure(
            r.state == "ready" or key(row["service"]) == key(r.service),
            "已交单，请使用原委托服务。",
        )
        ensure(row["expires"] >= day, localized("第 {0} 行 · 报价在核价日已失效。", i))
        ensure(row["eta"] > r.ready_at, "承诺交付必须晚于最早取货。")
        code = row["currency"]
        amount = require_amount(row["amount"], code)
        target = d["target"]
        value = convert(d["sheet"], amount, code, target, day, "planning")
        ensure(value > 0, "折合金额小于最小货币单位。")
        rows.append(
            {
                **row,
                "position": i,
                "amount": formatted(amount, code),
                "expires": row["expires"].isoformat(),
                "eta": row["eta"].isoformat(),
                "late": row["eta"] > r.due_at,
                "value": formatted(value, target),
                "observed": history_by_name[party],
            }
        )
    rows.sort(key=lambda row: ordered(row, d["objective"]))
    return dict(
        day=str(day),
        job=j.version,
        locked=bool(fixed(r)),
        objective=d["objective"],
        target=d["target"],
        sheet=source(d["sheet"]),
        rows=rows,
    )


def performance(x):
    if not x["n"]:
        return label("无已完成样本|No completed orders")
    return f"{x['ok']} / {x['n']} · {x['predicted']}%"


def preview(board, r, d):
    result = compute(r, d)
    signature = canonical_digest(result)
    choices = []
    for rank, q in enumerate(result["rows"], 1):
        snapshot = seal(board, r, PURPOSE, [board.req.data, signature, q["position"]])
        x = q["observed"]
        tag = (
            "超出约定|Late"
            if q["late"]
            else "优先核对|First to review"
            if rank == 1
            else "按时承诺|Within deadline"
        )
        price = q["currency"] + " " + q["amount"]
        eta = datetime.fromisoformat(q["eta"])
        basis = group(
            "报价与履约依据|Offer and observations",
            [
                ("原币|Original", price),
                ("折合|Converted", result["target"] + " " + q["value"]),
                ("承诺|Promised", stamp(eta)),
                ("交付截止|Due", stamp(r.due_at)),
                ("有效至|Valid through", q["expires"]),
                ("报价凭据|Quote", q["quote"]),
                ("准时 / 完成 · 估计准时率|On time / completed · estimate", performance(x)),
                (
                    "同线路准时 / 已交接|Same lane on time / delivered",
                    f"{x['ontime']} / {x['lane']}",
                ),
                ("曾有异常的委托|Orders with issues", x["incidents"]),
                ("汇率依据|FX", result["sheet"]["number"] if result["sheet"] else "—"),
            ],
        )
        text_value = f"{rank} · {q['carrier']} · {q['service']}"
        choices.append(
            option(
                [text_value, text_value],
                "交付承诺晚于约定，需要复核。|Late promise. Review before committing."
                if q["late"]
                else PRIORITIES[result["objective"]],
                {"snapshot": snapshot},
                [basis],
                tag,
            )
        )
    return suggestions(
        "propose-cost",
        choices,
        [
            f"{result['day']} · 优先满足交付截止，再按所选目标排序。采用过去 365 天内本公司同方式、同阶段的已交接委托，少量样本参考其他线路和同行表现。无样本时不估计准时率。",
            f"{result['day']} · Deadline first, then objective. Based on completed company orders of the same mode and service role over 365 days. Small samples use other routes and peers. No estimate without observations.",
        ],
    )
