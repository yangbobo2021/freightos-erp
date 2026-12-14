# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A service's own charges and their contribution to each bill. Always require commercial access."""

import hashlib
import json
import re

from ..access import COMMERCIAL, require
from ..care import balances, flow, offers
from . import accounts, filters
from .journey import joined

AMOUNTS = re.compile(
    r"费用|核销|款项|金额|收款|付款|收付|回款|开账|开票|出账|账单|欠多少|收了多少|收回多少|付了多少|待收|待付|余额|应收|应付|"
    r"\b(?:ar|ap|billing|bills?|invoices?|invoiced|billed|costs?|fees?|charges?|amounts?|payments?|paid|settled|balances?|receivables?|payables?|owed|outstanding)\b",
    re.I,
)
JOB = re.compile(r"这票|整票|单票|本票|\b(?:job|shipment)\b", re.I)
BOTH = re.compile(
    r"全部收付|全部费用|所有收付|收付明细|all (?:service )?(?:charges|payments)|both sides", re.I
)
ALL_UNITS = re.compile(r"各币种|全部币种|所有币种|all currencies", re.I)
RECHECK = re.compile(
    r"再查一次|刷新|现在呢|重新核对|还差多少|还有多少|有变化吗|再核对|check again|refresh|how much remains|what changed",
    re.I,
)


def follow(q):
    old = q.prior.get("customer_work", {})
    if not old.get("number", "").startswith("SR") or JOB.search(q.text):
        return False
    if accounts.BILL.search(q.text) or accounts.EXTERNAL.search(q.text):
        return False
    return bool(
        AMOUNTS.search(q.text)
        or old.get("account")
        and (RECHECK.search(q.text) or filters.currencies(q.text) or ALL_UNITS.search(q.text))
    )


def unit(q, row):
    t = q.t
    side = t(*accounts.DIRECTIONS[row["side"]])
    text = joined(side, row["currency"])
    primary = [
        ("confirmed", "确认版", "Confirmed"),
        ("unbilled", "未开", "Unbilled"),
        ("billed", "已开含税", "Billed gross"),
        ("settled", "已核销", "Settled"),
        ("open", "未核销", "Open"),
    ]
    extra = [
        ("tax", "其中税额", "Included tax"),
        ("variance", "较确认版差额", "Gross vs confirmed"),
        ("late", "其中逾期", "Overdue"),
        ("held", "其中暂停", "On hold"),
        ("void", "作废原额", "Voided basis"),
    ]
    parts = [t(zh, en) + " " + row[k] for k, zh, en in primary]
    for k, zh, en in extra:
        if row[k].strip("0."):
            parts.append(t(zh, en) + " " + row[k])
    return text + "  " + t("，", ", ").join(parts)


def evidence(q, line):
    t = q.t
    info = joined(line["number"], t(*accounts.DIRECTIONS[line["side"]]), line["item"])
    if line["state"] == "void":
        state = t("作废原额", "Voided basis")
        value = line["void"]
    elif line["state"] == "estimated":
        state = t("尚未开立", "Not billed")
        value = line["unbilled"]
    else:
        state = t("未核销", "Open")
        value = line["open"]
    return dict(
        label=info,
        value=joined(line["currency"], value),
        note=joined(state, line["bill"], line["due"]),
        to=line["to"],
    )


