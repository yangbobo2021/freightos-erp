# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from ..access import LEADS, revise
from ..boards.base import (
    command,
    group,
    label,
    link,
    option,
    page,
    register,
    route,
    state,
    suggestions,
    table,
)
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, day, lines, proof, text
from ..boards.freight import CATEGORIES, ensure, qty
from . import common as c
from .availability import checks_for
from .models import Fleet, FleetLicence, RoadAsset, RoadDriver


def owner(r):
    if r.driver_id:
        return c.name(r.driver)
    if r.asset_id:
        return c.plate(r.asset)
    return c.site(r.fleet)


def status(r):
    today = c.local(r.fleet)
    if r.state == "active":
        if r.start > today:
            return label("尚未生效|Future", "draft")
        if r.end < today:
            return label("已过期|Expired", "blocked")
        if r.end - today <= timedelta(days=30):
            return label("即将到期|Expires soon", "warning")
    return state(r.state, c.GRANTS)


def list_rights(q):
    return table(
        "核准范围|Credentials",
        [
            "证明|Credential",
            "类型|Type",
            "国家地区|Territories",
            "开始|From",
            "截止|Through",
            "状态|Status",
        ],
        [
            [
                link(r, c.CERTS),
                label(c.PAPERS[r.kind]),
                " · ".join(r.countries),
                str(r.start),
                str(r.end),
                status(r),
            ]
            for r in q.select_related("fleet").order_by("-end", "-pk")[:60]
        ],
    )


def follow(board, r):
    key = route(c.CERTS, r.pk)
    resolve_action(board.req, key, "fleet-right", r.state)
    if r.state == "draft":
        request_action(board.req, key, "fleet-right", r.number + " · 独立复核车队资质")
    if r.state == "active":
        request_action(
            board.req,
            key,
            "fleet-right",
            r.number + " · 到期前复核或续办",
            due=max(r.start, r.end - timedelta(days=30)),
            urgent=False,
        )


