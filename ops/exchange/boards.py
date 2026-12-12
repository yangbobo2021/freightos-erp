# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import FINANCE, LEADS, require, revise
from ..boards.base import (
    Board,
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
from ..boards.forms import Lookup, choice, code, csvfile, day, flag, lines, number, proof, text
from ..boards.freight import amount_text, country, currency, money
from ..controls.registers import CODES, REVIEW
from ..models import Role
from ..money import formatted, rounded
from . import service, sources
from .models import RateSheet
from .sources import KINDS, SOURCES


def sheets(kind):
    return Lookup(
        RateSheet,
        ("number", "series", "jurisdiction", "base", "edition", "source"),
        lambda x: f"{x.number} · {x.series} · {x.base} · {x.start} → {x.end}",
        {"state": "active", "kind": kind},
    )


TEAM = (*FINANCE, Role.CUSTOMS)
PERIOD = [day("start", "适用起日|From"), day("end", "适用至|Until")]
EDITION = [code("series", "系列|Series", 40), text("edition", "版本|Edition", 80)]
CUSTOM = [
    *EDITION,
    choice("kind", "用途|Use", KINDS),
    currency("base", "基准币|Base unit"),
    country("jurisdiction", "适用法域|Jurisdiction", required=False),
    *PERIOD,
    text("source", "原始依据|Source", 300),
]
CHECK = proof("来源、使用权和适用期核实|Source, permission and dates")
TYPES = {
    "inverse": "疑似倒置|Possible inversion",
    "shift": "变动较大|Large change",
    "": "常规|Within band",
}
FX = "exchange-rates"


def quotes(base, rates, checks=None):
    data = {x["currency"]: x for x in (checks or {}).get("rows", [])}
    rows = []
    for k, v in sorted(rates.items()):
        if k == base:
            continue
        x = data.get(k, {})
        rows.append(
            [
                k,
                v,
                x.get("last", ""),
                x.get("samples", ""),
                x.get("median", ""),
                x.get("percent", ""),
                label(TYPES[x["alert"]], "warning" if x["alert"] else "") if x else "",
            ]
        )
    return table(
        [f"每 1 {base} 对应外币单位", f"Foreign units per 1 {base}"],
        [
            "币种|Currency",
            "当前|Rate",
            "上次|Previous",
            "样本数|Samples",
            "中位数|Median",
            "较上次 %|Change %",
            "检查|Check",
        ],
        rows,
    )


def permitted(board, kind):
    if kind in ("accounting", "planning"):
        require(board.req, FINANCE)


@register
class Sheets(Board):
    module = "finance"
    model = RateSheet
    slug = FX
    noun = "汇率表|Rate sheet"
    title = "汇率管理|Exchange rates"
    subtitle = "核对适用期、用途、基准方向、版本与异常波动。|Verify purpose, dates, quotation basis, revisions and unusual changes."
    write = TEAM
    read = (*TEAM, Role.AUDITOR)
    states = CODES
    select = ("author__user", "reviewer__user")
    columns = [
        "汇率表|Sheet",
        "系列|Series",
        "用途|Use",
        "基准|Base",
        "版本|Edition",
        "适用期|Period",
        "法域|Market",
        "状态|State",
    ]
    search = ("series", "number", "base", "source", "edition", "jurisdiction")
    filters = {"kind": "kind", "jurisdiction": "jurisdiction", "base": "base"}
    order = ("-start", "-pk")

    def query(self):
        q = super().query().defer("original")
        if self.req.member.role == Role.CUSTOMS:
            q = q.filter(kind__in=("customs", "reference"))
        return q

    def visible(self, obj):
        return [x for x in super().visible(obj) if x["code"] != "store"]

    def row(self, s):
        return [
            link(s, self.slug),
            s.series,
            label(KINDS[s.kind]),
            s.base,
            s.edition,
            f"{s.start} → {s.end}",
            s.jurisdiction,
            state(s.state, CODES),
        ]

    def display(self, s):
        count = sum(bool(x["alert"]) for x in s.checks.get("rows", []))
        alerts = []
        if count:
            alerts.append(
                note(
                    "核实异常波动、币种精度及是否把直接汇率与倒数混用。|Review unusual changes, decimal precision and quotation direction.",
                    "warning",
                )
            )
        if s.kind == "reference":
            alerts.append(
                note(
                    "仅作市场参考，不能用于申报、开票或记账。|Reference only. No customs or transaction use.",
                    "warning",
                )
            )
        return page(
            group(
                "原始依据|Source",
                [
                    ("用途|Purpose", label(KINDS[s.kind])),
                    ("基准币|Base", s.base),
                    ("适用区域|Market", s.jurisdiction),
                    ("适用日期|Period", f"{s.start} → {s.end}"),
                    ("版本|Edition", s.edition),
                    ("来源|Publisher", s.source),
                    ("资料|Format", label(SOURCES[s.format])),
                    ("SHA-256", s.checksum),
                    ("对比版本|Compared with", s.checks.get("number", "")),
                    ("经办|Created", s.author.user.username),
                    ("依据|Evidence", s.evidence),
                    ("复核|Reviewed", s.reviewer.user.username if s.reviewer else ""),
                    ("意见|Decision", s.decision),
                    ("停用|Retired", s.reason),
                ],
            ),
            quotes(s.base, s.rates, s.checks),
            notes=alerts,
            metrics=[("外币|Quotes", len(s.rates) - 1), ("待核变化|Changes flagged", count)],
            extra=dict(state=s.state, alerts=count, rates=s.rates, source=s.source, kind=s.kind),
        )

    @command(
        "new",
        "登记汇率|Enter rates",
        [
            *CUSTOM,
            lines(
                "rows",
                "每 1 基准币的外币量|Foreign units per one base",
                [
                    currency(),
                    number(
                        "rate",
                        "汇率|Rate",
                        lo="0.000000000001",
                        hi="9999999999.999999999999",
                        places=12,
                    ),
                ],
                hi=240,
            ),
            CHECK,
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        permitted(self, d["kind"])
        rows = [(x["currency"], x["rate"]) for x in d.pop("rows")]
        original = "currency,rate\n" + "".join(f"{k},{amount_text(v)}\n" for k, v in rows)
        return service.stage(
            self, dict(d, format="manual", original=original, rates=sources.rates(rows, d["base"]))
        )

    @command(
        "csv",
        "导入汇率|Import sheet",
        [
            *CUSTOM,
            csvfile("original", "授权 CSV|Authorized CSV", sources.LIMIT, hint="currency,rate"),
            CHECK,
        ],
        create=True,
    )
    def csv(self, r, d):
        permitted(self, d["kind"])
        rows, _ = sources.read_csv(d["original"])
        return service.stage(self, dict(d, format="csv", rates=sources.rates(rows, d["base"])))

    @command(
        "hmrc",
        "导入英国月表|Import HMRC month",
        [
            text("edition", "公布版本|Publication", 80),
            csvfile("original", "英国关务月度 CSV|HMRC monthly CSV", sources.LIMIT),
            CHECK,
        ],
        create=True,
        help="请核对英国税务海关总署月表原件，每 1 英镑对应外币单位。|Use the monthly HMRC publication, in foreign units per pound.",
    )
    def hmrc(self, r, d):
        rows, dates = sources.read_csv(d["original"], True)
        return service.stage(
            self,
            dict(
                d,
                series="HMRC-GBP",
                kind="customs",
                format="hmrc",
                start=dates[0],
                end=dates[1],
                source=sources.HMRC,
                base="GBP",
                jurisdiction="GB",
                rates=sources.rates(rows, "GBP"),
            ),
        )

    @command(
        "daily",
        "欧洲央行参考价|ECB reference rates",
        create=True,
        preview=True,
        help="从欧洲央行读取公开日表，不会发送业务资料。仅作市场参考。|Read the public daily file from the ECB. No business data is sent. For information only.",
    )
    def daily(self, r, d):
        x = sources.fetch()
        return suggestions(
            "store",
            [
                option(
                    ["参考日 " + str(x["start"]), "Reference date " + str(x["start"])],
                    "使用文件所载日期。仅作行情参考。|Uses the publication date. Information only.",
                    {"snapshot": sources.ticket(self.req, x)},
                    [quotes(x["base"], x["rates"])],
                )
            ],
            x["source"],
        )

    @command(
        "store",
        "登记参考日表|Stage reference sheet",
        [text("snapshot", "参考数据|Source", 500000, readonly=True), CHECK],
        create=True,
    )
    def store(self, r, d):
        return service.stage(
            self, dict(sources.unpack(self.req, d["snapshot"]), evidence=d["evidence"])
        )

    @command(
        "review",
        "复核汇率|Review rates",
        [
            choice("decision", "复核结果|Review", REVIEW),
            flag(
                "outliers",
                "已核实异常变化和报价方向|Unusual changes and quotation direction verified",
            ),
            flag("replace", "同区间旧版一并停用|Replace the previous edition for these dates"),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        service.approve(self, r, d)

    @command(
        "retire",
        "停止使用|Withdraw rates",
        [proof()],
        when=lambda r: r.state == "active",
        roles=LEADS,
        style="danger",
    )
    def retire(self, r, d):
        revise(r, state="withdrawn", reason=d["evidence"])

    @command(
        "convert",
        "换算试算|Convert amount",
        [
            day("at", "使用日期|Date"),
            currency("source", "原币|From"),
            currency("target", "目标币|To"),
            money("amount", "金额|Amount"),
        ],
        preview=True,
        when=lambda r: r.state == "active",
    )
    def calc(self, r, d):
        a, b = d["source"], d["target"]
        result = service.convert(r, d["amount"], a, b, d["at"], r.kind, r.jurisdiction)
        ratio = service.factor(r, a, b)
        return suggestions(
            "",
            [
                option(
                    b + " " + formatted(result, b),
                    a + " " + formatted(d["amount"], a) + " × " + amount_text(rounded(ratio, 18)),
                    {},
                    [
                        group(
                            "依据|Source",
                            [
                                (a, r.rates[a]),
                                (b, r.rates[b]),
                                ("版本|Edition", r.edition),
                                ("用途|Purpose", label(KINDS[r.kind])),
                            ],
                        )
                    ],
                )
            ],
            "按目标币种精度取整。|Rounded to target currency scale.",
        )
