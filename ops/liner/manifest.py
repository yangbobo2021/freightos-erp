# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operational load and discharge declarations, with independently evidenced decisions."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..access import LEADS, Conflict, revise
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
    route,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, instant, pair, proof, text
from ..boards.freight import CATEGORIES, digest, ensure
from ..models import Role
from .capacity import KINDS, LOTS, PORTS, ROUTE, candidates
from .models import OCCUPIED, PortManifest
from .schedule import LINE_TEAM, current
from .tally import validate

PATH = "liner-manifests"
FLOW = {"arrival": "进港|Arrival", "departure": "出港|Departure"}
MOVES = {"load": "本港装|Load", "discharge": "本港卸|Discharge", "through": "过境|Transit"}
STATUS = {
    "draft": "待复核|Draft",
    "approved": "待报送|Approved",
    "pending": "待回执|Awaiting response",
    "accepted": "已接受|Accepted",
    "exempt": "有豁免依据|Exemption",
    "rejected": "需更正|Rejected",
    "withdrawn": "已撤回|Withdrawn",
}
OPEN = ("draft", "approved", "pending")
DONE = ("accepted", "exempt")
TEAM = (*LINE_TEAM, Role.CUSTOMS)


def data(c, flow):
    all_lots = candidates(c.voyage).filter(state__in=OCCUPIED)
    if flow == "arrival":
        rows = all_lots.filter(origin__seq__lt=c.seq, destination__seq__gte=c.seq)
    else:
        rows = all_lots.filter(origin__seq__lte=c.seq, destination__seq__gt=c.seq)
    lines = []
    for r in rows.order_by("pk"):
        ensure(not r.recheck, "有订舱尚未核对班期变化。")
        validate(r, True)
        houses = []
        if r.booking_id:
            houses = list(
                r.booking.parts.filter(active=True)
                .order_by("pk")
                .values_list("shipment__hbl", flat=True)
            )
        lines.append(
            dict(
                move="load"
                if r.origin_id == c.pk
                else "discharge"
                if r.destination_id == c.pk
                else "through",
                lot=r.pk,
                number=r.number,
                reference=r.reference,
                bill=r.bill,
                houses=houses,
                customer=r.customer.name,
                origin=r.origin.port,
                destination=r.destination.port,
                kind=r.kind,
                category=r.category,
                goods=r.goods,
                units=r.quantity,
                equipment=r.equipment,
                demand=r.demand,
                marks=r.identifiers,
            )
        )
    v = c.voyage
    return dict(
        flow=flow,
        vessel=v.vessel,
        voyage=v.voyage,
        registry=v.registry,
        line=v.line,
        port=c.port,
        terminal=c.terminal,
        berth=c.berth,
        seq=c.seq,
        eta=c.eta.isoformat(),
        etd=c.etd.isoformat(),
        zone=c.zone,
        items=lines,
    )


def overview(x):
    return group(
        "航次与报送范围|Scope",
        [
            ("进出|Flow", label(FLOW[x["flow"]])),
            ("船名|Vessel", x["vessel"]),
            ("船舶登记|Registry", x["registry"]),
            ("航次|Voyage", x["voyage"]),
            ("承运人|Line", x["line"]),
            ("挂港|Port", x["port"]),
            ("码头|Terminal", x["terminal"]),
            ("泊位|Berth", x["berth"]),
            ("到港|Arrival", stamp(x["eta"])),
            ("离港|Departure", stamp(x["etd"])),
            ("委托数|Requests", len(x["items"])),
            ("单元总量|Units", sum(i["units"] for i in x["items"])),
        ],
    )


def cargo(x):
    return table(
        "货物清单|Manifest lines",
        [
            "作业|Move",
            "委托|Lot",
            "承运确认|Reference",
            "主单|Master bill",
            "分单|Houses",
            "客户|Customer",
            "装卸港|Route",
            "货型|Load",
            "货类|Category",
            "品名|Goods",
            "件箱数|Qty",
            "重量 kg|Gross kg",
            "体积 m³|Cube m³",
            "箱号或标识|IDs",
        ],
        [
            [
                label(MOVES[i["move"]]),
                _link(i),
                i["reference"],
                i["bill"],
                " · ".join(i["houses"]),
                i["customer"],
                i["origin"] + " → " + i["destination"],
                label(KINDS[i["kind"]]),
                label(CATEGORIES[i["category"]]),
                i["goods"],
                i["units"],
                i["demand"]["kg"],
                i["demand"]["cube"],
                ", ".join(x["code"] for x in i["marks"]),
            ]
            for i in x["items"]
        ],
    )


def _link(i):
    from ..boards.base import cell

    return cell(i["number"], route(LOTS, i["lot"]))


def lineage(c):
    return table(
        "舱单与更正|Manifests and amendments",
        [
            "舱单|Manifest",
            "进出|Flow",
            "版次|Rev",
            "机构|Authority",
            "报送号|Filed",
            "回执号|Receipt",
            "状态|Status",
        ],
        [
            [
                link(x, PATH),
                label(FLOW[x.flow]),
                x.revision,
                x.authority,
                x.reference,
                x.answer_ref,
                state(x.state, STATUS),
            ]
            for x in c.manifests.order_by("-pk")
        ],
    )


