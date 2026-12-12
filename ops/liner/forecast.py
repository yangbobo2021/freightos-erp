# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local nearest-neighbour estimates for port stays. Never writes an actual event."""

from datetime import datetime, timedelta
from math import log1p

from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, revise
from ..boards.base import command, group, option, suggestions, table
from ..boards.forms import choice, instant, proof, text
from ..boards.freight import digest, ensure
from .capacity import PORTS
from .manifest import Prepare
from .models import OCCUPIED, PortCall, PortForecast, SpaceRequest
from .schedule import current, local, place

ACCEPTED = {
    "median": "相似挂靠中位数|Median",
    "buffer": "较宽裕时间|Upper estimate",
    "adjusted": "人工调整|Adjusted",
}


def minutes(start, end):
    return round((end - start).total_seconds() / 60)


def traffic(q):
    # Count the two sides independently. A busy call must not join every lift on
    # the loading side with every lift on the discharge side.
    def side(field):
        counts = (
            SpaceRequest.objects.filter(state__in=OCCUPIED, **{field: OuterRef("pk")})
            .order_by()
            .values(field)
            .annotate(n=Count("pk"))
            .values("n")
        )
        return Coalesce(Subquery(counts, output_field=IntegerField()), 0)

    return q.annotate(inbound=side("destination_id"), outbound=side("origin_id"))


def stay(c):
    return minutes(c.eta, c.etd)


def distance(a, b):
    return (
        2 * (a.terminal != b.terminal)
        + 1.1 * (a.voyage.schedule != b.voyage.schedule)
        + 0.9 * (a.voyage.registry != b.voyage.registry)
        + abs(log1p(stay(a)) - log1p(stay(b)))
        + 0.6 * abs(log1p(a.inbound + a.outbound) - log1p(b.inbound + b.outbound))
        + 0.4 * (local(a.eta, a).isoweekday() != local(b.eta, b).isoweekday())
    )


def quantile(rows, p):
    level = p * sum(x["weight"] for x in rows)
    cdf = 0
    for x in sorted(rows, key=lambda r: r["minutes"]):
        cdf += x["weight"]
        if cdf >= level:
            return x["minutes"]
    return max(x["minutes"] for x in rows)


def forecast(c):
    query = traffic(
        PortCall.objects.filter(workspace=c.workspace, port=c.port).select_related("voyage")
    )
    target = query.get(pk=c.pk)
    eta = c.arrived
    estimate = c.log.filter(timing="estimated", event="arrived", service=None).first()
    if not eta:
        eta = estimate.at if estimate else c.eta
    before = min(eta, timezone.now())
    examples = (
        query.filter(state="sailed", sailed__lt=before, arrived__isnull=False)
        .exclude(pk=c.pk)
        .order_by("-sailed", "pk")[:240]
    )
    ranked = sorted(((distance(target, x), x) for x in examples), key=lambda k: k[0])[:24]
    sample = [
        dict(
            id=x.pk,
            number=x.number,
            vessel=x.voyage.vessel,
            terminal=x.terminal,
            minutes=minutes(x.arrived, x.sailed),
            weight=round(1 / (1 + d) ** 2, 7),
            voyage=x.voyage.voyage,
        )
        for d, x in ranked
    ]
    out = dict(
        model="port-knn-1",
        port=c.port,
        eta=eta.isoformat(),
        schedule=c.etd.isoformat(),
        sample=sample,
        inputs=dict(
            terminal=c.terminal,
            vessel=c.voyage.registry,
            line=c.voyage.schedule,
            planned=stay(c),
            bookings=target.inbound + target.outbound,
        ),
    )
    if len(sample) < 3:
        return out
    floor = max(x for x in (c.arrived, c.alongside, c.operations, c.completed, eta) if x)

    def predict(p):
        try:
            when = max(floor, eta + timedelta(minutes=quantile(sample, p)))
            return when.isoformat()
        except OverflowError as e:
            raise ValidationError("日期超出范围，请核对计划。") from e

    return dict(out, median=predict(0.5), buffer=predict(0.9))


def measure(c):
    for f in c.forecasts.filter(measured=None):
        revise(
            f,
            measured=c.sailed,
            model_error=minutes(datetime.fromisoformat(f.forecast["median"]), c.sailed),
            chosen_error=minutes(f.target, c.sailed),
        )


