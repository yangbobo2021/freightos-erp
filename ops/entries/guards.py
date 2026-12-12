# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Apply declaration gates to all transport release paths that share a shipment."""

from django.utils import timezone

from ..boards.freight import canonical_digest, ensure
from ..dossiers.common import cargo
from ..models import Stage
from ..movement import Direction
from .impact import outstanding
from .validation import attrs, shipment_snapshot


def live(job):
    return job.entries.exclude(state="void")


def released(e, at=None):
    ensure(
        e.state == "released" and e.authority_ref and e.released_at,
        e.number + " · 请先核实申报放行回执。",
    )
    ensure(not outstanding(e), "放行后发现申报依据变动，请联系关务复核。")
    if at:
        ensure(
            e.released_at <= at if hasattr(at, "hour") else timezone.localdate(e.released_at) <= at,
            e.number + " · 交接时间早于放行。",
        )
    v = e.versions.first()
    ensure(
        v and v.status == "released" and v.digest == canonical_digest(v.payload),
        "请核对申报版本和实际放行依据。",
    )
    from ..borders.decisions import verify_release

    filing = (
        v.filings.filter(state__in=("released", "cleared"))
        .select_related("profile", "entry", "revision")
        .first()
    )
    ensure(
        filing
        and filing.authority_ref == e.authority_ref
        and filing.released_at == e.released_at
        and filing.cleared_at == e.cleared_at,
        "请核实本版的交接及放行结果。",
    )
    verify_release(filing)
    from ..cds.inbound import block

    block(e)
    # Historical filings retain the actual classification and schedule in force on submission.
    ensure(v.payload["shipment"] == shipment_snapshot(e), "单票和已放行记录不一致，请核实更正。")
    return v.payload


def guard(job, flow=None, at=None):
    from ..lowvalue.service import guard as parcel_gate

    parcel_gate(job, flow, at)
    if flow is None:
        from ..transit.process import guard as transit_gate

        transit_gate(job, "release", at)
    q = live(job)
    if flow:
        q = q.filter(flow=flow)
    scopes = {}
    for e in q.select_related("shipment__consol"):
        snapshot = released(e, at)
        terms = scopes.setdefault((e.flow, e.jurisdiction), {})
        for x in snapshot["cargo"]:
            ensure(x["pk"] not in terms, "申报出现重复货项。")
            terms[x["pk"]] = x
    from ..borders.policy import require_coverage

    require_coverage(job, scopes, flow, at)
    if not scopes:
        return
    lines = {x.pk: x for x in job.cargo_lines.filter(void_reason="")}
    for terms in scopes.values():
        ensure(set(terms) == set(lines), "该申报范围未覆盖全部货项。")
        for pk, line in lines.items():
            ensure(
                all(
                    terms[pk][k] == v
                    for k, v in {**cargo(line), **attrs(line, ("currency", "value"))}.items()
                    if k != "hs_code"
                ),
                "货项资料和放行时不一致，请核实更正。",
            )


def guard_step(job, target, day):
    if target == Stage.CANCELLED:
        from ..lowvalue.service import guard as parcel_gate

        parcel_gate(job, cancel=True)
        ensure(not live(job).exists(), "请先核实并结束申报。")
    elif target == Stage.CLEARED:
        guard(job, "import" if job.direction == Direction.IMPORT else "export", day)
    elif target == Stage.DEPARTED:
        guard(job, "export", day)
    elif target in (Stage.RELEASED, Stage.DELIVERED, Stage.CLOSED):
        guard(job, at=day)
        if target == Stage.CLOSED:
            for e in live(job):
                ensure(
                    e.cleared_at and timezone.localdate(e.cleared_at) <= day,
                    e.number + " · 结案前请核实最终清关回执。",
                )
