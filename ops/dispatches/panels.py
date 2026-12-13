# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import cell, external, group, label, link, note, page, route, stamp, table
from ..boards.forms import pair
from ..models import Role
from .attachments import checked_address
from .common import ACTIONS, AUDIENCE, CHANNELS, STAFF, STATES, TOPICS
from .plans import sections
from .service import current


def person(m):
    return m.user.first_name or m.user.username if m else ""


def display(board, n):
    rows = list(
        n.editions.select_related(
            "author__user", "reviewer__user", "sender__user", "site", "pack__shipment", "source"
        ).prefetch_related("actions__actor__user", "actions__visitor", "portal")
    )
    v = rows[0]
    live = current(n, v)
    notes = []
    if n.state in ("review", "ready") and not live:
        notes.append(
            note(
                "运输或收件资料已变化，请重新核对再拟稿。|Business facts have changed. Review the latest data and refresh the draft.",
                "warning",
            )
        )
    elif n.state == "review" and v.author_id == board.req.member.pk:
        notes.append(
            note(
                "请交由另一名客服、操作或主管独立复核。|Another customer service agent, operator or lead must verify this notice."
            )
        )
    elif n.state == "ready":
        notes.append(
            note(
                "邮件草稿未对外发出。请按核准版本交付，再登记真实凭据。|The email draft has not been sent. Deliver the approved version, then record the actual evidence."
            )
        )
    if not checked_address(v.basis["recipient"]["email"]) and n.state in ("ready", "review"):
        notes.append(
            note(
                "无可用邮件地址，请核实其他授权交付渠道。|No usable address. Verify another approved channel.",
                "warning",
            )
        )
    if v.pack_id and v.pack.state == "sent":
        notes.append(
            note(
                "请另行记录清单中每份文件的收妥情况。|Record individual document receipts on the pack.",
                "info",
                route("dossiers", v.pack_id),
            )
        )
    main = group(
        "办理记录|Notice",
        [
            ("单票|Job", external(n.shipment, "shipments")),
            ("事项|Subject", label(TOPICS[n.topic])),
            ("通知版本|Edition", n.revision),
            ("授权依据|Authorization", v.authority),
            ("拟稿人|Prepared by", person(v.author)),
            ("跟进期限|Follow up", n.due),
            ("复核人|Reviewer", person(v.reviewer)),
            ("复核依据|Decision", v.verdict),
            ("核准或退回|Reviewed at", stamp(v.reviewed_at)),
            ("跟进回执|Gather acknowledgment", label("是|Yes" if v.response_required else "否|No")),
            ("交付人|Sender", person(v.sender)),
            ("发送时间|Sent at", stamp(v.sent_at)),
            ("方式|Channel", label(CHANNELS[v.channel]) if v.channel else ""),
            (
                "门户联系人|Portal contact",
                v.portal.contact + " · " + v.portal.username if v.portal_id else "",
            ),
            ("停止展示|Removed from portal", stamp(v.hidden_at)),
            ("追踪号|Reference", v.reference),
            ("回执|Response", v.reply),
            ("来源待办|Source task", external(v.source, "tasks") if v.source_id else ""),
            ("交单包|Document pack", link(v.pack, "dossiers") if v.pack_id else ""),
            ("本版摘要|Edition SHA-256", v.digest),
        ],
    )
    parts = sections(v.basis, v.subject, v.text, v.suggestion)
    if v.pack_id:
        for row, f in zip(parts[-1]["rows"], v.basis["pack"]["files"], strict=True):
            row[1] = cell(f["number"], "/documents/" + str(f["document"]), f["checksum"])
    history = table(
        "版本履历|Edition history",
        ["版本|Issue", "事项|Action", "时间|When", "经办|Actor", "依据|Evidence"],
        [
            [
                r.revision,
                label(ACTIONS[a.kind]),
                stamp(a.at),
                person(a.actor) if a.actor_id else a.visitor.contact + " · " + a.visitor.number,
                a.explanation,
            ]
            for r in rows
            for a in r.actions.all()
        ],
    )
    archive = []
    for r in rows[1:]:
        p = r.basis["recipient"]
        archive.append(
            group(
                f"存档稿 · V{r.revision}|Archived · V{r.revision}",
                [
                    ("收件方|Recipient", p["name"]),
                    ("邮箱|Email", p["email"]),
                    ("主题|Subject", r.subject),
                    ("正文|Body", r.text),
                    (
                        "交单|Pack",
                        r.basis["pack"]["number"] + " V" + str(r.basis["pack"]["revision"])
                        if r.pack_id
                        else "",
                    ),
                    ("追踪号|Transmission", r.reference),
                    ("版本摘要|Edition hash", r.digest),
                ],
            )
        )
    return page(
        main,
        *parts,
        history,
        *archive,
        notes=notes,
        extra=dict(
            revision=n.revision,
            topic=n.topic,
            party=n.recipient_id,
            lang=v.lang,
            current=live,
            state=n.state,
            digest=v.digest,
            source=v.source_id,
            pack=v.pack_id,
            reference=v.reference,
            outcome=v.outcome,
        ),
    )


def facts(job, req):
    if req.member.role not in (*STAFF, Role.SALES, Role.AUDITOR):
        return []
    return [
        dict(
            id=n.pk,
            number=n.number,
            topic=pair(TOPICS[n.topic]),
            party=n.recipient.name,
            audience=pair(AUDIENCE[n.audience]),
            state=n.state,
            status=pair(STATES[n.state]),
            revision=n.revision,
            due=n.due,
            reference=n.reference,
        )
        for n in job.dispatch_notices.select_related("recipient").order_by("-updated_at", "-pk")[:8]
    ]
