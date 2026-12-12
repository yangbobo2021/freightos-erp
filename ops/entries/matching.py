# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local invoice-to-cargo alignment with abstention and replayable source evidence."""

import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal

from rapidfuzz.fuzz import ratio, token_sort_ratio

from ..boards.freight import amount_text, canonical_digest, ensure
from ..dossiers.common import cargo
from ..regions import master_data
from ..tariff.models import CodeBinding
from .models import EntryItem
from .reading import extract

MODEL = "Portfold invoice alignment 1"


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def used(e, replace=None):
    return (
        EntryItem.objects.filter(
            invoice__entry__shipment=e.shipment,
            invoice__entry__jurisdiction=e.jurisdiction,
            invoice__entry__flow=e.flow,
            invoice__void_reason="",
        )
        .exclude(invoice__entry__state="void")
        .exclude(invoice=replace)
    )


def available(e, replace=None):
    items = {x.pk: x for x in e.shipment.cargo_lines.filter(void_reason="").order_by("pk")}
    ensure(len(items) <= 3000, "此票请先按申报批次划分范围。")
    free = {pk: dict(packages=x.packages, gross=x.weight, price=x.value) for pk, x in items.items()}
    for line in used(e, replace).select_related("invoice"):
        if line.cargo_id not in items:
            continue
        pk = line.cargo_id
        if line.invoice.entry_id != e.pk:
            free.pop(pk, None)
            continue
        if pk in free:
            v = free[pk]
            v["packages"] -= line.packages
            v["gross"] -= line.gross
            if v["price"] is not None:
                v["price"] = (
                    v["price"] - line.price if items[pk].currency == line.invoice.currency else None
                )
    return [(items[k], v) for k, v in free.items() if v["gross"] > 0 and v["packages"] >= 0]


def bindings(e):
    return CodeBinding.objects.filter(
        cargo__shipment=e.shipment,
        superseded="",
        classification__jurisdiction=e.jurisdiction,
        classification__flow=e.flow,
    ).select_related(
        "classification__item__book", "classification__owner", "classification__product", "cargo"
    )


def evidence(e, entries, doc):
    # A confirmed item can supply a unit label. It cannot supply the current quantity or value.
    skus = {g.sku for g, _ in entries if g.sku}
    related = (
        EntryItem.objects.filter(
            invoice__entry__shipment__customer=e.shipment.customer,
            invoice__entry__jurisdiction=e.jurisdiction,
            invoice__entry__flow=e.flow,
            invoice__entry__state__in=["approved", "sent", "accepted", "released"],
            invoice__void_reason="",
            cargo__sku__in=skus,
        )
        .exclude(invoice__entry=e)
        .select_related("invoice__entry", "cargo")
        .order_by("-pk")[:2000]
    )
    examples = defaultdict(list)
    for x in related:
        k = (x.cargo.sku, x.cargo.country, x.cargo.category)
        if len(examples[k]) < 7:
            examples[k].append([x.unit, x.invoice.entry.number, x.invoice.entry.revision])
    books = {x.cargo_id: x for x in bindings(e)}
    signals = {}
    for g, v in entries:
        b = books.get(g.pk)
        matches = examples.get((g.sku, g.country, g.category), [])
        signals[g.pk] = dict(
            cargo=cargo(g),
            version=g.version,
            currency=g.currency,
            remaining={k: amount_text(n) for k, n in v.items()},
            binding=b.pk if b else None,
            code=b.classification.item.code if b else "",
            verified=bool(
                b and b.classification.state == "active" and b.cargo_version == g.version
            ),
            units=matches,
        )
    return signals


def score(data, g, v):
    same = 0
    reasons = []
    if data.get("sku") and g.sku:
        if normalize(data["sku"]) != normalize(g.sku):
            return (0, [])
        same += 65
        reasons.append("sku")
    if data.get("lot") and g.lot:
        if normalize(data["lot"]) != normalize(g.lot):
            return (0, [])
        same += 24
        reasons.append("lot")
    if desc := data.get("description"):
        a, b = normalize(desc)[:240], normalize(g.goods)
        similarity = max(ratio(a, b), token_sort_ratio(a, b))
        if similarity >= 62:
            same += round(45 * similarity / 100)
            reasons.append("words")
    for k, points in (("gross", 16), ("price", 13), ("packages", 6)):
        if data.get(k) and Decimal(data[k]) == v[k]:
            same += points
            reasons.append(k)
    if "sku" not in reasons and "words" not in reasons:
        return (0, [])
    return same, reasons


