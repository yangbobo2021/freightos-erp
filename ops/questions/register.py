# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read-only period checks stay local and use the same register as the finance desk."""

import re
from datetime import date, timedelta

from rest_framework.exceptions import ValidationError

from ..access import FINANCE, require
from ..billing import lock, period_close
from ..models import Role
from .periods import parse

INTENT = re.compile(
    r"锁账|关账|封账|业务账|账期.{0,12}(?:核对|关闭|重开|截止|结转)|重开账期"
    r"|\b(?:freight register|period (?:close|closing|lock|reopening)|month[- ]end close|(?:reopen|close|lock)(?: the| this| last| our)? (?:billing |posting |accounting |freight )?(?:period|books|month))\b",
    re.I,
)
FOLLOW = re.compile(
    r"(?:哪些日期是推定的|查看推定日|再查一次|刷新依据|还有哪些单据|which dates are inferred|show inferred dates|refresh evidence|check again)[?？。.]?",
    re.I,
)


def wants(q):
    return INTENT.search(q.text) or (q.prior.get("register") and FOLLOW.fullmatch(q.text.strip()))


def answer(q):
    require(q.req, (*FINANCE, Role.AUDITOR))
    workspace = q.ws
    t = q.t
    previous = q.prior.get("register", {})
    if re.search(r"明天|后天|下个?月|明年|明日|\btomorrow\b", q.text, re.I):
        raise ValidationError(
            t("请选择今天或更早的截止日。", "Choose a cutoff no later than today.")
        )
    period = parse(q, re.sub(r"^may (?:we|i) ", "", q.text, flags=re.I))
    cutoff = date.fromisoformat(period.get("through") or previous.get("through") or str(q.day))
    if cutoff > q.day or cutoff.year < 1900:
        raise ValidationError(
            t("请选择今天或更早的截止日。", "Choose a cutoff no later than today.")
        )
    active = lock.active(workspace).first()
    pending = period_close.pending(workspace)
    notes = [
        t(
            "只读核对，按本机构全部原币计算，未提交申请或改变锁定范围。",
            "Read only, across all currencies in this office. No request or cutoff change was made.",
        )
    ]
    if period and (not active or cutoff > active.through):
        notes.append(
            t(
                f"按 {cutoff} 作为截止日，从上次锁定后连续核对。",
                f"Checking through {cutoff}, starting immediately after the previous close.",
            )
        )
    rows = []

    def scope(digest, blocked=0):
        now = dict(
            through=str(cutoff),
            digest=digest,
            pending=pending.pk if pending else None,
            active=active.pk if active else None,
            blocked=blocked,
        )
        if previous.get("through") == now["through"] and previous != now:
            notes.append(
                t(
                    "与上次核对相比，业务账或待审状态已变化，已按最新记录重新核对。",
                    "The register or review status changed since the previous check. The answer uses the latest records.",
                )
            )
        return {"register": now}

    if active:
        rows.append(
            dict(
                label=t("当前锁定至", "Locked through"),
                value=str(active.through),
                note=active.number,
                to=f"/periods/{active.pk}",
            )
        )
    if pending:
        rows.append(
            dict(
                label=t("锁账待复核", "Pending close")
                if pending.operation == "close"
                else t("重开待复核", "Reopening pending"),
                value=pending.number,
                note=str(pending.through),
                to=f"/periods/{pending.pk}",
            )
        )
    if active and cutoff <= active.through:
        covered = lock.active(workspace).filter(through__gte=cutoff).order_by("through").first()
        if covered.pk != active.pk:
            rows.append(
                dict(
                    label=t("覆盖所查日期", "Period covering date"),
                    value=covered.number,
                    note=str(covered.through),
                    to=f"/periods/{covered.pk}",
                )
            )
        title = t(
            f"{cutoff} 已在锁定期间内。需从最近一期依次申请重开。",
            f"{cutoff} is locked. Reopen periods in reverse order if needed.",
        )
        return q.result(
            title,
            t("已锁期间", "Locked period"),
            to=f"/periods/{covered.pk}",
            rows=rows,
            notes=notes,
            scope=scope(covered.digest),
            options=[t("再查一次", "Check again")],
        )

    inferred = []

    def collect(v):
        if v["inferred"] and len(inferred) < 5:
            inferred.append(
                dict(
                    label=v["number"],
                    value=v["day"],
                    note=v["reference"],
                    to=f"/charges/{v['charge']}",
                )
            )

    summary = period_close.report(workspace, active, cutoff, accept=collect)
    remaining = period_close.blockers(workspace, cutoff)
    digest = summary["digest"]
    start = str(active.through + timedelta(days=1)) if active else t("最早记录", "First entry")
    to = f"/periods?through={cutoff}"
    review = remaining["count"]
    if review:
        title = t(
            f"暂不能锁账。还有 {review} 份账单、期初往来或更正待复核。",
            f"Cannot close yet. {review} bills, opening balances or adjustments await review.",
        )
    elif pending:
        if pending.operation == "close" and pending.through == cutoff and pending.digest != digest:
            title = t(
                "待审版本和当前凭证已不一致，请退回或撤回后重新核对。",
                "Pending vouchers changed. Reject or withdraw the request before checking again.",
            )
        else:
            title = t(
                "已有申请待复核，请先核实该申请。",
                "A request is pending. Review it before submitting another one.",
            )
    elif summary["inferred"]:
        title = t(
            "请先核实推定日期，确认后由有权人员申请锁账。",
            "Verify inferred dates before requesting a close.",
        )
    else:
        title = t(
            "未发现阻止提交的记录。请核实漏记事项，再由有权人员申请锁账。",
            "No submission blockers found. Check for omissions before an authorized user requests a close.",
        )
    if remaining["items"]:
        notes.append(
            t(
                "每类待审记录各列最早五份。",
                "Up to five earliest pending records of each kind are shown.",
            )
        )
        rows.extend(
            dict(
                label=x["number"],
                value=str(x["day"]),
                note=x["party"],
                to=f"/opening-balances/{x['opening']}" if "opening" in x else f"/bills/{x['bill']}",
            )
            for x in remaining["items"]
        )
    if inferred:
        rows.append(
            dict(
                label=t("推定日期", "Inferred dates"),
                value=str(summary["inferred"]),
                note=t("列出前五张，打开查看全部。", "First five shown. Open for all."),
                to=to + "&inferred=1",
            )
        )
        rows.extend(inferred)
    for b in summary["books"][:8]:
        rows.append(
            dict(
                label=b["currency"],
                value=b["debit"],
                note=t(
                    f"本期借贷各为此金额，共 {b['count']} 张凭证。",
                    f"Debits and credits each total this amount across {b['count']} vouchers.",
                ),
                to=to + "&currency=" + b["currency"],
            )
        )
    if len(summary["books"]) > 8:
        notes.append(
            t(
                "仅列前八种原币，完整结果见业务账。",
                "First eight currencies shown. Open the register for all.",
            )
        )
    result = (
        f"{start} → {cutoff} · "
        + t(f"{summary['count']} 张凭证。", f"{summary['count']} vouchers. ")
        + title
    )
    return q.result(
        result,
        t("锁账前核对", "Period close check"),
        scope=scope(digest, review),
        to=to,
        notes=notes,
        rows=rows,
        options=[t("再查一次", "Check again")],
    )
