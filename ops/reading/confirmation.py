# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Connect each human field decision to the corresponding original and local reading."""

from collections import defaultdict

from rest_framework.exceptions import ValidationError

from ..access import positive_id, scoped
from ..checks import FIELDS, normalize
from ..extraction import MAIL_KEYS, normalize_fields
from ..models import Attachment, Audit, Document


def stale():
    raise ValidationError("请对当前版本重新识别，或还原后人工复核。")


def compare(event, record, fields):
    proposed = event.changes["fields"]
    model_decisions = {}
    for key, result in event.changes.get("checks", {}).items():
        final = normalize(key, fields.get(key, ""))
        if result["status"] in ("unsupported", "detail"):
            state = "ignored"
        elif final == normalize(key, record.fields.get(key, "")):
            state = "kept"
        elif final == normalize(key, result["value"]):
            state = "accepted"
        else:
            state = "corrected"
        model_decisions[key] = state
    return {
        **({"model_decisions": model_decisions} if model_decisions else {}),
        "proposal": event.pk,
        "matched": [k for k, v in proposed.items() if fields.get(k) == v],
        "adjusted": [k for k, v in proposed.items() if fields.get(k) != v],
    }


def conclusion(event, source, fields):
    decisions = {}
    facts = event.changes
    for key, options in facts.get("readings", {}).items():
        final = normalize(key, fields.get(key, ""))
        choice = next((row for row in options if final == normalize(key, row["value"])), None)
        decisions[key] = dict(
            state="accepted" if choice else "corrected" if final != "" else "omitted",
            page=choice["page"] if choice else None,
            line=choice["line"] if choice else None,
            offset=choice["offset"] if choice else None,
        )
    return dict(
        proposal=event.pk,
        attachment=facts.get("attachment"),
        filename=source.filename,
        checksum=source.checksum,
        summary=facts.get("scan", {}),
        readings=facts.get("readings", {}),
        decisions=decisions,
    )


def confirm_conflicts(request, record, fields, scans):
    options = defaultdict(set)
    for item in scans:
        for key, rows in item["readings"].items():
            if key in fields:
                options[key].update(normalize(key, x["value"]) for x in rows)
    for key in options:
        if record.fields.get(key):
            options[key].add(normalize(key, record.fields[key]))
        for row in getattr(record, "candidates", {}).get(key, []):
            options[key].add(normalize(key, row["value"]))
    disputed = [k for k, v in options.items() if len(v) > 1]
    if not disputed:
        return []
    values = request.data.get("scan_confirmed")
    if not isinstance(values, dict):
        values = {}
    answers = {k: values[k] for k in disputed if k in values}
    if fields.get("mode") and "mode" not in disputed:
        answers["mode"] = fields["mode"]
    checked = normalize_fields(answers, FIELDS if isinstance(record, Document) else MAIL_KEYS)
    if any(
        k not in checked or normalize(k, checked[k]) != normalize(k, fields[k]) for k in disputed
    ):
        raise ValidationError("请逐项确认扫描差异，修改后需重新核对最终采用值。")
    return sorted(disputed)


def proposal_evidence(request, record, fields):
    primary = request.data.get("proposal")
    ids = request.data.get("scans", [])
    if not isinstance(ids, list) or len(ids) > 20:
        stale()
    keys = [positive_id(k) for k in ids]
    event = scoped(request, Audit, primary) if primary else None
    if event and event.action == "vision_extract":
        keys.append(event.pk)
    if len(keys) != len(set(keys)) or len(keys) > 20:
        stale()

    def valid(e):
        return (
            e.user_id == request.user.pk
            and e.resource == record._meta.model_name
            and e.target == record.pk
            and e.action in ("vision_extract", "model_extract")
            and e.changes.get("version") == record.version
            and e.changes.get("operator_version", request.member.version) == request.member.version
        )

    if event and not valid(event):
        stale()
    result = compare(event, record, fields) if event else {}
    if not keys:
        return result
    events = Audit.objects.filter(workspace=request.workspace, action="vision_extract").in_bulk(
        keys
    )
    if len(events) != len(keys) or not all(valid(e) for e in events.values()):
        stale()
    sources = (
        {None: record}
        if isinstance(record, Document)
        else Attachment.objects.filter(
            workspace=request.workspace, enquiry=record, replaced_by=None
        )
        .defer("data", "text")
        .in_bulk()
    )
    scans = []
    for key in keys:
        entry = events[key]
        source = sources.pop(entry.changes.get("attachment"), None)
        if not source or entry.changes.get("checksum", source.checksum) != source.checksum:
            stale()
        scans.append(conclusion(entry, source, fields))
    required = confirm_conflicts(request, record, fields, scans)
    if len(keys) == 1:
        if not event:
            result.update(compare(events[keys[0]], record, fields))
        result["scan_decisions"] = scans[0]["decisions"]
    result.update(scans=scans, scan_confirmed=required)
    return result


def latest(record):
    if not record.reviewed_by_id:
        return None
    event = (
        Audit.objects.filter(
            workspace_id=record.workspace_id,
            resource=record._meta.model_name,
            target=record.pk,
            action="review",
        )
        .only("created_at", "changes", "user_id")
        .order_by("-pk")
        .first()
    )
    if not event or not event.changes.get("scans"):
        return None
    return dict(
        at=event.created_at,
        sources=event.changes["scans"],
        confirmed=event.changes["scan_confirmed"],
        fields=event.changes["after"],
    )
