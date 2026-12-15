# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank factual message options. Internal instructions never enter outgoing text."""

from collections import Counter

from ..access import Conflict
from ..adapters.similarity import classify
from ..boards.base import group, label, note, option, suggestions, table
from ..boards.freight import canonical_digest, ensure
from ..directory.models import DirectorySite
from ..dossiers.models import Dossier
from ..models import Customer, Shipment, Stage
from ..planning import seal, unseal
from .attachments import checked_address
from .common import AUDIENCE, LANG, LIVE, TOPICS, path
from .content import context, outward, render
from .models import DispatchEdition, DispatchNotice

PURPOSE = "dispatch-draft"
EXAMPLES = {
    "confirm": [
        "核对订舱确认书 舱位落实 预订成功",
        "confirm booking reservation booked space confirmation",
    ],
    "alert": [
        "出口预报 预先通知 代理预报 目的港预报 提前预告",
        "send pre alert manifest to destination agent",
    ],
    "change": [
        "船期变更 航班改期 延期 延误 晚点 调整预计时间 推迟",
        "delay reschedule flight schedule changes revised eta postponed",
    ],
    "arrival": [
        "到港 到达 到货通知 已经抵达 提货安排",
        "send arrival notice arrived destination collection",
    ],
    "delivery": [
        "签收回单 签收证明 客户收货 妥投 送达",
        "confirm delivery delivered proof signed pod",
    ],
    "progress": [
        "查货 查询进度 目前状态 货物动态 轨迹跟踪 在哪里",
        "current status trace track update progress",
    ],
    "documents": [
        "随附文件 发票 交单 装箱单 资料清单 文件交接",
        "send attachments documents invoice packing list",
    ],
}


def advise(j, party, ctx, lang, prompt):
    which, keys = classify(prompt, EXAMPLES, "")
    recent = list(
        DispatchEdition.objects.filter(
            workspace_id=j.workspace_id,
            notice__recipient_id=party["id"],
            notice__audience=party["audience"],
            notice__shipment__mode=j.mode,
            outcome="confirm",
        )
        .order_by("-outcome_at", "-pk")
        .values_list("lang", flat=True)[:20]
    )
    often = Counter(recent).most_common(1)
    if lang != "auto":
        why = "chosen"
    elif party["locale"]:
        lang = "zh" if party["locale"].lower().startswith("zh") else "en"
        why = "locale"
    elif often and often[0][1] > len(recent) / 2:
        lang = often[0][0]
        why = "history"
    else:
        lang = "zh" if (party["country"] or j.workspace.country) == "CN" else "en"
        why = "region"
    candidates = ctx["topics"]
    preferred = ["change", "delivery", "arrival", "documents"]
    preferred += (
        ["alert", "confirm"]
        if party["audience"] == "agent" or j.stage != Stage.BOOKED
        else ["confirm", "alert"]
    )
    ranked = list(dict.fromkeys([k for k in [which, *preferred, "progress"] if k in candidates]))
    return dict(
        intent=which,
        keywords=keys[:12],
        ranked=ranked,
        lang=lang,
        language_source=why,
        history_count=len(recent),
        history_matches=recent.count(lang),
    )


REASONS = {
    "chosen": "经办人指定|Selected language",
    "locale": "收件方语言设置|Directory preference",
    "history": "同一对方同运输方式的收妥记录|Acknowledged replies for this party and mode",
    "region": "按地区预选，请确认|Regional default, please check",
}


def envelope(j, org, site, pack, audience, topic, plan):
    return [
        j.pk,
        org.pk,
        site.pk if site else None,
        pack.pk if pack else None,
        audience,
        topic,
        plan,
    ]


def sections(data, subject, body, advice):
    party = data["recipient"]
    language = [
        ("语言|Language", label(LANG[advice["lang"]])),
        ("建议依据|Language source", label(REASONS[advice["language_source"]])),
    ]
    if advice["history_count"]:
        language.append(
            (
                "同方式收妥记录|Past acknowledgments",
                f"{advice['history_matches']} / {advice['history_count']}",
            )
        )
    if advice["keywords"]:
        language.append(("意图线索（内部）|Internal intent terms", " · ".join(advice["keywords"])))
    result = [
        group(
            "收件范围|Recipient",
            [
                ("对象|Audience", label(AUDIENCE[party["audience"]])),
                ("单位|Company", party["name"]),
                ("网点|Site", party["location"]),
                ("联系人|Contact", party["contact"]),
                ("电邮|Email", party["email"]),
                *language,
            ],
        ),
        group("对外核对稿|Outgoing draft", [("主题|Subject", subject), ("正文|Body", body)]),
    ]
    if data["pack"]:
        result.append(
            table(
                "本批附件|Attachments",
                ["文件|File", "依据|Original", "版本|Version", "字节|Bytes"],
                [[f["name"], f["number"], f["version"], f["size"]] for f in data["pack"]["files"]],
            )
        )
    return result


