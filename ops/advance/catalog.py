# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q

from ..access import LEADS, record_event, revise
from ..boards.base import (
    command,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    state,
    suggestions,
    table,
)
from ..boards.forms import choice, code, count, day, flag, proof, text
from ..boards.freight import MODES, country, ensure
from ..borders.library import EU
from ..controls.registers import CODES, REVIEW, independent
from ..regions import TIME_ZONES
from ..tariff.books import CustomsBoard
from ..tariff.parsing import FLOWS
from .models import AdvancePolicy

SOURCES = {
    "EU": "https://taxation-customs.ec.europa.eu/customs/customs-security/import-control-system-2_en",
    "US": "https://www.cbp.gov/sites/default/files/2025-07/ACAS%20IG%20v2.3.4.3%20%28508%29.pdf",
    "CA": "https://www.cbsa-asfc.gc.ca/publications/dm-md/d3/d3-3-1-eng.html",
    "GB": "https://www.gov.uk/guidance/safety-and-security-declarations/safety-and-security-import-requirements-entry-summary-declarations",
    "CN": "https://online.customs.gov.cn/static/pages/guides/000629018002/000629018002.html",
    "AU": "https://www.abf.gov.au/importing-exporting-and-manufacturing/cargo-reporting-and-transhipped-goods/cargo-reports/cargo-reporter-obligations",
    "JP": "https://www.customs.go.jp/english/summary/advance5/index.htm",
    "NZ": "https://www.customs.govt.nz/business/trade-single-window-tsw/resource-material/technical-reference-documents",
}
SYSTEMS = {
    "EU": "ICS2 · ENS",
    "US": "CBP · ACAS",
    "CA": "CBSA · eManifest",
    "GB": "GB · Safety and Security",
    "CN": "中国海关 · 进出境舱单|China Customs · manifests",
    "AU": "ABF · Cargo report",
    "JP": "Japan Customs · AFR",
    "NZ": "NZ Customs · TSW",
    "local": "经核实的当地要求|Other local program",
}
POINTS = {
    "load": "装运前|Before loading",
    "depart": "启运前|Before departure",
    "arrive": "抵达前|Before arrival",
}
REPORTING = {
    "combined": "整份|Single filing",
    "multiple": "主分单分报|Multiple filings",
    "closure": "主分单及结束消息|With close message",
}
RULES = "advance-policies"
REPORTS = "advance-reports"
MODES_SUPPORTED = {
    "EU": ("ocean", "air", "road", "rail", "river"),
    "US": ("air",),
    "JP": ("ocean",),
    "AU": ("ocean", "air"),
    "NZ": ("ocean", "air"),
    "CA": ("ocean", "air", "rail", "road"),
    "GB": ("ocean", "air", "rail", "road"),
    "CN": ("ocean", "air", "rail", "road", "river"),
}
ROUTE = [
    country("jurisdiction", "报送法域|Jurisdiction"),
    choice("flow", "相对申报地的流向|Flow at jurisdiction", FLOWS),
    choice("mode", "方式|Mode", MODES),
]
INPUT = [
    *ROUTE,
    code("code", "规则代码|Code", 40),
    text("edition", "版本|Edition", 60),
    choice("scheme", "参考体系|Program", SYSTEMS),
    text("authority", "受理机构与渠道|Authority and channel", 140),
    text("source", "依据|Source", 500),
    choice("stage", "核验节点|Checkpoint", POINTS),
    choice("zone", "办理地时区|Filing time zone", {x: x for x in TIME_ZONES}),
    count("lead", "按本地依据提前分钟数|Lead minutes per local evidence", lo=0, hi=525600),
    choice("reporting", "分工|Filing arrangement", REPORTING),
    flag("require_address", "要求收发地址|Require party addresses", True),
    flag("require_hs", "核对商品编号|Check commodity codes"),
    day("valid_from", "适用起|From"),
    day("valid_until", "适用至|Through"),
    flag("mandatory", "对应起讫地强制核验至停用|Mandatory until withdrawn"),
    proof("本地要求、交接顺序和范围|Local requirements, timing and mandate"),
]
CAUTION = "按实际资料确定办理节点和提前量。配置和复核不会向主管机关发送。|Confirm deadlines, sequence and scope locally. No external transmission."


def match(d):
    market = d["jurisdiction"]
    system = "EU" if market in EU else market
    if d["flow"] != "import" and system != "CN":
        return ""
    if d["mode"] in MODES_SUPPORTED.get(system, ()):
        return system
    return ""


def applicable(consol):
    return Q(mode=consol.mode) & (
        Q(flow="import", jurisdiction=consol.destination[:2])
        | Q(flow="export", jurisdiction=consol.origin[:2])
    )


