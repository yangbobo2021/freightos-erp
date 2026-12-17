# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Show only the reviewing office's work and its own links to jobs."""

from django.db.models import Exists, F, OuterRef, Q

from ..access import LEADS, OPERATIONS
from ..boards.forms import pair
from .authority import READERS, status
from .mailbox import visible
from .models import ExchangeEvent, ExchangeFile

STATES = {
    "draft": "待复核|Draft",
    "sent": "待接收|Awaiting response",
    "accepted": "已接收|Accepted",
    "returned": "已退回|Returned",
    "void": "已撤稿|Discarded",
    "recalled": "已撤回|Recalled",
}


def adjacent(req, job):
    if req.member.role not in READERS:
        return
    w = req.workspace
    base = visible(w).order_by("-pk")
    for way, label, scope in [
        ("in", "收件交接|Incoming transfers", Q(link__destination=w, houses__arrival_id=job)),
        ("out", "发件交接|Outgoing transfers", Q(workspace=w, houses__source_id=job)),
    ]:
        rows = list(
            base.filter(scope).values("pk", "number", "revision", "state", "released", "current")[
                :5
            ]
        )
        if rows:
            yield dict(
                slug=f"transfers-{way}",
                title=pair(label),
                url=f"/handover/{way}?shipment={job}",
                more=len(rows) > 4,
                records=[
                    dict(
                        id=x["pk"],
                        to=f"/handover/{way}/" + str(x["pk"]),
                        name=x["number"] + " · v" + str(x["revision"]),
                        state=pair(
                            "历史版本|Superseded"
                            if x["released"] and not x["current"]
                            else STATES[x["state"]]
                        ),
                    )
                    for x in rows[:4]
                ],
            )


def work_rows(w):
    """Shared read model for both sides of a released transfer."""
    files = ExchangeFile.objects.filter(
        transfer=OuterRef("pk"),
        item__state="sent",
        issue__state="sent",
        issue__dossier__state="sent",
        issue__revision=F("issue__dossier__revision"),
    )
    pending = ExchangeEvent.objects.filter(house__transfer=OuterRef("pk"), checked=None)
    source = (
        visible(w)
        .defer("payload", "basis")
        .annotate(
            to_file=Exists(
                files.filter(decided=None).exclude(
                    house__arrival__stage__in=("cancelled", "closed", "undelivered")
                )
            ),
            to_post=Exists(files.filter(decided__isnull=False, posted=None)),
            to_check=Exists(pending),
        )
    )
    return source.annotate(
        correcting=Exists(visible(w).filter(previous=OuterRef("pk"), state="draft", workspace=w))
    )


def matters(ctx):
    if ctx.role not in OPERATIONS:
        return
    w = ctx.ws
    source = work_rows(w)
    outbound = Q(workspace=w)
    inbound = Q(link__destination=w, current=True)
    choices = (inbound & (Q(state="sent") | Q(state="accepted", to_file=True))) | (
        outbound
        & (
            Q(state="accepted") & (Q(to_post=True) | Q(to_check=True))
            | Q(state="returned", current=True, correcting=False)
        )
    )
    if ctx.role in LEADS:
        choices |= outbound & Q(state="draft") & ~Q(author__user_id=ctx.req.user.pk)
    for x in source.filter(choices).order_by().iterator(chunk_size=100):
        out = x.workspace_id == w.pk
        peer = (x.link.received if out else x.link.opened)["office"]
        active = status(x.link) == "active"

        def signal(kind, label, why, step, review=True, owner=None):
            return ctx.signal(
                x,
                kind,
                "docs",
                label,
                f"/handover/{'out' if out else 'in'}/{x.pk}",
                why,
                step,
                priority=1,
                review=review,
                refs=[x.reference, peer["code"], x.receipt],
                customer=peer["name"],
                owner=owner,
            )

        if x.state == "draft" and active:
            yield signal(
                "transfer-review",
                "交接待核准|Review transfer",
                "另一位成员已备好对外交接。|Another member prepared an external transfer.",
                "核对接收机构、授权范围和原件后决定是否发布。|Check the recipient, scope and originals before release.",
            )
        if x.state == "sent" and active:
            yield signal(
                "transfer-arrival",
                "待接收交接|Incoming transfer",
                "收到新的业务预报。|A new pre-alert is available.",
                "匹配本地客户和单票，核对差异后接收或退回。|Match local customers and jobs, then accept or return.",
            )
        if x.state == "returned" and active:
            yield signal(
                "transfer-return",
                "交接被退回|Transfer returned",
                "对方退回了本次预报。|The receiving office returned this version.",
                "查看退回原因，按原来源更正。|Review the return reason and prepare a correction.",
                review=False,
                owner=x.author_id if x.author.active else None,
            )
        if x.state != "accepted":
            continue
        if not out and active and x.to_file:
            yield signal(
                "transfer-file",
                "原件待收档|File originals",
                "已接收单票，仍有文件待处理。|Jobs accepted with documents outstanding.",
                "逐件查看原件后入档或退补。|Review each file before filing or returning it.",
            )
        if out and x.to_post:
            yield signal(
                "transfer-receipt",
                "交单回执待登记|Post receipts",
                "收件方已对文件作出处理。|The receiving office has responded to a file.",
                "与原交单批次核对后逐件登记。|Reconcile each receipt with the original delivery.",
            )
        if out and x.to_check:
            yield signal(
                "transfer-progress",
                "目的站节点待核对|Check destination events",
                "收到目的站实际节点的回传。|The destination reported a recorded event.",
                "核对日期、时区和对应单票，另行办理本地作业。|Check the date, time zone and job before acting locally.",
            )
