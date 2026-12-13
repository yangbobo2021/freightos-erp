# SPDX-FileCopyrightText: 2026 yangbobo2021
from .. import manifest
from ..boards.freight import ensure
from ..models import Stage


def check(x, rows, direction, mode):
    ensure(
        direction in ("import", "transit", "cross_trade"), "预报接收须选择进口、过境或第三国业务。"
    )
    ensure(x.mode == mode and mode in x.payload.get("master", {}), "此交接没有已核实的对应预报。")
    for r in rows:
        ensure(r.summary["action"] != "compare", "对已接收的更正请仅登记差异。")
        ensure(
            not r.job or (r.job.stage == Stage.DRAFT and not r.job.consol_id and not r.job.booking),
            "按预报接收时只能引用未关联且没有订舱号的本地草稿。",
        )


def join(board, consol, rows, evidence):
    return [
        manifest.join(
            board,
            r.job,
            dict(r.form.initial_data if r.form else {}, consol=consol.pk),
            evidence,
            new=r.job is None,
        )
        for r in rows
    ]


def reference(x):
    return f"{x.link.opened['office']['code']}-{x.number}-{x.digest[:12]}"