@register
class Policies(CustomsBoard):
    slug = RULES
    title = "舱单报送规则|Advance reporting rules"
    noun = "报送规则|Reporting rule"
    subtitle = "按地区、流向和运输方式管理预报期限及主分单报送职责。|Set lead times and responsibilities for pre-loading and pre-arrival reporting."
    states = CODES
    model = AdvancePolicy
    select = ("author__user", "reviewer__user")
    columns = [
        "编号|Rule",
        "法域|Market",
        "方向|Flow",
        "方式|Mode",
        "节点|Checkpoint",
        "提前分钟|Lead minutes",
        "分工|Scope",
        "状态|State",
    ]
    search = ("number", "code", "edition", "jurisdiction", "authority", "scheme")
    filters = {"jurisdiction": "jurisdiction", "mode": "mode", "flow": "flow"}

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            r.jurisdiction,
            label(FLOWS[r.flow]),
            label(MODES[r.mode]),
            label(POINTS[r.stage]),
            r.lead,
            label(REPORTING[r.reporting]),
            state(r.state, CODES),
        ]

    def overview(self, q):
        return page(notes=[note(CAUTION)])

    def display(self, r):
        return page(
            group(
                "适用范围|Scope",
                list(zip(self.columns, self.row(r), strict=True))
                + [
                    ("参考体系|Program", label(SYSTEMS[r.scheme])),
                    ("渠道|Channel", r.authority),
                    ("地区依据|Reference", r.source),
                    ("版本|Edition", r.edition),
                    ("时区|Zone", r.zone),
                    ("期间|Period", f"{r.valid_from} – {r.valid_until}"),
                    ("强制核验|Enforce", label("是|Yes" if r.mandatory else "否|No")),
                    (
                        "核对收发地址|Check addresses",
                        label("是|Yes" if r.require_address else "否|No"),
                    ),
                    ("核对归类编码|Check codes", label("是|Yes" if r.require_hs else "否|No")),
                ],
            ),
            group(
                "核验|Review",
                [
                    ("经办|Owner", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("结果|Decision", r.decision),
                    ("停用|Reason", r.reason),
                ],
            ),
            table(
                "已建舱单|Reports",
                ["业务|Report", "办理期限|Cutoff"],
                [[link(x, REPORTS), x.cutoff.isoformat()] for x in r.reports.order_by("-pk")[:25]],
            ),
            extra={"state": r.state},
        )

    @command(
        "plan", "查找报送参考|Find reference", ROUTE, create=True, preview=True, style="primary"
    )
    def plan(self, r, d):
        k = match(d)
        options = []
        if k:
            reporting = (
                "closure"
                if k == "CA"
                else "multiple"
                if (k == "EU" and d["mode"] in ("air", "ocean")) or k == "JP"
                else "combined"
            )
            options.append(
                option(
                    SYSTEMS[k],
                    "核对办理条件后调整|Check all fields against current local procedures",
                    dict(
                        d,
                        scheme=k,
                        source=SOURCES[k],
                        authority=SYSTEMS[k].split("|")[0],
                        reporting=reporting,
                    ),
                    [group("参考|Reference", [("来源|Source", SOURCES[k])])],
                )
            )
        options.append(option(SYSTEMS["local"], CAUTION, dict(d, scheme="local")))
        return suggestions("new", options, CAUTION)

    @command("new", "建立报送规则|New reporting rule", INPUT, create=True, help=CAUTION)
    def new(self, r, d):
        ensure(
            d["scheme"] == "local" or d["scheme"] == match(d),
            "参考体系与所选法域、流向、方式不符，请使用已核实的地方规则。",
        )
        if d["scheme"] == "EU" and d["mode"] not in ("air", "ocean"):
            ensure(d["reporting"] == "combined", "请核实此运输方式适用的完整报送安排。")
        ensure(d["valid_from"] <= d["valid_until"], "请核对适用期。")
        prior = self.query().filter(code=d["code"])
        ensure(not prior.filter(edition=d["edition"]).exists(), "报送版本重复。")
        ensure(
            not prior.exclude(
                **{k: d[k] for k in ("jurisdiction", "flow", "mode", "scheme")}
            ).exists(),
            "换版请保持范围和体系。",
        )
        return self.add(AdvancePolicy, "APR", author=self.req.member, **d)

    @command(
        "review",
        "复核报送规则|Review rule",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok and (old := self.query().filter(code=r.code, state="active").first()):
            ensure(r.pk > old.pk, "请勿启用已被新版本替代的草案。")
            revise(old, state="superseded", reason=r.number)
            record_event(self.req, old, "superseded", replacement=r.number)
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "withdraw", "停用|Withdraw", [proof()], roles=LEADS, when=lambda r: r.state == "active"
    )
    def withdraw(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"])
