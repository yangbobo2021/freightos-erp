# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Forwarder working copies for a single consignment, from recorded shipper evidence.

No classification, handling decisions, signatures or transmission here.
"""

from datetime import date

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, Conflict, record_event, revise
from ..boards.base import group, option, suggestions, table
from ..boards.duties import request_action, resolve_action
from ..boards.forms import choice, day, lines, pair, proof, ref, text
from ..boards.freight import canonical_digest, ensure
from ..controls import cargo as references
from ..controls.models import CargoEdition
from ..freight import verify_cargo, verify_legs
from ..localization import message as localized
from ..models import Role, Stage
from ..movement import Category, Mode
from ..records import ensure_open
from .common import PROOFS, cargo, cert_path, shipment_facts, source
from .models import Certificate, CertificateVersion

KIND = "declaration"
AUTHORS = (*OPERATIONS, Role.CUSTOMS)
ACCESS = (*AUTHORS, Role.AUDITOR)
LOCAL = {
    "AU": "澳大利亚 · 州或领地运输文件复核|Australia · state or territory document evidence",
    "CN": "中国 · 托运清单核实依据|China · shipper list verification",
    "US": "美国 · 运输文件核实依据|USA · shipping paper verification",
}
NAMES = {
    Mode.OCEAN: "海运危险货物声明核对稿|Maritime declaration worksheet",
    Mode.AIR: "航空托运人声明核对稿|Air shipper declaration worksheet",
    Mode.ROAD: "公路运输文件核对稿|Road document worksheet",
    Mode.RAIL: "铁路运输文件核对稿|Rail document worksheet",
    Mode.RIVER: "内河运输文件核对稿|Inland waterway document worksheet",
}
LIMIT = 300


def preparing(c):
    return c.kind == KIND and c.state in ("draft", "change")


def cargo_lines(job):
    items = source(job)
    return {k: v for k, v in items.items() if v.category == Category.HAZARDOUS}


def route(c, travel=None):
    j = c.shipment
    parts = list(j.legs.filter(void_reason="").order_by("sequence"))
    verify_legs(j, parts)
    main = j.consol
    base = [
        dict(
            index=x.sequence,
            mode=x.mode,
            origin=x.origin,
            destination=x.destination,
            carrier=x.carrier,
            service=x.service,
            reference=x.reference,
            day=str(timezone.localdate(x.depart_at)),
            departure=x.depart_at.isoformat(),
            arrival=x.arrive_at.isoformat(),
        )
        for x in parts
    ]
    if not base:
        base = [
            dict(
                index=1,
                mode=j.mode,
                origin=j.origin,
                destination=j.destination,
                carrier=main.carrier if main else "",
                service=main.voyage if main else "",
                reference=j.booking or j.reference,
                day=str(travel or ""),
            )
        ]
    out = []
    for leg in base:
        ensure(leg["mode"] in NAMES, "请按空运、海运、公路、铁路或内河实际承运段核对申报资料。")
        areas = [c.jurisdiction]
        if leg["mode"] in (Mode.ROAD, Mode.RAIL, Mode.RIVER):
            areas = list(dict.fromkeys([leg["origin"][:2], leg["destination"][:2]]))
        for area in areas:
            local = area if leg["mode"] == Mode.ROAD and area in LOCAL else ""
            out.append(dict(leg, area=area, local=local, part=str(leg["index"]) + "-" + area))
    return out


def worksheet(c, travel=None):
    cargoes = cargo_lines(c.shipment)
    ensure(cargoes, "请先核实本票的危险货物明细与专项依据。")
    parts = route(c, travel)
    ensure(len(cargoes) * len(parts) <= LIMIT, "本次申报核对超出三百行，请复核分段与资料范围。")
    return cargoes, parts


def fields(c, commit=False):
    goods, parts = worksheet(c)
    opts = {
        p["part"]
        + "-"
        + k: f"{p['index']} · {p['area']} · {p['origin']} → {p['destination']} · {g.goods} · {g.sku} · {g.lot} · #{k}"
        for p in parts
        for k, g in goods.items()
    }
    defaults = [
        dict(position=p["part"] + "-" + k, basis=x.clearance_ref)
        for p in parts
        for k, x in goods.items()
    ]
    fields = [
        ref("original", "托运人已复核原件|Reviewed shipper original", PROOFS),
        text("reference", "原件引用及签署方|Original reference and signer", 180),
        day("travel", "首段拟启运日（公司时区）|First dispatch date (office time)"),
        *[proof(LOCAL[i], "local_" + i) for i in sorted({p["local"] for p in parts if p["local"]})],
        lines(
            "records",
            "原件逐项核实|Verify each source entry",
            [
                choice("position", "承运段、地区及货项|Leg, jurisdiction and cargo", opts),
                text("key", "机构对照号|Office reference key", 60),
                text("identifier", "原件编号|Source identifier", 32),
                text("classification", "原件归类|Classification on source", 80),
                text("group", "原件组别，按原件可留空|Source group if shown", 80, False),
                text("invoice", "原始单证页码及行号|Source page and line", 140),
                proof("逐项复核依据|Line evidence", "basis"),
            ],
            lo=len(opts),
            hi=len(opts),
            default=defaults,
        ),
    ]
    if commit:
        fields.extend(
            [
                text("snapshot", "核对版本|Reviewed version", 64, readonly=True),
                proof("委托、核实和申请依据|Mandate and verification"),
            ]
        )
    return fields


def choose(c, parts):
    active = {}
    covered = set()
    modes = {p["mode"] for p in parts}
    rows = CargoEdition.objects.defer("payload").filter(
        workspace_id=c.workspace_id, mode__in=modes, state__in=("active", "withdrawn", "superseded")
    )
    for r in rows:
        covered.add(r.code)
        if r.state == "active":
            active[r.code] = r
    result = {}
    for p in parts:
        code = references.scope(p["mode"], p["area"])
        if code not in covered and not p["local"]:
            code = references.scope(p["mode"])
        version = active.get(code)
        ensure(version, localized("{0} · 请先复核启用适用的授权资料。", code))
        target = date.fromisoformat(p["day"])
        ensure(
            version.as_of <= target <= version.review_by
            and version.as_of <= timezone.localdate() <= version.review_by,
            localized("{0} · 本次核实或运输日期不在资料有效期内。", version.number),
        )
        result[p["part"]] = version
    return result


def capture(c, doc, travel):
    j = c.shipment
    ensure(j.shipper and j.consignee, "请先核实单票的托运人和收货人。")
    ensure(
        doc
        and doc.shipment_id == j.pk
        and doc.workspace_id == c.workspace_id
        and doc.reviewed_by_id
        and not doc.archived_reason,
        "请核实本票已复核的托运人原件。",
    )
    verify_cargo(j)
    goods, segments = worksheet(c, travel)
    ensure(str(travel) == segments[0]["day"], "拟启运日应与首段的公司当地日期一致。")
    editions = choose(c, segments)
    main = j.consol
    facts = {
        "original": [doc.pk, doc.version, doc.number, doc.checksum, doc.reviewed_by_id],
        "travel": str(travel),
        "segments": segments,
        "master": [main.pk, main.mbl, main.voyage, main.carrier, str(main.etd), str(main.eta)]
        if main
        else [],
        "job": [j.hbl, j.reference, j.booking, j.direction, j.direct],
        "parties": [j.number, j.shipper, j.consignee],
        "lines": {
            k: dict(cargo(x), net=str(x.net or ""), marks=x.marks, version=x.version)
            for k, x in goods.items()
        },
        "versions": {
            k: dict(
                id=v.pk,
                number=v.number,
                version=v.version,
                code=v.code,
                edition=v.edition,
                checksum=v.checksum,
                source=v.publisher,
                from_day=str(v.as_of),
                through=str(v.review_by),
            )
            for k, v in editions.items()
        },
    }
    return facts, editions, goods


def current(c, v):
    snapshot = v.facts.get("declaration", {})
    prior = snapshot.get("source")
    if not prior or not v.source_document_id:
        return False
    try:
        now, _, _ = capture(c, v.source_document, date.fromisoformat(prior["travel"]))
        return prior == now
    except (ValidationError, ValueError):
        return False


def structured(c, d):
    ensure_open(c.shipment)
    src, editions, goods = capture(c, d["original"], d["travel"])
    mapping = {r["position"]: r for r in d["records"]}
    locations = [(p["part"], k) for p in src["segments"] for k in goods]
    ensure(
        set(mapping) == {f"{p}-{k}" for p, k in locations}, "请逐段逐项核对，不能重复或遗漏货项。"
    )
    indexes = {e.pk: references.catalog(e) for e in set(editions.values())}
    checks = []
    items = []
    for part, key in locations:
        row = mapping[part + "-" + key]
        edition = editions[part]
        entry = indexes[edition.pk].get(row["key"].upper())
        ensure(entry, localized("{0} · 未找到该对照号，请核实原件和授权版本。", edition.number))
        for field in ("identifier", "classification", "group"):
            ensure(
                row[field] == entry[field],
                localized(
                    "{0} · {1} 的编号、归类或组别与资料不一致，请退回核实。",
                    edition.number,
                    entry["key"],
                ),
            )
        checks.append(
            dict(part=part, line=key, entry=entry, invoice=row["invoice"], evidence=row["basis"])
        )
        items.append(
            dict(
                goods=cargo(goods[key]),
                invoice=row["invoice"],
                criterion=part + " · " + entry["key"],
                evidence=row["basis"],
            )
        )
    return (
        {
            "source": src,
            "reference": d["reference"],
            "regional": {k[6:]: v for k, v in d.items() if k.startswith("local_")},
            "records": checks,
        },
        items,
        editions,
    )


def signature(c, data):
    return canonical_digest(
        c.pk, c.version, c.jurisdiction, c.scheme, shipment_facts(c.shipment), data
    )


def sections(data):
    src = data["source"]
    main = src["master"]
    number, shipper, consignee = src["parties"]
    facts = group(
        "托运声明及资料|Shipper evidence",
        [
            ("单票|Job", number),
            ("托运人|Shipper", shipper),
            ("收货人|Consignee", consignee),
            ("主单|Master", main[1] if main else ""),
            ("分单|House", src["job"][0]),
            ("原件|Source", src["original"][2]),
            ("签署与引用|Signature reference", data["reference"]),
            ("拟启运日|First dispatch", src["travel"]),
            ("原件 SHA-256|Source SHA-256", src["original"][3]),
        ],
    )
    pages = []
    for leg in src["segments"]:
        part = leg["part"]
        edition = src["versions"][part]
        scope = group(
            NAMES[leg["mode"]],
            [
                (
                    "承运段|Leg",
                    str(leg["index"]) + " · " + leg["origin"] + " → " + leg["destination"],
                ),
                ("适用地区|Jurisdiction", leg["area"]),
                ("启运日|Dispatch", leg["day"]),
                ("承运人|Carrier", leg["carrier"]),
                ("班次|Service", leg["service"]),
                ("承运引用|Reference", leg["reference"]),
                (
                    "核实版本|Edition",
                    edition["number"] + " · " + edition["code"] + " · " + edition["edition"],
                ),
                ("来源|Source", edition["source"]),
                ("复核至|Reviewed through", edition["through"]),
                *([(LOCAL[leg["local"]], data["regional"][leg["local"]])] if leg["local"] else []),
            ],
        )
        rows = []
        volumes = []
        proof = []
        for x in data["records"]:
            if x["part"] != part:
                continue
            entry = x["entry"]
            g = src["lines"][x["line"]]
            rows.append(
                [
                    g["sku"] or x["line"],
                    entry["identifier"],
                    entry["name"],
                    entry["classification"],
                    entry["group"],
                ]
            )
            volumes.append(
                [
                    g["sku"] or x["line"],
                    g["marks"],
                    str(g["packages"]) + " " + g["package_type"],
                    g["weight"],
                    g["net"],
                ]
            )
            proof.append(
                [
                    g["sku"] or x["line"],
                    g["goods"],
                    g["lot"],
                    entry["key"],
                    entry["source"],
                    x["invoice"],
                    x["evidence"],
                ]
            )
        pages.append(
            (
                leg,
                [
                    scope,
                    table(
                        "声明货项|Declared items",
                        [
                            "SKU",
                            "编号|ID",
                            "核对名称|Designation",
                            "归类|Class",
                            "组别|Group",
                        ],
                        rows,
                    ),
                    table(
                        "包装与重量|Packages and weights",
                        [
                            "SKU",
                            "唛头|Marks",
                            "包装|Packages",
                            "毛重 kg|Gross kg",
                            "净重 kg|Net kg",
                        ],
                        volumes,
                    ),
                    table(
                        "逐项依据|Line evidence",
                        [
                            "SKU",
                            "货项|Goods",
                            "批次|Lot",
                            "对照号|Key",
                            "资料位置|Source",
                            "原件行|Original line",
                            "核实依据|Evidence",
                        ],
                        proof,
                    ),
                ],
            )
        )
    return facts, pages


def summary(data):
    facts, pages = sections(data)
    return [facts, *[section for _, grouped in pages for section in grouped]]


def previews(c, d):
    data, _, _ = structured(c, d)
    values = {k: v for k, v in d.items() if k != "original"}
    values.update(snapshot=signature(c, data), original=d["original"].pk, travel=str(d["travel"]))
    return suggestions(
        "prepare-declaration",
        [
            option(
                "核对各段声明资料|Review declaration by leg",
                "请依据原件核实归类与适用地区。|Confirm classifications and jurisdictions from the original.",
                values,
                summary(data),
            )
        ],
        "仅比对已录入的编号与授权资料，不作归类、签发或放行决定。|Checks submitted references. Classification, issuance and release need separate authorization.",
    )


def prepare(board, c, d):
    from .certificates import transition

    data, items, editions = structured(c, d)
    if signature(c, data) != d["snapshot"]:
        raise Conflict("资料版本、行程或货物已有变化，请重新核对。")
    v = board.add(
        CertificateVersion,
        certificate=c,
        revision=c.revision + 1,
        author=board.req.member,
        source_document=d["original"],
        items=items,
        authority=d["evidence"],
        facts=dict(
            shipment=shipment_facts(c.shipment),
            country=c.country,
            scheme=c.scheme,
            applicant=c.applicant,
            declaration=data,
        ),
    )
    v.catalogues.set(set(editions.values()))
    transition(board, c, "review", d["evidence"], revision=v.revision)


def copies(c, v):
    if c.state not in ("ready", "sent", "received", "verified") or not v.reviewer_id:
        return []
    facts, pages = sections(v.facts["declaration"])
    base = dict(
        code=f"{c.number} R{v.revision}",
        footer=pair(
            "经办核对稿 · 未签发 · 需另核适用版本及正式文件|Working copy only · Unsigned · Check edition and issued originals"
        ),
    )
    result = []
    if len(pages) > 1:
        result.append(
            dict(
                base,
                title=pair("分段及联运声明汇总|Multimodal declaration summary"),
                sections=[facts, *[s for _, rows in pages for s in rows]],
            )
        )
    for leg, rows in pages:
        result.append(
            dict(
                base,
                title=[t + " · " + leg["part"] for t in pair(NAMES[leg["mode"]])],
                sections=[facts, *rows],
            )
        )
    return result


def affected(req, query, trigger):
    from .service import invalidate

    rows = (
        query.filter(
            workspace=req.workspace,
            kind=KIND,
            state__in=("review", "ready", "sent", "received", "verified"),
        )
        .exclude(shipment__stage__in=(Stage.CLOSED, Stage.CANCELLED))
        .select_related("shipment")
        .distinct()
    )
    for c in rows:
        from .common import fresh

        if fresh(c):
            continue
        before = c.state
        revise(c, state="change" if before in ("review", "ready") else "recheck")
        record_event(req, c, "needs_correction", prior=before, source=trigger)
        resolve_action(req, cert_path(c), "cert", trigger)
        request_action(
            req,
            cert_path(c),
            "cert",
            "复查申报资料 · " + c.number,
            trigger,
            shipment=c.shipment,
            due=c.required_by,
        )
        for item in (
            c.deliverables.select_related("dossier")
            .exclude(state="void")
            .exclude(dossier__state="void")
        ):
            invalidate(req, item.dossier, trigger, {item.pk})


def on_edition(req, r):
    affected(
        req,
        Certificate.objects.filter(versions__catalogues=r, versions__revision=F("revision")),
        r.number,
    )


def on_scope(req, edition):
    # The first approval of a regional edition can displace a global reference.
    global_uses = Certificate.objects.filter(
        versions__catalogues__code=references.scope(edition.mode),
        versions__revision=F("revision"),
    )
    affected(req, global_uses, edition.number)


def on_document(req, d):
    affected(
        req,
        Certificate.objects.filter(versions__source_document=d, versions__revision=F("revision")),
        d.number,
    )


def on_master(req, consol):
    affected(req, Certificate.objects.filter(shipment__consol=consol), consol.number)


def on_job(req, j):
    affected(req, j.trade_certificates.all(), j.number)


def checkpoint(job, when, *, depart=False):
    """Use contractual gates only. A later receipt cannot satisfy an earlier hand-off."""
    from .service import check

    gates = [Stage.BOOKED, Stage.LOADED]
    if depart:
        gates.append(Stage.DEPARTED)
    pending = job.dossiers.filter(gate__in=gates, items__kind=KIND).exclude(state="void").distinct()
    for packet in pending:
        active = packet.items.filter(kind=KIND).exclude(state="void")
        if not active.exists():
            continue
        ensure(
            packet.state == "complete"
            and all(
                i.state == "accepted" and i.received_at and i.received_at <= when for i in active
            ),
            localized("{0} · 请先核实危险货物声明的约定回执及交接时刻。", packet.number),
        )
        check(packet, timezone.localdate(when))
