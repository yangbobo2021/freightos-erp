# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import external, group, label, link, note, page, register, state, table
from ..boards.forms import pair
from . import forecast, manifest
from .bookings import roster
from .capacity import CALLS, PORTS, ROUTE, candidates
from .events import BASIS, EVENTS, SERVICES, STEPS, Events
from .forecast import minutes
from .models import PortCall
from .schedule import LINE_TEAM, place


def activities(c):
    events = {**EVENTS, **STEPS}
    return table(
        "港口与服务时间记录|Statement of facts",
        [
            "事件|Event",
            "时间性质|Time type",
            "当地时间|Local time",
            "服务|Service",
            "来源|Source",
            "凭据|Evidence",
            "经办|By",
        ],
        [
            [
                label(events[x.event]),
                label(BASIS[x.timing]),
                place(x.at, c),
                x.service.reference if x.service_id else "",
                x.source,
                x.evidence,
                x.actor.user.username,
            ]
            for x in c.log.select_related("actor__user", "service").order_by("at", "pk")
        ],
    )


def services(c):
    return table(
        "服务委托|Services",
        [
            "单号|Reference",
            "服务|Service",
            "提供方|Provider",
            "状态|State",
            "开始|Start",
            "完成|Finish",
            "委托凭证|Authority",
            "回执|Response",
        ],
        [
            [
                x.reference,
                x.name,
                external(x.vendor, "customers", "name"),
                state(x.state, SERVICES),
                place(x.started, c),
                place(x.finished, c),
                x.evidence,
                x.receipt,
            ]
            for x in c.services.select_related("vendor")
        ],
    )


def delays(c):
    return table(
        "作业停时|Stoppages",
        ["起|From", "止|To", "分钟|Minutes", "原因|Reason", "依据|Evidence"],
        [
            [place(x.start, c), place(x.end, c), minutes(x.start, x.end), x.reason, x.evidence]
            for x in c.interruptions.all()
        ],
    )


def indicators(c):
    down = sum(minutes(x.start, x.end) for x in c.interruptions.all())
    return dict(
        dwell=minutes(c.arrived, c.sailed) if c.sailed else None,
        wait=minutes(c.arrived, c.alongside) if c.alongside else None,
        minutes=max(0, minutes(c.operations, c.completed) - down) if c.completed else None,
        interruption=down,
        late=minutes(c.etd, c.sailed) if c.sailed else None,
    )


@register
class Calls(Events):
    slug = PORTS
    module = "liner"
    title = "港口挂靠|Port calls"
    subtitle = "跟进预计时间、服务、舱单和实际作业|Timing, services, manifests and handling"
    noun = "挂靠|Port call"
    model = PortCall
    states = CALLS
    write = LINE_TEAM
    columns = (
        "挂靠|Call",
        "港口|Port",
        "码头|Terminal",
        "航次|Voyage",
        "代理|Agent",
        "当地到港|Arrival",
        "当地离港|Departure",
        "状态|State",
    )
    filters = {
        "customer": ("agent_id", "voyage__principal_id"),
        "port": "port",
        "voyage": "voyage_id",
    }
    search = (
        "number",
        "voyage__number",
        "port",
        "terminal",
        "berth",
        "voyage__voyage",
        "voyage__vessel",
        "agent__name",
    )
    select = ("voyage", "agent")
    prefetch = ("interruptions",)
    order = ("-eta", "seq")

    def row(self, c):
        return [
            link(c, PORTS),
            c.port,
            c.terminal,
            link(c.voyage, ROUTE, "voyage", c.voyage.vessel),
            c.agent.name,
            place(c.arrived or c.eta, c),
            place(c.sailed or c.etd, c),
            state(c.state, CALLS),
        ]

    def headline(self, c):
        return f"{c.port} · {c.voyage.vessel} / {c.voyage.voyage} · {c.number}"

    def display(self, c):
        v = c.voyage
        stats = indicators(c)
        description = group(
            "船期与实际|Schedule and actuals",
            [
                ("航次|Voyage", link(v, ROUTE, "voyage", v.vessel)),
                ("港序|Sequence", c.seq),
                ("码头|Terminal", c.terminal),
                ("泊位|Berth", c.berth),
                ("时区|Zone", c.zone),
                ("当地代理|Agent", external(c.agent, "customers", "name")),
                ("计划到港|ETA", place(c.eta, c)),
                ("计划离港|ETD", place(c.etd, c)),
                ("作业截点|Cutoff", place(c.cutoff, c)),
                *[(label_, place(getattr(c, k), c)) for k, label_ in EVENTS.items()],
                ("离港偏差 min|Departure variance min", stats["late"]),
            ],
        )
        records = activities(c)
        lost = delays(c)
        jobs = candidates(v)
        forecasted = c.forecasts.first()
        detail = dict(
            state=c.state,
            stats=stats,
            log=c.log.count(),
            forecasted=c.forecasts.count(),
            services=[s.pk for s in c.services.all()],
        )
        if forecasted:
            detail["prediction"] = dict(
                basis=forecasted.forecast,
                target=forecasted.target,
                chosen=forecasted.chosen,
                model_error=forecasted.model_error,
                chosen_error=forecasted.chosen_error,
            )
        instructions = []
        if v.state in ("draft", "cancelled"):
            instructions.append(
                note("航次未发布或已取消。|The voyage is unpublished or cancelled.")
            )
        if c.state not in ("omitted", "sailed"):
            for flow in manifest.FLOW:
                m = manifest.active_manifest(c, flow)
                if m and (m.state in manifest.DONE and not manifest.matches(m)):
                    instructions.append(
                        note(
                            "舱单已与当前资料不符，请核对变更。|Manifest requires amendment.",
                            "danger",
                            f"/work/{manifest.PATH}/{m.pk}",
                        )
                    )
        return page(
            description,
            forecast.history(c) if forecasted else None,
            records,
            services(c),
            manifest.lineage(c),
            roster(jobs.filter(origin=c), "装港委托|Loading"),
            roster(jobs.filter(destination=c), "卸港委托|Discharge"),
            lost,
            metrics=[
                ("在港 min|Stay min", stats["dwell"]),
                ("等泊 min|Waiting min", stats["wait"]),
                ("净作业 min|Working min", stats["minutes"]),
                ("停时 min|Stopped min", stats["interruption"]),
            ],
            prints=[
                dict(
                    title=pair("挂靠事实记录|Statement of facts"),
                    code=c.number,
                    sections=[description, records, lost],
                    footer=pair(
                        "按登记凭据整理，供各方复核。|Prepared for review from the recorded evidence."
                    ),
                )
            ],
            extra=detail,
            notes=instructions,
        )
