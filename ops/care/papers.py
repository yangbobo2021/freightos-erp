# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One active duty across a customer's case and its requested original."""

from ..access import OPERATIONS, Conflict, record_event
from ..boards.base import Board, external, label, link, state, table
from ..boards.forms import choice, proof
from ..boards.freight import ensure
from ..models import Role
from ..portal.models import PaperIssue
from ..portal.submissions import DUTY, KINDS, SLUG, STATES
from ..records import ensure_open
from . import flow

STAFF = (*OPERATIONS, Role.SERVICE)
ROUTES = {
    "requested": (("new",), "file", "paper_request"),
    "received": (("file",), "receipt", "paper_submit"),
    "change": (("receipt",), "file", "paper_return"),
    "accepted": (("receipt",), "filing", "paper_accept"),
    "void": (("receipt", "file"), "new", "paper_void"),
}


def validate(c, r):
    if (
        not c.portal_id
        or c.portal_id != r.access_id
        or c.shipment_id != r.shipment_id
        or c.customer_id != r.shipment.customer_id
        or r.access.customer_id != c.customer_id
        or c.workspace_id != r.workspace_id
        or c.workspace_id != r.shipment.workspace_id
        or c.workspace_id != r.access.workspace_id
    ):
        raise Conflict()


def transition(req, r, owner):
    c = r.case
    validate(c, r)
    allowed, target, action = ROUTES[r.state]
    if c.state not in allowed or c.workspace_id != req.workspace.pk:
        raise Conflict()
    flow.move(
        Board(req),
        c,
        target,
        action,
        r.number,
        owner=owner if owner and owner.role in STAFF else None,
        paper=r.number,
        revision=r.revision,
        due=str(r.due),
    )
    record_event(req, c, action, reference=r.number, revision=r.revision, access=r.access_id)


def current(c):
    r = c.papers.select_related("shipment", "access").latest("pk")
    validate(c, r)
    if r.state != "accepted":
        raise Conflict()
    i = (
        PaperIssue.objects.select_related("document")
        .defer("data", "text", "document__data", "document__text")
        .get(request=r, workspace=c.workspace, revision=r.revision)
    )
    d = i.document
    if (
        not d
        or d.shipment_id != c.shipment_id
        or d.checksum != i.checksum
        or d.workspace_id != c.workspace_id
        or d.kind != r.kind
        or i.decision != "accept"
    ):
        raise Conflict()
    return r, d


def edition(d):
    return f"{d.number} V{d.version}"


def inputs(c):
    _, d = current(c)
    ensure(d.archived_reason or d.reviewed_by_id, "请先复核本次核收的单证，再确认补件。")
    number = edition(d)
    conclusion = (
        f"{number} 已归档，另行补件|{number} archived, request replacement"
        if d.archived_reason
        else f"{number} 与工单相符|{number} matches this request"
    )
    return [
        choice("edition", "单证核对结果|Document finding", {number: conclusion}),
        proof("核对说明（内部）|Internal verification note"),
    ]


def finish(board, c, data):
    ensure_open(c.shipment)
    r, d = current(c)
    if edition(d) != data["edition"]:
        raise Conflict()
    archived = bool(d.archived_reason)
    ensure(archived or d.reviewed_by_id, "请先复核本次核收的单证，再确认补件。")
    flow.move(
        board,
        c,
        "new",
        "file_archived" if archived else "file_check",
        data["evidence"],
        doc=d,
        owner=board.req.member,
        paper=r.number,
        revision=r.revision,
        archived=archived,
    )


def duty(c):
    if c.state in ("file", "receipt"):
        from ..boards.base import route

        r = c.papers.latest("pk")
        return route(SLUG, r.pk), DUTY
    return flow.path(c), flow.SOURCE


def section(board, c):
    from ..portal.desk import CustomerFiles

    if not c.portal_id or board.req.member.role not in CustomerFiles.read:
        return None
    from django.db.models import F

    rows = c.papers.filter(workspace=c.workspace, shipment=c.shipment, access=c.portal).order_by(
        "-pk"
    )
    docs = {
        i.request_id: i.document
        for i in PaperIssue.objects.filter(
            workspace=c.workspace,
            request__in=rows,
            revision=F("request__revision"),
            document__workspace=c.workspace,
            document__shipment=c.shipment,
        )
        .select_related("document")
        .only(
            "request_id",
            "document__number",
            "document__reviewed_by_id",
            "document__archived_reason",
        )
    }
    entries = []
    for r in rows:
        d = docs.get(r.pk)
        check = (
            label(
                "已归档，需另补|Archived, request again"
                if d.archived_reason
                else "已复核|Reviewed"
                if d.reviewed_by_id
                else "待复核|Pending review"
            )
            if d
            else "—"
        )
        entries.append(
            [
                link(r, SLUG),
                label(KINDS[r.kind]),
                r.due,
                r.revision,
                state(r.state, STATES),
                external(d, "documents") if d else "—",
                check,
            ]
        )
    if not entries:
        return None
    return table(
        "工单补件|Submitted documents",
        [
            "交接号|Ref.",
            "类型|Type",
            "交件期限|Due",
            "版本|Version",
            "交接状态|Handoff",
            "单证|Document",
            "单证状态|Document review",
        ],
        entries,
    )


def provenance(req, doc):
    """Only the current revision may route the reviewer back to a waiting case."""
    from ..boards.base import route
    from ..portal.desk import CustomerFiles

    if req.member.role not in CustomerFiles.read:
        return
    source = (
        PaperIssue.objects.filter(workspace=req.workspace, document=doc)
        .select_related("request__case", "request__access", "request__shipment")
        .defer("data", "text")
        .first()
    )
    if not source:
        return
    r = source.request
    if (
        r.workspace_id != req.workspace.pk
        or doc.shipment_id != r.shipment_id
        or source.checksum != doc.checksum
    ):
        raise Conflict()
    result = dict(number=r.number, to=route(SLUG, r.pk), revision=source.revision, case=None)
    if r.case_id:
        c = r.case
        validate(c, r)
        resume = (
            c.state == "filing" and req.member.role in STAFF and c.papers.latest("pk").pk == r.pk
        )
        result["case"] = dict(number=c.number, to=flow.path(c), resume=resume)
    return result
