# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use only local released precedents to propose terms, never control or signature data."""

from types import SimpleNamespace

from django.db.models import F, Prefetch
from rest_framework.exceptions import ValidationError

from ..boards.base import group, label, link, note, option, suggestions, table
from ..checks import discrepancies
from ..models import Document, Shipment
from ..recall import neighbours
from .instructions import BILL_PATH, MODES, PAYMENT, basis, checksum, validate_facts
from .models import Instructions


def query(facts, **kwargs):
    return SimpleNamespace(
        subject=facts["shipper"] + " " + facts["consignee"],
        body=" ".join(
            [
                facts["origin"],
                facts["destination"],
                facts["carrier"],
                facts["equipment"],
                *(j["goods"] for j in facts["jobs"]),
            ]
        ),
        **kwargs,
    )


def precedents(r, p, facts):
    qs = Instructions.objects.filter(
        workspace=r.workspace,
        bill__state="released",
        revision=F("bill__revision"),
        bill__booking__consol__origin=r.consol.origin,
        bill__booking__consol__destination=r.consol.destination,
        bill__booking__consol__direction=r.consol.direction,
        bill__part__isnull=p is None,
    ).exclude(bill__booking=r)
    if p:
        qs = qs.filter(bill__part__shipment__customer_id=p.shipment.customer_id)
    else:
        qs = qs.filter(bill__booking__consol__carrier__iexact=r.consol.carrier)
    results = []
    for v in qs.select_related("bill").order_by("-pk")[:300]:
        if all(v.basis[k].casefold() == facts[k].casefold() for k in ("shipper", "consignee")):
            results.append(query(v.basis, revision=v))
    return [
        (row.revision, score) for row, score in neighbours(query(facts), results) if score >= 0.7
    ]


def analysis(r, p):
    facts = basis(r, p)
    validate_facts(r, p, facts)
    hints = precedents(r, p, facts)
    choices = {
        "scope": str(p.pk) if p else "master",
        "issuer": r.workspace.name if p else r.consol.carrier,
        "clauses": " / ".join(dict.fromkeys(x["goods"] for x in facts["contents"]))[:2000],
    }
    matching = []
    reasons = []
    for v, score in hints:
        matching.append(
            [
                link(v.bill, BILL_PATH, "reference"),
                f"{score:.0%}",
                label(MODES[v.terms["kind"]]),
                label(PAYMENT[v.terms["freight"]]),
            ]
        )
    if len(hints) >= 2:
        for key in ("kind", "freight", "receipt", "delivery", "issue_place"):
            values = {v.terms[key] for v, _ in hints}
            if len(values) == 1:
                choices[key] = values.pop()
        if all(v.terms["notify"].casefold() == facts["consignee"].casefold() for v, _ in hints):
            choices["notify"] = facts["consignee"]
    jobs = Shipment.objects.filter(sea_parts__booking=r, sea_parts__active=True).prefetch_related(
        Prefetch(
            "documents",
            queryset=Document.objects.only(
                "shipment_id",
                "number",
                "version",
                "checksum",
                "fields",
                "archived_reason",
                "reviewed_by_id",
            ).order_by("pk"),
        )
    )
    if p:
        jobs = jobs.filter(pk=p.shipment_id)
    sources = []
    for j in jobs.order_by("pk"):
        sources += [
            (d.number, d.version, d.checksum) for d in j.documents.all() if not d.archived_reason
        ]
        reasons.extend(
            (
                j.number,
                issue["field"],
                " · ".join(z["source"] + " " + z["value"] for z in issue["values"]),
            )
            for issue in discrepancies(j)
        )
    choices["snapshot"] = checksum(
        facts, dict(history=[(v.pk, v.checksum) for v, _ in hints], documents=sources)
    )
    return facts, choices, matching, reasons


def preview(r, p):
    try:
        f, d, hints, issues = analysis(r, p)
    except ValidationError as exc:
        return suggestions(
            "draft-bill",
            [],
            notes=[
                note(
                    [str(exc.detail[0]), "Check packing, bill reference, shipper and consignee."],
                    "warning",
                )
            ],
        )
    details = [
        group(
            "本次依据|Sources",
            [
                ("托运人|Shipper", f["shipper"]),
                ("收货人|Consignee", f["consignee"]),
                ("货描建议|Proposed description", d["clauses"]),
                (
                    "单证建议|Document",
                    label(MODES[d["kind"]]) if "kind" in d else label("待核对|Manual"),
                ),
                (
                    "运费建议|Freight",
                    label(PAYMENT[d["freight"]]) if "freight" in d else label("待核对|Manual"),
                ),
            ],
        )
    ]
    if issues:
        details.append(
            table(
                "关联单证差异|Document discrepancies",
                ["单票|Shipment", "字段|Field", "来源和值|Evidence"],
                issues,
            )
        )
    if hints:
        details.append(
            table(
                "相似的已放货单据|Similar released documents",
                ["单号|Bill", "相似度|Similarity", "类型|Kind", "运费|Freight"],
                hints,
            )
        )
    total = f["total"]
    return suggestions(
        "draft-bill",
        [
            option(
                [f["reference"], f["reference"]],
                f"{total['packages']} pcs · {total['weight']} kg · {total['volume']} m³",
                d,
                details,
            )
        ],
        "根据本次实装准备货描。仅有两份及以上同线路、同收发货人的相似历史单据一致时才带入相应惯例。请独立核对本票要求和签发机构。|Description from actual cargo. Terms require agreement among two or more similar released bills on this lane with the same parties. Confirm the issuer and instructions.",
        [
            note(
                "关联资料还有差异，核稿确认前请处理。|Resolve differences before approval.",
                "warning",
            )
        ]
        if issues
        else [],
    )
