# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Ground replies in the same live rows as the desk. No workflow writes on a read."""

import re
from datetime import date
from urllib.parse import urlencode

from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ...access import SALES, Conflict, require
from ...application.clarify import ASK
from ...foundation.fingerprints import digest
from ...report_read import consistent_read
from ...rfq.analytics import REASONS
from ...rfq.detail import details
from ...rfq.guidance import intake
from ...rfq.progress import records
from ...rfq.purchase import tradeoffs
from ...rfq.query import browse
from ...semantics.rfq import STAGES, STEPS
from . import calendar, knowledge
from . import rfq_terms as terms

LIMIT = 10

SCOPES = {
    "all": "全部|All",
    "open": "在办|Open",
    "mine": "我的在办|My open enquiries",
    "unowned": "待接手|Awaiting a handler",
    "late": "已超时|Overdue",
    "soon": "即将超时|Due soon",
    "closed": "已结案|Closed",
    "no_reply": "未首响|No first response",
    "today": "今天收到|Received today",
    "no_quote": "未首次报价|Not quoted",
    "issued": "已出具|Issued",
    "due": "今天或之前到期|Due through today",
    "reply_late": "首响超时|First response late",
    "quote_late": "报价超时|Quotation late",
}
BLOCKS = {
    "late": "达不到要求日期|Arrival too late",
    "expired": "回价已失效|Expired",
    "closed": "询价已结束|Closed",
    "pending": "待回价|Awaiting price",
    "declined": "供应商拒绝|Declined",
    "inactive": "客户已停用|Inactive customer",
    "withdrawn": "已撤回|Withdrawn",
    "superseded": "需求已变更|Requirements changed",
    "unavailable": "到达日期无法核实|Arrival unknown",
}


def path(f):
    return "/rfqs" + ("?" + urlencode(f) if f else "")


