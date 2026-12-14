# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operational checks for evidence of title, surrender, amendment and delivery."""

from django.db.models import Prefetch
from django.utils import timezone

from ..access import LEADS, OPERATIONS, revise
from ..boards.base import Board, command
from ..boards.forms import choice, count, instant, proof, text
from ..boards.freight import ensure
from ..checks import discrepancies
from ..localization import message as localized
from ..models import Document, Stage
from .instructions import (
    ACTIONS,
    AUTHORS,
    CONTROLLED,
    entry,
    existing,
    fields,
    follow,
    frozen,
    needed,
    prepare,
    scope,
    title,
    verify,
)
from .loads import last, live_units
from .models import BillEntry, SeaUnit

RELEASE_TYPES = {
    "waybill": "记名海运单|Named waybill",
    "original": "纸质交单|Paper presentation",
    "electronic": "电子交回|Electronic surrender",
    "telex": "电放|Telex",
}
TRANSPORT = {"board": "已装船|On board", "received": "收货待运|Received for shipment"}
EVIDENCE = [
    instant("at", "事件或查验时间|Event or verification time"),
    text("reference", "外部凭证编号|Receipt ID"),
    proof("实际依据|Supporting record"),
]
RETURN_FIELDS = [
    text("holder", "现持有人|Current holder", 180),
    count(
        "originals", "交回正本份数，电子填 0|Originals presented, electronic zero", 0, 99, default=0
    ),
]
HOLDER_FIELDS = [
    text("recipient", "实际受领人|Recipient", 180),
    text("authority", "授权与身份核对记录|Authority and identity record", 300),
]


def reviewed(board, b):
    ensure(frozen(b).author_id != board.req.member.pk, "请由非本版制单人复核。")


def recallable(b):
    if b.part_id:
        if b.booking.service == "fcl":
            taken = b.part.loads.filter(voided="", unit__events__stage="out").values_list(
                "unit__events__detail", flat=True
            )
            if any(not entry.get("controlled") for entry in taken):
                return False
        return b.part.shipment.stage not in (Stage.DELIVERED, *Stage.concluded())
    return not live_units(b.booking).filter(state__in=("out", "stripped", "returned")).exists()


def can_deliver(b):
    if b.kind == "waybill":
        return b.state == "issued"
    if b.state != "surrendered":
        return False
    return (
        b.entries.filter(event="surrender", revision=b.revision).get().detail["purpose"]
        == "delivery"
    )


def require_papers(r, job=None, *, kind="sent", at=None, day=None):
    documents = existing(r)
    for key, description in needed(r, job).items():
        if kind == "unit" and key != "master":
            continue
        ensure(key in documents, localized("{0} · 请先制作运输单据。", description))
        b = documents[key]
        ensure(
            b.state in ("sent", "approved", *CONTROLLED),
            localized("{0} · 待核对补料或退修。", title(b)),
        )
        verify(b)
        if kind != "sent":
            ensure(b.state == "released", localized("{0} · 请先核对放货指令。", title(b)))
            if kind in ("unit", "collection"):
                ensure(
                    b.released_at <= at <= b.valid_until
                    and not b.entries.filter(
                        event="extend", revision=b.revision, at__gt=at
                    ).exists(),
                    localized("{0} · 提离时放货指令未生效或已过期。", title(b)),
                )
            elif b.part_id and day:
                ensure(
                    timezone.localdate(b.released_at) <= day <= timezone.localdate(b.valid_until)
                    and not b.entries.filter(
                        event="extend", revision=b.revision, at__date__gt=day
                    ).exists(),
                    localized("{0} · 交付日不符合分单放货期限。", title(b)),
                )


def title_check(b, d):
    ensure(d["holder"].casefold() == b.holder.casefold(), "持有人与上次交接不符。")
    ensure(d["originals"] == b.original_count, "当前流程需要整套纸质正本或电子控制交接记录。")


