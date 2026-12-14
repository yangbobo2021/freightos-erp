# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, record_event, revise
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
from ..boards.forms import choice, count, day, instant, lines, pair, proof, ref, text
from ..boards.freight import JOBS, ensure
from .bundle import archive
from .common import (
    AUTHORS,
    CERT_SLUG,
    DOSSIERS,
    GATES,
    LINES,
    PACK_SLUG,
    PURPOSES,
    REVIEWERS,
    chronological,
    mutable,
)
from .models import Dossier, Handover
from .planning import (
    FLOW,
    MEDIUM,
    PREFER,
    SCENARIOS,
    add_requirements,
    list_fields,
    recommend,
    supply,
    supply_fields,
)
from .service import capture, check, gate_fields, invalidate, items, update

DECISION = {"accept": "通过|Approve", "change": "退补|Changes"}
ANSWERS = {"accepted": "收妥|Accepted", "returned": "退回|Return"}


def editable(p):
    return p.state in ("collect", "change") and mutable(p)


def manifest(entries):
    return table(
        "交单清单|Document register",
        [
            "名称|Item",
            "种类|Type",
            "指定产地|Required origin",
            "正本|Originals",
            "副本|Copies",
            "版本|Version",
            "凭证|Original",
            "证明|Certificate",
            "状态|State",
            "回执时间|At",
            "回执|Receipt",
        ],
        [
            [
                i.name,
                label(PURPOSES[i.kind]),
                i.country,
                i.originals,
                i.copies,
                i.document.version if i.document else "",
                external(i.document, "documents") if i.document else "",
                link(i.certificate, CERT_SLUG) if i.certificate else "",
                state(i.state, LINES),
                stamp(i.received_at),
                i.receipt,
            ]
            for i in entries
        ],
    )


def history(p):
    data = list(p.history.select_related("author__user", "reviewer__user"))
    return [
        table(
            "交接批次|Handover history",
            [
                "版本|Revision",
                "制单人|Prepared by",
                "依据|Basis",
                "复核人|Reviewed by",
                "意见|Review",
                "交接|Handover",
                "追踪号|Tracking",
                "交接凭证|Transmission",
                "状态|Status",
            ],
            [
                [
                    h.revision,
                    h.author.user.username,
                    h.evidence,
                    h.reviewer.user.username if h.reviewer_id else "",
                    h.review,
                    stamp(h.at),
                    h.tracking,
                    h.transmission,
                    state(h.state, DOSSIERS),
                ]
                for h in data
            ],
        ),
        table(
            "逐件交接记录|Copies and receipts",
            [
                "批次|Revision",
                "项目|Item",
                "文件|File",
                "指定产地|Required origin",
                "正本|Originals",
                "副本|Copies",
                "回执|Response",
                "时间|Time",
                "处理意见|Finding",
                "SHA-256",
            ],
            transactions(data),
        ),
    ]


def transactions(data):
    for h in data:
        receipts = {v["item"]: v for v in h.receipts if "item" in v}
        for i in h.snapshot["contents"]["items"]:
            if i["item"] in h.snapshot["included"]:
                x = receipts.get(i["item"], {})
                yield [
                    h.revision,
                    i["name"],
                    i["number"],
                    i.get("country", ""),
                    i["originals"],
                    i["copies"],
                    label(ANSWERS[x["state"]]) if x else "",
                    stamp(x.get("at")),
                    x.get("receipt"),
                    i["checksum"],
                ]


