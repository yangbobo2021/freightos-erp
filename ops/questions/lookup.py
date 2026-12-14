# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve "this job" explicitly, including a controlled choice from a shared reference."""

import re

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from ..access import COMMERCIAL, positive_id, require
from ..assistant import LABELS
from ..boards.base import INTERNAL
from ..models import Shipment, Stage
from . import accounts, checkpoints, closing, fees, outcomes
from .references import Reference, connected

SIZE = 8
PICK = re.compile(r"(?:第\s*(\d+)\s*票|(?:choose|select|shipment|job)\s*#?(\d+))[\s.。?？]*", re.I)
MORE = re.compile(r"下一页|再看一页|next page|more matches", re.I)
BACK = re.compile(r"上一页|previous page", re.I)
OTHERS = re.compile(r"同号其他单票|同一编号|全部匹配|other matches|all matches", re.I)
STATUS = re.compile(
    r"查货|查件|短少|少到|未补回|实收|核准件数|交付件数|运输进度|货物进度|物流进度|运输状态|单票进度|海关|放货|换单|清关|关务|可提|报关|拿货|哪天到|进港|货在哪|核对交期|到哪|在哪里|航班|船期|航段|改期|放行|交接|提货|到货|签收|起飞|卸船|开船|提离|交期|到港|什么时候到|到了吗|在途|查进度"
    r"|\b(?:track(?:ing)?|where|shipment status|transit status|transport status|handover|clearance|collection|delivery|pod|shortfalls?|shortages?|signed quantity|received pieces|flights?|voyage|customs|release[d]?|pick.?up|delivered|arriv\w+|depart\w+|eta|etd)\b",
    re.I,
)
AGAIN = re.compile(
    r"进度|到达|预计|估计|还要多久|几天|多久|截至|时刻|风险|谁负责|跟进|发生什么|异常|延误|待办|接下来|下一步|重查|刷新|凭据|证据|催|问题|收货|交货|分批|情况|动态|更新"
    r"|\b(?:updates?|progress|status|next|exceptions?|tasks?|risks?|actions?|problems?|attention|delays?|delayed|when|how long|check again|refresh|handover|evidence|batches)\b",
    re.I,
)
WRITE = re.compile(
    r"代我|替我|直接|请发|帮我(?:发|确认|完成|提交|改|办|登记)|立即(?:提|确|发)|"
    r"^(?:please\s+)?(?:release|post|send|confirm|submit|cancel|change|record|pay)\b",
    re.I,
)


def stage(job, q, code=None):
    code = code or job.stage
    if job.direction == "import" and code == Stage.DRAFT:
        return q.t("待预报", "Awaiting pre-alert")
    if code == Stage.LOADED and job.mode not in ("ocean", "river"):
        return q.t("已装载", "Loaded")
    if code == Stage.CLEARED:
        return (
            q.t("进口放行已记录", "Import clearance recorded")
            if job.direction == "import"
            else q.t("起运地放行已记录", "Origin clearance recorded")
        )
    return q.t(*LABELS[code])


def choices(q, ref, page, query, *, check=False, result=""):
    t = q.t
    count = query.count()
    if not count:
        return q.result(
            t(
                "本机构未查到关联单票。请检查完整编号、资料是否仍有效及所属机构。",
                "No linked shipment in this office. Check the full reference, current assignment and office.",
            ),
            ref.label(q),
            notes=[
                t(
                    "按完整编号查询，含空格的编号请用引号括起。",
                    "Use a complete reference in quotes if it contains spaces.",
                )
            ],
        )
    start = page * SIZE
    if start >= count or page < 0:
        raise ValidationError(
            t(
                "匹配范围已变化，请重新输入编号。",
                "The matches have changed. Enter the reference again.",
            )
        )
    jobs = list(query[start : start + SIZE])
    actions = []
    if start > 0:
        actions.append(t("上一页", "Previous page"))
    if start + len(jobs) < count:
        actions.append(t("下一页", "Next page"))
    return q.result(
        t(
            f"关联 {count} 票。请按客户、分单或路线选择一票核对。",
            f"{count} linked shipments. Select one by customer, house or lane.",
        ),
        ref.label(q),
        scope={
            "matches": dict(
                ref=ref.public(), page=page, ids=[j.pk for j in jobs], check=check, result=result
            )
        },
        rows=[
            dict(
                label=f"{j.number} · {stage(j, q)}",
                value=j.customer_name,
                note=" · ".join(
                    filter(
                        None,
                        [
                            j.hbl or (j.consol.mbl if j.direct and j.consol else ""),
                            j.origin + " → " + j.destination,
                            j.reference,
                        ],
                    )
                ),
                to=f"/shipments/{j.pk}",
                ask=t(f"第 {start + i} 票", f"Choose {start + i}"),
            )
            for i, j in enumerate(jobs, 1)
        ],
        notes=[
            t(
                f"显示第 {start + 1} 至 {start + len(jobs)} 票，未合并数量。",
                f"Showing {start + 1}–{start + len(jobs)}. Quantities are per shipment.",
            )
        ],
        options=actions,
    )