def align(rows, entries):
    # Keep unique, high-margin matches. Repeated SKU rows may share cargo.
    all_ids = []
    details = []
    for data in rows:
        scored = [(*score(data, g, v), g.pk) for g, v in entries]
        scored = sorted([p for p in scored if p[0]], key=lambda t: (-t[0], t[2]))[:3]
        ok = bool(
            scored and scored[0][0] >= 39 and (len(scored) < 2 or scored[0][0] - scored[1][0] >= 10)
        )
        pk = scored[0][-1] if ok else None
        all_ids.append(pk)
        details.append(
            dict(
                line=data.get("source_line"),
                cargo=pk,
                candidates=[dict(cargo=i, score=s, matched=m) for s, m, i in scored],
            )
        )
    return all_ids, details


def prepare(e, doc, replace=None):
    data = extract(doc.text)
    entries = available(e, replace)
    signals = evidence(e, entries, doc)
    data["model"] = MODEL
    data["document"] = [doc.pk, doc.version, doc.checksum]
    data["replace"] = replace.pk if replace else None
    data["entries"] = signals
    rows = data["rows"]
    if rows:
        selected, data["matches"] = align(rows, entries)
    else:
        ensure(len(entries) <= 200, "发票中未识别到明细，请手工指定本次申报货项。")
        selected = [x.pk for x, v in entries]
        rows = [{} for x in entries]
        data["matches"] = [dict(line=None, cargo=pk, candidates=[]) for pk in selected]
        data["issues"].append([0, "manual"])
    head = data["header"].copy()
    codes = {signals[pk]["currency"] for pk in selected if pk and signals[pk]["currency"]}
    if not head.get("currency") and len(codes) == 1:
        head["currency"] = next(iter(codes))
    if head.get("currency") not in master_data()["currencies"]:
        head.pop("currency", None)
    multiplicity = Counter(selected)
    lines = []
    for i, (pk, row) in enumerate(zip(selected, rows, strict=True), 1):
        chosen = signals.get(pk)
        values = {
            k: v
            for k, v in row.items()
            if k
            in ("position", "description", "unit", "quantity", "packages", "net", "gross", "price")
        }
        values.setdefault("position", i)
        values.setdefault("method", "transaction" if e.flow == "import" else "export")
        if chosen:
            values["cargo"] = pk
            goods = chosen["cargo"]
            left = chosen["remaining"]
            values.setdefault("description", goods["goods"])
            if multiplicity[pk] == 1:
                values.setdefault("gross", left["gross"])
                values.setdefault("packages", left["packages"])
                if (
                    left["price"]
                    and chosen["currency"] == head.get("currency")
                    and Decimal(left["price"]) > 0
                ):
                    values.setdefault("price", left["price"])
            hist = chosen["units"]
            if hist and len({x[0] for x in hist}) == 1:
                values.setdefault("unit", hist[0][0])
            for attr, value in (("country", goods["country"]), ("hs", chosen["code"])):
                if row.get(attr) and value and row[attr].replace(".", "").upper() != value:
                    data["issues"].append([row.get("source_line", 0), attr])
            if not chosen["verified"]:
                data["issues"].append([row.get("source_line", 0), "classification"])
        lines.append(values)
    if lines and all(x.get("price") for x in lines):
        prices = sum(Decimal(x["price"]) for x in lines)
        if head.get("total") and prices != Decimal(head["total"]):
            data["issues"].append([0, "balance"])
        if "total" not in head and not any(k == "conflict:total" for i, k in data["issues"]):
            head["total"] = amount_text(prices)
    args = dict(head, items=lines, document=doc.pk, replaced=replace.pk if replace else None)
    data["suggested"] = args
    token = canonical_digest(e.pk, e.version, data)
    return data, dict(args, snapshot=token)


def changed(report, d):
    expected = report["suggested"]
    if len(expected["items"]) != len(d["items"]):
        return True
    for a, b in [(expected, d), *zip(expected["items"], d["items"], strict=True)]:
        for k in a.keys() & b.keys() - {"items"}:
            actual = b[k]
            if hasattr(actual, "pk"):
                actual = actual.pk
            if a[k] not in (None, ""):
                if isinstance(actual, (int, Decimal)):
                    if Decimal(str(a[k])) != actual:
                        return True
                elif normalize(str(actual)) != normalize(str(a[k])):
                    return True
    return False