def active_manifest(c, flow):
    return c.manifests.filter(flow=flow).exclude(state="withdrawn").first()


def require(c, flow, at):
    x = data(c, flow)
    m = active_manifest(c, flow)
    if not x["items"] and not m and not c.manifests.filter(flow=flow, state="withdrawn").exists():
        return
    ensure(
        m and m.state in DONE and x == m.snapshot,
        "舱单未齐、回执待核实或货物有变，请重核进出港清单。",
    )
    ensure(not m.answered or m.answered <= at, "舱单回执晚于实际作业时刻。")


def matches(m):
    try:
        return data(m.call, m.flow) == m.snapshot
    except ValidationError:
        return False


def verify(m):
    if not matches(m):
        raise Conflict("舱单来源已变化，请撤回后按新资料报送。")


def update(board, m, status, **changes):
    revise(m, state=status, **changes)
    revise(m.call)
    key = "manifest-" + m.flow
    if status in DONE and matches(m):
        resolve_action(board.req, route(PORTS, m.call_id), key, "已核对舱单依据")
    elif status in ("rejected", "withdrawn", *DONE):
        request_action(
            board.req,
            route(PORTS, m.call_id),
            key,
            "处理舱单更正 · " + m.call.number,
            m.reference,
            owner=board.req.member,
        )


class Prepare(Board):
    @command(
        "prepare",
        "核对进出港舱单|Check manifest",
        [choice("flow", "进出港|Direction", FLOW)],
        roles=TEAM,
        preview=True,
        style="ai",
        when=lambda c: current(c.voyage) and c.state not in ("omitted", "sailed"),
    )
    def prepare(self, c, d):
        flow = d["flow"]
        current_manifest = active_manifest(c, flow)
        x = data(c, flow)
        before = (
            {r["lot"]: r for r in current_manifest.snapshot["items"]} if current_manifest else {}
        )
        now = {r["lot"]: r for r in x["items"]}
        changed = sum(before[k] != now[k] for k in before.keys() & now.keys())
        added = len(now.keys() - before.keys())
        removed = len(before.keys() - now.keys())
        ok = not current_manifest or current_manifest.state not in OPEN
        explanation = (
            "请审查关联货物及过境明细。|Check loaded, discharged and transit cargo."
            if ok
            else "有正在处理的版本，请先核对回执或撤回凭证。|An active revision requires a response or withdrawal."
        )
        return suggestions(
            "draft" if ok else "",
            [
                option(
                    FLOW[flow],
                    [
                        f"新增 {added} · 更改 {changed} · 移出 {removed}",
                        f"Added {added} · Changed {changed} · Removed {removed}",
                    ],
                    dict(flow=flow, snapshot=digest(x)),
                    [overview(x), cargo(x)],
                )
            ],
            explanation,
        )

    @command(
        "draft",
        "送审舱单|Submit manifest",
        [
            text("snapshot", "底稿版本|Version", 64, readonly=True),
            choice("flow", "方向|Flow", FLOW, readonly=True),
            text("authority", "受理方|Authority", 180),
            proof("核对依据或更正原因|Basis or amendment"),
        ],
        roles=TEAM,
        style="hidden",
        when=lambda c: current(c.voyage) and c.state not in ("omitted", "sailed"),
    )
    def draft(self, c, d):
        flow = d["flow"]
        prior = c.manifests.filter(flow=flow).first()
        ensure(not prior or prior.state not in OPEN, "已有未关闭版本。")
        x = data(c, flow)
        if digest(x) != d["snapshot"]:
            raise Conflict("舱单依据变化，请先核对更新。")
        m = self.add(
            PortManifest,
            "PM",
            call=c,
            flow=flow,
            revision=prior.revision + 1 if prior else 1,
            snapshot=x,
            submitted_by=self.req.member,
            authority=d["authority"],
            evidence=d["evidence"],
        )
        request_action(
            self.req,
            route(PORTS, c.pk),
            "manifest-" + flow,
            "核实舱单回执 · " + m.number,
            c.port,
            owner=self.req.member,
        )
        return PATH, m


