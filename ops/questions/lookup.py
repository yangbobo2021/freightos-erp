# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve "this job" explicitly, including a controlled choice from a shared reference."""

import re

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from ..access import COMMERCIAL, positive_id, require
from ..assistant import LABELS
from ..boards.base import INTERNAL
from ..models import Shipment, Stage
from . import accounts, closing
from .references import Reference, connected

SIZE = 8
PICK = re.compile(r"(?:第\s*(\d+)\s*票|(?:choose|select|shipment|job)\s*#?(\d+))[\s.。?？]*", re.I)
MORE = re.compile(r"下一页|再看一页|next page|more matches", re.I)
BACK = re.compile(r"上一页|previous page", re.I)
OTHERS = re.compile(r"同号其他单票|同一编号|全部匹配|other matches|all matches", re.I)
STATUS = re.compile(
    r"查货|查件|运输进度|货物进度|物流进度|运输状态|单票进度|到哪|在哪里|航班|船期|航段|改期|放行|交接|提货|到货|签收|起飞|卸船|开船|提离|交期|到港|什么时候到|到了吗|在途|查进度"
    r"|\b(?:track(?:ing)?|where|shipment status|transit status|transport status|handover|flights?|voyage|customs|release[d]?|pick.?up|delivered|arriv\w+|depart\w+|eta|etd)\b",
    re.I,
)
AGAIN = re.compile(
    r"进度|发生什么|异常|延误|待办|接下来|下一步|重查|刷新|凭据|证据|催|问题|收货|交货|分批|情况|动态|更新"
    r"|\b(?:updates?|progress|status|next|exceptions?|tasks?|delayed?|check again|refresh|handover|evidence|batches)\b",
    re.I,
)
WRITE = re.compile(
    r"代我|替我|直接|请发|帮我(?:发|确认|完成|提交|改|办|登记)|立即(?:提|确|发)|"
    r"^(?:please\s+)?(?:release|post|send|confirm|submit|cancel|change|record|pay)\b",
    re.I,
)


def stage(job, q):
    if job.direction == "import" and job.stage == Stage.DRAFT:
        return q.t("待预报", "Awaiting pre-alert")
    if job.stage == Stage.LOADED and job.mode == "air":
        return q.t("已装载", "Loaded")
    return q.t(*LABELS[job.stage])


def choices(q, ref, page, query):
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
        scope={"matches": dict(ref=ref.public(), page=page, ids=[j.pk for j in jobs])},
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
    if ref and codes:
        raise ValidationError(
            q.t("请先指定一个单票或运输编号。", "Specify one shipment or freight reference.")
        )
    if ref:
        require(req, INTERNAL)
        linked = connected(q.ws, ref)
        two = list(linked[:2])
        if len(two) != 1:
            return choices(q, ref, 0, linked)
        job = two[0]
    elif match and not codes:
        require(req, INTERNAL)
        ref = Reference(**match["ref"])
        page = match["page"]
        if BACK.fullmatch(text) or MORE.fullmatch(text):
            return choices(q, ref, page + (1 if MORE.fullmatch(text) else -1), connected(q.ws, ref))
        if pick := PICK.fullmatch(text):
            index = int(pick[1] or pick[2]) - page * SIZE - 1
            if not 0 <= index < len(match["ids"]):
                raise ValidationError(
                    q.t("请选择本页列出的单票。", "Select a shipment shown on this page.")
                )
            job = scoped(q, ref, match["ids"][index])
        elif STATUS.search(text) or AGAIN.search(text) or accounts.wants(text) or notice:
            return choices(q, ref, page, connected(q.ws, ref))
        else:
            return
    elif current and not codes and (not key or positive_id(key) == q.prior["job"]):
        if not (
            STATUS.search(text)
            or AGAIN.search(text)
            or notice
            or accounts.wants(text)
            or closing.INTENT.search(text)
            or OTHERS.fullmatch(text)
        ):
            return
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
        and (STATUS.search(text) or codes and (text.upper() in codes or AGAIN.search(text)))
        and (codes or key or q.prior.get("job"))
    ):
        require(req, INTERNAL)
        where = (
            dict(number=next(iter(codes))) if codes else dict(pk=positive_id(key or q.prior["job"]))
        )
        job = get_object_or_404(Shipment, workspace=q.ws, **where)
    else:
        return

    if closing.INTENT.search(text):
        return closing.answer(q, {job.number})
    question = re.sub(r"\bbill of lading\b", "", text, flags=re.I)
    if accounts.wants(question):
        require(req, COMMERCIAL)
        return accounts.job_account(q, job, accounts.side(question))
    from .transit import progress

    answer = progress(q, job, ref, notice=notice)
    if WRITE.search(text) and not notice and not accounts.MUTATION.search(text):
        answer["answer"] = (
            q.t("仅查询，未办理业务。\n", "Read only. No action was taken.\n") + answer["answer"]
        )
    return answer
