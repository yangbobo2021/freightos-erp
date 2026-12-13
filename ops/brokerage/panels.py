# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework.exceptions import APIException

from ..boards.base import external, group, label, link, note, page, route, stamp, state, table
from ..boards.forms import pair
from ..boards.freight import lane
from ..dossiers.common import DOSSIERS
from .guards import ACTIONS, RELEASES, SIDE, STATES, approved


def actor(user):
    return (user.user.first_name or user.user.username) if user else ""


def current(c):
    if c.state != "released":
        return False
    try:
        approved(c)
    except APIException:
        return False
    return True


def display(board, c):
    j = c.shipment
    bundles = list(c.bundles.select_related("dossier"))
    rows = list(c.releases.select_related("author__user", "reviewer__user", "original"))
    notes = []
    valid = current(c)
    if c.state == "hold":
        notes.append(
            note(
                "正在暂停办理，请先核实限制及恢复依据。|On hold. Verify the restriction and evidence to resume.",
                "warning",
            )
        )
    if c.state == "released" and not valid:
        notes.append(
            note(
                "放行时的资料已变化，请核实差异、办理补正后再登记。|Release evidence changed. Reconcile the differences and obtain a new receipt.",
                "warning",
            )
        )
    first = next((b.dossier for b in bundles if b.dossier.state != "complete"), None)
    if first and c.state != "void":
        notes.append(
            note(
                "请先完成关联交单，并核实报关行逐项收妥。|Complete the document pack and verify receipt by the broker.",
                "info",
                route("dossiers", first.pk),
            )
        )
    if c.state == "review" and rows[0].author_id == board.req.member.pk:
        notes.append(
            note(
                "请交由另一位关务或负责人独立核实。|A different customs officer or lead must review this notice."
            )
        )
    mandate = group(
        "委托事项|Appointment",
        [
            ("单票|Job", external(j, "shipments", hint=lane(j))),
            ("业务参考|Client reference", j.reference),
            ("环节|Side", label(SIDE[c.side])),
            ("国家或地区|Country or region", c.country),
            ("关区|Office", c.office),
            ("报关行|Broker", external(c.broker, "customers", hint=c.identity["name"])),
            ("受托方名称|Appointed party", c.identity["name"]),
            ("登记号|Registration", c.identity["registration"]),
            ("联系人|Contact", c.identity["contact"]),
            ("电话|Telephone", c.identity["phone"]),
            ("电邮|Email", c.identity["email"]),
            ("委托时刻|Appointed", stamp(c.appointed)),
            ("交单期限|Due", c.due),
            ("办理要求|Instructions", c.instructions),
        ],
    )
    status = group(
        "受理与放行|Filing and clearance",
        [
            ("状态|Status", state(c.state, STATES)),
            ("委托经办|Case owner", actor(c.author)),
            ("授权依据|Authority", c.authorization),
            ("最近受理号|Last filing", c.reference),
            ("暂停依据|Restriction", c.restrictions),
            ("最近通知|Last event", stamp(c.last_at)),
            (
                "适用节点|Required for",
                label(
                    dict(
                        cleared="放行|Clearance",
                        departed="启运|Departure",
                        released="目的地放行|Destination clearance",
                        delivered="交付|Delivery",
                        closed="结案|Closing",
                    )[c.gate]
                ),
            ),
        ],
    )
    packs = table(
        "报关交单|Document packs",
        ["清单|Pack", "要求|Requested", "期限|Due", "版本|Issue", "状态|Status", "依据|Evidence"],
        [
            [
                link(b.dossier, "dossiers"),
                stamp(b.requested),
                b.dossier.due,
                b.dossier.revision,
                state(b.dossier.state, DOSSIERS),
                b.purpose,
            ]
            for b in bundles
        ],
    )
    releases = []
    for r in rows:
        receipt = r.basis["receipt"]
        original = r.basis.get("original")
        releases.append(
            group(
                f"放行凭证 · V{r.revision}|Release evidence · V{r.revision}",
                [
                    ("结果|Status", state(r.state, RELEASES)),
                    ("签发机构|Authority", r.authority),
                    ("凭证号|Release reference", r.reference),
                    ("实际放行|Released", stamp(r.at)),
                    ("申报编号|Filing", receipt["reference"]),
                    (
                        "收妥版本|Acknowledged issues",
                        " · ".join(
                            f"{b['number']} V{b['revision']}"
                            for b in receipt["documents"]["packets"]
                        ),
                    ),
                    ("放行依据|Release evidence", r.evidence),
                    (
                        "关联原件|Original",
                        external(r.original, "documents", hint=f"V{original['version']}")
                        if original
                        else "",
                    ),
                    ("原件摘要|Original digest", original["checksum"] if original else ""),
                    ("登记人|Recorded by", actor(r.author)),
                    ("核实人|Checked by", actor(r.reviewer)),
                    ("核实时刻|Reviewed", stamp(r.checked)),
                    ("核实意见|Review notes", r.answer),
                ],
            )
        )
    ledger = table(
        "办理记录|Case history",
        [
            "业务时刻|Effective",
            "事项|Action",
            "经办人|Recorded by",
            "参考|Reference",
            "来源|Source",
            "依据|Evidence",
            "状态|Status",
            "登记时间|Logged",
        ],
        [
            [
                stamp(n.at),
                label(ACTIONS[n.kind]),
                actor(n.actor),
                n.reference,
                n.origin,
                n.evidence,
                state(n.state, STATES),
                stamp(n.created_at),
            ]
            for n in c.notices.select_related("actor__user")
        ],
    )
    copies = (
        []
        if c.state == "void"
        else [
            dict(
                title=pair("报关委托事项|Broker instructions"),
                code=c.number,
                sections=[mandate],
                footer=pair(
                    "请以正式委托和交单资料为准，并回复受理、退补及放行凭证。|Refer to the signed mandate and document pack. Return filing, correction and release evidence."
                ),
            )
        ]
    )
    return page(
        status,
        mandate,
        packs,
        *releases,
        ledger,
        notes=notes,
        prints=copies,
        extra=dict(
            state=c.state,
            side=c.side,
            country=c.country,
            gate=c.gate,
            revision=c.revision,
            valid=valid,
            packs=[
                dict(
                    id=b.dossier_id,
                    number=b.dossier.number,
                    link=route("dossiers", b.dossier_id),
                    state=b.dossier.state,
                    revision=b.dossier.revision,
                )
                for b in bundles
            ],
        ),
    )


def facts(job):
    from ..movement import next_step, reached
    from .guards import active

    out = []
    for c in active(job).order_by("due", "pk"):
        c.shipment = job
        valid = current(c)
        p = c.bundles.exclude(dossier__state="complete").first()
        out.append(
            dict(
                id=c.pk,
                number=c.number,
                broker=c.identity["name"],
                gate=c.gate,
                due=c.due,
                side=pair(SIDE[c.side]),
                country=c.country,
                office=c.office,
                status=pair(STATES[c.state]),
                state=c.state,
                reference=c.reference,
                valid=valid,
                pending=p.dossier_id if p else None,
                required=next_step(job) == c.gate or reached(job, c.gate),
            )
        )
    return out
