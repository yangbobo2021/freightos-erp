# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.core import signing
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

SALT = "portfold.question.v1"


def principal(req):
    return [req.workspace.pk, req.member.pk, req.user.pk, req.member.role]


def token(req, scope):
    return signing.dumps(dict(actor=principal(req), scope=scope), salt=SALT, compress=True)


def report_token(req, result):
    detail = result["selection"]
    focused = bool(detail.get("segment") or detail.get("slice") or detail["include"] != "all")
    # Only the headline report is shared. Detail selection is scoped to the records table.
    return token(
        req,
        dict(query=result["scope"], digest="" if focused else result["digest"], focused=focused),
    )


class Question:
    def __init__(self, req, text, en):
        self.req = req
        self.ws = req.workspace
        self.en = en
        self.text = text
        self.day = timezone.localdate()
        self.actor = principal(req)
        self.prior = {}
        value = req.data.get("context")
        if value:
            if not isinstance(value, str) or len(value) > 32000:
                raise ValidationError(self.t("请重新指定查询范围。", "Start a new query."))
            try:
                payload = signing.loads(value, salt=SALT, max_age=3600)
            except signing.BadSignature as error:
                raise ValidationError(
                    self.t("问题上下文已失效，请重新输入。", "Context expired. Please start again.")
                ) from error
            if payload["actor"] != self.actor:
                raise PermissionDenied(
                    self.t(
                        "请在当前机构和岗位重新提问。",
                        "Please ask again with your current role and office.",
                    )
                )
            self.prior = payload["scope"]

    def t(self, zh, en):
        return en if self.en else zh

    def result(
        self,
        answer,
        title,
        *,
        scope=None,
        to="",
        notes=(),
        rows=(),
        options=(),
        mode="local",
        plan=None,
        **details,
    ):
        handle = token(self.req, scope) if scope else ""
        if scope and scope.get("query") and not details.get("report"):
            details["preset"] = scope["query"]
        if scope and ("matches" in scope or "transport" in scope):
            details["tracking"] = True
        return dict(
            answer=answer,
            sources=[],
            followups=[],
            offers=[],
            mode=mode,
            proof=dict(
                title=title,
                context=handle,
                to=to,
                notes=list(notes),
                rows=list(rows),
                options=list(options),
                plan=plan,
                as_of=timezone.localtime().isoformat(timespec="seconds"),
                office=self.ws.name,
                zone=self.ws.time_zone,
                **details,
            ),
        )
