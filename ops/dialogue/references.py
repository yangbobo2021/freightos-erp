# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Re-open references under today's scope. No caller may supply historical field values."""

import re
from collections import defaultdict

from django.http import Http404
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ..access import positive_id
from ..actions.definition import check_keys
from ..application.history import EXTRAS, Source, permitted
from ..boards.base import BOARDS, resolve
from ..facts.capture import heads
from ..facts.models import Original
from ..semantics.catalogue import SUBJECTS
from ..semantics.fields import scalar
from .models import WorkReference

SUMMARY = set(
    """
id version number name subject state stage customer customer_name shipment enquiry quote consol
booking hbl mbl carrier code party direction origin destination mode goods category incoterm
weight pieces packages volume currency amount invoice reference item title filename checksum
issued_on paid_on due_on ready_on review reviewed_at completed_at resolution requested_on
approved_at due_on valid_until buy sell terms_days owner cost_stage
""".split()
)


def identify(value):
    if not isinstance(value, dict):
        raise ValidationError("请核对引用业务及版本。")
    check_keys(value, ("kind", "id", "version"))
    kind = value.get("kind")
    if not isinstance(kind, str) or not kind or len(kind) > 80:
        raise ValidationError("请核对引用业务及版本。")
    result = dict(kind=kind.removeprefix("work/"), id=positive_id(value.get("id")))
    if "version" in value:
        result["version"] = positive_id(value["version"])
    return result


def normalize(refs):
    if not isinstance(refs, list) or len(refs) > 100:
        raise ValidationError("一次最多关联一百条业务记录。")
    unique = {}
    for item in refs:
        ref = identify(item)
        unique.setdefault((ref["kind"], ref["id"]), ref)
    return list(unique.values())


def source(request, kind):
    if kind in SUBJECTS or kind in EXTRAS:
        return permitted(request, kind)
    if kind in BOARDS:
        qs = resolve(request, kind).query().select_related(None).prefetch_related(None)
    else:
        raise NotFound()
    return Source(
        kind,
        qs,
        {
            f.name: f
            for f in qs.model._meta.fields
            if f.name in SUMMARY
            and (request.commercial or f.name not in ("amount", "buy", "sell", "currency"))
        },
    )


def grouped(request, refs, *, proof=False, strict=True):
    ids = defaultdict(set)
    for ref in refs:
        ids[ref["kind"]].add(ref["id"])
    results = {}
    for kind, keys in ids.items():
        try:
            src = source(request, kind)
        except (NotFound, Http404, PermissionDenied):
            if strict:
                raise PermissionDenied()
            continue
        fields = {k: f for k, f in src.columns.items() if k in SUMMARY}
        rows = src.qs.only(*fields).in_bulk(keys)
        if strict and len(rows) != len(keys):
            raise NotFound()
        files = defaultdict(list)
        trail = {}
        if proof:
            trail = heads(request.workspace.pk, src.resource, rows)
            originals = Original.objects.filter(
                workspace=request.workspace, resource=src.resource, target__in=rows
            ).values("target", "uid", "sha256", "size", "filename")
            for item in originals:
                item["uid"] = str(item["uid"])
                files[item.pop("target")].append(item)
        for pk, row in rows.items():
            values = {key: scalar(getattr(row, f.attname)) for key, f in fields.items()}
            revision = trail.get(pk)
            results[kind, pk] = dict(
                kind=kind,
                target=pk,
                observed=row.version,
                facts=values,
                originals=files[pk],
                seal=revision.seal
                if revision and revision.after and revision.after.get("version") == row.version
                else "",
            )
    return results


def freeze(request, refs):
    refs = normalize(refs)
    records = grouped(request, refs, proof=True)
    return [records[r["kind"], r["id"]] for r in refs]


def pointer(frame):
    return dict(kind=frame["kind"], id=frame["target"], version=frame["observed"])


def store(turn, frames):
    WorkReference.objects.bulk_create(
        [WorkReference(workspace_id=turn.workspace_id, turn=turn, **frame) for frame in frames]
    )


def current(request, observations):
    return grouped(request, [{"kind": v.kind, "id": v.target} for v in observations], strict=False)


def presented(item, live):
    now = live[item.kind, item.target]
    return dict(
        kind=item.kind,
        id=item.target,
        version=item.observed,
        then=item.facts,
        current=now["facts"],
        changed=now["observed"] != item.observed or now["facts"] != item.facts,
        seal=item.seal,
        originals=item.originals,
    )


def references_in_answer(answer):
    refs = []
    sources = answer.get("sources", [])
    if not isinstance(sources, list):
        return []
    for link in sources:
        if not isinstance(link, dict):
            continue
        kind = link.get("kind")
        key = link.get("id")
        if (
            isinstance(kind, str)
            and (kind in SUBJECTS or kind in EXTRAS or kind in BOARDS or kind == "rates")
            and isinstance(key, int)
            and key > 0
        ):
            refs.append(dict(kind=kind, id=key))
    proof = answer.get("proof") or {}
    # New clients can combine independently verified goals in one turn.
    for extra in proof.get("additional", []):
        refs.extend(references_in_answer(dict(proof=extra)))
    cards = [
        card
        for row in (answer.get("agent") or {}).get("goals", ())
        for card in row.get("cards", ())
        if card.get("record")
    ]
    impact = [change for card in cards for change in card.get("impact", ())]
    rows = [
        *cards,
        *impact,
        *proof.get("rows", []),
        *(proof.get("schedule") or {}).get("handover", []),
    ]
    tasks = [dict(to=r["task_to"]) for r in rows if isinstance(r, dict) and r.get("task_to")]
    for entry in [proof, *rows, *tasks, *sources]:
        if isinstance(entry, dict):
            path = entry.get("to") or entry.get("path") or ""
            if isinstance(path, str) and (
                hit := re.match(r"^/(?:work/)?([a-z-]+)/(\d+)(?:/|[?#]|$)", path)
            ):
                kind = "inbox" if hit[1] == "rfqs" else hit[1]
                if kind in SUBJECTS or kind in EXTRAS or kind in BOARDS or kind == "rates":
                    refs.append(dict(kind=kind, id=int(hit[2])))
    for row in proof.get("rfq_records", []):
        if row.get("bid"):
            refs.append(dict(kind="rfq-bids", id=row["bid"]))
        if row.get("file"):
            refs.append(dict(kind="rfq-files", id=row["file"]))
    return refs


def include(req, primary, extra):
    # A report may cite many rows from outside the selected page. Attach every
    # distinct supported source without diluting the user's explicit selection.
    seen = {(r["kind"], r["id"]) for r in primary}
    groups = list(primary)
    for ref in extra:
        match = identify(ref)
        key = match["kind"], match["id"]
        if key not in seen:
            groups.append(match)
            seen.add(key)
    rows = grouped(req, groups, proof=True)
    return [rows[r["kind"], r["id"]] for r in groups]
