# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import DESK, LEADS, revise
from ..boards.base import (
    Board,
    command,
    group,
    label,
    link,
    option,
    page,
    register,
    stamp,
    suggestions,
    table,
)
from ..boards.forms import Lookup, choice, code, count, day, flag, lines, proof, text
from ..boards.freight import country, ensure
from ..regions import TIME_ZONES
from .calendar import Days, mask
from .models import DayException, WorkCalendar

CALENDAR = Lookup(
    WorkCalendar,
    ("number", "code", "name", "country", "zone"),
    lambda x: f"{x.code} · {x.name} · {x.zone}",
)
WEEK_HINT = "1 至 7 表示周一至周日，例如 12345 为周一至周五。|Use 1 for Monday through 7 for Sunday. 12345 means weekdays."


@register
class Calendars(Board):
    slug = "calendars"
    module = "trade"
    model = WorkCalendar
    title = "作业日历|Working calendars"
    noun = "作业日历|Work calendar"
    subtitle = "当地营业日、休息日与补班|Local work weeks and exceptional hours"
    write = LEADS
    columns = (
        "代码|Code",
        "日历|Calendar",
        "国家或地区|Territory",
        "时区|Time zone",
        "工作日|Weekdays",
        "例外|Overrides",
    )
    search = ("code", "name", "country", "zone", "number")
    filters = {"country": "country"}
    prefetch = ("exceptions",)

    def headline(self, r):
        return f"{r.code} · {r.name}"

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            r.name,
            r.country,
            r.zone,
            r.weekdays,
            sum(e.current for e in r.exceptions.all()),
        ]

    def display(self, r):
        cal = Days(r)
        return page(
            group(
                "日常安排|Schedule",
                [
                    ("国家或地区|Territory", r.country),
                    ("时区|Time zone", r.zone),
                    ("工作日|Weekdays", r.weekdays),
                    ("下一个工作日（含今天）|Next working day", cal.reach(timezone.localdate())),
                    ("例外天数|Exceptions", len(cal.exceptions)),
                    ("依据|Source", r.evidence),
                ],
            ),
            table(
                "日期例外|Exceptions",
                ["日期|Day", "实际安排|Service", "生效|Active", "依据|Evidence", "登记|Recorded"],
                [
                    [
                        e.day,
                        label("工作|Open" if e.working else "休息|Closed"),
                        "✓" if e.current else "",
                        e.reason,
                        stamp(e.created_at),
                    ]
                    for e in r.exceptions.order_by("-day", "-pk")
                ],
            ),
            table(
                "适用班次|Applies to",
                ["合同|Agreement", "班次|Service", "起点|From", "终点|To", "星期|Departures"],
                [
                    [
                        link(s.pool, "allotments") if self.req.commercial else s.pool.number,
                        s.service,
                        s.origin,
                        s.destination,
                        s.weekdays,
                    ]
                    for s in r.segments.select_related("pool").filter(pool__state="active")
                ],
            ),
            extra={"exceptions": len(cal.exceptions)},
        )

    @command(
        "new",
        "新建日历|New calendar",
        [
            code("code", "代码|Code", 32),
            text("name", "名称|Name"),
            country("country", "国家或地区|Territory"),
            choice(
                "zone",
                "服务地时区|Service time zone",
                {z: z for z in TIME_ZONES},
                default="Asia/Shanghai",
            ),
            text("weekdays", "每周工作日|Working days", 7, default="12345", hint=WEEK_HINT),
            proof("日历来源|Source"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        d["weekdays"] = mask(d["weekdays"])
        return self.add(WorkCalendar, "CAL", **d)

    @command(
        "exceptions",
        "登记例外|Record exceptions",
        [
            lines(
                "items",
                "例外安排|Exceptions",
                [
                    day("day", "日期|Date"),
                    flag("working", "开放作业|Open"),
                    text("reason", "原因与依据|Reason and source", 180),
                ],
            )
        ],
        style="primary",
        help="同一天的最新记录生效。影响新推算和未成交报价，已有承运记录保留原快照。|Newest entry per date applies to new schedules and unaccepted quotes. Commitments keep their original basis.",
    )
    def exceptions(self, r, d):
        seen = set()
        for item in d["items"]:
            ensure(item["day"] not in seen, "日期重复。")
            seen.add(item["day"])
            old = r.exceptions.filter(current=True, day=item["day"]).first()
            if old:
                revise(old, current=False)
            self.add(DayException, actor=self.req.member, calendar=r, **item)

    @command(
        "count",
        "换算工作日|Calculate date",
        [
            day("start", "起算日|From"),
            count("length", "工作日数|Work days", 0, 365),
            choice(
                "direction",
                "推算方向|Direction",
                {"after": "向后推算|Later", "before": "倒排期限|Earlier"},
                default="after",
            ),
        ],
        roles=DESK,
        preview=True,
    )
    def count_days(self, r, d):
        days = Days(r)
        result = days.work(d["start"], d["length"], 1 if d["direction"] == "after" else -1)
        return suggestions(
            "",
            [option(str(result), [r.name, r.name], {})],
            "起算日如休息，先按方向移到工作日，再加减指定工作日数。|First roll to an open day, then count working days.",
        )
