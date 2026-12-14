# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Ocean requests, their channels, and the unfulfilled forward book."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.utils import timezone

from ..sea.models import Booking, CarrierRequest
from ..sea.service import BOOKING, CHANNELS, RELATION, REPLY, REQUEST, SERVICE
from .definitions import LANE, Fact, Measure, Report, count, dim, distinct, extra, lane, mean, rate
from .desk import hours
from .query import instant

WAYS = {**CHANNELS, "verified": "书面补认|Reconciled"}
DIMS = (
    "carrier",
    *LANE,
    "mode",
    "direction",
    "service",
    "equipment",
    "relation",
    "category",
    "office",
    "state",
)
LIVE = ("requested", "change", "confirmed", "cancelling")


def dimensions(ws, b, snapshot=None):
    c = b.consol
    data = snapshot or {}
    route = SimpleNamespace(
        origin=data.get("origin", c.origin), destination=data.get("destination", c.destination)
    )
    return dict(
        **lane(route),
        carrier=dim(data.get("carrier", c.carrier)),
        mode=dim(c.mode),
        direction=dim(c.direction),
        service=dim(b.service, SERVICE[b.service]),
        equipment=dim(data.get("equipment", b.equipment)),
        relation=dim(b.relation, RELATION[b.relation]),
        category=dim(data.get("category", b.category)),
        office=dim(ws.pk, ws.name),
        state=dim(b.state, BOOKING[b.state]),
    )


def automated(channel):
    return None if channel in ("unknown", "verified") else channel == "exchange"


def requests(ws, q):
    column = "at" if q.by == "applied" else "reply_time"
    rows = CarrierRequest.objects.filter(workspace=ws, **q.window(column, True))
    rows = rows.select_related("booking__consol", "actor__user").order_by("-" + column, "-pk")
    for r in rows.iterator(chunk_size=300):
        b = r.booking
        initial = r.kind == "book"
        confirm = r.reply == "accept"
        supplement = r.submitted_via == "verified"
        answered = r.reply_time is not None and not supplement
        via = automated(r.submitted_via)
        reply = automated(r.replied_via)
        dims = dimensions(ws, b, r.snapshot)
        dims.update(
            kind=dim(r.kind, REQUEST[r.kind]),
            reply=dim(r.reply, REPLY[r.reply]),
            channel=dim(r.submitted_via, WAYS[r.submitted_via]),
            reply_channel=dim(r.replied_via, WAYS[r.replied_via]) if r.reply_time else dim(None),
            owner=dim(r.actor_id, r.actor.user.username),
        )
        values = dict(
            booking=(b.pk,),
            initial=initial,
            accepted=initial and confirm,
            acceptance=confirm if initial and answered else None,
            converted=bool(b.carrier_ref) if initial else None,
            rejected=initial and r.reply == "reject",
            changed=r.reply == "change",
            amend=r.kind == "amend" and not supplement,
            cancelled=r.kind == "cancel" and confirm,
            awaiting=r.reply == "pending",
            supplement=supplement,
            responded=answered,
            response=hours(r.at, r.reply_time) if answered else None,
            external=via is True,
            manual=via is False,
            unknown=r.submitted_via == "unknown",
            automation=via,
            manual_share=not via if via is not None else None,
            reply_unknown=answered and reply is None,
            auto_reply=reply if answered else None,
            manual_reply=not reply if answered and reply is not None else None,
        )
        notes = [
            extra("集运|Consolidation", b.consol.number, f"/consols/{b.consol_id}"),
            extra("提交|Requested", timezone.localtime(r.at).isoformat(timespec="minutes")),
            extra(
                "回执|Reply",
                timezone.localtime(r.reply_time).isoformat(timespec="minutes")
                if r.reply_time
                else "",
            ),
            extra("申请版本|Revision", r.seq),
            extra("申请时预计离港|ETD at submission", r.snapshot["etd"]),
            extra("承运确认号|Carrier reference", r.reference),
        ]
        yield Fact(
            timezone.localdate(getattr(r, column)),
            b.number + " / " + str(r.seq),
            f"/work/ocean-bookings/{b.pk}",
            dims,
            values,
            notes,
            b.service_ref,
        )


def history(ws, day):
    # Reference period is by initial submission, never by last amendment.
    q = CarrierRequest.objects.filter(
        workspace=ws,
        kind="book",
        at__gte=instant(day - timedelta(days=90)),
        at__lt=instant(day),
        reply_time__lt=instant(day),
    )
    past = defaultdict(dict)
    for row in q.values("snapshot", "booking_id", "reply"):
        snap = row["snapshot"]
        key = (snap["carrier"], snap["origin"], snap["destination"])
        past[key][row["booking_id"]] = row["reply"] == "accept"
    return {k: (len(v), sum(v.values()), v) for k, v in past.items()}