def clock(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M") if dt else ""


def current_holder(row, q):
    from .responsibility import holder

    if info := row.get("responsibility"):
        return holder(q, info)
    return row["owner_name"] or q.t("已结束，无在办责任", "Closed. No active obligation")


def sample(row, q):
    return dict(
        label=row["number"] + " · " + (row["customer_name"] or row["subject"]),
        value=STAGES[row["stage"]].split("|")[q.en],
        note=" · ".join(
            v
            for v in (
                current_holder(row, q),
                clock(row["due"]),
                row["next_step"][q.en],
            )
            if v
        ),
        to=f"/rfqs/{row['id']}",
    )


def freeze(ctx, read):
    def snapshot(now):
        result = read(now)
        result.pop("as_of", None)
        return result

    value = snapshot(ctx.now)
    stamp = digest(value)

    def check(now):
        try:
            fresh = snapshot(now)
        except (calendar.Unclear, Http404, NotFound, PermissionDenied, ValidationError) as exc:
            # A previously verified view no longer resolves under the lock.
            raise Conflict() from exc
        if digest(fresh) != stamp:
            raise Conflict()

    ctx.checks.append(check)
    return value


def delivery_category(item):
    """Report the delivery verdict, never the due date, carrier or a bid identifier."""
    if not item["fields"].get("deliver_by"):
        return "deadline_not_specified"
    if not item["bids"] or any(b["block"] not in (None, "", "late") for b in item["bids"]):
        return "some_arrivals_not_verifiable"
    if all(b["block"] == "late" for b in item["bids"]):
        return "none_projected_on_time"
    if any(b["block"] == "late" for b in item["bids"]):
        return "some_projected_late"
    return "all_projected_on_time"


def comparison_category(item):
    """Project only a finite conclusion; suppliers and quantities always stay local."""
    bids = item["bids"]
    groups = list(tradeoffs(bids))
    if not groups:
        return (
            "different_services_or_currencies"
            if sum(not b["block"] for b in bids) > 1
            else "insufficient_eligible_bids"
        )
    if len(groups) > 1:
        return "separate_comparison_groups"
    ties = groups[0]["ties"]
    if ties:
        return "tied_on_both" if ties > 1 else "same_bid_cheapest_and_fastest"
    return "cost_speed_tradeoff"


def comparisons(item, q, values):
    bids = item["bids"]
    groups = list(tradeoffs(bids))
    if not groups and sum(not b["block"] for b in bids) > 1:
        values.append(
            q.t(
                "没有同服务、同币种的可比回价。",
                "No two eligible bids share a service and currency.",
            )
        )
    leaders = {}
    for group in groups[:3]:
        low, fast = group["low"], group["fast"]
        for option in (low, fast):
            leaders[option["id"]] = option
        name = low["supplier"]
        service = group["service"] + " · " + low["terms"]["currency"]
        days, amount, ties = group["days"], group["premium"], group["ties"]
        if ties > 1:
            sentence = q.t(
                f"{service}，{ties} 份回价并列最低成本和最早预计到达。",
                f"{service} has {ties} bids tied for lowest cost and earliest arrival.",
            )
        elif ties:
            sentence = q.t(
                f"{service}，{name} 成本最低且预计最早到达。",
                f"For {service}, {name} offers both the lowest cost and earliest arrival.",
            )
        else:
            other = fast["supplier"]
            sentence = q.t(
                f"{service}，{name} 成本最低。相比之下，{other} 预计早 {days} 天到达，多 {amount}。",
                f"For {service}, {name} has the lowest cost. {other} is expected to arrive "
                f"{days} {'day' if days == 1 else 'days'} earlier for {amount} more.",
            )
        values.append(sentence)
    if len(groups) > 3:
        values.append(
            q.t(
                f"共 {len(groups)} 个可比组，以上说明其中 3 组。",
                f"Showing three of {len(groups)} comparable groups.",
            )
        )
    if len(bids) > LIMIT:
        values.append(
            q.t(
                f"已核对全部 {len(bids)} 份，列出 {LIMIT} 份，可打开询价查看全部依据。",
                f"Checked all {len(bids)}. Showing {LIMIT}. Open the enquiry for all sources.",
            )
        )
    for bid in bids:
        if len(leaders) >= LIMIT:
            break
        leaders.setdefault(bid["id"], bid)
    return list(leaders.values())


def estimate_basis(item, q):
    # window() uses the later of today's office date and the reviewed readiness.
    fields = item["fields"]
    ready, due = fields.get("ready_on"), fields.get("deliver_by")
    basis = (
        q.t(f"按备货日 {ready} 与今天中较晚者起算", f"From the later of {ready} and today")
        if ready
        else q.t("未填备货日，暂按今天起算", "No readiness date. Estimated from today")
    )
    deadline = (
        q.t(f"要求交付日 {due}", f"Deliver by {due}")
        if due
        else q.t(
            "未填交付期限，无法判断能否按期交付", "No deadline. Cannot assess on-time delivery"
        )
    )
    return q.t(
        f"{basis}，{deadline}。采购总成本包含已登记的采购附加费。",
        f"{basis}. {deadline}. Total costs include recorded purchase surcharges.",
    )


def bid_rows(item, q, bids):
    rows = []
    for bid in bids:
        price = bid["terms"]
        value = bid["number"]
        parts = []
        if "cost" in bid["tags"]:
            parts.append(q.t("同组最低", "Lowest in group"))
        if "speed" in bid["tags"]:
            parts.append(q.t("同组最快", "Fastest in group"))
        if not parts:
            parts.append(BLOCKS.get(bid["block"], "可用|Available").split("|")[q.en])
        if price:
            value = price["currency"] + " " + price["total"]
            parts.append(price["carrier"])
            if bid["arrival"]:
                parts.append(q.t("预计到达 ", "ETA ") + str(bid["arrival"]))
                if not bid["block"] and item["fields"].get("deliver_by"):
                    parts.append(q.t("预计满足交期", "Projected on time"))
        rows.append(
            dict(
                label=bid["supplier"] + " · " + bid["service"],
                value=value,
                note=" · ".join(parts),
                to=f"/rfqs/{item['id']}#bid-{bid['id']}",
            )
        )
    return rows


def occupied(ctx):
    return ctx.thread and (ctx.thread.proposal or ctx.thread.draft.get("action"))


def receive(ctx, q, message):
    title = q.t("询价登记草稿", "Enquiry intake draft")
    if occupied(ctx):
        return q.result(
            q.t(
                "请先处理已有草稿或预览。未替换内容，未登记新询价。",
                "Review the existing draft or preview first. Nothing was replaced or registered.",
            ),
            title,
        )
    source = message["source"].strip()
    if not source:
        return q.result(
            q.t(
                "请在冒号后粘贴客户询价原话。原始邮件或附件可以从工作台导入。",
                "Paste the request after the colon. Use the desk to import a message file or attachments.",
            ),
            title,
            to="/rfqs",
        )
    values, hints = intake(source, q.en)
    ctx.draft = dict(
        op="fill",
        action="inbox.create",
        arguments=values,
        purpose=q.t("根据客户原话准备新询价", "Prepare a new enquiry from the customer message"),
    )
    return q.result(
        q.t(
            "已在本地整理询价草稿。请核对原话、主题和发件人。确认登记后才会开始分派并计时。",
            "Draft prepared locally. Check the message, subject and sender. Routing and timing start only on confirmation.",
        ),
        title,
        notes=[
            *hints,
            q.t(
                "未联系外部人员，尚未生成报价或单票。",
                "No external message, quote or shipment has been created.",
            ),
        ],
        to="/rfqs",
    )


def claim(ctx, q, row):
    require(q.req, SALES)
    if not row["active"] or row["owner"]:
        return q.t(
            "已有有效负责人或询价已结案，未准备认领。",
            "Already assigned or closed. No draft prepared.",
        )
    if occupied(ctx):
        return q.t(
            "请先处理对话中的已有草稿或预览。", "Review your existing draft or preview first."
        )
    number = row["number"]
    ctx.draft = dict(
        op="fill",
        action="rfqs.assign",
        target=row["id"],
        version=row["version"],
        arguments=dict(
            owner=q.req.member.pk,
            basis=row["basis"],
            evidence=q.t(f"本人申请接手询价 {number}", f"I request ownership of {number}"),
        ),
        purpose=q.t(f"认领询价 {number}", f"Claim enquiry {number}"),
    )
    return q.t(
        "已准备认领草稿。请核对并预览，确认后才会分派。",
        "Review and preview the claim draft. Assignment requires confirmation.",
    )


def reason_for(row, text, q):
    state = row["stage"]
    asked = knowledge.rfq_stages(knowledge.matches(text))
    lines = []
    if asked and state not in asked:
        old = " / ".join(STAGES[s].split("|")[q.en] for s in asked)
        current = STAGES[state].split("|")[q.en]
        lines.append(
            q.t(
                f"你问的是“{old}”。重新核对后，这份询价当前显示为“{current}”。",
                f"You asked about {old}. This enquiry now shows {current}.",
            )
        )
    if state == "review":
        if not row["reviewed"]:
            lines.append(
                q.t("当前版本尚未完成人工核对。", "The current version has not been reviewed.")
            )
        if not row["customer"]:
            lines.append(q.t("尚未关联客户。", "No customer has been linked."))
        if row["conflicts"]:
            lines.append(q.t("原件之间有冲突，请逐项核对。", "Check conflicting original sources."))
        missing = [ASK[key][q.en] for key in row["missing"] if key in ASK]
        if missing:
            lines.append(
                q.t("建议一并核实", "Also check ") + q.t("、", ", ").join(missing) + q.t("。", ".")
            )
    else:
        lines.append(row["stage_meaning"][q.en])
    if step := STEPS.get(state):
        if row["next_step"][q.en] != step.split("|")[q.en]:
            lines.append(step.split("|")[q.en])
    return lines


def single(ctx, q, text, lookup, *, focus=""):
    def load(now):
        source = records(q.ws, details=True).filter(**lookup).first()
        return details(q.req, source, now=now) if source else {}

    row = freeze(ctx, load)
    if not row:
        raise calendar.Unclear()
    title = row["number"] + " · " + STAGES[row["stage"]].split("|")[q.en]
    values = [title]
    notes = []
    proof = dict(
        id=row["id"], stage=row["stage"], missing=row["missing"], conflicts=row["conflicts"]
    )
    link = [{"file": row["file"]}] if row.get("file") else []
    rows = []
    explain_state = bool(
        knowledge.WHY.search(text) or knowledge.rfq_stages(knowledge.matches(text))
    )
    if focus:
        explain_state = focus == "status"
    if explain_state:
        values.extend(reason_for(row, text, q))
    if not focus and terms.CLAIM.search(text):
        values.append(claim(ctx, q, row))
    elif focus == "bids" or not focus and not explain_state and terms.BIDS.search(text):
        require(q.req, SALES)
        count = len(row["bids"])
        n = sum(not b["block"] for b in row["bids"])
        values.append(
            q.t(
                f"{count} 份供应商询价，目前可用 {n} 份。同服务、同币种内按当前货量比较总成本和预计到达日期。",
                f"{n} of {count} supplier requests are usable. Costs and arrival estimates are compared only within the same service and currency.",
            )
        )
        shown = comparisons(row, q, values)
        if focus:
            proof["comparison"] = comparison_category(row)
            proof["delivery"] = delivery_category(row)
            if count:
                values.append(estimate_basis(row, q))
            notes.append(
                q.t(
                    "到达时间按运输时效估算，需另向供应商确认。",
                    "Arrival is estimated using transit time. Confirm with the supplier.",
                )
            )
        rows = bid_rows(row, q, shown)
        link.extend(dict(bid=b["id"]) for b in shown)
        if not focus and (not count or "草稿" in text or "draft" in text):
            draft = row["supplier_draft"].get(q.t("zh", "en"))
            if draft:
                values.append(draft)
                notes.append(
                    q.t(
                        "请核对品名、敏感资料和收件人后自行发送。",
                        "Check cargo, sensitive fields and addressee before sending.",
                    )
                )
    elif focus == "clarify" or not focus and not explain_state and terms.CLARIFY.search(text):
        draft = row["draft"].get(q.t("zh", "en"))
        if row["conflicts"]:
            notes.append(
                q.t("原件之间有冲突，请先核对凭据。", "Sources conflict. Check the originals.")
            )
        if draft:
            values.append(draft)
            notes.append(
                q.t(
                    "仅为追问草稿，尚未联系客户。",
                    "Clarification draft only. The customer has not been contacted.",
                )
            )
        else:
            values.append(
                q.t(
                    "没有待起草的补充问题，请复核原件、特殊要求和商业条件。",
                    "No clarification draft. Review the originals, special handling and commercial terms.",
                )
            )
    else:
        if ctx.business.planning:
            notes.insert(
                0,
                q.t(
                    "建议先核实以下步骤。未替你认领、分派、发信或出具报价。",
                    "Check the suggested steps. No claim, reassignment, message or quote was issued.",
                ),
            )
        values.append(current_holder(row, q))
        if row["due"]:
            values.append(q.t("最近时限 ", "Next deadline ") + clock(row["due"]))
        if row["active"]:
            values.append(row["next_step"][q.en])
            if row["missing"]:
                notes.append(
                    q.t(
                        "可先核对缺项并起草追问。",
                        "Review missing details and draft a clarification.",
                    )
                )
        if job := row["shipment"]:
            rows.append(
                dict(
                    label=job["number"],
                    value=q.t("成交单票", "Converted shipment"),
                    note="",
                    to=f"/shipments/{job['id']}",
                )
            )
        if row.get("loss"):
            values.append(REASONS[row["loss"]].split("|")[q.en])
    return q.result(
        "\n".join(values),
        title,
        to=f"/rfqs/{row['id']}",
        scope={"rfq": {"id": row["id"]}},
        rfq=proof,
        rfq_records=link,
        notes=notes,
        rows=rows,
        options=[q.t("这份询价还缺什么？", "What is missing from this enquiry?")]
        if row["active"] and row["missing"] and not terms.CLARIFY.search(text)
        else [],
    )


def percent(number, q):
    return q.t("样本不足", "No denominator") if number is None else f"{number:g}%"


def period(f, q):
    values = []
    if f.get("from_on") or f.get("through"):
        values.append(
            q.t("收件 ", "Received ")
            + (f.get("from_on") or "…")
            + " – "
            + (f.get("through") or "…")
        )
    if f.get("due_from") or f.get("due_through"):
        values.append(
            q.t("到期 ", "Due ")
            + (f.get("due_from") or "…")
            + " – "
            + (f.get("due_through") or "…")
        )
    for k in ("mode", "direction", "origin", "destination", "destination_region", "channel", "q"):
        if f.get(k):
            values.append(str(f[k]))
    if f.get("stage"):
        values.append(STAGES[f["stage"]].split("|")[q.en])
    if f.get("owner"):
        values.append(
            q.t("本人", "Mine")
            if str(f["owner"]) == str(q.req.member.pk)
            else q.t("指定负责人", "Filtered owner")
        )
    if f.get("customer"):
        values.append(q.t("指定客户", "Filtered customer"))
    if f.get("loss"):
        values.append(REASONS[f["loss"]].split("|")[q.en])
    for k in [f.get("scope", "all"), *f.get("also", "").split(",")]:
        if k and k != "all":
            values.append(SCOPES[k].split("|")[q.en])
    return " · ".join(values) or q.t("机构全部询价", "All office enquiries")


def loss_words(data, q):
    return " · ".join(
        REASONS[key].split("|")[q.en] + " " + str(n)
        for key, n in sorted(data["losses"].items(), key=lambda a: -a[1])
    )


def review(ctx, q, text, f, d, rows, notes):
    report = d["review"]
    x = report["totals"]
    n = x["total"]
    won, lost = x["won"], x["lost"]
    ratio = percent(x["win_rate"], q)
    phrasing = [
        q.t(
            f"{n} 份询价，已转单 {won}，流失 {lost}，在办 {x['open']}。成交率 {ratio}。",
            f"{n} enquiries, {won} converted, {lost} lost and {x['open']} open. Win rate {ratio}.",
        )
    ]
    notes.append(
        q.t(
            "按询价去重。成交率为转单数除以转单与流失之和。单独签约、接受待转单以及归档均不计入。",
            "Win rate uses distinct converted enquiries divided by converted plus lost. Contracts, acceptance without conversion and archives are excluded.",
        )
    )
    for k, zh, en in (("reply", "首响", "First response"), ("quote", "首次报价", "First quote")):
        m = x[k]
        notes.append(
            q.t(
                f"{zh}按时 {m['met']}/{m['eligible']}，已超时未完成 {m['missed']}，时限未知 {m['unknown']}。",
                f"{en} on time {m['met']}/{m['eligible']}, overdue and outstanding {m['missed']}, unknown target {m['unknown']}.",
            )
        )
    if x["avg_minutes"] is not None:
        notes.append(
            q.t(
                f"有记录的首响平均用时 {x['avg_minutes']} 分钟。",
                f"Recorded responses averaged {x['avg_minutes']} minutes.",
            )
        )
    if x["losses"]:
        phrasing.append(q.t("已登记原因为 ", "Recorded reasons were ") + loss_words(x, q))
    if f.get("loss") == "response":
        amount = " · ".join(k + " " + v for k, v in sorted(x["quoted"].items())) or "—"
        unknown = lost - x["lost_with_quote"]
        phrasing = [
            q.t(
                f"明确因回复过慢流失 {lost} 份。每份最后一次出具的报价合计 {amount}。其中 {unknown} 份没有可核实报价。",
                f"{lost} losses attributed to slow response. Last issued quotes total {amount}. {unknown} have no verified amount.",
            )
        ]
        notes.insert(
            0,
            q.t(
                "仅用已登记的流失原因。各币种独立合计，报价金额不能当作已发生的收入或利润损失。",
                "Only recorded loss reasons count. Quoted amounts by currency do not establish lost revenue or profit.",
            ),
        )
    if f.get("pattern") == "repeat":
        phrasing = [
            q.t(
                f"在 {n} 份询价中，{report['group_count']} 家客户符合高频询价、低成交的筛查条件。",
                f"{report['group_count']} customers met the frequent enquiry, low conversion test across {n} enquiries.",
            )
        ]
        notes.insert(
            0,
            q.t(
                "筛查条件为至少 3 份询价、至少 2 份有结论且成交率低于三分之一。排除未识别客户。",
                "At least three enquiries, at least two outcomes and a win rate below one third. Unidentified customers excluded.",
            ),
        )
        rows.clear()
        for g in report["groups"]:
            drill = {**f, "segment": g["key"]}
            drill.pop("pattern")
            rows.append(
                dict(
                    label=g["title"],
                    value=percent(g["win_rate"], q),
                    note=q.t(
                        f"{g['total']} 份 · 转单 {g['won']} · 流失 {g['lost']}",
                        f"{g['total']} enquiries · {g['won']} converted · {g['lost']} lost",
                    ),
                    to=path(drill),
                )
            )
    elif terms.COMPARE.search(text) and not f.get("loss"):
        if f.get("from_on") and f.get("through"):
            start, end = date.fromisoformat(f["from_on"]), date.fromisoformat(f["through"])
            span = (end - start).days + 1
            if not 1 <= span <= 366 or start.year <= 1901:
                raise calendar.Unclear()
            prior = {
                **f,
                "from_on": str(start - span * calendar.DAY),
                "through": str(start - calendar.DAY),
            }
            old = freeze(ctx, lambda now: browse(q.req, prior, now=now, size=0))["review"]["totals"]
            prior_rate = percent(old["win_rate"], q)
            decided = won + lost
            prior_n = old["won"] + old["lost"]
            notes.append(
                q.t(
                    f"前期有结论 {prior_n} 份，本期有结论 {decided} 份。",
                    f"Decided enquiries: {prior_n} in the prior period and {decided} in the current period.",
                )
            )
            rows.insert(
                0,
                dict(
                    label=period(prior, q),
                    value=prior_rate,
                    note=loss_words(old, q) or "—",
                    to=path(prior),
                ),
            )
            if None in (old["win_rate"], x["win_rate"]):
                phrasing.append(
                    q.t(
                        "相邻等长期间缺少有结论样本，无法判断变化方向。",
                        "Insufficient outcomes to compare the preceding equal period.",
                    )
                )
            else:
                diff = x["win_rate"] - old["win_rate"]
                if diff >= 0 and re.search(r"下降|降低|下滑|drop|declin|fall|fell", text):
                    phrasing.append(
                        q.t("比较结果未显示成交率下降。", "The comparison does not show a decline.")
                    )
                phrasing.append(
                    q.t(
                        f"前期成交率 {prior_rate}，本期变化 {diff:+.1f} 个百分点。",
                        f"Prior win rate {prior_rate}. Change {diff:+.1f} percentage points.",
                    )
                )
            notes.append(
                q.t(
                    "按收件日期划分相邻等长期间，使用当前已知结论。未决询价和样本量会影响比较，不能仅凭超时推断流失原因。",
                    "Equal receipt windows use known outcomes to date. Open cases and sample size can affect comparisons. Lateness alone does not prove causation.",
                )
            )
        else:
            notes.append(
                q.t(
                    "请指定收件期间，以便与上一等长期间比较。",
                    "Specify a receipt period for comparison.",
                )
            )
    return "\n".join(phrasing)


REASONS_DUE = {
    "reply": "还没有首响凭据|No first response recorded",
    "price": "对客报价承诺将到期或已过期|Customer quote due or overdue",
    "supplier": "需催收供应商回价|Follow up with the supplier",
    "follow": "约定了下一次跟进|Promised follow-up",
    "sale": "销售机会待跟进|Opportunity follow-up",
    "feedback": "需核实客户反馈|Customer response due",
    "revision": "需评估改报|Revision pending",
    "validity": "报价有效期|Offer validity",
}


def priority_list(ctx, q, params):
    """Intersect the full authorised selection with the desk's mine and due lenses."""
    if params.get("by") or params.get("segment"):
        raise calendar.Unclear()
    qualifiers = [*params.get("also", "").split(","), "mine", "due"]
    also = ",".join(dict.fromkeys(k for k in qualifiers if k and k != params.get("scope")))
    filters = {**params, "order": "due", "also": also}

    def read(now):
        overdue = 0

        def observe(row):
            nonlocal overdue
            overdue += int(row["urgency"] == "late")

        d = browse(q.req, filters, now=now, size=LIMIT, observe=observe)
        d["overdue"] = overdue
        return d

    d = freeze(ctx, read)
    n = d["count"]
    late = d["overdue"]
    shown = d["results"]
    message = q.t(
        f"其中由你负责、截至今天需跟进 {n} 份，已超时 {late} 份，今天尚未超时 {n - late} 份。",
        f"Of these, {n} are yours and due by today. {late} overdue, {n - late} still due today.",
    )
    if shown:
        first = shown[0]
        why = REASONS_DUE.get(first["clock"], STAGES[first["stage"]]).split("|")[q.en]
        message += (
            q.t(
                f"先看 {first['number']}，{why}，时限 {clock(first['due'])}。",
                f" Start with {first['number']}. {why}, due {clock(first['due'])}. ",
            )
            + first["next_step"][q.en]
        )
    return (
        dict(total=n, overdue=late, today=n - late, filters=filters, to=path(filters)),
        message,
        shown,
    )


def priorities_note(q):
    return q.t(
        "按机构当地时间和最近待办时限排序，逾期在前。仅给出建议，没有改派、改期或联系客户。",
        "Ordered by nearest deadline in office time, overdue first. Advice only. No reassignment, rescheduling or outreach.",
    )


def breakdown(ctx, q, text, prior, stages):
    """One consistent full-scope count with a matching desk link per phase."""
    if (customer := terms.MATCH.search(text)) and terms.PHRASES.search(customer[0]):
        raise calendar.Unclear()
    text = knowledge.BY_STAGE.sub(" ", terms.PHRASES.sub(" ", text))
    text = knowledge.EACH.sub(" ", knowledge.SAME.sub(" ", text))
    f = terms.bind(ctx, text, prior.get("filters"))
    if f.get("by") or f.get("segment") or f.get("pattern"):
        raise calendar.Unclear()
    f.pop("stage", None)

    def tally(now):
        counts = browse(q.req, f, now=now, size=0)["stages"]
        return {key: counts.get(key, 0) for key in stages}

    counts = freeze(ctx, tally)
    rows, summary = [], [period(f, q)]
    for key, n in counts.items():
        label = STAGES[key].split("|")[q.en]
        summary.append(q.t(f"{label} {n} 份", f"{label} · {n}"))
        rows.append(dict(label=label, value=str(n), note="", to=path({**f, "stage": key})))
    return q.result(
        "\n".join(summary),
        q.t("各阶段询价数", "Enquiries by stage"),
        scope={"rfq": {"filters": f, "breakdown": list(stages)}},
        rows=rows,
        rfq=dict(filters=f, total=sum(counts.values()), breakdown=counts),
    )


def listing(ctx, q, text, prior):
    reading = ctx.business
    if reading.breakdown:
        return breakdown(ctx, q, text, prior, reading.breakdown)
    if (
        prior.get("breakdown")
        and terms.REFINE.search(text)
        and not terms.stage_words(text)
        and not reading.stage
    ):
        return breakdown(ctx, q, text, prior, prior["breakdown"])
    if reading.stage:
        text = knowledge.SAME.sub(" ", text)
    # A relative period for a trend is always labelled, including the default.
    default_window = bool(
        reading.analysis
        and terms.COMPARE.search(text)
        and re.search(r"最近(?!的?\s*(?:\d|[一二两三四五六七八九十]))|近期|\brecently\b", text)
    )
    if default_window:
        text = re.sub(r"最近|近期|\brecently\b", "近30天", text, count=1)
    text = re.sub(r"帮我安排(?:一下|下)?(?:优先级)?|安排一下(?:优先级)?", " ", text)
    params = terms.bind(ctx, text, prior.get("filters"))
    if reading.stage:
        params["stage"] = reading.stage
    if reading.planning:
        params["order"] = "due"
    d = freeze(ctx, lambda now: browse(q.req, params, now=now, size=LIMIT))
    n = d["count"]
    notes = []
    if default_window:
        notes.append(
            q.t(
                "“最近”暂按含今天的近 30 个自然日，和此前 30 天比较。可指定其他收件期间。",
                "Recently means the last 30 calendar days including today, compared with the preceding 30. You can specify another receipt period.",
            )
        )
    shown = d["results"]
    rfq = dict(filters=params, total=n, review=d["review"])
    if reading.priority:
        focus, message, shown = priority_list(ctx, q, params)
        rfq["priority"] = focus
        notes.append(priorities_note(q))
    rows = [sample(r, q) for r in shown]
    count = rfq.get("priority", rfq)["total"]
    if count > len(rows):
        notes.append(
            q.t(
                f"显示前 {len(rows)} 份，打开工作台可查看全部匹配记录。",
                f"First {len(rows)} shown. Open the desk for all matches.",
            )
        )
    if d["review"]:
        answer = review(ctx, q, text, params, d, rows, notes)
    else:
        answer = q.t(f"共 {n} 份匹配询价。", f"{n} matching enquiries.")
        if reading.priority:
            answer += "\n" + message
        elif n and params.get("order", "due") == "due" and (first := shown[0])["active"]:
            answer += (
                q.t(f"先看 {first['number']}。", f" Start with {first['number']}. ")
                + first["next_step"][q.en]
            )
        if reading.planning and not reading.priority:
            notes.append(priorities_note(q))
    summary = period(params, q)
    return q.result(
        summary + "\n" + answer,
        q.t("客户询价", "Customer enquiries"),
        scope={"rfq": {"filters": params}},
        to=path(params),
        rows=rows,
        notes=notes,
        rfq=rfq,
        rfq_records=[{"file": r["file"]} for r in shown if r.get("file")],
    )


@consistent_read
def read(ctx, q):
    if message := terms.INTAKE.fullmatch(q.text):
        return receive(ctx, q, message)
    text = ctx.business.query
    prior = q.prior.get("rfq", {})
    if ctx.business.unclear:
        return q.result(
            q.t(
                "请指定一个阶段，或明确要分别统计各阶段的数量。没有扩大查询或办理业务。",
                "Choose one stage or request a separate count for each stage. No broader lookup or changes were made.",
            ),
            q.t("确认统计范围", "Check the scope"),
            scope=q.prior or None,
        )
    codes = set(terms.REFERENCE.findall(text))
    selected = ctx.view.get("selected", []) if ctx.carry else []
    try:
        if (
            len(codes) > 1
            or terms.BLOCK.search(text)
            or terms.CLAIM.search(text)
            and ctx.business.topics
            or re.search(
                r"分配给(?!我)|指派给(?!我)|认领所有|批量|全部认领|跟进并|接手所有|(?:claim|assign) all",
                text,
            )
        ):
            raise calendar.Unclear()
        targeted = (
            ctx.business.current
            or terms.SINGLE.search(text)
            or terms.CLAIM.search(text)
            or (
                (terms.CLARIFY.search(text) or terms.BIDS.search(text))
                and not any(re.search(p, text) for p in terms.STEP.values())
            )
        )
        if codes or targeted:
            if codes:
                lookup = {"number__iexact": next(iter(codes))}
            elif len(selected) == 1 and selected[0]["kind"] == "inbox":
                lookup = {"pk": selected[0]["id"]}
            elif not selected and prior.get("id"):
                lookup = {"pk": prior["id"]}
            else:
                return q.result(
                    q.t(
                        "请选中一份询价或给出完整编号，我才能核实当前阶段、原因和下一步。没有办理业务。",
                        "Select one enquiry or give its full reference to verify its stage, reasons and next steps. No changes made.",
                    ),
                    q.t("选择一份询价", "Select an enquiry"),
                    to="/rfqs",
                    scope=q.prior or None,
                )
            return single(ctx, q, text, lookup)
        return listing(ctx, q, text, prior)
    except (calendar.Unclear, ValidationError):
        return q.result(
            q.t(
                "还不能完整核对这组询价条件。请选中一份询价或提供完整编号，也可指定收件期间、运输方式、方向、起讫代码和状态。没有扩大查询或办理业务。",
                "I could not verify the full scope. Select one enquiry or supply its number, receipt dates, mode, direction, route codes and status. No broader search or change was made.",
            ),
            q.t("核对询价范围", "Check enquiry scope"),
            scope=q.prior or None,
            options=[
                q.t("哪些询价还待认领？", "Which enquiries are awaiting a handler?"),
                q.t("今天收到的空运出口询价", "Air export enquiries received today"),
            ],
        )
