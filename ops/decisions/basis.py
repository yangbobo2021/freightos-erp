# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Small per-job observations. Compare evidence without copying originals or customer addresses."""

from django.utils import timezone

from ..boards.base import route
from ..boards.forms import pair
from ..care import flow
from ..care.attention import customer_work
from ..carriage.service import ISSUES
from ..dispatches.common import STATES, TOPICS
from ..milestones import actual_days
from ..models import Stage
from ..movement import stage_words
from ..portal import submissions


def show(*pieces):
    return " · ".join(str(text) for text in pieces if text is not None and text != "")


def moment(at):
    return timezone.localtime(at).isoformat(timespec="minutes") if at else None


def observe(job, info):
    """Values contain business facts. Revision is also compared for corrections to the same fact."""
    records = {}
    job_path = f"/shipments/{job.pk}"

    def put(kind, key, ref, path, status, *detail, version=None, alert=False):
        label = pair(status)
        records[f"{kind}-{key}"] = dict(
            kind=kind,
            ref=ref,
            to=path,
            value=[show(s, *detail) for s in label],
            revision=version,
            alert=bool(alert),
        )

    dates = actual_days(job)
    put(
        "job",
        job.pk,
        job.number,
        job_path,
        stage_words(job),
        dates.get(job.stage),
        job.booking,
        job.hbl,
        version=job.version,
    )
    deadline = info.get("commitment")
    if deadline and deadline["requested"]:
        projected = deadline["arrived"] or deadline["planned"]
        mark = "到达|Arrived" if deadline["arrived"] else "预计到达|Planned arrival"
        put(
            "target",
            job.pk,
            job.number,
            job_path,
            [f"{t} {projected or '—'} / {deadline['requested']}" for t in pair(mark)],
            alert=deadline["result"] in ("late", "risk", "unverified"),
            version=deadline["result"],
        )
    if job.consol_id:
        line = job.consol
        put(
            "master",
            line.pk,
            line.number,
            f"/consols/{line.pk}",
            show(line.vessel, line.voyage),
            line.mbl,
            f"{line.etd or '—'} → {line.eta or '—'}",
            version=line.version,
        )
    for c in job.containers.all():
        put(
            "container",
            c.pk,
            c.code,
            job_path + "?tab=containers",
            "已还箱|Returned" if c.returned else "在用|Active",
            c.seal,
            version=c.version,
        )
    for d in job.documents.all():
        label = (
            "已归档|Archived"
            if d.archived_reason
            else "已核对|Verified"
            if d.reviewed_by_id
            else "待复核|To review"
        )
        put(
            "document",
            d.pk,
            d.number,
            f"/documents/{d.pk}",
            label,
            d.kind,
            version=d.version,
            alert=not d.archived_reason and not d.reviewed_by_id,
        )
    for leg in job.legs.all():
        if not leg.void_reason:
            put(
                "leg",
                leg.pk,
                f"{leg.origin} → {leg.destination}",
                job_path + "?tab=legs",
                leg.mode,
                moment(leg.depart_at),
                moment(leg.arrive_at),
                version=leg.version,
            )
    air = info.get("air_plan")
    if air:
        put(
            "air",
            air["file"],
            air["number"],
            route("air-files", air["file"]),
            "舱位已确认|Space confirmed" if air["phase"] == "confirmed" else "核对舱位|Check space",
            f"{air['confirmed']} / {air['pieces']}",
            air["cutoff"],
            air["eta"],
            alert=air["phase"] != "confirmed",
            version=[air["reviewed"], air["file_state"], air["released"]],
        )
        for part in air["batches"]:
            gap = part.get("proof")
            put(
                "flight",
                part["id"],
                part["number"],
                route("air-bookings", part["id"]),
                "班次变动待核实|Schedule needs review"
                if part["review"]
                else "|".join(gap["title"])
                if gap
                else part["state"],
                show(gap["code"], gap["airport"], gap["at"]) if gap else "",
                part["pieces"],
                *[
                    show(h["code"], h["depart"], h["arrive"], h["status"], h["handling"])
                    for h in part["flights"]
                ],
                version=[(h["departed"], h["arrived"]) for h in part["flights"]]
                + ([gap["revision"]] if gap else []),
                alert=bool(part["review"] or gap),
            )
    sea = info.get("sea_plan")
    if sea:
        put(
            "booking",
            sea["id"],
            sea["number"],
            route("ocean-bookings", sea["id"]),
            "订舱变动待核实|Check booking change" if sea["review"] else sea["status"],
            sea["reference"],
            f"{sea['packed']} / {job.packages or '—'}",
            version=sea["calls"],
            alert=sea["review"] or sea["state"] in ("change", "cancelling"),
        )
        for unit in sea["units"]:
            put(
                "unit",
                unit["id"],
                unit["code"],
                route("sea-units", unit["id"]),
                unit["status"],
                unit["pieces"],
                version=unit["events"],
                alert=unit["awaiting"],
            )
        for bill in sea["papers"]:
            due = bill["expires"]
            put(
                "bill",
                bill["id"],
                bill["reference"] or sea["number"],
                route("ocean-bills", bill["id"]),
                bill["status"],
                due,
                alert=due
                and due <= timezone.now()
                and job.stage not in (Stage.DELIVERED, *Stage.concluded()),
            )
        if sea["claim"]:
            c = sea["claim"]
            put(
                "claim",
                c["id"],
                c["number"],
                route("sea-claims", c["id"]),
                "差异待核实|Discrepancy",
                alert=True,
            )
    if scope := info.get("delivery_variance"):
        released = scope["released"]
        quantity = f"{released if released is not None else '—'} / {scope['booked']}"
        labels = scope["status"]
        if scope["amend"]:
            labels = [show(labels[0], "待更正委托"), show(labels[1], "Order amendment required")]
        put(
            "delivery",
            scope["id"],
            scope["number"],
            scope["link"],
            labels,
            quantity,
            alert=scope["state"] != "undelivered" and (scope["amend"] or released is None),
            version=scope["version"],
        )
    # Include changes of the promised arrival even when the job itself did not move.
    orders = {r.pk: r for r in job.carrier_orders.all()}
    for row in info.get("carrier_orders", []):
        r = orders[row["id"]]
        problem = pair(ISSUES.get(r.incident, ""))
        delayed = not r.received_at and (r.forecast > r.due_at or r.forecast < timezone.now())
        label = [show(row["status"][i], problem[i]) for i in range(2)]
        put(
            "carrier",
            r.pk,
            r.number,
            route("carrier-orders", r.pk),
            label,
            r.tracking,
            moment(r.received_at or r.forecast),
            f"{r.received} / {r.basis['packages']}",
            alert=delayed or r.state == "hold",
            version=r.version,
        )
    for c in info.get("broker_cases", []):
        put(
            "broker",
            c["id"],
            c["number"],
            route("broker-cases", c["id"]),
            c["status"],
            c["country"],
            c["reference"],
            c["due"],
            version=[c["gate"], c["pending"], c["valid"]],
            alert=c["state"] in ("hold", "change") or c["state"] == "released" and not c["valid"],
        )
    # The signature also covers customer handovers. No price, file bytes or messages are copied.
    for work in customer_work(job.workspace, job=job, files=True, now=timezone.now()):
        c, r, d, t = work.case, work.paper, work.document, work.task
        owner = t.owner if t and t.owner_id else None
        name = (
            owner.user.username
            if owner
            and owner.workspace_id == job.workspace_id
            and owner.active
            and owner.user.is_active
            else ""
        )
        follow = [
            show(name or unknown, work.due, moment(work.target), late if work.late else "")
            for unknown, late in (("待分派", "已逾期"), ("Unassigned", "Overdue"))
        ]
        if c:
            put(
                "service",
                c.pk,
                c.number,
                flow.path(c),
                [show(state, note) for state, note in zip(pair(flow.STATES[c.state]), follow)],
                version=[c.version, t.version if t else None],
                alert=work.late or not name or c.state in ("disputed", "filing", "receipt"),
            )
        if r:
            outcome = ""
            if d:
                outcome = (
                    "已归档，需另补|Archived, replacement needed"
                    if d.archived_reason
                    else "已复核|Reviewed"
                    if d.reviewed_by_id
                    else "待复核|Pending review"
                )
            put(
                "submission",
                r.pk,
                r.number,
                route(submissions.SLUG, r.pk),
                [
                    show(
                        kind,
                        "V" + str(r.revision) if r.revision else "",
                        state,
                        r.due,
                        d.number if d else "",
                        review,
                        note if not c or c.state in ("file", "receipt") else "",
                    )
                    for kind, state, review, note in zip(
                        pair(submissions.KINDS[r.kind]),
                        pair(submissions.STATES[r.state]),
                        pair(outcome),
                        follow,
                    )
                ],
                version=work.basis(),
                alert=work.late
                or r.state in ("change", "received")
                or bool(
                    d and c and c.state == "filing" and (d.archived_reason or not d.reviewed_by_id)
                ),
            )
    # This section is private to the change checker. Only authorized readers see notice deltas.
    for n in job.dispatch_notices.order_by("pk"):
        put(
            "notice",
            n.pk,
            n.number,
            route("dispatch-notices", n.pk),
            [show(a, b) for a, b in zip(pair(TOPICS[n.topic]), pair(STATES[n.state]))],
            "v" + str(n.revision),
            n.due,
            version=n.version,
            alert=n.state == "change",
        )
    return records
