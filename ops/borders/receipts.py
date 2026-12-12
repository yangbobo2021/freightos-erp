# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS
from ..boards.base import command, external, group, label, register, stamp, state, table
from ..boards.forms import choice, code, instant, proof, ref
from ..cds.staging import available
from ..controls.registers import REVIEW
from . import decisions, handoff
from .filings import FilingWork
from .package import archive
from .preparation import DOC

ACTUAL = instant("at", "实际时间，留空为此刻|Actual time, leave blank for now", False)
MESSAGE = code("message_id", "外部消息编号|External message ID", 120)
PROOF = ref("document", "已核实回执或补料原件|Reviewed receipt or response document", DOC, False)


def action_fields(f):
    return [
        choice("kind", "通知或办理结果|Notification or action", decisions.choices(f)),
        MESSAGE,
        ACTUAL,
        code("authority_ref", "官方受理号|Official reference", 120, False, default=f.authority_ref),
        code("code", "原始状态码|Original status code", 40, False),
        PROOF,
        proof("外部依据与核验结果|External evidence and verification"),
    ]


def events(f):
    history = (
        f.events.select_related("actor__user", "reviewer__user", "document")
        .defer("document__data", "document__text")
        .order_by("-pk")
    )
    ev = decisions.pending(f)
    if not history:
        return []
    return [
        group(
            "待核实决定|Decision requiring review",
            [
                ("通知|Notice", label(decisions.KINDS[ev.kind])),
                ("编号|Message", ev.message_id),
                ("时间|Time", stamp(ev.at)),
                ("关联号|Official reference", ev.authority_ref),
                ("录入|Recorded by", ev.actor.user.username),
                ("依据|Evidence", ev.evidence),
                ("SHA-256", ev.fingerprint),
            ],
        )
        if ev
        else None,
        table(
            "消息记录|Message history",
            [
                "实际时间|When",
                "外部编号|Message ID",
                "来源|Source",
                "代码|Code",
                "内容|Notification",
                "官方编号|Reference",
                "核验|Review",
                "对应状态|Result",
                "原件|Document",
                "经办|By",
                "依据|Evidence",
                "复核人|Reviewer",
                "核实意见|Decision",
                "原文摘要|Source SHA-256",
            ],
            [
                [
                    stamp(e.at),
                    e.message_id,
                    e.channel,
                    e.code,
                    label(decisions.KINDS[e.kind]),
                    e.authority_ref,
                    state(e.status, decisions.STATUS),
                    state(e.result, handoff.STATES),
                    external(e.document, "documents") if e.document_id else "",
                    e.actor.user.username,
                    e.evidence,
                    e.reviewer.user.username if e.reviewer_id else "",
                    e.decision,
                    e.source_digest,
                ]
                for e in history
            ],
        ),
    ]


@register
class Filings(FilingWork):
    def events(self, f):
        from ..cds.board import links

        return [links(f), *events(f)]

    def downloads(self, f):
        if available(f) and self.req.member.role in self.write:
            links = {"handoff": ("代理交接包|Filing packet", f.number + ".zip")}
            if f.entry.jurisdiction == "GB" and f.profile.channel == "gateway":
                links["draft"] = ("CDS 草稿 XML|Draft CDS XML", f.number + "-draft.xml")
            return links
        return {}

    def download(self, f, key):
        if key == "draft":
            from ..cds.declaration import draft

            return draft(f).encode(), "application/xml"
        return archive(f)

    def extra(self, f):
        return {
            "authority_ref": f.authority_ref,
            "released_at": f.released_at,
            "cleared_at": f.cleared_at,
            "events": list(
                f.events.values("kind", "message_id", "status", "result", "at", "channel")
            ),
        }

    def receipt_fields(self, f):
        return action_fields(f)

    @command(
        "submit",
        "登记已实际递交|Record actual submission",
        [MESSAGE, ACTUAL, PROOF, proof("递交人、渠道及凭据|Submitter, channel and receipt")],
        when=available,
        style="primary",
        help="仅在已获授权并完成递交后登记。此操作不会发送文件。|Record an authorized submission already made. No transmission occurs.",
    )
    def submit(self, f, d):
        d["at"] = d["at"] or timezone.now()
        decisions.receive(self, f, dict(d, kind="sent"))

    @command(
        "notify",
        "登记外部回执|Record external notice",
        "receipt_fields",
        when=lambda f: f.state in decisions.ACTIVE,
        help="按原件区分放行与清关。只有明确同时确认两项时才能选择合并结果。|Use joint clearance only when both decisions are explicit.",
        style="primary",
    )
    def notify(self, f, d):
        d["at"] = d["at"] or timezone.now()
        decisions.receive(self, f, d)

    @command(
        "verify",
        "复核回执|Verify notice",
        [
            choice("decision", "结论|Decision", REVIEW),
            proof("核实原件与申报范围|Check original and scope"),
        ],
        when=lambda f: f.state in decisions.ACTIVE and decisions.pending(f) is not None,
        roles=LEADS,
        style="primary",
    )
    def verify(self, f, d):
        decisions.decide(self, f, d)
