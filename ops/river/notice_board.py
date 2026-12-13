# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import replace

from django.utils import timezone

from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from . import common as c
from . import notices as n
from .models import RiverNotice
from .notice_batch import FIELDS


def handling(items):
    return table(
        "提送预报|Handling notifications",
        [
            "预报|Notice",
            "码头|Terminal",
            "提送|Move",
            "箱号|Box",
            "访问号|Visit ID",
            "状态|Status",
            "进度|Stage",
        ],
        [
            [
                link(x, n.BOARD),
                c.terminal(x.call.terminal),
                label(n.SIDES[x.side]),
                x.load.lot.code,
                x.call.visit,
                label(n.STATUSES[x.status]) if x.status else "",
                state(x.state, n.STATES),
            ]
            for x in items
        ],
    )


def action(kind):
    @command(
        kind,
        n.EVENTS[kind],
        kind + "_fields",
        when=lambda r: n.allowed(r, kind),
        style="danger" if kind in ("decline", "revoke", "recall") else "",
    )
    def invoke(self, r, d):
        n.apply(self, r, kind, d)

    invoke.__name__ = "perform_" + kind
    invoke.command = replace(invoke.command, method=invoke.__name__)
    return invoke


def fields(kind):
    def get(self, r):
        defaults = dict(
            box=r.load.lot.code,
            visit=r.call.visit,
            correlates=n.correlation(r, kind),
            carrier=r.load.lot.order.operator.number,
        )
        return [replace(field, default=defaults.get(field.key)) for field in FIELDS[kind]]

    return get


def actions(cls):
    for kind in FIELDS:
        fn = action(kind)
        setattr(cls, fn.__name__, fn)
        setattr(cls, kind + "_fields", fields(kind))
        cls.commands[kind] = fn.command
    return cls


@register
@actions
class Notices(c.RiverBoard):
    slug = n.BOARD
    title = "驳运提送预报|Barge notifications"
    subtitle = "分别核实提送授权、箱状态和码头受理。|Track nominations, terminal snapshots and pre-notification responses separately."
    noun = "提送预报|Notification"
    model = RiverNotice
    states = n.STATES
    select = n.RELATIONS
    search = (
        "number",
        "call__visit",
        "call__run__voyage",
        "load__lot__code",
        "load__lot__order__number",
        "nomination",
        "request",
        "response",
    )
    filters = {
        "customer": (
            "load__lot__order__customer_id",
            "load__lot__owner_id",
            "load__lot__order__operator_id",
        ),
        "shipment": "load__lot__order__shipment_id",
        "container": "load__lot__box_id",
        "order": "load__lot__order_id",
        "terminal": "call__terminal_id",
        "side": "side",
        "run": "call__run_id",
        "box": "load__lot__code",
    }
    columns = [
        "预报|Notice",
        "提送|Move",
        "实箱|Box",
        "码头|Terminal",
        "航次|Voyage",
        "当地时段|Local call",
        "指定|Nomination",
        "待核实|Check",
        "状态|Stage",
    ]

    def row(self, r):
        why = n.problem(r, timezone.now(), True) if r.state not in n.RETIRED else ""
        return [
            link(r, self.slug),
            label(n.SIDES[r.side]),
            r.load.lot.code,
            c.terminal(r.call.terminal),
            c.voyage(r.call.run),
            c.here(r.call.terminal, r.call.start),
            r.nomination,
            label(why) if why else "",
            state(r.state, n.STATES),
        ]

    def display(self, r):
        lot = r.load.lot
        why = n.problem(r, timezone.now(), True) if r.state not in n.RETIRED else ""
        return page(
            group(
                "作业与承运|Handling",
                [
                    ("实箱号|Box", lot.code),
                    ("提送|Move", label(n.SIDES[r.side])),
                    ("委托|Order", c.order(lot.order)),
                    ("航次|Voyage", c.voyage(r.call.run)),
                    ("装载船舶|Vessel", c.craft(r.load.vessel)),
                    (
                        "承运方|Carrier",
                        external(
                            lot.order.operator, "customers", "name", lot.order.operator.number
                        ),
                    ),
                    ("码头|Terminal", c.terminal(r.call.terminal)),
                    ("访问号|Visit", r.call.visit),
                    ("开始|Start", c.here(r.call.terminal, r.call.start)),
                    ("结束|End", c.here(r.call.terminal, r.call.end)),
                ],
            ),
            group(
                "提送核实|Nomination and status",
                [
                    ("指定方|Issuer", r.issuer.name if r.issuer_id else ""),
                    ("指定承运人|Nominee", r.nominee.name if r.nominee_id else ""),
                    ("指定凭据|Authority", r.nomination),
                    ("授权生效|Effective", stamp(r.authorised)),
                    ("授权截止|Until", stamp(r.until)),
                    ("待回查询|Query", r.query),
                    ("最近状态|Status", label(n.STATUSES[r.status]) if r.status else ""),
                    ("状态时刻|Snapshot", stamp(r.snapshot)),
                    ("复查时间|Refresh by", stamp(r.fresh)),
                    ("预报版次|Revision", r.revision),
                    ("预报编号|Message", r.request),
                    ("回复|Response", r.response),
                    ("受理开始|Valid from", stamp(r.valid_from)),
                    ("受理截止|Valid to", stamp(r.valid_to)),
                ],
            ),
            table(
                "凭据历史|Handling history",
                [
                    "版次|Rev",
                    "操作|Action",
                    "发生|Actual",
                    "参考号|Reference",
                    "原单号|Correlates",
                    "状态|Status",
                    "经办|Operator",
                    "依据|Evidence",
                    "批次 / 行|Batch / row",
                ],
                [
                    [
                        x.revision,
                        label(n.EVENTS[x.kind]),
                        stamp(x.at),
                        x.reference,
                        x.details.get("correlates", ""),
                        label(n.STATUSES[x.details["status"]]) if x.details.get("status") else "",
                        x.actor.user.username,
                        x.evidence,
                        (x.batch[:10] + " / " + str(x.row)) if x.row else "",
                    ]
                    for x in r.events.select_related("actor__user").order_by("-pk")
                ],
            ),
            notes=([note(why, "warning")] if why else [])
            + [
                note(
                    "仅登记实际外部记录。箱状态会变化，作业前按现场时间重新核实。|Record actual external messages only. Recheck status at handling time."
                )
            ],
            extra=dict(
                state=r.state,
                revision=r.revision,
                nomination=r.nomination,
                request=r.request,
                query=r.query,
                status=r.status,
                side=r.side,
                box=lot.code,
                visit=r.call.visit,
                fresh=r.fresh,
            ),
        )