class Control(Board):
    write = AUTHORS

    def revision_inputs(self, b):
        return fields(b.booking, frozen(b).terms)

    @command(
        "revise",
        "根据最新资料修订|Revise instructions",
        "revision_inputs",
        when=lambda b: (
            b.state in ("draft", "change", "void")
            and b.booking.state in ("confirmed", "moving", "received")
        ),
        style="primary",
    )
    def update_draft(self, b, d):
        prepare(self, b.booking, b.part, d, b)

    @command(
        "send",
        "核对报送或预报|Record SI or pre-alert",
        [
            choice(
                "flow",
                "业务来源|Evidence",
                {"send": ACTIONS["send"], "receive": ACTIONS["receive"]},
            ),
            *EVIDENCE,
        ],
        when=lambda b: b.state == "draft",
        style="primary",
    )
    def send(self, b, d):
        verify(b)
        entry(self, b, d["flow"], d)
        follow(self.req, b, "sent", d["evidence"])

    @command(
        "review",
        "复核运输单据|Review instructions",
        [
            choice(
                "decision",
                "复核结果|Decision",
                {"approve": ACTIONS["approve"], "return": ACTIONS["return"]},
            ),
            *EVIDENCE,
        ],
        when=lambda b: b.state == "sent",
        roles=LEADS,
        style="primary",
    )
    def review(self, b, d):
        if d["decision"] == "approve":
            reviewed(self, b)
            for item in (
                scope(b)
                .select_related("shipment")
                .prefetch_related(
                    Prefetch(
                        "shipment__documents",
                        queryset=Document.objects.only(
                            "number", "shipment_id", "fields", "archived_reason"
                        ),
                    )
                )
            ):
                ensure(
                    not discrepancies(item.shipment),
                    localized("{0} · 请先消除关联单证差异。", item.shipment.number),
                )
            verify(b)
        entry(self, b, d["decision"], d)
        follow(self.req, b, "approved" if d["decision"] == "approve" else "change", d["evidence"])

    @command(
        "reopen",
        "收回核稿|Return proof for revision",
        EVIDENCE,
        roles=LEADS,
        when=lambda b: b.state == "approved",
        style="danger",
    )
    def reopen(self, b, d):
        entry(self, b, "return", d)
        follow(self.req, b, "change", d["evidence"])

    def issue_fields(self, b):
        return [
            choice("clause", "签发依据|Issue basis", TRANSPORT),
            instant("issued_at", "实际签发时间|Issued at"),
            text("signed_by", "签发授权人|Issuer signatory", 180),
            *([text("holder", "初始持有人|Initial holder", 180)] if b.kind != "waybill" else []),
            *EVIDENCE,
        ]

    @command(
        "issue",
        "登记签发回执|Record issue receipt",
        "issue_fields",
        when=lambda b: b.state == "approved",
        roles=OPERATIONS,
        style="primary",
        help="只登记实际签发记录。请保留原件或平台签发凭证。|Record verified issuance only. Retain the actual signed original or platform evidence.",
    )
    def issue(self, b, d):
        verify(b)
        when = d["issued_at"]
        ensure(
            not b.entries.filter(event="amend", at__gt=when).exists(),
            "新签发时间早于原单作废登记。",
        )
        ensure(when <= d["at"], "签发时间不能晚于回执核对时间。")
        units = SeaUnit.objects.filter(contents__part__in=scope(b), contents__voided="").distinct()
        for u in units:
            v = last(
                u,
                "aboard" if d["clause"] == "board" else "origin" if u.advised_equipment else "open",
            )
            ensure(v and v.at <= when, localized("{0} · 请先核对实际装船或接货时间。", u.code))
        source = b.provider or b.issuer
        ensure(
            not BillEntry.objects.filter(
                workspace=self.ws,
                event="issue",
                source__iexact=source,
                reference__iexact=d["reference"],
            ).exists(),
            "该签发凭证已登记。",
        )
        holder = d.get("holder", "")
        entry(
            self,
            b,
            "issue",
            d,
            holder=holder,
            clause=d["clause"],
            signed_by=d["signed_by"],
            issued_at=when.isoformat(),
            originals=b.original_count,
        )
        follow(self.req, b, "issued", d["evidence"], holder=holder)

    @command(
        "transfer",
        "登记背书交接|Record transfer",
        [*RETURN_FIELDS, *HOLDER_FIELDS, *EVIDENCE],
        when=lambda b: b.state == "issued" and b.kind != "waybill",
        roles=OPERATIONS,
    )
    def transfer(self, b, d):
        verify(b)
        title_check(b, d)
        ensure(d["recipient"].casefold() != b.holder.casefold(), "交接双方相同。")
        ensure(
            not b.entries.filter(reference__iexact=d["reference"], event="transfer").exists(),
            "该交接回执已登记。",
        )
        entry(
            self,
            b,
            "transfer",
            d,
            holder=b.holder,
            recipient=d["recipient"],
            authority=d["authority"],
            originals=d["originals"],
        )
        revise(b, holder=d["recipient"])

    @command(
        "surrender",
        "登记交回|Record surrender",
        [
            *RETURN_FIELDS,
            choice(
                "purpose",
                "用途|Purpose",
                {"delivery": "提货|Delivery", "amendment": "改单|Amendment"},
            ),
            *HOLDER_FIELDS,
            *EVIDENCE,
        ],
        when=lambda b: b.state == "issued" and b.kind != "waybill",
        roles=OPERATIONS,
        style="primary",
    )
    def surrender(self, b, d):
        verify(b)
        title_check(b, d)
        entry(
            self,
            b,
            "surrender",
            d,
            holder=b.holder,
            purpose=d["purpose"],
            originals=d["originals"],
            recipient=d["recipient"],
            authority=d["authority"],
        )
        follow(self.req, b, "surrendered", d["evidence"], holder="", recipient=d["recipient"])

    @command(
        "amend",
        "核对作废与改单|Record withdrawal for amendment",
        EVIDENCE,
        when=lambda b: (b.state == "issued" and b.kind == "waybill") or b.state == "surrendered",
        roles=LEADS,
        style="danger",
        help="请核对原运输单据的作废回执和撤回授权。|Verify issuer cancellation and authority to withdraw the prior document.",
    )
    def amend(self, b, d):
        ensure(recallable(b), "已经办理交付，不能撤销原始签发凭证。")
        entry(self, b, "amend", d)
        follow(self.req, b, "change", d["evidence"], holder="", recipient="")

    def release_fields(self, b):
        options = {
            "waybill": ["waybill"],
            "paper": ["original", "telex"],
            "electronic": ["electronic"],
        }[b.kind]
        return [
            choice(
                "method",
                "交单方式|Release basis",
                {x: RELEASE_TYPES[x] for x in options},
                default=options[0],
            ),
            text(
                "recipient",
                "实际放货对象|Release to",
                180,
                default=b.recipient or frozen(b).basis["consignee"],
            ),
            text("authority", "身份及放货授权|Identity and release authority", 300),
            text("order", "提货单或电子放货号|Delivery order"),
            instant("valid_until", "提货截止|Valid through"),
            *EVIDENCE,
        ]

    @command(
        "release",
        "核对放货指令|Record delivery order",
        "release_fields",
        when=can_deliver,
        roles=LEADS,
        style="primary",
        help="逐单查验签发方及交接回执。交接凭证不能替代海关放行。|Check each issuer and holder record. Customs clearance is separate.",
    )
    def release(self, b, d):
        from ..controls.service import guard
        from ..operator_hooks import customs_release

        for part in scope(b):
            guard(part.shipment, recipient=d["recipient"], day=timezone.localdate(d["at"]))
            customs_release(part.shipment, at=d["at"])
            from ..advance.guards import guard as advance

            advance(part.shipment, "arrive", d["at"])
        verify(b)
        ensure(d["at"] <= d["valid_until"], "提货截止时间早于指令。")
        recipient = b.recipient or frozen(b).basis["consignee"]
        ensure(
            d["recipient"].casefold() == recipient.casefold(),
            "放货对象与记名收货人或交单授权不符。",
        )
        ensure(
            not b.booking.bills.exclude(pk=b.pk).filter(delivery_order__iexact=d["order"]).exists(),
            "放货指令已经分配给同批其他提单。",
        )
        entry(
            self,
            b,
            "release",
            d,
            order=d["order"],
            valid_until=d["valid_until"].isoformat(),
            recipient=recipient,
            authority=d["authority"],
            method=d["method"],
        )
        follow(
            self.req,
            b,
            "released",
            d["evidence"],
            recipient=recipient,
            delivery_order=d["order"],
            released_at=d["at"],
            valid_until=d["valid_until"],
        )

    @command(
        "recall",
        "撤回放货指令|Recall delivery order",
        EVIDENCE,
        when=lambda b: b.state == "released" and recallable(b),
        roles=LEADS,
        style="danger",
    )
    def recall(self, b, d):
        entry(self, b, "recall", d, order=b.delivery_order)
        follow(
            self.req,
            b,
            "issued" if b.kind == "waybill" else "surrendered",
            d["evidence"],
            delivery_order="",
            released_at=None,
            valid_until=None,
        )

    @command(
        "void",
        "撤回制单|Withdraw draft",
        EVIDENCE,
        roles=LEADS,
        when=lambda b: b.state in ("draft", "change") and b.booking.state == "confirmed",
        style="danger",
    )
    def discard(self, b, d):
        entry(self, b, "void", d)
        follow(self.req, b, "void", d["evidence"])

    @command(
        "extend",
        "登记有效期延长|Extend validity",
        [instant("valid_until", "新截止时间|Extended until"), *EVIDENCE],
        when=lambda b: (
            b.state == "released"
            and (
                recallable(b)
                or b.part_id
                and b.part.shipment.stage not in (Stage.DELIVERED, *Stage.concluded())
                or not b.part_id
                and live_units(b.booking).filter(state__in=("aboard", "landed")).exists()
            )
        ),
        roles=LEADS,
    )
    def extend(self, b, d):
        ensure(
            d["valid_until"] > max(b.valid_until, d["at"]), "新的有效期应在当前截止和本次授权之后。"
        )
        entry(
            self, b, "extend", d, order=b.delivery_order, valid_until=d["valid_until"].isoformat()
        )
        revise(b, valid_until=d["valid_until"])