def answer(q, case):
    require(q.req, COMMERCIAL)
    t = q.t
    prior = q.prior.get("customer_work") or {}
    previous = prior.get("account", {}) if prior.get("number") == case.number else {}
    selected = accounts.side(q.text)
    if (
        previous
        and not selected
        and not BOTH.search(q.text)
        and not (accounts.AR.search(q.text) or accounts.AP.search(q.text))
    ):
        selected = previous["side"]
    code = filters.single(sorted(filters.currencies(q.text)), q)
    if not code and not ALL_UNITS.search(q.text):
        code = previous.get("currency", "")
    status = "incomplete"
    to = flow.path(case)
    job = case.shipment
    version = case.revision
    groups = []
    lines = []
    notes = []
    options = [t("再查一次", "Check again"), t("工单进度", "Service case status")]
    if case.kind != "extra":
        status = "unpriced"
    elif case.state == "done":
        plan = offers.current(case)
        results = balances.breakdown(case, plan)
        status = results["status"]

        def match(row):
            return (not code or row["currency"] == code) and (
                not selected or row["side"] == selected
            )

        groups = [g for g in results["groups"] if match(g)]
        lines = [line for line in results["lines"] if match(line)]
    basis = json.dumps([case.version, status, groups, lines], sort_keys=True)
    digest = hashlib.sha256(basis.encode()).hexdigest()
    account = dict(side=selected, currency=code)
    changed = bool(previous and previous == account and prior["digest"] != digest)
    if changed:
        notes.append(
            t(
                "本工单的计费依据或收付已变化，已按最新记录重算。",
                "Charges or allocations changed. Recalculated from the latest records.",
            )
        )
    header = joined(
        case.number,
        t("工单收付", "Service balances"),
        "V" + str(version) if version else "",
        selected,
        code,
    )
    text = [header]
    rows = []
    if status == "unpriced":
        text.append(
            t(
                "此工单不属追加服务，未产生追加服务费用。",
                "This request does not generate additional service fees.",
            )
        )
    elif status == "incomplete":
        text.append(
            t(
                "追加服务未完成验收，尚未据此计费。",
                "Service acceptance is incomplete. No resulting charges yet.",
            )
        )
    elif status == "included":
        text.append(
            t(
                "原约定已包含这项服务，无新增收支。",
                "Included in the existing agreement. No additional charges.",
            )
        )
    else:
        if not groups:
            text.append(
                t(
                    "本工单在所选方向和币种下没有费用。",
                    "No service charges for this side and currency.",
                )
            )
        for group in groups:
            text.append(unit(q, group))
            if "report" in group:
                rows.append(
                    dict(
                        label=joined(
                            t("费用分析", "Reconciliation"), group["currency"], group["side"]
                        ),
                        value=group["open"],
                        note=t(
                            "未核销，按费用登记日查本工单",
                            "Open balance for this service by charge date",
                        ),
                        to=group["report"],
                    )
                )
        bills = {}
        for line in lines:
            if line["bill"]:
                bills[line["bill"]] = line["link"]
        rows.extend(evidence(q, line) for line in lines[:12])
        rows.extend(
            dict(
                label=b,
                value=t("整张账单", "Full bill"),
                note=t("进入后含其他分摊", "Includes other allocations"),
                ask=b,
                to=link,
            )
            for b, link in list(bills.items())[:8]
        )
        if len(lines) > 12 or len(bills) > 8:
            notes.append(
                t(
                    "显示部分来源，完整清单见原工单。",
                    "Showing sample links. See the service case for the full list.",
                )
            )
        notes.append(
            t(
                "只计本工单，不合并同票其他费用。较确认版差额为已开含税额减对应行确认金额，作废费用不计入未核销。",
                "This case only. Variance compares billed gross with the confirmed amount for the same lines. Voids are excluded from open balances.",
            )
        )
        options.extend(
            [
                t("只看工单应收", "Service receivables only"),
                t("只看工单应付", "Service payables only"),
                t("工单全部收付", "All service charges"),
            ]
        )
        if code:
            options.append(t("全部币种", "All currencies"))
    if job:
        options.append(t("单票全部收付", "Show all payments on this shipment"))
    scope = dict(
        job=case.shipment_id, customer_work=dict(number=case.number, digest=digest, account=account)
    )
    return q.result(
        "\n".join(text),
        header,
        scope=scope,
        to=to,
        rows=rows,
        notes=notes,
        options=options,
        shipment=case.shipment_id,
        changed=changed,
    )