def future(ws, q):
    ref = history(ws, q.today)
    bookings = (
        Booking.objects.filter(workspace=ws, state__in=LIVE, **q.window("consol__etd"))
        .select_related("consol")
        .order_by("consol__etd", "pk")
    )
    for b in bookings.iterator(chunk_size=300):
        c = b.consol
        n, yes, included = ref.get((c.carrier, c.origin, c.destination), (0, 0, {}))
        if b.pk in included:
            n -= 1
            yes -= int(included[b.pk])
        known = bool(n)
        values = dict(
            confirmed=b.state == "confirmed",
            open=b.state != "confirmed",
            pending=b.state == "requested",
            change=b.state == "change",
            cancelling=b.state == "cancelling",
            confirmed_share=b.state == "confirmed",
            cutoff=bool(c.cutoff and c.cutoff < q.today and b.state != "confirmed"),
            late=c.etd < q.today,
            containers=b.slots if b.service != "loose" else 0,
            with_history=known,
            history=100 * yes / Decimal(n) if known else None,
        )
        notes = [
            extra("集运|Consolidation", c.number, f"/consols/{c.pk}"),
            extra("航次|Voyage", c.voyage),
            extra("截点|Cut-off", c.cutoff),
            extra(
                "历史首次确认 / 已答复|Past accepts / replies",
                str(yes) + " / " + str(n) if n else None,
            ),
        ]
        yield Fact(
            c.etd,
            b.number,
            f"/work/ocean-bookings/{b.pk}",
            dimensions(ws, b),
            values,
            notes,
            b.service_ref,
        )


OCEAN = Report(
    "ocean",
    "海运订舱|Sea bookings",
    "每版提交一条，撤销和变更单列。首次接受率仅比较已回复的初次订舱。办理方式依据操作员登记的凭据，外部自动交换独立于本系统。|One record per request version. Initial acceptance uses answered first submissions. External automation is attested by staff, not a local transmission.",
    {"applied": "申请日|Submitted", "answered": "回执日|Replied"},
    (*DIMS, "kind", "reply", "owner", "channel", "reply_channel"),
    (
        count("requests", "申请及补认版本|Request revisions"),
        distinct("booking", "订舱数|Bookings"),
        Measure("initial", "初次申请|Initial requests"),
        Measure("accepted", "首次确认|First-pass accepts"),
        rate(
            "acceptance",
            "首次接受率|Initial acceptance",
            "已答复的初次申请中直接接受的比例。|Direct accepts among answered initial requests.",
        ),
        rate(
            "converted",
            "曾获确认比例|Ever confirmed",
            "所有初次申请中已取得确认号的比例，含补正后确认和确认后取消。|Initial requests with any confirmation, including later amendments or cancellations.",
        ),
        Measure("rejected", "首次拒绝|Initial declines"),
        Measure("changed", "需补正|Changes requested"),
        Measure("amend", "变更提交|Amendments filed"),
        Measure("cancelled", "确认取消|Accepted cancellations"),
        Measure("awaiting", "待回执|Pending"),
        Measure("supplement", "书面补认|Reconciliations"),
        Measure("responded", "实际答复|Replies"),
        mean(
            "response",
            "平均响应|Mean response",
            "h",
            "所有已答复版本，排除同步补认。|Answered revisions excluding simultaneous reconciliations.",
        ),
        Measure("manual", "人工提交|Manually filed"),
        Measure("external", "外部自动提交|External automation"),
        Measure("unknown", "提交方式未知|Unknown channel"),
        rate(
            "automation",
            "自动提交比例|Automated submissions",
            "有明确方式的提交中外部自动交换占比。|Among submissions with known channel.",
        ),
        rate(
            "manual_share",
            "人工提交比例|Manual submission share",
            "已知提交方式中非自动办理的比例，含人工录入外部门户。|Manual entries, including carrier portals, among submissions with known channel.",
        ),
        Measure("reply_unknown", "回复方式未知|Unknown reply channel"),
        rate(
            "auto_reply",
            "自动回复比例|Automated replies",
            "有明确方式的实际回复中外部自动交换占比。|Among replies with known channel.",
        ),
        rate(
            "manual_reply",
            "人工回复比例|Manual reply share",
            "实际回复中方式已知且非自动的占比，排除书面补认。|Manual share of replies with known channel, excluding reconciliations.",
        ),
    ),
    requests,
    "carrier",
    "acceptance",
)

FORWARD = Report(
    "forward",
    "待履行订舱|Forward book",
    "按最新预计离港日查看已提交但尚未启运的海运订舱。对照本地过去 90 天同承运人、同起讫地已回复的初次申请，排除本单。|Submitted sea bookings awaiting movement by current ETD. Each reference uses answered initial requests on the same carrier and lane in the prior 90 days, excluding this booking.",
    {"etd": "最新预计离港|Latest ETD"},
    DIMS,
    (
        count("bookings", "待履行|Unfulfilled"),
        Measure("confirmed", "确认待启运|Confirmed"),
        Measure("open", "待确认或撤销|Not firm"),
        rate("confirmed_share", "当前已确认占比|Confirmed share"),
        Measure("pending", "待回复|Awaiting reply"),
        Measure("change", "需补正|Amend"),
        Measure("cancelling", "撤销待复|Cancellation pending"),
        Measure("cutoff", "已过截点待确认|Cut-off missed"),
        Measure("late", "已过计划日|Past ETD"),
        Measure("containers", "计划箱位|Container slots"),
        Measure("with_history", "有历史对照|With benchmarks"),
        mean(
            "history",
            "历史接受率参考|Reference acceptance",
            "%",
            "以待履行订舱为权重的逐票历史接受率均值。无样本的订舱不参与。|Mean of available reference rates across matching bookings.",
        ),
    ),
    future,
    "carrier",
    "bookings",
    future=True,
)