def propose(board, n, d):
    j = n.shipment if n else d["shipment"]
    org = n.recipient if n else d.get("agent") or j.customer
    audience = n.audience if n else "agent" if d.get("agent") else "customer"
    site = d["site"]
    pack = d["pack"]
    ctx = context(j, org, audience, site, pack)
    p = ctx["recipient"]
    choice = advise(j, p, ctx, d["language"], d["instruction"])
    notes = []
    active = DispatchNotice.objects.filter(
        shipment=j, recipient=org, audience=audience, state__in=LIVE
    ).exclude(pk=n.pk if n else None)
    live = {r.topic: r for r in active}
    wanted = n.topic if n else d["topic"]
    pool = choice["ranked"] if wanted == "auto" else [wanted]
    out = []
    if not checked_address(p["email"]):
        notes.append(
            note(
                "未设置可用的邮件地址，无法下载邮件。可核实后使用其他有据可查的渠道。|No valid mailbox on file. Email export is unavailable. Verify the recipient before using another channel.",
                "warning",
            )
        )
    if choice["intent"] and choice["intent"] not in ctx["topics"]:
        notes.append(
            note(
                "指示所需的业务事实尚不齐全。只列出现有记录支持的通知。|The requested event is unverified. Only supported notices are listed.",
                "warning",
            )
        )
    if audience == "agent":
        notes.append(
            note(
                "代理预报可包括主单、收发货方和品名，请核对本票代理授权。|Pre-alerts to agents can include the master reference, parties and goods. Check the appointment.",
                "warning",
            )
        )
    for key in pool:
        if key not in ctx["topics"]:
            notes.append(
                note(
                    "当前节点或交单状态不支持该通知。请核对实际记录。|Check the current stage and document status before issuing this notice.",
                    "warning",
                )
            )
            continue
        if key in live:
            notes.append(
                note(
                    "已有同类型通知在办。|There is already an open notice of this type.",
                    "info",
                    path(live[key]),
                )
            )
            continue
        data = outward(j, ctx, key)
        subject, body = render(data, choice["lang"])
        signed = envelope(j, org, site, pack, audience, key, choice)
        params = dict(
            snapshot=seal(board, n, PURPOSE, [signed, canonical_digest(data, subject, body)])
        )
        desc = (
            "按本次指示和当前单票记录拟稿。|Matches your request and this shipment's facts."
            if key == choice["intent"]
            else "根据当前单票节点和可交付资料拟稿。|Based on the current shipment and available documents."
        )
        if key == "change":
            desc = "有关联的未完班期变更任务。|There is an open schedule change task."
        out.append(
            option(
                TOPICS[key],
                desc,
                params,
                sections(data, subject, body, choice),
                "建议|Suggested"
                if not out
                and wanted == "auto"
                and (not choice["intent"] or key == choice["intent"])
                else "",
            )
        )
    return suggestions(
        "amend" if n else "new",
        out,
        "逐项核对业务事实与收件范围。只有另一个人复核后才可导出或登记发送。|Verify the facts and recipient scope. Another reviewer must approve before export or handover.",
        notes,
    )


def read(board, n, d):
    values, key = unseal(board, n, PURPOSE, d["snapshot"])
    job, party, office, documents, role, topic, plan = values

    def load(model, pk):
        if not pk:
            return None
        row = model.objects.filter(workspace=board.ws, pk=pk).first()
        if not row:
            raise Conflict()
        return row

    j = load(Shipment, job)
    org = load(Customer, party)
    site = load(DirectorySite, office)
    pack = load(Dossier, documents)
    if n:
        ensure(
            (n.shipment_id, n.recipient_id, n.audience, n.topic) == (job, party, role, topic),
            "不能更换通知所指的单票、类型或收件方。",
        )
    elif DispatchNotice.objects.filter(
        shipment=j, recipient=org, audience=role, topic=topic, state__in=LIVE
    ).exists():
        raise Conflict("已有同类型通知在办。")
    ctx = context(j, org, role, site, pack)
    data = outward(j, ctx, topic)
    subject, body = render(data, plan["lang"])
    if canonical_digest(data, subject, body) != key:
        raise Conflict("通知依据已变化，请重新核对方案。")
    return j, org, site, pack, data, plan
