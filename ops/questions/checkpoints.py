# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explain the next permitted event from live checks, without advancing a shipment."""

import hashlib
import json
import re

from django.utils.translation import override

from ..models import Role
from ..readiness import inspect
from .journey import joined

INTENT = re.compile(
    r"(?:下一(?:个)?(?:运输|业务)?节点|节点(?:核对|预查|检查)|下一步.{0,9}(?:条件|缺|限制|凭据|卡|阻))"
    r"|(?:能否|能不能|可以|能|为什么|怎么|为何|能不).{0,8}(?:推进|往下办|进到下一步)"
    r"|(?:这票|单票|本票|目前|还)(?:还)?(?:缺什么|缺哪些|差哪些|差什么|卡在哪)"
    r"|\b(?:next (?:milestone|checkpoint)|(?:check|recheck) (?:the )?milestone|what(?:'s| is| are)? (?:still )?(?:missing|blocking)|(?:can|could|may) (?:i|we) (?:proceed|advance|move forward)|ready to (?:advance|proceed))\b",
    re.I,
)
ENGLISH = {
    Role.ADMIN: "Admin",
    Role.MANAGER: "Manager",
    Role.OPS: "Operations",
    Role.DISPATCH: "Dispatch",
    Role.WAREHOUSE: "Warehouse",
    Role.CUSTOMS: "Customs",
}


def answer(j, scope, changed, label, current, ref):
    q, t, job = j.q, j.t, j.job
    with override("en" if q.en else "zh-hans"):
        check = inspect(q.req, job, q.day)
    rows = check["issues"]
    fact = [
        check["stage"],
        check["target"],
        str(q.day),
        [(r["key"], r["to"], r["reason"]) for r in rows],
    ]
    key = hashlib.sha256(json.dumps(fact, ensure_ascii=False).encode()).hexdigest()
    scope["transport"]["check"] = dict(digest=key, en=q.en)
    prior = q.prior.get("transport", {}).get("check")
    if prior and prior["en"] == q.en and prior["digest"] != key and q.prior.get("job") == job.pk:
        changed = True
        j.notes.append(
            t(
                "上次核对后，节点或限制条件已变化。",
                "The milestone or blockers have changed since the previous check.",
            )
        )
    summary = [joined(job.number, job.customer_name, current, q.day)]
    if check["state"] == "final":
        summary.append(t("本票已终止，没有后续节点。", "No further milestone is available."))
    elif check["state"] == "manager":
        summary.append(
            t("已签收。请由主管核对结案条件。", "Delivered. Ask a manager to check closeout.")
        )
    else:
        summary.append(joined(t("核对节点", "Milestone checked"), label))
        if check["ready"]:
            summary.append(
                t(
                    "现有记录通过预查。还需核实实际回执和业务日期。",
                    "Current checks pass. Verify the actual evidence and date.",
                )
            )
        else:
            summary.append(
                t(
                    f"有 {len(rows)} 个环节待处理。",
                    "One area needs attention."
                    if len(rows) == 1
                    else f"{len(rows)} areas need attention.",
                )
            )
            for r in rows:
                j.row(r["label"], t("待处理", "Blocked"), r["reason"], r["to"])
        if not check["allowed"]:
            roles = " / ".join(ENGLISH[r] if q.en else Role(r).label for r in check["roles"])
            summary.append(joined(t("需交给以下岗位登记", "Recording requires one of"), roles))
        j.notes.append(
            t(
                "各环节列出首项限制，提交时按实际业务日期重新核对。",
                "Each area shows its first blocker. Submission repeats checks for the chosen date.",
            )
        )
    j.notes.append(t("本次仅核对，没有更新单票。", "Read only. No shipment was changed."))
    options = [
        t("运输进度", "Shipment status"),
        t("有哪些异常和待办？", "Which exceptions and tasks?"),
    ]
    if check["state"] in ("active", "closeout"):
        options.insert(0, t("重新核对下一节点", "Recheck next milestone"))
    if q.req.commercial:
        options.append(t("查看本票收付", "Show all payments"))
    if ref:
        options.append(t("同号其他单票", "Other matches"))
    return q.result(
        "\n".join(summary),
        t("下一节点核对", "Milestone check"),
        scope=scope,
        to=j.path + ("?checks=1" if check["state"] == "active" else ""),
        notes=j.notes,
        rows=j.rows,
        options=options,
        shipment=job.pk,
        changed=changed,
    )
