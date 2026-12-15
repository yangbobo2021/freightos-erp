# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Route read-only questions before the general assistant. The UI sends no earlier conversations."""

import re
from unicodedata import normalize

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from ..access import COMMERCIAL, positive_id, require
from ..assistant import NOTICE, WRITE_REPLY
from ..models import Shipment
from ..records import text_input
from ..report_read import consistent_read
from . import accounts, checkpoints, closing, filters, intents, projection, register, service
from .context import Question
from .lookup import lookup
from .references import KINDS, Reference, normalized, split

DRAFT = re.compile(
    rf"邮件|通知|{WRITE_REPLY}|写信|客户进度|mail|draft|customer (?:message|update)|update (?:the )?(?:customer|client)",
    re.I,
)
GLOBAL = re.compile(r"全公司|全机构|全部单票|全体|全局|company.wide|all shipments|workspace", re.I)


@consistent_read
def locate(req):
    q = Question(req, "", req.data.get("lang") == "en")
    kind = text_input(req, "kind", 15)
    value = normalize("NFKC", text_input(req, "value", 160))
    if kind not in KINDS or not value.isprintable() or len(value) > 160:
        raise ValidationError(q.t("请核对编号和类型。", "Check the reference and its type."))
    return lookup(q, set(), normalized(Reference(kind, value)))


@consistent_read
def resolve(q, codes):
    req = q.req
    ref, text = split(q)
    q.text = text
    if ref:
        codes = set(re.findall(r"(?<![A-Z0-9])S\d{7,20}(?![A-Z0-9])", text.upper()))
    refs = set(accounts.BILL.findall(text.upper()))
    external = accounts.EXTERNAL.findall(text)
    if service.requested(q, codes):
        if ref or refs or external or GLOBAL.search(text) or register.wants(q):
            raise service.invalid(q)
        return service.answer(q, codes)
    if ref and (refs or external or GLOBAL.search(text) or register.wants(q)):
        raise ValidationError(q.t("请先核对一个运输编号。", "Check one freight reference first."))
    if codes and (refs or external):
        raise ValidationError(
            q.t("请先选择一个单票或账单编号。", "Choose a job or bill reference first.")
        )
    if register.wants(q):
        if codes or refs or external or (req.data.get("shipment") and not GLOBAL.search(text)):
            raise ValidationError(
                q.t(
                    "业务账按机构核对，请先退出单票或账单范围。",
                    "Check the register at office level without a job or bill.",
                )
            )
        return register.answer(q)
    if not (refs or external or GLOBAL.search(text)):
        result = lookup(q, codes, ref, notice=bool(DRAFT.search(text)))
        if result:
            return result
    if NOTICE.search(text):
        return
    if not (refs or external or GLOBAL.search(text)) and checkpoints.INTENT.search(text):
        raise ValidationError(
            q.t(
                "请先指定一张单票或一个运输编号核对下一节点。",
                "Select a shipment or enter a freight reference to check the next milestone.",
            )
        )
    if (
        closing.INTENT.search(text)
        and not GLOBAL.search(text)
        and (codes or not intents.PATTERNS["service.undelivered"].search(text))
    ):
        if refs or external:
            raise ValidationError(
                q.t("请用单票编号查询结案。", "Check closeout with the shipment number.")
            )
        return closing.answer(q, codes)
    if refs or external:
        return accounts.open_bill(q, refs, external)
    local = not GLOBAL.search(text)
    follow = (
        not codes
        and (
            accounts.MORE.search(text)
            or accounts.wants(text)
            or (q.prior.get("bill") and projection.interested(q))
        )
        and not re.search(
            r"本月|上个?月|今天|昨天|近\d+天|按(?:客户|承运人|方式|运输方式|负责人)|this month|last month|by customer",
            text,
            re.I,
        )
    )
    if local and follow and q.prior.get("bill"):
        return accounts.open_bill(q, set(), [])
    if local and (
        (accounts.wants(text) and (codes or req.data.get("shipment")))
        or (follow and q.prior.get("job"))
    ):
        require(req, COMMERCIAL)
        where = (
            dict(number=next(iter(codes)))
            if codes
            else dict(pk=positive_id(req.data.get("shipment") or q.prior["job"]))
        )
        job = get_object_or_404(Shipment, workspace=q.ws, **where)
        selected = accounts.side(text)
        if not accounts.wants(text) and job.pk == q.prior.get("job"):
            selected = q.prior.get("side", "")
        return accounts.job_account(q, job, selected)


def without_names(text):
    return intents.QUOTED.sub(" ", filters.cleaned(text))


def shipment_codes(text, en):
    codes = set(re.findall(r"(?<![A-Z0-9])S\d{7,20}(?![A-Z0-9])", without_names(text).upper()))
    if len(codes) > 1:
        raise ValidationError(
            "Please ask about one shipment at a time." if en else "请每次只查询一个单票编号。"
        )
    return codes


def ask(req, text, codes, en, remote):
    routed = without_names(text)
    q = Question(req, routed, en)
    from . import branches

    if q.prior.get("branches") or (
        branches.START.search(routed)
        and not (
            codes
            or q.prior.get("query")
            or req.data.get("shipment")
            or DRAFT.search(routed)
            or accounts.BILL.search(routed)
        )
    ):
        return branches.answer(q, text)
    if not codes and not service.requested(q, codes):
        from .catalog import named
        from .worklist import answer as personal_work

        if result := named(q, text):
            return result
        if result := personal_work(q, text, remote):
            return result
    result = resolve(q, codes)
    if result:
        if accounts.MUTATION.search(q.text):
            result["answer"] = (
                q.t("本次仅查询记录，未办理任何业务。", "Read only. No action was taken.")
                + "\n"
                + result["answer"]
            )
        return result
    # The title 承运通知改分差异数 includes 通知, which otherwise requests a customer draft.
    draft_text = intents.PATTERNS["intake.rerouted"].sub(" ", routed)
    if NOTICE.search(draft_text) or codes or req.data.get("shipment") and not GLOBAL.search(routed):
        return None
    from .analytics import analyze

    q.text = text
    return analyze(q, remote)