def history(c):
    return table(
        "离港预测回看|Forecasts vs departure",
        [
            "形成时间|As of",
            "样本|Calls",
            "方案|Choice",
            "模型时间|Median",
            "采用时间|Selected",
            "模型差 min|Model error",
            "采用差 min|Selected error",
            "类型|Evaluation",
            "意见|Reason",
        ],
        [
            [
                place(f.created_at, c),
                len(f.forecast["sample"]),
                f.chosen,
                place(datetime.fromisoformat(f.forecast["median"]), c),
                place(f.target, c),
                f.model_error,
                f.chosen_error,
                (
                    "—"
                    if not f.measured
                    else ("回填 / Retrospective" if f.measured < f.created_at else "当期 / Live")
                ),
                f.basis,
            ]
            for f in c.forecasts.all()
        ],
    )


def can_forecast(c):
    return current(c.voyage) and c.state not in ("omitted", "sailed")


class Forecasts(Prepare):
    @command(
        "forecast", "预测在港时长|Estimate port stay", when=can_forecast, preview=True, style="ai"
    )
    def suggest(self, c, d):
        f = forecast(c)
        n = len(f["sample"])
        if not f.get("median"):
            return suggestions(
                "",
                [],
                [
                    f"目前仅有 {n} 次同港完结挂靠。至少需要 3 次，暂时保留原班期。",
                    f"Only {n} comparable calls. At least three needed. Keep the schedule.",
                ],
            )
        source = table(
            "本公司同港完结挂靠|Prior calls at this port",
            [
                "挂靠|Call",
                "船名|Vessel",
                "航次|Voyage",
                "码头|Terminal",
                "在港 min|Stay min",
                "相似权重|Weight",
            ],
            [
                [
                    _source_link(x),
                    x["vessel"],
                    x["voyage"],
                    x["terminal"],
                    x["minutes"],
                    x["weight"],
                ]
                for x in f["sample"]
            ],
        )
        arrival = datetime.fromisoformat(f["eta"])
        options = []
        for k in ("median", "buffer"):
            proposed = datetime.fromisoformat(f[k])
            delta = minutes(c.etd, proposed)
            title = [
                f"{local(proposed, c):%m-%d %H:%M} · 偏差 {delta:+d} 分",
                f"{local(proposed, c):%m-%d %H:%M} · {delta:+d} min",
            ]
            options.append(
                option(
                    title,
                    ACCEPTED[k],
                    dict(snapshot=digest(f), chosen=k, target=f[k]),
                    [
                        group(
                            "估算依据|Estimate",
                            [
                                ("到港基准|Arrival", place(arrival, c)),
                                ("计划离港|ETD", place(c.etd, c)),
                                ("在港分钟|Stay min", minutes(arrival, proposed)),
                                ("参考样本|Examples", n),
                                ("本港装卸委托|Bookings", f["inputs"]["bookings"]),
                            ],
                        ),
                        source,
                    ],
                    tag="P50" if k == "median" else "P90",
                )
            )
        return suggestions(
            "retain",
            options,
            "比较码头、航线、船舶、计划时长、装卸委托数与星期。分位数为历史参考，不能保证本次时效。|Weighted by terminal, service, ship, stay, bookings and weekday. Historical percentiles are not guarantees.",
        )

    @command(
        "retain",
        "留存预测与调整|Save forecast",
        [
            text("snapshot", "依据版本|Version", 64, readonly=True),
            choice("chosen", "参考方案|Option", ACCEPTED, readonly=True),
            instant("target", "预计离港时间，可调整|Expected departure, editable"),
            proof("采用或调整原因|Decision basis"),
        ],
        when=can_forecast,
        style="hidden",
        help="记录本次判断，离港后回看偏差。班期与实际动态保持独立。|Compare after departure. Schedule and actual times remain separate.",
    )
    def retain(self, c, d):
        f = forecast(c)
        if digest(f) != d["snapshot"] or "median" not in f or d["chosen"] == "adjusted":
            raise Conflict("预测依据变化，请重算。")
        floor = max(
            t
            for t in (
                c.arrived,
                c.alongside,
                c.operations,
                c.completed,
                datetime.fromisoformat(f["eta"]),
            )
            if t
        )
        ensure(d["target"] >= floor, "预计离港不能早于已有节点。")
        chosen = (
            d["chosen"] if d["target"] == datetime.fromisoformat(f[d["chosen"]]) else "adjusted"
        )
        self.add(
            PortForecast,
            call=c,
            forecast=f,
            target=d["target"],
            chosen=chosen,
            basis=d["evidence"],
            actor=self.req.member,
        )


def _source_link(x):
    from ..boards.base import cell, route

    return cell(x["number"], route(PORTS, x["id"]))
