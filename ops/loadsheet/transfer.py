# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Move a verified declaration into cargo records once, inside the workspace write lock."""

from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..boards.freight import ensure
from ..brokerage.service import on_job
from ..freight import Cargo, editable, verify_cargo
from ..models import Audit, CargoLine, Stage
from ..movement import REVIEWED
from ..records import text_input
from ..sales.presentation import checksum
from ..sales.service import stale
from .calculation import KEYS
from .manifest import COLUMNS, inputs, normalized, total
from .review import compare, rescan

FILLABLE = {"goods", "country", "unit", "package_type"}


def available(job):
    editable(job, True)
    ensure(
        not job.cargo_lines.filter(void_reason="").exists(),
        "已有货物明细，请逐行核对，避免重复转入。",
    )


def save_lines(req, job, lines, source, revision, clearance, *, doc=None, numbers=None):
    """Only accepts rows from the common declaration validator or an immutable checked edition."""
    available(job)
    if job.category in REVIEWED or any(item["category"] in REVIEWED for item in lines):
        ensure(bool(clearance) and len(clearance) <= 180, "请填写专项复核依据。")
    entries = []
    rows = numbers if numbers else list(range(1, len(lines) + 1))
    for number, item in zip(rows, lines, strict=True):
        data = {k: v for k, v in item.items() if k in COLUMNS and k != "unit"}
        if item["category"] in REVIEWED:
            data["clearance_ref"] = clearance
        entries.append(
            CargoLine(
                workspace=req.workspace,
                shipment=job,
                planned_unit=item["unit"],
                origin_document=doc,
                origin_row=number if doc else None,
                notes=f"{source} V{revision} · #{number} · {item['unit']} · "
                + item.get("marks", ""),
                **data,
            )
        )
    CargoLine.objects.bulk_create(entries)
    if hasattr(job, "_prefetched_objects_cache"):
        job._prefetched_objects_cache.pop("cargo_lines", None)
    verify_cargo(job)
    created = [[row.pk, row.version] for row in entries]
    Audit.objects.bulk_create(
        [
            Audit(
                workspace=req.workspace,
                user=req.user,
                action="create",
                resource="cargoline",
                target=line.pk,
                label=job.number,
                changes=dict(source=source, revision=revision, line=num),
            )
            for num, line in zip(rows, entries, strict=True)
        ]
    )
    revise(job)
    on_job(req, job)
    from ..dossiers.declaration import on_job as declaration_change

    declaration_change(req, job)
    record_event(req, job, "items", source=source, revision=revision, lines=created)
    return created


def state(req, doc, grid):
    from ..portal.packing import RESERVED

    job = doc.shipment
    fields = {k: str(getattr(job, k)) if getattr(job, k) is not None else None for k in KEYS}
    differences = compare({k: grid["totals"].get(k) for k in KEYS}, fields)
    checks = compare({k: grid["totals"].get(k) for k in KEYS}, doc.fields)
    reasons = []
    if req.member.role not in Cargo.write_roles:
        reasons.append("role")
    if doc.kind not in ("packing", "other"):
        reasons.append("kind")
    if not doc.reviewed_by_id or doc.archived_reason:
        reasons.append("review")
    if not grid["usable"] or not all(k in grid["totals"] for k in KEYS):
        reasons.append("incomplete")
    if checks:
        reasons.append("document")
    if differences:
        reasons.append("shipment")
    if job.stage not in (Stage.DRAFT, Stage.BOOKED):
        reasons.append("stage")
    if job.cargo_lines.filter(void_reason="").exists():
        reasons.append("existing")
    if job.client_loads.filter(state__in=RESERVED).exists():
        reasons.append("reserved")
    special = job.category in REVIEWED or any(
        line["values"].get("category") in REVIEWED for line in grid["lines"]
    )
    return dict(
        job=job.pk,
        job_version=job.version,
        version=doc.version,
        number=job.number,
        quantity=job.quantity,
        category=job.category,
        values=fields,
        differences=differences,
        checks=checks,
        blocked=reasons,
        special=special,
    )


def posted(raw, allowed):
    if (
        not isinstance(raw, dict)
        or set(raw) - set(allowed)
        or any(
            not isinstance(v, (int, str)) or isinstance(v, bool) or not str(v).strip()
            for v in raw.values()
        )
    ):
        raise ValidationError("只能补录原件缺少的品名、原产地、包装类型或单元序号。")
    return raw


def supplement(req, job, grid):
    rows = grid["lines"]
    default = posted(req.data.get("defaults", {}), FILLABLE.intersection(grid["missing"]))
    requested = req.data.get("rows", {})
    if not isinstance(requested, dict) or set(requested) - {str(line["row"]) for line in rows}:
        raise ValidationError("请核实装箱原件行号。")
    changes = []
    resolved = []
    for line in rows:
        values = line["values"]
        number = line["row"]
        missing = FILLABLE - values.keys()
        manual = posted(requested.get(str(number), {}), missing)
        extra = {**{k: v for k, v in default.items() if k in missing}, **manual}
        if extra:
            changes.append(dict(row=number, values=extra))
        resolved.append({**values, **extra})
    numbers = [line["row"] for line in rows]
    return normalized(job, resolved, numbers=numbers), changes, numbers


def prepare(req, doc):
    job = doc.shipment
    stale(req.data, "job_version", job)
    grid = rescan(doc)
    if req.data.get("source") != grid["digest"]:
        raise Conflict("装箱资料有变化，请重新核对。")
    current = state(req, doc, grid)
    ensure(not current["blocked"], "请核实单证、件重尺和已有装载资料，当前不能转入。")
    available(job)
    lines, changes, numbers = supplement(req, job, grid)
    amounts = total(lines)
    ensure(
        not compare({k: amounts[k] for k in KEYS}, current["values"]),
        "货物明细与单票不符，请核对总数。",
    )
    ensure(
        job.category not in REVIEWED or any(line["category"] == job.category for line in lines),
        "本票货物需要专项复核，请在对应货物明细记录凭据。",
    )
    clearance = text_input(req, "clearance", 180, False)
    ensure(not current["special"] or clearance, "请填写专项复核依据。")
    data = dict(
        job=job.number,
        document=doc.number,
        job_version=job.version,
        version=doc.version,
        source=grid["digest"],
        user=req.user.pk,
        checksum=doc.checksum,
        rows=numbers,
        changes=changes,
        lines=inputs(lines),
        totals=amounts,
        clearance=clearance,
        evidence=text_input(req, "evidence", 300),
    )
    return dict(**data, digest=checksum(data))


def transfer(req, doc):
    data = prepare(req, doc)
    if req.data.get("digest") != data["digest"]:
        raise Conflict("请先预览本次转入的明细，确认后再提交。")
    created = save_lines(
        req,
        doc.shipment,
        data["lines"],
        doc.number,
        doc.version,
        data["clearance"],
        doc=doc,
        numbers=data["rows"],
    )
    record_event(
        req,
        doc,
        "adopt_packing",
        shipment=doc.shipment.number,
        created=created,
        **{k: v for k, v in data.items() if k != "lines"},
    )
    return dict(shipment=doc.shipment_id, created=created, job_version=doc.shipment.version)
