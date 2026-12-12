# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local values are paired with the original invoice item ID, never matched by row order."""

from collections import Counter, defaultdict

from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..boards.base import group, option, suggestions, table
from ..boards.forms import Lookup, choice, code, day, lines, number, proof, ref, text
from ..boards.freight import canonical_digest, country, ensure
from ..entries.validation import plain
from ..models import Document
from . import policy as rules
from .models import Filing

DOC = Lookup(
    Document,
    ("number", "filename"),
    lambda x: x.number + " · " + x.filename,
    lambda q, req, f: (
        q.filter(shipment_id=f.entry.shipment_id, reviewed_by__isnull=False, archived_reason="")
        .exclude(kind="invoice")
        .defer("data", "text")
    ),
)


def items(v):
    return {str(x["id"]): (inv, x) for inv in v.payload["invoices"] for x in inv["items"]}


def name(inv, x):
    return f"{inv['reference']} · {x['position']} · {x['sku']} · {x['code']}"


def matches(spec, x=None):
    when = spec["condition"]
    return when == "always" or (
        x is not None and when in ("permit", "preference") and bool(x.get(when))
    )


def field(s):
    key = "v_" + s["key"]
    title = s["zh"] + "|" + s["en"]
    kw = {"required": matches(s)}
    if s["condition"] in ("permit", "preference"):
        kw["hint"] = rules.CONDITIONS[s["condition"]]
    kind = s["kind"]
    if s["allowed"]:
        return choice(key, title, {x: x for x in rules.choices(s)}, **kw)
    if kind == "country":
        return country(key, title, **kw)
    if kind == "date":
        return day(key, title, **kw)
    if kind == "quantity":
        return number(key, title, **kw)
    return (code if kind == "code" else text)(key, title, s["length"], **kw)


def subset(f, level):
    return [x for x in f.profile.fields if x["scope"] == level]


def fields(f):
    by_line = subset(f, "item")
    goods = items(f.revision)
    rows = (
        [
            lines(
                "goods",
                "逐行补充|Local details per item",
                [
                    choice(
                        "line",
                        "申报行|Declared item",
                        {k: [name(*v)] * 2 for k, v in goods.items()},
                    ),
                    *(field(s) for s in by_line),
                ],
                lo=len(goods),
                hi=len(goods),
                default=[dict(line=k) for k in goods],
            )
        ]
        if by_line
        else []
    )
    return [
        *[field(x) for x in subset(f, "header")],
        *rows,
        lines(
            "documents",
            "补充单证|Supporting documents",
            [
                ref("document", "本票已核单证|Reviewed document", DOC),
                text("purpose", "用途|Purpose", 140),
            ],
            lo=0,
            hi=80,
        ),
        text("snapshot", "匹配版本|Proposal version", 64, False, readonly=True),
        text("correction", "调整依据|Adjustment basis", 300, False),
        proof("当地资料及交接范围已核实|Local data and hand-off scope verified"),
    ]


def history(f):
    """Count prior filed outcomes within one approved profile and one customer."""
    h = defaultdict(Counter)
    traces = []
    past = (
        Filing.objects.filter(
            profile=f.profile,
            entry__shipment__customer_id=f.entry.shipment.customer_id,
            entry__party_id_code=f.entry.party_id_code,
            entry__declarant_id_code=f.entry.declarant_id_code,
            entry__shipment__mode=f.entry.shipment.mode,
            state="cleared",
            workspace=f.workspace_id,
        )
        .select_related("revision")
        .order_by("-cleared_at", "-id")[:60]
    )
    for previous in past:
        if canonical_digest(previous.payload) != previous.digest:
            continue
        traces.append(previous.number)
        data = previous.payload["local"]
        for k, val in data["header"].items():
            if val:
                h[(k,)][val] += 1
        old = items(previous.revision)
        for line, row in data["goods"].items():
            x = old[line][1]
            for k, val in row.items():
                if val:
                    h[(k, x["code"], x["origin"], x["sku"])][val] += 1
    return h, traces


