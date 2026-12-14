# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.db.models import Count, Q
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..access import COMMERCIAL, Conflict, revise
from ..boards.base import (
    command,
    external,
    label,
    link,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, count, day, lines, proof, ref, text
from ..boards.freight import PARTIES, ensure
from ..contracts.calendar import offset
from ..money import formatted
from ..sea.models import SeaUnit
from . import findings, followup
from .billing import Controls, latest
from .engine import (
    EXTERNAL,
    METHODS,
    SIDES,
    STATES,
    calculate,
    conditions,
    digest,
    override,
    snapshot,
    spans,
    today,
    unique,
)
from .models import Assessment, Calculation
from .rates import AUTHORS, EVENTS, FILE, FLOW, KINDS, RATES, REGIMES
from .report import parts, report, sheet, timeline

UNITS = Lookup(
    SeaUnit,
    ("number", "code", "booking__number", "booking__carrier_ref", "booking__consol__mbl"),
    lambda u: f"{u.code} · {u.booking.number} · {u.booking.consol.mbl}",
    lambda q, req, o: (
        q.exclude(state__in=["advised", "open", "void"])
        .exclude(booking__service="loose")
        .select_related("booking__consol")
    ),
)


@register
class Fees(Controls):
    module = "ocean"
    slug = FILE
    title = "用箱与堆存核对|Container fees"
    subtitle = "核算免费期、比较交接方案、复核分摊及异议|Free time, handover scenarios, billing and disputes"
    noun = "费用核对单|Assessment"
    read = COMMERCIAL
    write = AUTHORS
    model = Assessment
    states = dict(STATES, approved="已核定|Assessed")
    search = (
        "number",
        "unit__code",
        "unit__booking__consol__mbl",
        "tariff__agreement",
        "party__name",
        "calculations__invoice__invoice",
    )
    filters = {
        "unit": "unit_id",
        "customer": "party_id",
        "shipment": "unit__contents__part__shipment_id",
        "container": "unit__container_id",
        "consol": "unit__booking__consol_id",
        "side": "side",
        "tariff": "tariff_id",
    }
    columns = (
        "核对单|Assessment",
        "箱号|Container",
        "往来单位|Party",
        "方向|Flow",
        "费用|Fee",
        "收付|Side",
        "起算地|Location",
        "首个收费日|First chargeable",
        "核对金额|Value",
        "状态|State",
    )
    select = ("unit__booking__consol", "tariff__calendar", "party")

    def perform(self, cmd, obj):
        result = super().perform(cmd, obj)
        if obj and cmd.code in followup.ACTIONS:
            followup.reflect(self.req, obj)
        return result

    def action(self, code, obj):
        from dataclasses import replace

        cmd = super().action(code, obj)
        if not obj:
            return cmd
        local = f"{obj.tariff.calendar.zone} · {today(obj)}"
        zh, _, en = cmd.help.partition("|")
        return replace(cmd, help=[f"作业地日期 {local}。{zh}", f"Service date {local}. {en}"])

    def badge(self, a, c):
        if a.state != "approved" or a.regime == "contract" or not c or not c.net:
            return state(a.state, STATES)
        if not findings.authorized(self.req):
            return label("已核定|Assessed", "approved")
        check = c.inspections.only("held").first()
        if not check:
            return label("待核原票|Invoice needed", "review")
        if check.held:
            return label("原票待核差异|Invoice on hold", "high")
        return label("待复核入账|Awaiting independent review", "review")

    def detail(self, obj):
        data = super().detail(obj)
        if obj.state == "approved":
            data["state"] = self.badge(obj, latest(obj))
        return data

    def row(self, a):
        c = None
        x = None
        if a.state == "watch":
            try:
                x = calculate(a)
            except ValidationError:
                pass
        elif a.state != "void":
            c = latest(a)
            x = c.snapshot
        return [
            link(a, FILE),
            link(a.unit, "sea-units", "code"),
            external(a.party, "customers", "name"),
            label(FLOW[a.tariff.flow]),
            label(KINDS[a.tariff.kind]),
            label(SIDES[a.side]),
            a.tariff.location,
            x["next_charge"] if x else "",
            x.get("net", x["total"]) + " " + a.currency if x else "",
            self.badge(a, c),
        ]

    def overview(self, q):
        n = q.aggregate(
            **{
                k: Count("pk", filter=Q(state=k), distinct=True)
                for k in ("watch", "review", "approved", "disputed")
            }
        )
        return page(metrics=[(self.states[k], v) for k, v in n.items()])

    def display(self, a):
        try:
            data = calculate(a) if a.state == "watch" else None
        except ValidationError:
            return report(a, None, True, findings.authorized(self.req))
        return report(a, data, False, findings.authorized(self.req))

    def downloads(self, a):
        return {
            f"v{c.revision}": (
                f"核算记录 · {c.revision}|Evidence · {c.revision}",
                f"{a.number}-v{c.revision}.json",
            )
            for c in a.calculations.only("revision")
        }

    def download(self, a, key):
        c = a.calculations.select_related("requested__user", "reviewer__user").get(
            revision=int(key[1:])
        )
        return JSONRenderer().render(
            dict(
                assessment=a.number,
                revision=c.revision,
                requested=c.requested.user.username,
                source=c.request,
                calculation=c.snapshot,
                sha256=digest(c.snapshot),
                status=c.state,
                review=c.review,
                reviewer=c.reviewer.user.username if c.reviewer_id else "",
                reviewed=c.reviewed_at,
                invoice=findings.posted(c.invoice, findings.authorized(self.req)),
                inspections=findings.evidence(c) if findings.authorized(self.req) else [],
                extensions=c.deadlines if findings.authorized(self.req) else [],
                claims=findings.claims(c) if findings.authorized(self.req) else [],
            )
        ), "application/json"

    @command(
        "new",
        "发起用箱核对|New assessment",
        [
            ref("unit", "已装箱单元|Packed unit", UNITS),
            ref("tariff", "适用费率|Tariff", RATES),
            day("price_date", "计价基准日|Pricing date"),
            choice("side", "收付方向|Direction", SIDES),
            ref("party", "往来单位|Party", PARTIES),
            proof("计费责任依据|Basis of responsibility", "responsibility"),
            choice("method", "分摊方式|Allocation", METHODS, default="weight"),
            choice("regime", "已核实适用范围|Verified regime", REGIMES),
            proof(
                "计价日、分摊与适用范围确认凭据|Pricing, allocation and scope evidence", "authority"
            ),
        ],
        create=True,
        style="primary",
    )
    def new(self, a, d):
        u = d["unit"]
        r = d["tariff"]
        conditions(u, r, d["party"], d["price_date"], d["regime"])
        unique(u, r, d["side"])
        return self.add(Assessment, "DF", author=self.req.member, currency=r.currency, **d)

    def anchors(self, a):
        fields = []
        for key, stage in (("start", a.tariff.start_event), ("end", a.tariff.stop_event)):
            if stage in EXTERNAL:
                val = a.manual.get(key, {})
                fields += [
                    day(
                        key,
                        (
                            "起算凭证日|Start evidence date"
                            if key == "start"
                            else "截止凭证日|End evidence date"
                        ),
                        False,
                        default=val.get("date"),
                        hint=EVENTS[stage],
                    ),
                    text(
                        key + "_proof",
                        "起算凭据|Start evidence" if key == "start" else "截止凭据|End evidence",
                        300,
                        False,
                        default=val.get("evidence", ""),
                    ),
                ]
        return [
            *fields,
            lines(
                "spans",
                "免计日期（含首尾）|Excluded days inclusive",
                [
                    day("start", "起日|From"),
                    day("end", "止日|Through"),
                    text("reason", "约定与凭证|Agreement and evidence", 300),
                ],
                lo=0,
                default=a.exclusions,
            ),
            proof("变更依据|Change evidence"),
        ]

    @command(
        "anchors",
        "维护计时依据|Edit counting rules",
        "anchors",
        when=lambda a: a.state == "watch",
        help="实际箱动态自动带入。保留所有适用的免计区间，修改后将按新依据重新计算。|Physical events are automatic. Keep all applicable exclusions. Saving recalculates the day sheet.",
    )
    def change(self, a, d):
        manual = override(a, d)
        a.exclusions = spans(d["spans"])
        calculate(a)
        revise(a, manual=manual, exclusions=a.exclusions)

    def choices(self, a):
        x = calculate(a)
        if not x or not x["actual"]:
            return [count("delay", "比较延后天数|Compare delay in days", 1, 365, default=3)]
        return []

    @command(
        "project",
        "比较与送审|Compare and review",
        "choices",
        when=lambda a: a.state == "watch",
        preview=True,
        style="ai",
        help="未交接时比较多种方案。取得实际起止凭据后可核对每日费用并送审。|Compare scenarios until the final event. Review daily charges and submit once actual dates are available.",
    )
    def project(self, a, d):
        x = calculate(a)
        ensure(x, "先取得起算依据，再试算费用。")
        if x["actual"]:
            x = snapshot(a)
            return suggestions(
                "submit",
                [
                    option(
                        x["net"] + " " + a.currency,
                        "按实际节点核对各单票净额|Review net amounts by shipment",
                        {"snapshot": digest(x)},
                        [timeline(x), parts(x), sheet(x)],
                    )
                ],
                "已具备实际交接凭据。核对后交由另一名负责人审批。|Actual events available. A second reviewer must approve.",
            )
        views = []
        for delay in sorted({0, 1, 7, d["delay"]}):
            result = calculate(a, offset(today(a), delay)) if delay else x
            diff = formatted(Decimal(result["total"]) - Decimal(x["total"]), a.currency)
            views.append(
                [
                    result["end"],
                    result["charge_days"],
                    result["total"] + " " + a.currency,
                    "+" + diff + " " + a.currency,
                    result["next_charge"],
                ]
            )
        return suggestions(
            "",
            [
                option(
                    "按交接日比较|Compare handover dates",
                    "以作业地今天为基准，未计入其他费用与减免。|Compared to today on site. Other charges and relief excluded.",
                    {},
                    [
                        table(
                            "费用情景|Scenarios",
                            [
                                "假设交接日|Handover",
                                "收费日数|Days",
                                "费用|Cost",
                                "增加|Increase",
                                "首个收费日|First chargeable",
                            ],
                            views,
                        )
                    ],
                )
            ],
            "估算无法入账，请核对预计提离、装船或还箱日。|Forecast only. Verify gate, sailing or return plans.",
        )

    @command(
        "submit",
        "送审用箱费用|Submit assessment",
        [
            text("snapshot", "核算版本|Version", 64, readonly=True),
            proof("费用核对与送审依据|Review request"),
        ],
        when=lambda a: a.state == "watch",
        style="hidden",
    )
    def submit(self, a, d):
        x = snapshot(a)
        if digest(x) != d["snapshot"]:
            raise Conflict("核算依据已变更，请重新核对。")
        revise(a, state="review", revision=a.revision + 1)
        self.add(
            Calculation,
            assessment=a,
            revision=a.revision,
            requested=self.req.member,
            snapshot=x,
            gross=x["total"],
            reduction=x["reduction"],
            net=x["net"],
            request=d["evidence"],
        )
