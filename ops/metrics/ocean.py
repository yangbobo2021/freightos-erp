# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Ocean requests, their channels, and the unfulfilled forward book."""

from types import SimpleNamespace

from django.utils import timezone

from ..sea.models import CarrierRequest
from ..sea.service import BOOKING, CHANNELS, RELATION, REPLY, REQUEST, SERVICE, path
from .definitions import LANE, Fact, Measure, Report, count, dim, distinct, extra, lane, mean, rate
from .desk import hours
from .query import chunks
from .sea_history import EMPTY, MIN_TAIL, history, key
from .sea_watch import Review, bookings, tasks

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
        elapsed = hours(r.at, r.reply_time) if answered else None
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
            response=elapsed,
            first_response=elapsed if initial else None,
            external=via is True,
            manual=via is False,
            unknown=r.submitted_via == "unknown",
            automation=via,
            manual_share=not via if via is not None else None,
            reply_unknown=answered and reply is None,
            auto_reply=reply if answered else None,
            manual_reply=not reply if answered and reply is not None else None,
        )
        clocks = (
            extra("提交|Requested", timezone.localtime(r.at).isoformat(timespec="minutes")),
            extra(
                "回执|Reply",
                timezone.localtime(r.reply_time).isoformat(timespec="minutes")
                if r.reply_time
                else "",
            ),
        )
        notes = [
            extra("集运|Consolidation", b.consol.number, f"/consols/{b.consol_id}"),
            *clocks,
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
            source={"clocks": clocks},
        )


def future(ws, q):
    refs = history(ws, q.today)
    orders = bookings(ws).filter(**q.window("consol__etd")).order_by("consol__etd", "pk")
    for batch in chunks(orders.iterator(chunk_size=300)):
        work = tasks(ws, batch)
        for b in batch:
            reference = refs.get(key(b), EMPTY)
            review = Review(b, q.today, reference, work[path(b)])
            yield projection(ws, review)


def projection(ws, review):
    b = review.booking
    c = b.consol
    ref, flags, elapsed, slow = review.evaluate()
    values = dict(
        confirmed=b.state == "confirmed",
        open=b.state != "confirmed",
        pending=b.state == "requested",
        change=b.state == "change",
        cancelling=b.state == "cancelling",
        confirmed_share=b.state == "confirmed",
        cutoff="missed" in flags,
        late="late" in flags,
        containers=b.slots if b.service != "loose" else 0,
        with_history=ref.n > 0,
        history=ref.rate,
        watch=bool(flags),
        near="soon" in flags,
        revision="revision" in flags,
        slow=slow,
        waiting=elapsed,
        median=ref.median,
        lead=ref.p90,
    )
    dims = dimensions(ws, b)
    dims.update(
        booked_by=dim("partner", "代理|Agent")
        if b.partner_space
        else dim("desk", "本公司|Our desk"),
        history_size=dim("tail", "至少 10 份|10 or more")
        if ref.n >= MIN_TAIL
        else dim("few", "1–9 份|1–9")
        if ref.n
        else dim("none", "无样本|No sample"),
        attention=dim("watch", "优先跟进|Prioritize")
        if flags
        else dim("routine", "按计划|Routine"),
    )
    review_url = f"/booking-review/{b.pk}?signature={review.signature}"
    notes = [
        extra("历史对照与跟进|Compare and follow up", b.number, review_url),
        extra("集运|Consolidation", c.number, f"/consols/{c.pk}"),
        extra("航次|Voyage", c.voyage),
        extra("截点|Cut-off", c.cutoff),
        extra(
            "历史首次确认 / 已答复|Past accepts / replies",
            str(ref.yes) + " / " + str(ref.n) if ref.n else None,
        ),
        extra("首次拒绝 / 补正|Decline / amend", f"{ref.no} / {ref.change}" if ref.n else None),
    ]
    return Fact(
        c.etd,
        b.number,
        path(b),
        dims,
        values,
        notes,
        b.service_ref,
        source=dict(link=review_url, flags=flags, cutoff=c.cutoff, count=ref.n),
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
            "first_response",
            "平均首次响应|Mean first response",
            "h",
            "已答复的初次申请，含首次要求补正或拒绝。|Answered initial requests including changes or declines.",
        ),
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
    (*DIMS, "booked_by", "history_size", "attention"),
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
        Measure(
            "watch",
            "优先跟进|Priority follow-up",
            note="计划已过、需补正或变更待核、未确认且已过或接近截点、久候首复，按订舱去重。|Past ETD, amendments, open discrepancies, unconfirmed near or past cut-off and slow first replies. Each booking counts once.",
        ),
        Measure(
            "near",
            "临近截点待确认|Cut-off approaching",
            note="未确认且截点在今天或明天，无截点按预计离港日。|Unconfirmed with cut-off today or tomorrow. Uses ETD when no cut-off is on file.",
        ),
        Measure("revision", "变更待核|Recheck changes"),
        Measure(
            "slow",
            "久候首次回执|Slow first replies",
            mode="observed",
            note="仅待首次回执且有至少 10 份历史样本的申请，截至今日零时的等待时长严格超过历史 P90。|First requests awaiting reply at local midnight longer than the P90 of at least ten historical replies.",
        ),
        mean(
            "waiting",
            "平均已等时长|Mean wait at midnight",
            "h",
            "所有待回复版本含撤舱及变更，按本地今日零时计算，今日申请为零。|All pending revisions including amendments and cancellations. As of local midnight. Same-day requests count as zero.",
        ),
        mean(
            "median",
            "逐单历史首复中位均值|Mean reference median",
            "h",
            "先逐票取同线路同承运人首次回执时长的中位数，再对有样本的预约取平均。|Mean of each comparable booking’s median first response time.",
        ),
        mean(
            "lead",
            "逐单历史首复 P90 均值|Mean reference P90",
            "h",
            "逐票从至少十份样本中取覆盖九成的时长，再按有足够样本的订舱取平均。|Per booking, the nearest-rank P90 with ten or more replies. The total averages those benchmarks.",
        ),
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