def initial(f):
    e = f.entry
    h, prior = history(f)
    sources = []

    def values(specs, inv=None, x=None):
        proposal = {}
        for s in specs:
            k = s["key"]
            source = s["source"]
            if not source or s["condition"] in ("preference", "permit") and not matches(s, x):
                continue
            basis = rules.SOURCES[source]
            if source == "history":
                counts = h[(k, x["code"], x["origin"], x["sku"]) if x else (k,)]
                if not counts:
                    continue
                winner, n = counts.most_common(1)[0]
                if n * 2 <= sum(counts.values()):
                    continue
                value = winner
                basis = f"{n}/{sum(counts.values())} 已清关|{n}/{sum(counts.values())} cleared"
            elif x is not None:
                value = {
                    "procedure": x["procedure"] or e.procedure,
                    "country": x["origin"],
                    "permit": (x["permit"] or {}).get("reference", ""),
                    "invoice": inv["reference"],
                }.get(source, x.get(source))
            else:
                value = {
                    "entry": e.number,
                    "origin": e.shipment.origin[:2],
                    "destination": e.shipment.destination[:2],
                }.get(source, getattr(e, source, ""))
            if not value:
                continue
            try:
                value = plain(field(s).validate(None, None, value))
            except ValidationError:
                continue
            if s["kind"] == "digits" and not (value.isascii() and value.isdigit()):
                continue
            proposal["v_" + k] = value
            sources.append([name(inv, x) if x else e.number, k, value, basis])
        return proposal

    proposed = values(subset(f, "header"))
    if spec := subset(f, "item"):
        proposed["goods"] = [
            dict(line=key, **values(spec, inv, x)) for key, (inv, x) in items(f.revision).items()
        ]
    files = []
    docs = []
    for doc in f.profile.documents:
        kind = doc["kind"]
        possibles = list(
            e.shipment.documents.filter(kind=kind, archived_reason="", reviewed_by__isnull=False)
            .defer("data", "text")
            .order_by("id")[:2]
        )
        if len(possibles) == 1:
            r = possibles[0]
            docs.append(dict(document=r.pk, purpose=rules.DOCS[kind].split("|")[0]))
            files.append((r.pk, r.version, r.checksum))
    proposed["documents"] = docs
    token = canonical_digest(f.profile.digest, f.revision.digest, sources, proposed, prior, files)
    return {"snapshot": token, "sources": sources, "prior": prior, "proposed": proposed}


def preview(f):
    data = initial(f)
    docs = f.profile.documents
    return suggestions(
        "complete",
        [
            option(
                f.profile.code + " · " + f.profile.edition,
                "仅预填本票与同一主体既往清关依据。需逐项核对。|Verify values suggested from this job or prior clearance for this party.",
                dict(data["proposed"], snapshot=data["snapshot"]),
                [
                    table(
                        "预填依据|Prefill evidence",
                        ["申报行|Line", "字段|Field", "候选|Value", "来源|Source"],
                        [[i, k, v, {"value": s.split("|")}] for i, k, v, s in data["sources"]],
                    ),
                    group(
                        "覆盖范围|Scope",
                        [
                            ("规则|Rule", f.profile.authority),
                            ("参考交接|Prior filings", " · ".join(data["prior"][:10])),
                            (
                                "补充单证|Supporting documents",
                                " · ".join(rules.DOCS[d["kind"]].split("|")[0] for d in docs),
                            ),
                        ],
                    ),
                ],
            )
        ],
    )


def normalized(specs, values, x=None):
    result = {}
    for s in specs:
        key = s["key"]
        v = plain(values["v_" + key])
        if not v:
            ensure(not matches(s, x), s["zh"] + " · 缺少必填资料。")
        elif s["kind"] == "digits":
            ensure(v.isascii() and v.isdigit(), s["zh"] + " · 请仅填写数字。")
        result[key] = v or ""
    return result


def changes(proposed, submitted):
    def shrink(data):
        result = {k: plain(v) for k, v in data.items() if k.startswith("v_") and v}
        for r in data.get("goods", []):
            for k, v in r.items():
                if k != "line" and v:
                    result[r["line"] + "." + k] = plain(v)
        for r in data.get("documents", []):
            doc = r["document"]
            result["doc." + str(getattr(doc, "pk", doc))] = True
        return result

    actual = shrink(submitted)
    return [k for k, v in shrink(proposed).items() if actual.get(k) != v]


def normalize(f, d):
    current = {}
    if d["snapshot"]:
        current = initial(f)
        if current["snapshot"] != d["snapshot"]:
            raise Conflict("申报、依据或参考交接已变化，请重新匹配。")
        current["changed"] = changes(current["proposed"], d)
        ensure(not current["changed"] or d["correction"], "请说明调整预填内容的依据。")
    lines = {}
    if spec := subset(f, "item"):
        original = items(f.revision)
        for row in d["goods"]:
            key = row["line"]
            ensure(key not in lines, "重复申报行。")
            lines[key] = normalized(spec, row, original[key][1])
        ensure(set(lines) == set(original), "请覆盖所有申报行。")
    return {"header": normalized(subset(f, "header"), d), "goods": lines}, current
