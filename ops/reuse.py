# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Change which verified enquiry facts may inform future work, without editing the enquiry."""

from rest_framework.exceptions import PermissionDenied, ValidationError

from .access import DESK, LEADS, Conflict, record_event, revise
from .models import EnquiryReuse
from .recall import STABLE, same
from .records import text_input


def setting(request, item):
    if (
        request.member.role not in DESK
        or not item.reviewed_by_id
        or not item.sender
        or not item.customer_id
        or item.state not in ("reviewed", "quoted", "won")
    ):
        return None
    rule = getattr(item, "reuse", None)
    blocked = rule.disabled if rule else []
    keys = [k for k in STABLE if item.fields.get(k) or k in blocked]
    if not keys:
        return None
    editable = request.member.role in LEADS or request.member.pk == item.reviewed_by_id
    return dict(
        revision=rule.version if rule else 0,
        editable=editable,
        keys=keys,
        copied=[k for k in keys if same(k, item.fields.get(k), item.recalled.get(k))],
        disabled=blocked,
        updated_at=rule.updated_at if rule else None,
        reason=rule.reason if rule and editable else "",
        actor=rule.changed_by.user.get_username() if rule and editable else "",
    )


def configure(request, item):
    before = setting(request, item)
    if not before or not before["editable"]:
        raise PermissionDenied("仅原复核人或主管可更改已复核委托的历史引用。")
    revision = request.data.get("revision")
    if type(revision) is not int or revision != before["revision"]:
        raise Conflict("历史引用设置已更新，请刷新后重新选择。")
    keys = request.data.get("disabled")
    if (
        not isinstance(keys, list)
        or len(keys) > len(STABLE)
        or not all(isinstance(k, str) and k in before["keys"] for k in keys)
        or len(keys) != len(set(keys))
    ):
        raise ValidationError("请选择本委托可设置的历史字段。")
    disabled = [k for k in STABLE if k in keys]
    if disabled == before["disabled"]:
        raise ValidationError("请至少更改一个历史引用字段。")
    reason = text_input(request, "reason")
    values = dict(reason=reason, changed_by=request.member, disabled=disabled)
    if revision:
        revise(item.reuse, **values)
    else:
        EnquiryReuse.objects.create(workspace=request.workspace, enquiry=item, **values)
    record_event(
        request,
        item,
        "history_fields",
        before=before["disabled"],
        after=disabled,
        source_version=item.version,
        setting_version=revision + 1,
        reason=reason,
    )
    return setting(request, item)
