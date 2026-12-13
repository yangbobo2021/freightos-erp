# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Directed, time-bounded, independently approved travel data."""

import re

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import LEADS, revise
from ..boards import sheets
from ..boards.base import command, group, link, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, count, lines, proof, sheetfile, text, validate
from ..boards.freight import amount_text as num
from ..boards.freight import canonical_digest, currency, ensure, qty
from ..money import require_amount
from ..regions import COUNTRY_CODES
from . import common as c
from . import places
from .models import RoadLink, RoadMatrix, RoadPlace
from .reading import fold

MATRICES = "road-matrices"
SELECT = Lookup(
    RoadMatrix,
    ("number", "reference", "provider"),
    lambda r: r.reference + " · " + r.currency + " · " + str(r.count),
    {"state": "active"},
)
FIELDS = [
    text("origin", "起点代码|Origin", 40),
    text("destination", "终点代码|Destination", 40),
    qty("km", "公路距离 km|Road km"),
    count("drive", "行驶分钟|Driving min", 1, 2880),
    qty("gross", "限重 kg|Gross limit kg"),
    qty("clearance", "限高 m|Height limit m"),
    qty("toll", "通行费|Toll", "0", default="0"),
    text(
        "via",
        "途经国家地区代码|Transit countries",
        500,
        False,
        hint="中转地域用空格分隔，起讫地域已计入。|Space-separated codes. Endpoints included automatically.",
    ),
]
NAMES = {fold(s): f.key for f in FIELDS for s in (f.key, *f.label.split("|"))}
INPUT = [
    text("reference", "数据版本|Edition"),
    text("provider", "供应方及适用范围|Source and scope", 180),
    *c.interval(),
    lines(
        "classes",
        "适用动力车型|Vehicle classes",
        [choice("kind", "车型|Class", c.POWER)],
        hi=len(c.POWER),
    ),
    c.goods(),
    currency(),
    sheetfile(
        "data",
        "路段表 · CSV / XLSX|Distance matrix · CSV / XLSX",
        required=False,
        limit=4_000_000,
        hint="表格最多 5000 行，表头用 origin,destination,km,drive,gross,clearance,toll,via。也可在下方手填。|Up to 5000 rows. Headings origin,destination,km,drive,gross,clearance,toll,via. Or enter legs below.",
    ),
    lines("arcs", "手工录入路段|Manual legs", FIELDS, lo=0, hi=100),
    proof("道路、适用限制及数据授权依据|Routing source, restrictions and licence"),
]


def load(board, d):
    data, arcs = d.pop("data"), d.pop("arcs")
    ensure(bool(data) != bool(arcs), "请上传路段表或手工录入，二选一。")
    source = ""
    if data:
        source, header, rows = sheets.read(data, limit=5000, width=len(FIELDS))
        names = [NAMES.get(fold(k)) for k in header]
        ensure(
            all(names)
            and len(set(names)) == len(names)
            and {x.key for x in FIELDS[:6]} <= set(names),
            "请核对路段表列名。",
        )
        items = []
        for n, values in rows:
            ensure(len(values) <= len(names), f"第 {n} 行超过表头。")
            try:
                items.append(
                    (
                        n,
                        validate(
                            FIELDS,
                            board.req,
                            None,
                            {k: v for k, v in zip(names, values, strict=False) if v != ""},
                        ),
                    )
                )
            except ValidationError as ex:
                raise ValidationError(f"第 {n} 行 · " + sheets.message(ex.detail)) from ex
    else:
        items = list(enumerate(arcs, 1))
    sites = {
        p.code.casefold(): p
        for p in RoadPlace.objects.filter(workspace=board.ws, state="active").select_related(
            "warehouse"
        )
        if not p.warehouse_id or p.warehouse.state == "open"
    }
    links = []
    seen = set()
    for n, vals in items:
        a, b = (sites.get(vals[k].casefold()) for k in ("origin", "destination"))
        msg = f"第 {n} 行 · "
        ensure(a and b and a != b, msg + "起讫场所代码无效或相同。")
        ensure((a.pk, b.pk) not in seen, msg + "重复的有向路段。")
        seen.add((a.pk, b.pk))
        areas = {a.place[:2], b.place[:2]} | {
            v for v in re.split(r"[\s,，/]+", vals.pop("via").upper()) if v
        }
        ensure(areas <= set(COUNTRY_CODES), msg + "途经国家或地区代码无效。")
        ensure(vals["km"] < 100000 and vals["clearance"] < 100, msg + "请核对距离与限高的单位。")
        require_amount(vals["toll"], d["currency"], positive=False)
        links.append(
            {
                **vals,
                "origin_id": a.pk,
                "destination_id": b.pk,
                "countries": sorted(areas),
                "row": n,
            }
        )
        del links[-1]["origin"], links[-1]["destination"]
    d.update(source=source, digest=canonical_digest(links), count=len(links))
    return links