@register
class Credentials(c.RoadBoard):
    slug = c.CERTS
    title = "车队资质|Fleet credentials"
    subtitle = "核对业务地域、准运范围和有效日期。可从车队、司机或设备登记申请。|Verify territory, cargo scope and validity. File from a fleet, driver or asset."
    noun = "资质|Credential"
    states = c.GRANTS
    model = FleetLicence
    order = ("end", "pk")
    columns = [
        "编号|Number",
        "持有人|Holder",
        "类型|Type",
        "生效|Effective",
        "截止|Expires",
        "状态|State",
    ]
    search = ("number", "reference", "fleet__code", "driver__name", "asset__registration", "issuer")
    select = ("driver", "asset", "fleet")
    filters = {"fleet": "fleet_id", "driver": "driver_id", "asset": "asset_id"}

    def row(self, r):
        return [
            link(r, self.slug, hint=r.reference),
            owner(r),
            label(c.PAPERS[r.kind]),
            str(r.start),
            str(r.end),
            status(r),
        ]

    def display(self, r):
        return page(
            group(
                "核准资料|Authorisation",
                [
                    ("持有人|Holder", owner(r)),
                    ("车队|Fleet", c.site(r.fleet)),
                    ("类型|Type", label(c.PAPERS[r.kind])),
                    ("出具方|Issued by", r.issuer),
                    ("档案索引|File reference", r.reference),
                    ("生效至截止|Period", f"{r.start} → {r.end} · {r.fleet.zone}"),
                    ("当前效力|Current status", status(r)),
                    ("国家或地区|Territories", " · ".join(r.countries)),
                    ("申请人|Requester", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("复核依据|Review", r.decision),
                    (
                        "撤销人|Revoked by",
                        r.withdrawn_by.user.username if r.withdrawn_by_id else "",
                    ),
                    ("撤销依据|Revocation", r.reason),
                ],
            ),
            table(
                "货类范围|Cargo scope",
                ["货类|Category"],
                [[label(CATEGORIES[x])] for x in r.categories],
            ),
            table(
                "准驾车型|Licensed classes", ["车型|Class"], [[label(c.POWER[x])] for x in r.types]
            )
            if r.driver_id
            else None,
            extra=dict(
                state=r.state,
                start=str(r.start),
                end=str(r.end),
                countries=r.countries,
                types=r.types,
                categories=r.categories,
            ),
        )

    @command(
        "review",
        "复核资质|Review credential",
        [
            choice(
                "decision", "处理|Decision", {"accept": "核实通过|Approve", "reject": "驳回|Reject"}
            ),
            proof("独立复核依据|Independent evidence"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        ensure(r.author_id != self.req.member.pk, "请由申请人以外的主管复核。")
        ok = d["decision"] == "accept"
        if ok:
            ensure(
                c.local(r.fleet) <= r.end
                and r.fleet.state == "active"
                and (r.driver or r.asset or r.fleet).state == "active"
                and (not r.fleet.partner_id or r.fleet.partner.active),
                "请核对有效期和资源状态。",
            )
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )
        follow(self, r)

    @command(
        "revoke",
        "撤销资格|Revoke",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
        style="danger",
    )
    def revoke(self, r, d):
        revise(r, state="revoked", reason=d["evidence"], withdrawn_by=self.req.member)
        follow(self, r)
        from .shifts import warn

        warn(self, r.fleet.duties, "licence")


class Profile(c.RoadBoard):
    states = c.ACTIVE

    def headline(self, r):
        return r.code + " · " + (r.registration if isinstance(r, RoadAsset) else r.name)

    @command(
        "suspend", "暂停使用|Suspend", [proof()], when=lambda r: r.state == "active", style="danger"
    )
    def suspend(self, r, d):
        revise(r, state="blocked", reason=d["evidence"])
        from .shifts import resource_change

        resource_change(self, r)

    @command(
        "resume", "解除暂停|Resume", [proof()], roles=LEADS, when=lambda r: r.state == "blocked"
    )
    def resume(self, r, d):
        revise(r, state="active", reason=d["evidence"])

    def grant_fields(self, r):
        holder = []
        if isinstance(r, Fleet):
            holder = [
                choice("kind", "核准项目|Type", {x: c.PAPERS[x] for x in ("operator", "insurance")})
            ]
        elif isinstance(r, RoadDriver):
            holder = [
                lines(
                    "types",
                    "准驾车型|Licensed classes",
                    [choice("type", "车型|Class", c.POWER)],
                    hi=len(c.POWER),
                )
            ]
        return [
            *holder,
            text("issuer", "出具方|Issuer", 140),
            text("reference", "证明索引|Credential file reference", 90),
            day("start", "生效日|From"),
            day("end", "截止日|Through"),
            c.areas(),
            c.goods(),
            proof("核发与查验依据|Source verification"),
        ]

    @command(
        "file",
        "登记资质|File credential",
        "grant_fields",
        when=lambda r: r.state == "active",
        style="primary",
    )
    def qualify(self, r, d):
        f = c.subject(r)
        ensure(
            f.state == "active" and d["start"] <= d["end"] and c.local(f) <= d["end"],
            "请核对车队和有效期。",
        )
        if isinstance(r, RoadDriver):
            d.update(kind="driver", driver=r, types=c.unique(d["types"], "type"))
        elif isinstance(r, RoadAsset):
            d.update(kind="asset", asset=r, types=[])
        else:
            d.update(types=[])
        d.update(
            countries=c.unique(d["countries"], "country"),
            categories=c.unique(d["categories"], "category"),
        )
        right = self.add(FleetLicence, "FC", fleet=f, author=self.req.member, **d)
        follow(self, right)
        return c.CERTS, right

    def period_fields(self, r):
        fields = [*c.interval(), c.areas(), c.goods()]
        if isinstance(r, RoadDriver):
            fields.append(choice("power", "拟驾驶车型|Planned class", c.POWER))
        if isinstance(r, RoadAsset):
            fields.append(qty("km", "预计增加 km|Expected km", "0", default="0"))
        return fields

    @command("check", "查可用范围|Check scope", "period_fields", roles=c.INSPECT, preview=True)
    def check_scope(self, r, d):
        results = checks_for(self.ws, r, d)
        n = sum(not x.passed for x in results)
        return suggestions(
            "",
            [
                option(
                    (f"需处理 {n} 项|{n} unresolved" if n else "所选范围已核实|Scope covered"),
                    "实际排班还将核对组合、工时和时段。|Resource pairing, hours and reservations are checked at scheduling.",
                    {},
                    [
                        table(
                            "逐项核对|Checks",
                            ["资源|Resource", "结果|Outcome", "说明|Reason", "证明|Records"],
                            [
                                [
                                    x.resource,
                                    label("通过|Pass", "active")
                                    if x.passed
                                    else label("阻止|Blocked", "blocked"),
                                    label(x.reason),
                                    ", ".join(x.evidence),
                                ]
                                for x in results
                            ],
                        )
                    ],
                )
            ],
            "按所属车队当地日期检查完整区间。|Covers the entire interval in fleet time.",
        )
