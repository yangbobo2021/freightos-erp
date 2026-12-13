# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A local reconciliation worksheet. It never transmits terminal messages."""

import csv
import io
from dataclasses import replace

from rest_framework.exceptions import ValidationError

from ..boards import sheets
from ..boards.base import command, label, link, option, suggestions, table
from ..boards.forms import choice, code, instant, proof, sheetfile, text, validate
from ..boards.freight import canonical_digest, ensure
from ..borders.package import safe
from . import common as c
from . import notices as n
from .models import RiverNotice, RiverNoticeEvent

KEYS = [code("box", "实箱号|Container", 11), code("visit", "码头访问号|Visit ID", 100)]
MATCH = code("correlates", "原请求或指定编号|Original reference", 100)
UNTIL = instant("until", "有效截止|Expires")
EXTRA = {
    "nominate": [
        choice("issuer", "指定方|Issuer", n.ISSUERS),
        code("carrier", "指定承运人编号|Carrier account", 40),
        UNTIL,
    ],
    "revoke": [MATCH],
    "query": [],
    "status": [
        MATCH,
        choice("status", "返回状态|Status", n.STATUSES),
        replace(UNTIL, required=False),
    ],
    "send": [],
    "accept": [MATCH, instant("valid_from", "生效时间|Valid from"), UNTIL],
    "decline": [MATCH],
    "recall": [MATCH],
    "cancel": [MATCH],
    "refuse": [MATCH],
}
FIELDS = {k: [*KEYS, *v, *c.RECEIPT] for k, v in EXTRA.items()}
HEADER = "notice version call side box visit carrier event at reference correlates issuer status valid_from until evidence".split()
FILE = sheetfile("source", "箱务回件表|Handling events")


def records(r):
    return (
        RiverNotice.objects.filter(call__run=r, load__active=True)
        .select_related(*n.RELATIONS)
        .order_by("call__seq", "pk")
    )


def report(r):
    out = io.StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADER)
    for x in records(r).exclude(state__in=n.RETIRED):
        row = [
            x.number,
            x.version,
            x.call.seq,
            x.side,
            x.load.lot.code,
            safe(x.call.visit),
            x.load.lot.order.operator.number,
        ]
        writer.writerow([*row, *([""] * (len(HEADER) - len(row)))])
    return out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8"


def read(board, r, source):
    checksum, head, rows = sheets.read(source, limit=1000, width=len(HEADER))
    ensure(head == HEADER, "请按本航次导出的列名与顺序填写。")
    open_items = {row[0] for _, row in rows if row}
    data = {x.number: x for x in records(r).filter(number__in=open_items)}
    seen = set(
        RiverNoticeEvent.objects.filter(notice__in=data.values()).values_list(
            "notice_id", "kind", "reference"
        )
    )
    snapshot = canonical_digest(
        r.pk,
        r.version,
        checksum,
        [
            (
                x.pk,
                x.version,
                x.call.version,
                x.call.window.version,
                x.load.version,
                x.load.vessel.version,
            )
            for x in data.values()
        ],
    )
    events = []
    for k, row in rows:
        try:
            record = dict(zip(HEADER, row, strict=False))
            x = data.get(record.get("notice"))
            ensure(x and str(x.version) == record.get("version"), "预报编号或版本过期。")
            ensure(
                record.get("call") == str(x.call.seq) and record.get("side") == x.side,
                "挂靠或提送方向不符。",
            )
            ensure(record.get("carrier") == x.load.lot.order.operator.number, "承运人不符。")
            if record.get("visit") == safe(x.call.visit):
                record["visit"] = x.call.visit
            kind = record.get("event")
            ensure(kind in FIELDS, "请填写有效事件代码。")
            selected = {f.key for f in FIELDS[kind]}
            other = (
                set(HEADER) - selected - {"notice", "version", "call", "side", "carrier", "event"}
            )
            ensure(not any(record.get(col) for col in other), "当前事件含无关列。")
            fields = validate(
                FIELDS[kind], board.req, x, {key: record.get(key) for key in selected}
            )
            unique = (x.pk, kind, fields["reference"])
            ensure(unique not in seen, "同一动作回执重复。")
            seen.add(unique)
            n.transition(x, kind, fields)
            events.append((k, x, kind, fields, x.state))
        except ValidationError as err:
            raise ValidationError(f"第 {k} 行 · " + sheets.message(err.detail)) from err
    return snapshot, checksum, events


def preview(board, r, d):
    snapshot, _, events = read(board, r, d["source"])
    rows = [
        [
            k,
            link(x, n.BOARD),
            x.call.seq,
            fields["box"],
            label(n.SIDES[x.side]),
            label(n.EVENTS[kind]),
            fields["reference"],
            label(n.STATES[state]),
        ]
        for k, x, kind, fields, state in events
    ]
    return suggestions(
        "apply_events",
        [
            option(
                [f"核对 {len(rows)} 条码头事件", f"Review {len(rows)} terminal events"],
                "按原行序处理，保留批次摘要与行号。|Apply in sheet order and retain batch digest and row IDs.",
                dict(source=d["source"], snapshot=snapshot),
                [
                    table(
                        "逐行结果|Result by row",
                        [
                            "行|Row",
                            "预报|Notice",
                            "站序|Call",
                            "实箱|Box",
                            "提送|Move",
                            "事件|Event",
                            "参考号|Ref",
                            "结果|Result",
                        ],
                        rows,
                    )
                ],
            )
        ],
        "只记录已有外部凭据。本操作不向外发送消息。|Records external evidence locally. Nothing will be transmitted.",
    )


def write(board, r, d):
    fingerprint, batch, events = read(board, r, d["source"])
    ensure(fingerprint == d["snapshot"], "批次或来源状态已变，请重新核对。")
    fresh = {x.pk: x for x in records(r).filter(pk__in={x.pk for _, x, *_ in events})}
    for row, x, kind, fields, _ in events:
        n.apply(board, fresh[x.pk], kind, fields, batch=batch, row=row)


class BatchHandling(c.RiverBoard):
    def downloads(self, r):
        items = super().downloads(r)
        if records(r).exclude(state__in=n.RETIRED).exists():
            items["event-sheet"] = (
                "箱务回件模板|Handling event template",
                r.number + "-handling.csv",
            )
        return items

    def download(self, r, key):
        if key == "event-sheet":
            return report(r)
        return super().download(r, key)

    @command(
        "events",
        "核对箱务回件|Reconcile handling events",
        [FILE],
        when=lambda r: r.state in ("booked", "moving"),
        roles=c.OPS,
        preview=True,
        style="ai",
        help="使用本航次回件模板，每行一项事件，时间含 UTC 偏移。|Use the rotation template. One event per row with UTC offsets.",
    )
    def events(self, r, d):
        return preview(self, r, d)

    @command(
        "apply_events",
        "确认箱务回件|Apply handling events",
        [
            replace(FILE, readonly=True),
            text("snapshot", "批次摘要|Batch digest", 64, readonly=True),
            proof(),
        ],
        when=lambda r: r.state in ("booked", "moving"),
        roles=c.OPS,
    )
    def apply_events(self, r, d):
        write(self, r, d)