@register
class Packets(Board):
    module = "dossiers"
    slug = PACK_SLUG
    title = "交单与回执|Document handovers"
    subtitle = "整理单证、查缺、补正与交接|Assemble, review, deliver and reconcile"
    noun = "交单清单|Pack"
    write = AUTHORS
    states = DOSSIERS
    model = Dossier
    select = ("shipment", "owner__user")
    search = (
        "number",
        "shipment__number",
        "recipient",
        "instruction",
        "history__tracking",
        "items__document__number",
    )
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
        "purpose": "purpose",
        "direction": "direction",
    }
    columns = (
        "清单|Pack",
        "业务单|Shipment",
        "用途|Purpose",
        "交接对象|Counterparty",
        "方向|Flow",
        "交单日|Due",
        "状态|Status",
    )

    def row(self, p):
        return [
            link(p, self.slug),
            external(p.shipment, "shipments"),
            label(SCENARIOS[p.purpose]),
            p.recipient,
            label(FLOW[p.direction]),
            p.due,
            state(p.state, DOSSIERS),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待复核|Review", q.filter(state="review").count()),
                ("待补正|Changes", q.filter(state="change").count()),
                (
                    "逾期未收妥|Overdue",
                    q.exclude(state__in=("complete", "void"))
                    .filter(due__lt=timezone.localdate())
                    .count(),
                ),
            ]
        )

    def downloads(self, p):
        if self.req.member.role in AUTHORS and p.state in ("ready", "sent", "complete"):
            return {"bundle": ("下载本批文件包|Download batch", f"{p.number}-R{p.revision}.zip")}
        return {}

    def download(self, p, key):
        return archive(p)

    def display(self, p):
        records = list(items(p))
        missing = sum(row.state in ("returned", "missing") for row in records)
        alert = []
        if p.state not in ("void", "complete") and p.due < timezone.localdate():
            alert.append(note("已过交单期限。|Delivery overdue.", "warning"))
        if missing:
            alert.append(
                note("还有未备齐或需替换的文件。|Collect or replace outstanding items.", "warning")
            )
        info = group(
            "交接要求|Handover requirements",
            [
                ("业务单|Job", external(p.shipment, "shipments")),
                ("交接对象|Counterparty", p.recipient),
                ("用途|Purpose", label(SCENARIOS[p.purpose])),
                ("交付方式|Medium", label(MEDIUM[p.medium])),
                ("方向|Direction", label(FLOW[p.direction])),
                ("截止日|Due", p.due),
                ("最晚核对节点|Required before", label(GATES[p.gate])),
                ("交单要求|Instruction", p.instruction),
                ("责任人|Owner", p.owner.user.username),
            ],
        )
        register = manifest(records)
        return page(
            info,
            register,
            *history(p),
            table(
                "已撤项目|Withdrawn items",
                ["名称|Name", "依据|Authority"],
                [[x.name, x.receipt] for x in p.items.filter(state="void")],
            )
            if p.items.filter(state="void").exists()
            else None,
            notes=alert,
            metrics=[
                ("文件项|Items", len(records)),
                ("欠件|Missing", missing),
                ("收妥|Accepted", sum(i.state == "accepted" for i in records)),
                ("批次|Batch", p.revision),
            ],
            prints=[
                dict(
                    title=pair("交单清单|Document handover list"),
                    code=f"{p.number} R{p.revision}",
                    sections=[info, register],
                    footer=pair(DOSSIERS[p.state]),
                )
            ]
            if records
            else [],
            extra={
                "state": p.state,
                "revision": p.revision,
                "missing": missing,
                "items": [
                    dict(
                        id=i.pk,
                        state=i.state,
                        kind=i.kind,
                        country=i.country,
                        document=i.document_id,
                    )
                    for i in records
                ],
            },
        )

    @command(
        "new",
        "新建交单|New pack",
        [
            ref("shipment", "业务单|Shipment", JOBS),
            text("recipient", "交接对象|Counterparty", 180),
            choice("purpose", "用途|Purpose", SCENARIOS, default="trade"),
            choice("direction", "方向|Flow", FLOW, default="out"),
            choice("medium", "交付方式|Medium", MEDIUM, default="electronic"),
            day("due", "交单期限|Due"),
            choice("gate", "在哪一步前收妥|Required before", GATES, default="closed"),
            proof("委托、信用证或要求依据|Handover instructions", key="instruction"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        gate_fields(d["shipment"], d["gate"])
        p = self.add(Dossier, "DP", owner=self.req.member, **d)
        update(self.req, p, "collect", d["instruction"])
        return p

    @command(
        "recommend",
        "建议交单清单|Suggest checklist",
        [choice("origin", "明确的产地证明要求|Origin instruction", PREFER, default="none")],
        when=lambda p: editable(p) and not p.items.exists(),
        preview=True,
        style="ai",
    )
    def propose(self, p, d):
        return recommend(p, d)

    def list_fields(self, p):
        return list_fields(p)

    @command("list", "增加交单项目|Add requirements", "list_fields", when=editable)
    def add_rows(self, p, d):
        add_requirements(self, p, d)

    def inputs(self, p):
        return supply_fields(p)

    @command(
        "supply",
        "补齐或替换|Supply documents",
        "inputs",
        when=lambda p: editable(p) and p.items.exclude(state__in=("accepted", "void")).exists(),
        style="primary",
    )
    def replace_docs(self, p, d):
        supply(self, p, d)

    @command(
        "submit",
        "提交交单复核|Submit for review",
        [proof("交单依据|Pack evidence")],
        when=lambda p: (
            editable(p)
            and p.items.filter(state="ready").exists()
            and not p.items.filter(state__in=("missing", "returned")).exists()
        ),
        style="primary",
    )
    def submit(self, p, d):
        snapshot = capture(p, p.due)
        subset = list(p.items.filter(state="ready").values_list("pk", flat=True))
        h = self.add(
            Handover,
            dossier=p,
            revision=p.revision + 1,
            author=self.req.member,
            evidence=d["evidence"],
            snapshot={"contents": snapshot, "included": subset},
        )
        update(self.req, p, "review", d["evidence"], revision=h.revision)

    @command(
        "review",
        "复核清单|Review handover",
        [choice("decision", "决定|Decision", DECISION), proof("复核依据|Review basis")],
        when=lambda p: p.state == "review",
        roles=REVIEWERS,
        style="primary",
    )
    def review(self, p, d):
        h = p.history.first()
        ensure(h.author_id != self.req.member.pk, "请由另一人复核本批交单。")
        if d["decision"] == "accept":
            check(p, p.due, h)
        target = "ready" if d["decision"] == "accept" else "change"
        revise(h, reviewer=self.req.member, review=d["evidence"], state=target)
        update(self.req, p, target, d["evidence"])

    @command(
        "send",
        "登记文件交接|Record handover",
        [
            instant("at", "实际交接时间|Handed over at"),
            text("tracking", "实物或电子追踪号|Tracking reference"),
            proof("交接记录|Handover evidence"),
        ],
        when=lambda p: p.state == "ready",
        style="primary",
        help="记录已发生的交接，不自动向外发送。|Record an actual exchange. This action does not transmit documents.",
    )
    def send(self, p, d):
        chronological(d["at"])
        h = check(p, timezone.localdate(d["at"]))
        ensure(
            not p.history.exclude(pk=h.pk).filter(tracking=d["tracking"]).exists(),
            "本清单已使用该追踪号。",
        )
        previous = p.history.filter(at__isnull=False).first()
        if previous:
            chronological(d["at"], previous.at)
            for receipt in previous.receipts:
                if "at" in receipt:
                    from django.utils.dateparse import parse_datetime

                    chronological(d["at"], parse_datetime(receipt["at"]))
        for x in p.items.filter(pk__in=h.snapshot["included"]):
            revise(x, state="sent")
        revise(h, at=d["at"], tracking=d["tracking"], transmission=d["evidence"], state="sent")
        update(self.req, p, "sent", d["evidence"])

    def answers(self, p):
        available = {i.pk: i.name for i in p.items.filter(state="sent")}
        return [
            instant("at", "回执时间|Received at"),
            lines(
                "items",
                "本次回执项目|Acknowledgments",
                [
                    choice("item", "项目|Item", available),
                    choice("state", "回执结果|Result", ANSWERS, default="accepted"),
                    proof("逐项凭证或退补意见|Receipt or rejection", key="receipt"),
                ],
                hi=max(1, len(available)),
            ),
        ]

    @command(
        "receive",
        "登记逐件回执|Record receipts",
        "answers",
        when=lambda p: p.state == "sent",
        style="primary",
    )
    def receive(self, p, d):
        h = p.history.first()
        chronological(d["at"], h.at)
        eligible = {str(i.pk): i for i in p.items.filter(state="sent")}
        submitted = list(h.receipts)
        for row in d["items"]:
            item = eligible.pop(row["item"], None)
            ensure(item, "该项已经回复。")
            revise(item, state=row["state"], receipt=row["receipt"], received_at=d["at"])
            submitted.append(
                dict(
                    item=item.pk,
                    state=item.state,
                    receipt=item.receipt,
                    at=d["at"].isoformat(),
                    **(
                        dict(client=self.req.portal.pk)
                        if hasattr(self.req, "portal")
                        else dict(actor=self.req.member.pk)
                    ),
                )
            )
        target = (
            "sent"
            if eligible
            else ("change" if p.items.filter(state="returned").exists() else "complete")
        )
        revise(h, state=target, receipts=submitted)
        update(self.req, p, target, d["items"][-1]["receipt"])

    @command(
        "reopen",
        "撤回重整|Recall for changes",
        [proof("原批次处理及重整依据|Recall and replacement authorization")],
        when=lambda p: p.state in ("review", "ready", "sent", "complete") and mutable(p),
        roles=LEADS,
        style="danger",
    )
    def reopen(self, p, d):
        invalidate(self.req, p, d["evidence"])

    @command(
        "void",
        "取消交单|Cancel pack",
        [proof("取消及原批次处理依据|Cancellation authority")],
        when=lambda p: mutable(p) and p.state != "void",
        roles=LEADS,
        style="danger",
    )
    def cancel(self, p, d):
        h = p.history.first()
        if h and h.state != "complete":
            revise(h, state="void")
        update(self.req, p, "void", d["evidence"])

    def counts(self, p):
        return [
            choice("item", "项目|Item", {i.pk: i.name for i in items(p) if i.state != "accepted"}),
            count("originals", "正本|Originals", 0, 999),
            count("copies", "副本|Copies", 0, 999),
            proof("份数或撤项授权|Authority for revised count or withdrawal"),
        ]

    @command(
        "quantity",
        "调整份数或撤项|Adjust or withdraw item",
        "counts",
        roles=LEADS,
        when=lambda p: editable(p) and items(p).exclude(state="accepted").exists(),
        help="仅调整尚未收妥的项目。两项均为零时撤项。|Only outstanding items are editable. Set both counts to zero to withdraw.",
    )
    def adjust(self, p, d):
        row = items(p).get(pk=d["item"])
        prior = dict(kind=row.kind, name=row.name, originals=row.originals, copies=row.copies)
        if d["originals"] or d["copies"]:
            revise(row, originals=d["originals"], copies=d["copies"])
        else:
            ensure(
                not p.items.filter(state="accepted").exists()
                or items(p).exclude(state="accepted").exclude(pk=row.pk).exists(),
                "此项是最后一项待办，请先明确其余项目的补交或撤回安排。",
            )
            revise(row, state="void", receipt=d["evidence"])
        record_event(
            self.req,
            row,
            "quantity",
            p.number,
            previous=prior,
            new=[d["originals"], d["copies"]],
            authority=d["evidence"],
        )
        update(self.req, p, "collect", d["evidence"])