@register
class Manifests(Board):
    slug = PATH
    title = "进出港舱单|Port manifests"
    subtitle = (
        "逐版比对装卸及过境货，核实报送与回执|Load, discharge and transit records by revision"
    )
    noun = "舱单|Manifest"
    module = "liner"
    states = STATUS
    model = PortManifest
    write = TEAM
    columns = (
        "舱单|Manifest",
        "航次|Voyage",
        "港口|Call",
        "进出|Flow",
        "版本|Revision",
        "报送号|Reference",
        "受理方|Authority",
        "状态|State",
    )
    search = (
        "number",
        "call__port",
        "call__voyage__voyage",
        "reference",
        "answer_ref",
        "authority",
    )
    filters = {"port": "call__port", "call": "call_id", "voyage": "call__voyage_id"}
    select = ("call__voyage", "submitted_by__user", "reviewer__user")

    def row(self, m):
        return [
            link(m, PATH),
            link(m.call.voyage, ROUTE, "voyage"),
            link(m.call, PORTS, "port"),
            label(FLOW[m.flow]),
            m.revision,
            m.reference,
            m.authority,
            state(m.state, STATUS),
        ]

    def display(self, m):
        x = m.snapshot
        valid = matches(m)
        live = active_manifest(m.call, m.flow) == m
        notes = []
        if not live:
            notes.append(
                note(
                    "历史版本，请查看挂靠记录中的最新舱单。|Historical revision. Check the latest manifest."
                )
            )
        elif not valid:
            notes.append(
                note(
                    "当前船货资料与底稿不同，须复核更正。|Source records changed. Check amendments.",
                    "danger",
                )
            )
        return page(
            overview(x),
            group(
                "处理记录|Record",
                [
                    ("挂靠|Call", link(m.call, PORTS)),
                    ("申报机构|Authority", m.authority),
                    ("提交人|Submitted", m.submitted_by.user.username),
                    ("核对或更正|Source", m.evidence),
                    ("复核人|Reviewer", m.reviewer.user.username if m.reviewer_id else ""),
                    ("复核意见|Review", m.review),
                    ("报送时间|Filed", stamp(m.sent)),
                    ("报送号|Reference", m.reference),
                    ("传输凭证|Handover", m.transmission),
                    ("回执时间|Received", stamp(m.answered)),
                    ("回执号|Response", m.answer_ref),
                    ("意见|Response details", m.reply),
                    ("撤回|Withdrawal", m.withdrawal),
                    ("版本摘要|Digest", digest(x)),
                ],
            ),
            cargo(x),
            lineage(m.call),
            notes=notes,
            prints=[
                dict(
                    title=pair("舱单核对件|Manifest review"),
                    code=f"{m.number} · {m.revision}",
                    sections=[overview(x), cargo(x)],
                    footer=pair(
                        "内部核对用，申报以主管机关规定与真实回执为准。|Internal review. Refer to the official filing and response."
                    ),
                )
            ],
            extra=dict(
                state=m.state, revision=m.revision, lines=x["items"], live=live, valid=valid
            ),
        )

    def downloads(self, m):
        return {"manifest": ("核对数据|Manifest data", m.number + ".json")}

    def download(self, m, key):
        return JSONRenderer().render(
            dict(
                number=m.number,
                revision=m.revision,
                status=m.state,
                scope="internal-review",
                manifest=m.snapshot,
            )
        ), "application/json"

    @command(
        "review",
        "复核港口舱单|Review port manifest",
        [
            choice(
                "decision",
                "复核结论|Decision",
                {
                    "approved": "批准报送|Approve",
                    "rejected": "退回|Return",
                    "exempt": "已核实无需报送|Documented exemption",
                },
            ),
            proof("复核或豁免凭据|Review or exemption evidence"),
        ],
        roles=LEADS,
        when=lambda m: m.state == "draft",
        style="primary",
    )
    def review(self, m, d):
        ensure(m.submitted_by_id != self.req.member.pk, "请由另一名负责人复核。")
        if d["decision"] != "rejected":
            verify(m)
        update(self, m, d["decision"], reviewer=self.req.member, review=d["evidence"])

    @command(
        "file",
        "登记实际报送|Record filing",
        [
            instant("at", "报送时间|Filed"),
            text("reference", "报送号|Filing reference"),
            proof("传输凭证|Transmission evidence"),
        ],
        when=lambda m: m.state == "approved",
        style="primary",
    )
    def file(self, m, d):
        verify(m)
        ensure(d["at"] <= timezone.now(), "请登记已经发生的报送。")
        ensure(
            not PortManifest.objects.filter(
                workspace=self.ws, authority=m.authority, reference=d["reference"]
            ).exists(),
            "相同受理方的传输编号重复。",
        )
        update(
            self, m, "pending", sent=d["at"], reference=d["reference"], transmission=d["evidence"]
        )

    @command(
        "answer",
        "登记舱单回执|Record response",
        [
            instant("at", "回执时间|Received"),
            text("reference", "回执编号|Response ID"),
            choice(
                "decision",
                "受理结果|Result",
                {"accepted": "已接受|Accepted", "rejected": "退修|Rejected"},
            ),
            proof("回执凭证|Response evidence"),
        ],
        when=lambda m: m.state == "pending",
        style="primary",
    )
    def answer(self, m, d):
        ensure(m.sent <= d["at"] <= timezone.now(), "请核对报送与实际收到回执的时间。")
        update(
            self, m, d["decision"], answered=d["at"], answer_ref=d["reference"], reply=d["evidence"]
        )

    @command(
        "withdraw",
        "撤回记录|Withdraw",
        [proof("撤回及报送撤销凭证|Withdrawal evidence")],
        roles=LEADS,
        when=lambda m: m.state in OPEN,
        style="danger",
    )
    def withdraw(self, m, d):
        update(self, m, "withdrawn", withdrawal=d["evidence"])
