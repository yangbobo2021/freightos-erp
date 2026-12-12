# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import command, group, link, page, register, stamp, state
from ..boards.forms import choice, count, day, lines, proof, ref, text
from ..boards.freight import ensure
from ..dossiers.common import chronological
from . import common as c
from . import roster as s
from .models import OutsideDuty, ShiftRule


def summary(r):
    return group(
        "排班限额（分钟）|Scheduling limits in minutes",
        [
            ("车队|Fleet", c.site(r.fleet)),
            ("适用日期|Validity", f"{r.start} → {r.end} · {r.fleet.zone}"),
            ("地域|Coverage", ", ".join(r.countries)),
            ("单班总时长|Max shift", r.span),
            ("单班驾驶|Max driving", r.drive),
            ("连续驾驶|Continuous driving", r.continuous),
            ("单次完整休息|Full break", r.pause),
            ("班间休息|Rest between shifts", r.rest),
            ("滚动天数|Rolling days", r.days),
            ("区间累计班长|Window duty", r.window_span),
            ("区间驾驶时间|Window driving", r.window_drive),
            ("清单|Checklist", " · ".join(r.checks)),
            ("依据|Evidence", r.evidence),
            ("申请人|Requester", r.author.user.username),
            ("复核|Decision", r.decision),
            ("复核人|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
            ("撤销|Revocation", r.reason),
        ],
    )


@register
class Rules(c.RoadBoard):
    slug = s.RULES
    title = "车队排班规则|Hours policies"
    subtitle = "按经审核的当地口径登记分钟限额和出车检查要求。|Record approved local limits in minutes and required vehicle checks."
    noun = "规则|Policy"
    states = c.GRANTS
    model = ShiftRule
    select = ("fleet", "author__user", "reviewer__user")
    search = ("number", "reference", "fleet__code", "fleet__name")
    filters = {"fleet": "fleet_id"}
    columns = [
        "规则|Policy",
        "车队|Fleet",
        "生效|From",
        "截至|Through",
        "单班分钟|Shift min",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug, "reference"),
            c.site(r.fleet),
            str(r.start),
            str(r.end),
            r.span,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(summary(r), extra=dict(state=r.state))

    @command(
        "new",
        "登记排班规则|Create policy",
        [
            c.FLEET,
            text("reference", "规则版本|Policy version", 80),
            day("start", "生效日|From"),
            day("end", "截止日|Through"),
            c.areas(),
            count("span", "单班总时长上限（分钟）|Maximum shift min", 1, 2880),
            count("drive", "单班驾驶上限（分钟）|Max driving min", 1, 2880),
            count("continuous", "连续驾驶上限（分钟）|Continuous driving min", 1, 2880),
            count("pause", "完整休息（分钟）|Full break min", 1, 1440),
            count("rest", "班间休息（分钟）|Rest between shifts min", 1, 2880),
            count("days", "滚动时间窗（天）|Rolling days", 1, s.MAX_DAYS),
            count(
                "window_span",
                "窗口内累计班长上限（分钟）|Maximum duty in window min",
                1,
                s.MAX_DAYS * 1440,
            ),
            count(
                "window_drive",
                "窗口内累计驾驶上限（分钟）|Driving in window min",
                1,
                s.MAX_DAYS * 1440,
            ),
            lines(
                "checks",
                "逐车必查事项|Required vehicle checks",
                [text("item", "项目|Check", 100)],
                hi=30,
            ),
            proof("适用范围、例外处理及审核依据|Applicability, exceptions and source"),
        ],
        create=True,
        style="primary",
        help="限额由所属组织登记。跨境和例外规则需在排班前另行核准。|Record your organisation’s restrictions. Validate local exceptions and cross-border rules separately.",
    )
    def new(self, r, d):
        ensure(d["start"] <= d["end"] and d["end"] >= c.local(d["fleet"]), "请核对有效日期。")
        ensure(
            d["continuous"] <= d["drive"] <= d["span"] <= d["window_span"] <= d["days"] * 1440,
            "请核对排班上限与窗口。",
        )
        ensure(d["drive"] <= d["window_drive"] <= d["window_span"], "请核对窗口驾驶上限。")
        d.update(
            countries=c.unique(d["countries"], "country"), checks=c.unique(d["checks"], "item")
        )
        return self.add(ShiftRule, "HRP", author=self.req.member, **d)

    @command(
        "review",
        "独立核准|Approve policy",
        [
            choice("decision", "复核|Decision", {"accept": "核准|Accept", "reject": "拒绝|Reject"}),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        ensure(r.author_id != self.req.member.pk, "制订人与复核人须不同。")
        ok = d["decision"] == "accept"
        if ok:
            ensure(r.fleet.state == "active" and c.local(r.fleet) <= r.end, "请核对车队与有效期。")
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "revoke",
        "撤销规则|Revoke policy",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="danger",
    )
    def revoke(self, r, d):
        revise(r, state="revoked", reason=d["evidence"])
        from .shifts import warn

        warn(self, r.duties, "policy")


@register
class Outside(c.RoadBoard):
    slug = s.EXTERNAL
    title = "外部工时|Outside hours"
    subtitle = "将外部已完成工作计入班间休息和累计工时。|Include external work in rest checks and rolling hours."
    noun = "外部工时|Outside duty"
    states = {"active": "计入|Included", "void": "作废|Voided"}
    model = OutsideDuty
    select = ("driver__fleet", "actor__user")
    search = ("number", "driver__name", "driver__code")
    filters = {"driver": "driver_id"}
    columns = [
        "编号|Record",
        "人员|Driver",
        "开始|Start",
        "结束|End",
        "驾驶分钟|Driving min",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.name(r.driver),
            stamp(r.start),
            stamp(r.end),
            r.drive,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "已工作时段|Worked interval",
                [
                    ("司机|Driver", c.name(r.driver)),
                    ("开始|Start", stamp(r.start)),
                    ("结束|End", stamp(r.end)),
                    ("驾驶分钟|Driving min", r.drive),
                    ("来源|Source", r.evidence),
                    ("登记人|By", r.actor.user.username),
                    ("作废|Voided", r.reason),
                ],
            ),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "登记已发生工时|Record hours",
        [
            ref("driver", "人员|Driver", c.DRIVER),
            *c.interval(),
            count("drive", "驾驶分钟|Driving min", 0, 2880),
            proof("工时、记录来源与完整性|Source and completeness"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        from .models import RoadShift
        from .shifts import warn

        start, end, driver = d["start"], d["end"], d["driver"]
        chronological(end)
        ensure(
            start < end and d["drive"] <= s.minutes(end - start) <= 2880, "请核对时间和驾驶分钟。"
        )
        ensure(
            not driver.outside.filter(start__lt=end, end__gt=start, state="active").exists(),
            "外部工时重叠。",
        )
        q = RoadShift.objects.filter(s.working(driver))
        ensure(
            not q.filter(state="ended", began__lt=end, ended__gt=start).exists(),
            "与已完成班次重复。",
        )
        r = self.add(OutsideDuty, "EXT", actor=self.req.member, **d)
        warn(self, q, "outside")
        return r

    @command(
        "void",
        "冲销错误记录|Void incorrect entry",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="danger",
    )
    def void(self, r, d):
        revise(r, state="void", reason=d["evidence"])
