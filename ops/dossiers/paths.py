# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Document verification uses the document desk's own change gate."""

from django.utils import translation
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..actions.guidance import Path
from ..foundation.fingerprints import digest
from ..localization import error_fields
from ..models import Document
from ..report_read import consistent_read


@consistent_read
def examine(path, request, selected, now, en, prepare):
    from ..documents import reviewable

    document = (
        Document.objects.filter(workspace=request.workspace, pk=selected)
        .select_related("shipment")
        .defer("data")
        .first()
    )
    if not document:
        return {}
    issue = ""
    with translation.override("en" if en else "zh-hans"):
        try:
            reviewable(document)
        except (ValidationError, Conflict) as exc:
            detail = error_fields(exc.detail)
            issue = str(detail[0] if isinstance(detail, list) else detail)
    return dict(
        record=document.number,
        version=document.version,
        issue=issue,
        to=f"/documents/{document.id}",
        basis=digest([document.version, document.checksum, document.shipment.version, issue]),
    )


PATHS = (
    Path(
        "papers.verify",
        "复核单证识别与修订|Review document extraction",
        "/documents",
        (
            "单证中心|Documents",
            "单证内容|Document content",
            "识别与复核|Extract & review",
            "复核说明|Review note",
            "确认复核|Confirm review",
        ),
        "单票在办且单证可修改。对照原件修正差异，空字段复核或改动已复核值时必填说明。|Open job and editable document. Check the original. Explain an empty review or changes to previously verified fields.",
        "保留原件、识别结果和修订凭据。识别完成仍需人工确认。|Keeps the original, extracted fields and revision evidence. Human confirmation is required.",
        "documents.review",
        "documents",
        inspect=examine,
        reference="D",
    ),
)
SUGGESTIONS = {"documents.review": ("papers.verify",)}
