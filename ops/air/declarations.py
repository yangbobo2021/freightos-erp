# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Independent approval and tracking for limited airline disclosure packages."""

from django.http import Http404
from django.utils import timezone
from rest_framework.renderers import JSONRenderer

from ..access import LEADS, Conflict
from ..boards.base import (
    Board,
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import choice, instant, proof, text
from ..boards.freight import ensure
from . import disclosure as service
from . import one_record as wire
from .common import CONTROL
from .models import AirDisclosure

ACTIONS = {
    "prepared": "提交|Submitted",
    "approved": "核准|Approved",
    "declined": "退修|Returned",
    "sent": "已传递|Sent",
    "accepted": "收妥|Accepted",
    "returned": "接收方退补|Recipient requested changes",
    "cancelled": "撤回|Withdrawn",
    "replaced": "换版|Replaced",
    "late": "仅存档回执|Historical receipt",
    "document_changed": "原件变更|Document changed",
    "credential_withdrawn": "资质已撤销|Credential withdrawn",
    "reviewed": "运单重新复核|Waybill reviewed again",
    "expired": "复查资料失效|Source no longer valid",
    "file_cancelled": "航空档案取消|File cancelled",
}


def history(r):
    return table(
        "版本办理经过|Events on this edition",
        [
            "事件|Event",
            "实际时间|Occurred",
            "传递或回执|Reference",
            "结果|Result",
            "经办|Recorded by",
            "登记时间|Logged",
            "依据|Evidence",
        ],
        [
            [
                label(ACTIONS[x["event"]]),
                stamp(x.get("occurred")),
                x.get("reference"),
                label(ACTIONS[x["result"]]) if x.get("result") else None,
                x["by"],
                stamp(x["at"]),
                x.get("evidence"),
            ]
            for x in r.log
        ],
    )


def evidence(r):
    return dict(
        number=r.number,
        edition=r.edition,
        active=r.active,
        state=r.state,
        recipient=r.recipient,
        channel=r.channel,
        gate=r.gate,
        deadline=r.deadline,
        original=r.basis,
        checksum=r.checksum,
        snapshot=r.details,
        authority=r.authority,
        history=r.log,
    )


def stage(r, status):
    return r.active and r.state == status


@register
class Declarations(Board):
    module = "air"
    slug = service.SLUG
    title = "航空材料交接|Air declaration exchange"
    noun = "交接单|Declaration transfer"
    subtitle = "从航空档案核对原声明，跟踪接收方、授权和回执|Start from an air file. Check existing declarations, permissions and acknowledgements"
    model = AirDisclosure
    read = service.VIEW
    write = CONTROL
    states = service.STATES
    select = service.FETCH
    search = (
        "number",
        "recipient",
        "transmission",
        "house__file__waybill__code",
        "house__label",
        "credential__reference",
        "original__number",
    )
    filters = {
        "file": "house__file_id",
        "shipment": "house__shipment_id",
        "credential": "credential_id",
    }
    columns = (
        "交接单|Transfer",
        "运单|Waybill",
        "单票|Job",
        "接收方|Recipient",
        "版本|Edition",
        "跟进日|Due",
        "状态|Status",
    )
    order = ("-active", "deadline", "-pk")

    def query(self):
        return super().query().defer("original__text", "original__data")

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.house.file, "air-files", hint=r.house.label),
            external(r.house.shipment, "shipments"),
            r.recipient,
            r.edition,
            r.deadline,
            state(r.state, self.states)
            if r.active or r.state == "cancelled"
            else label("历史|History"),
        ]

    def detail(self, obj):
        result = super().detail(obj)
        if not obj.active and obj.state != "cancelled":
            result["state"] = label("历史|History")
        elif obj.active and not service.usable(obj):
            result["state"] = state("invalid", self.states)
        return result

    def display(self, r):
        h = r.house
        raw = r.details
        notes = []
        today = service.local_day(h.shipment)
        if not r.active:
            notes.append(
                note(
                    "该版已撤回或换版，保留历史交接结果。|This edition was withdrawn or replaced. Its historical response is preserved."
                )
            )
        elif not service.usable(r) or r.state == "invalid":
            notes.append(
                note(
                    "原件、适用资质或运单已变更或到期。请回航空档案核实，必要时通知接收方并补正。|Verify changed or expired sources on the air file. Notify the recipient and replace as needed.",
                    "danger",
                    f"/work/air-files/{h.file_id}",
                )
            )
        elif r.state == "returned":
            notes.append(
                note(
                    "请从航空档案重新核对同一接收方的原件，补交将生成新版本。|Start from the air file to resubmit for this recipient.",
                    "warning",
                    f"/work/air-files/{h.file_id}",
                )
            )
        if r.active and r.state != "accepted" and r.deadline < today:
            notes.append(note("已超过约定跟进日。|Follow-up date passed.", "danger"))
        notes.append(
            note(
                "下载不等于交接。对外操作请经实际授权渠道办理，再登记凭据。|Downloads are not transmissions. Log receipts from your authorized channel."
            )
        )
        records = (
            r.house.disclosures.filter(identity=r.identity)
            .order_by("-edition")
            .only("number", "state", "edition", "sent", "acknowledged", "active")
        )
        return page(
            group(
                "授权与接收方|Authority and recipient",
                [
                    ("航空档案|Air file", link(h.file, "air-files")),
                    ("单票|Job", external(h.shipment, "shipments")),
                    ("运单|Waybill", h.label),
                    ("主单|Master", h.file.waybill.code),
                    ("接收方|Recipient", r.recipient),
                    ("渠道|Channel", r.channel),
                    ("跟进日|Follow-up", r.deadline),
                    ("交接条件|Condition", label(service.GATES[r.gate])),
                    ("传递引用号|Transmission", r.transmission),
                    ("实际传递|Sent", stamp(r.sent)),
                    ("实际答复|Response", stamp(r.acknowledged)),
                    ("核实及授权|Evidence", r.authority),
                    ("经办|Prepared", r.prepared.user.username),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer else None),
                    ("复核意见|Review", r.review),
                ],
            ),
            group(
                "所选原件和资质|Chosen source and credential",
                [
                    (
                        "核实的原件|Original",
                        external(r.original, "documents", "number", r.original.filename),
                    ),
                    ("原件版本|Version", r.basis["document"][1]),
                    ("原件 SHA-256|Document SHA-256", r.basis["document"][3]),
                    ("托运人|Shipper", r.basis["job"][2]),
                    (
                        "托运人资质|Credential",
                        link(r.credential, "air-credentials", hint=r.credential.reference),
                    ),
                    ("有效至|Valid until", r.basis["credential"][-1]),
                ],
            ),
            group(
                "电子文件核对|Electronic exchange",
                [
                    ("版本|Profile", wire.PROFILE),
                    ("文件 SHA-256|File SHA-256", r.checksum),
                    ("原件状态代码|Source status", raw["status"]),
                    ("原声明出具|Issued", stamp(raw["issued_on"])),
                    ("声明对象|Declaration", raw["declaration_id"]),
                    ("签发机构|Issuer", raw["issuer_id"]),
                    ("托运对象|Shipment", raw["shipment_id"]),
                    ("运单对象|Waybill", raw["waybill_id"]),
                    ("拼单主单|Master", raw.get("master_id")),
                ],
            ),
            history(r),
            table(
                "接收方交接历史|Recipient history",
                ["版次|Edition", "交接单|Transfer", "状态|State", "传递|Sent", "回执|Response"],
                [
                    [
                        v.edition,
                        link(v, self.slug),
                        state(v.state, self.states),
                        stamp(v.sent),
                        stamp(v.acknowledged),
                    ]
                    for v in records
                ],
            ),
            notes=notes,
            extra=evidence(r),
        )

    def downloads(self, r):
        result = {"evidence": ("办理记录|Evidence", r.number + "-log.json")}
        if (
            self.req.member.role in CONTROL
            and r.active
            and r.state in ("ready", "sent", "accepted")
            and service.usable(r)
        ):
            result["one-record"] = (
                "交接文件 · ONE Record|Exchange · ONE Record",
                r.number + "-v" + str(r.edition) + ".jsonld",
            )
        return result

    def download(self, r, key):
        if key == "evidence":
            return JSONRenderer().render(evidence(r)), "application/json"
        if key != "one-record" or key not in self.downloads(r):
            raise Http404
        service.fresh(r)
        return wire.encoded(r.graph), "application/ld+json"

    @command(
        "review",
        "复核交接|Review exchange",
        [
            choice(
                "decision",
                "结论|Decision",
                {"approved": "核准传递|Authorize", "declined": "退修|Return"},
            ),
            proof("核对声明原件、接收方与许可依据|Original, recipient and permission evidence"),
        ],
        roles=LEADS,
        when=lambda r: stage(r, "review") and service.usable(r),
        style="primary",
    )
    def review(self, r, d):
        ensure(r.prepared_id != self.req.member.pk, "请由另一位负责人复核声明和接收授权。")
        approved = d["decision"] == "approved"
        if approved:
            service.fresh(r)
        service.note_change(
            self.req,
            r,
            d["decision"],
            state="ready" if approved else "returned",
            reviewer=self.req.member,
            reviewed_at=timezone.now(),
            review=d["evidence"],
            detail=dict(evidence=d["evidence"]),
        )

    @command(
        "send",
        "登记实际交接|Record transmission",
        [
            instant("sent", "实际传递时间|Sent at"),
            text("reference", "传递引用号|Transmission reference", 160),
            text("checksum", "传递文件 SHA-256|SHA-256 of transmitted file", 64),
            proof("渠道及送达凭据|Channel and delivery evidence"),
        ],
        when=lambda r: stage(r, "ready") and service.usable(r),
        style="primary",
    )
    def send(self, r, d):
        service.fresh(r)
        if r.checksum != d["checksum"].lower():
            raise Conflict("传递文件校验值不一致，请核实所用版本。")
        ensure(r.reviewed_at <= d["sent"] <= timezone.now(), "传递时间须在审批之后且已经发生。")
        ensure(
            not AirDisclosure.objects.filter(
                workspace=self.ws, identity=r.identity, transmission__iexact=d["reference"]
            ).exists(),
            "该接收方的传递引用号已登记。",
        )
        service.note_change(
            self.req,
            r,
            "sent",
            state="sent",
            transmission=d["reference"],
            sent=d["sent"],
            detail=dict(
                reference=d["reference"], occurred=d["sent"].isoformat(), evidence=d["evidence"]
            ),
        )

    @command(
        "reply",
        "登记接收回执|Record recipient response",
        [
            text("transmission", "原传递引用号|Transmission reference", 160),
            text("reference", "实际回执号|Response reference", 160),
            instant("at", "实际答复时间|Responded at"),
            choice(
                "decision",
                "结果|Outcome",
                {"accepted": "已收妥|Accepted", "returned": "退回补正|Changes requested"},
            ),
            proof("实际答复凭据|Recipient evidence"),
        ],
        when=lambda r: bool(r.sent and not r.acknowledged),
        style="primary",
        help="已换版、已撤回或来源失效的交接只会留存回执。|Responses to replaced, stale or withdrawn editions are kept only as evidence.",
    )
    def reply(self, r, d):
        ensure(r.transmission == d["transmission"], "请核对实际回执与原传递引用号。")
        ensure(r.sent <= d["at"] <= timezone.now(), "请核对回执时间与交接时间。")
        current = stage(r, "sent") and service.usable(r)
        decision = d["decision"]
        status = decision if current else ("invalid" if r.active and r.state == "sent" else r.state)
        service.note_change(
            self.req,
            r,
            decision if current else "late",
            state=status,
            acknowledged=d["at"],
            detail=dict(
                result=decision,
                reference=d["reference"],
                occurred=d["at"].isoformat(),
                evidence=d["evidence"],
            ),
        )

    @command(
        "mark-invalid",
        "登记来源失效|Record source expiry",
        [proof("复查依据及后续处置|Source review and follow-up")],
        when=lambda r: r.active and r.state not in service.REPLACE and not service.usable(r),
    )
    def invalidate(self, r, d):
        service.note_change(
            self.req, r, "expired", state="invalid", detail=dict(evidence=d["evidence"])
        )

    @command(
        "cancel",
        "登记撤回|Record withdrawal",
        [
            proof(
                "撤回依据，已传递时含接收方处置结果|Withdrawal including recipient disposition if sent"
            )
        ],
        roles=LEADS,
        when=lambda r: r.active,
        style="danger",
    )
    def cancel(self, r, d):
        service.note_change(
            self.req,
            r,
            "cancelled",
            active=False,
            state="cancelled",
            detail=dict(evidence=d["evidence"]),
        )