@register
class Matrices(c.RoadBoard):
    slug = MATRICES
    model = RoadMatrix
    title = "货车路段与通行费|Road matrices"
    subtitle = "按供应来源核对方向、车型、途经地域与数据时效。|Verify directed road data and permitted vehicles by source."
    noun = "路段版本|Road matrix"
    states = c.GRANTS
    select = ("author__user", "reviewer__user")
    search = (
        "number",
        "reference",
        "provider",
        "digest",
        "arcs__origin__code",
        "arcs__destination__code",
    )
    columns = [
        "路段版本|Edition",
        "提供方|Provider",
        "路段数|Legs",
        "有效至|Through",
        "币种|Currency",
        "状态|Status",
    ]

    def row(self, r):
        return [
            link(r, self.slug, "reference", r.number),
            r.provider,
            r.count,
            stamp(r.end),
            r.currency,
            state(r.state, self.states),
        ]

    def display(self, r):
        edges = r.arcs.select_related("origin", "destination").order_by("row")
        return page(
            group(
                "通行数据|Routing source",
                [
                    ("版本|Edition", r.reference),
                    ("提供方|Source", r.provider),
                    ("起始|From", stamp(r.start)),
                    ("有效至|Until", stamp(r.end)),
                    ("车型|Classes", ", ".join(r.classes)),
                    ("适用货类|Cargo", ", ".join(r.categories)),
                    ("依据|Evidence", r.evidence),
                    ("录入人|Author", r.author.user.username),
                    ("审批人|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("审批|Decision", r.decision),
                    ("撤回|Withdrawal", r.reason),
                    ("路段摘要|Data digest", r.digest),
                    ("原表摘要|Source digest", r.source),
                ],
            ),
            table(
                "有向路段|Directed legs",
                [
                    "行|Row",
                    "起点|From",
                    "终点|To",
                    "地域|Coverage",
                    "km",
                    "分钟|Minutes",
                    "限重 kg|Max kg",
                    "限高 m|Height m",
                    ["通行费 " + r.currency, "Toll " + r.currency],
                ],
                [
                    [
                        x.row,
                        places.addr(x.origin),
                        places.addr(x.destination),
                        " · ".join(x.countries),
                        num(x.km),
                        x.drive,
                        num(x.gross),
                        num(x.clearance),
                        num(x.toll),
                    ]
                    for x in edges
                ],
            ),
            extra=dict(count=r.count, state=r.state),
        )

    @command(
        "new",
        "登记路段版本|Register matrix",
        INPUT,
        create=True,
        style="primary",
        help="每个方向单独登记。请使用含交通和通行条件的适用数据。|Enter each direction separately, with applicable traffic and road restrictions.",
    )
    def new(self, r, d):
        ensure(d["start"] < d["end"] and d["end"] > timezone.now(), "请核对有效时段。")
        d.update(
            classes=c.unique(d["classes"], "kind"), categories=c.unique(d["categories"], "category")
        )
        links = load(self, d)
        r = self.add(RoadMatrix, "MX", author=self.req.member, **d)
        RoadLink.objects.bulk_create(
            [RoadLink(workspace=self.ws, matrix=r, **x) for x in links], batch_size=300
        )
        return r

    @command(
        "review",
        "核准路段|Review matrix",
        [
            choice(
                "decision", "复核|Decision", {"accept": "通过|Approve", "reject": "拒绝|Reject"}
            ),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        ensure(r.author_id != self.req.member.pk, "请由独立主管审批。")
        ok = d["decision"] == "accept"
        if ok:
            ensure(
                r.end > timezone.now()
                and not r.arcs.exclude(
                    origin__state="active", destination__state="active"
                ).exists(),
                "版本已过时或场所已停用。",
            )
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "revoke",
        "撤销路段版本|Withdraw matrix",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="danger",
    )
    def revoke(self, r, d):
        revise(r, state="revoked", reason=d["evidence"])
        from django.db.models import Q

        from .models import RoadPlan
        from .plans import warn

        for plan in (
            RoadPlan.objects.filter(
                Q(runs__revised_matrix=r) | Q(matrix=r, runs__revised_matrix=None)
            )
            .exclude(state__in=("void", "complete"))
            .distinct()
        ):
            warn(self, plan, "路段数据已撤回")