def scoped(q, ref, key):
    checked = connected(q.ws, ref).filter(pk=key).first()
    if not checked:
        raise ValidationError(
            q.t(
                "原编号与所选单票的关联已变化，请重新查询。",
                "The selected shipment is no longer linked. Look it up again.",
            )
        )
    return checked


def lookup(q, codes, ref, *, notice=False):
    req = q.req
    text = q.text.strip()
    match = q.prior.get("matches")
    current = q.prior.get("transport")
    key = req.data.get("shipment")
    check = bool(not notice and checkpoints.INTENT.search(text))
    result = (
        ("feecheck" if fees.INTENT.search(text) else outcomes.wanted(text)) if not notice else ""
    )
    if ref and codes:
        raise ValidationError(
            q.t("请先指定一个单票或运输编号。", "Specify one shipment or freight reference.")
        )
    if ref:
        require(req, INTERNAL)
        linked = connected(q.ws, ref)
        two = list(linked[:2])
        if len(two) != 1:
            return choices(q, ref, 0, linked, check=check, result=result)
        job = two[0]
    elif match and not codes:
        require(req, INTERNAL)
        ref = Reference(**match["ref"])
        page = match["page"]
        check = check or match.get("check", False)
        result = result or match.get("result", "")
        if BACK.fullmatch(text) or MORE.fullmatch(text):
            return choices(
                q,
                ref,
                page + (1 if MORE.fullmatch(text) else -1),
                connected(q.ws, ref),
                check=check,
                result=result,
            )
        if pick := PICK.fullmatch(text):
            index = int(pick[1] or pick[2]) - page * SIZE - 1
            if not 0 <= index < len(match["ids"]):
                raise ValidationError(
                    q.t("请选择本页列出的单票。", "Select a shipment shown on this page.")
                )
            job = scoped(q, ref, match["ids"][index])
        else:
            return choices(q, ref, page, connected(q.ws, ref), check=check, result=result)
    elif current and not codes and (not key or positive_id(key) == q.prior["job"]):
        if not (
            STATUS.search(text)
            or AGAIN.search(text)
            or check
            or result
            or notice
            or accounts.wants(text)
            or closing.INTENT.search(text)
            or OTHERS.fullmatch(text)
        ):
            raise ValidationError(
                q.t(
                    "请指定运输进度、交接、待办或结算。询问其他主题前请清除查件范围。",
                    "Ask about progress, handover, tasks or billing. Clear tracking before changing topics.",
                )
            )
        require(req, INTERNAL)
        if current.get("ref"):
            ref = Reference(**current["ref"])
            if OTHERS.fullmatch(text):
                return choices(q, ref, 0, connected(q.ws, ref))
            job = scoped(q, ref, q.prior["job"])
        else:
            job = get_object_or_404(Shipment, workspace=q.ws, pk=q.prior["job"])
    elif (
        not notice
        and (
            result
            or check
            or STATUS.search(text)
            or codes
            and (text.upper() in codes or AGAIN.search(text))
        )
        and (codes or key or q.prior.get("job"))
    ):
        require(req, INTERNAL)
        where = (
            dict(number=next(iter(codes))) if codes else dict(pk=positive_id(key or q.prior["job"]))
        )
        job = get_object_or_404(Shipment, workspace=q.ws, **where)
    else:
        return

    if closing.INTENT.search(text) and not notice:
        return closing.answer(q, {job.number})
    if result == "feecheck" and not notice:
        return fees.answer(q, job)
    if result and not notice:
        return outcomes.answer(q, job, ref, result)
    question = re.sub(r"\bbill of lading\b", "", text, flags=re.I)
    if accounts.wants(question) and not notice:
        require(req, COMMERCIAL)
        return accounts.job_account(q, job, accounts.side(question))
    from .transit import progress

    answer = progress(q, job, ref, notice=notice, check=check)
    if WRITE.search(text) and not notice and not accounts.MUTATION.search(text):
        answer["answer"] = (
            q.t("仅查询，未办理业务。\n", "Read only. No action was taken.\n") + answer["answer"]
        )
    return answer
