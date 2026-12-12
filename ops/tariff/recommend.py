# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank current schedule entries using BM25 plus independently approved local examples."""

import math
import re
import unicodedata
from array import array
from collections import Counter, defaultdict
from functools import lru_cache

from django.db.models import Q

from ..boards.freight import canonical_digest, ensure
from .models import Classification, TariffBook, TariffItem

MODEL = "PF classification · BM25 + kNN 1"
STOP = set(
    "the other others for and within article articles product products made from this that of by or not to with without including similar goods use generic 其他 其它 制品 产品 用于".split()
)
KEYS = ("name", "material", "purpose", "features")


def tokens(value):
    text = unicodedata.normalize("NFKD", value.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = []
    for match in re.finditer(r"([\u3400-\u9fff]+)|([^\W_\u3400-\u9fff]+)", text):
        cjk, word = match.groups()
        if cjk:
            words.extend(cjk[i : i + 2] for i in range(len(cjk) - 1))
        elif len(word) > 1 and word not in STOP and not word.isdigit():
            words.append(
                word[:-1]
                if word.isascii()
                and word.endswith("s")
                and not word.endswith(("ss", "us", "is"))
                and len(word) > 4
                else word
            )
    return Counter(s for s in words if s not in STOP)


def bag(row):
    return tokens(
        " ".join([row["name"]] * 3 + [row["material"], row["purpose"]] * 2 + [row["features"]])
    )


@lru_cache(maxsize=2)
def index(ws, book, checksum):
    docs = []
    postings = defaultdict(lambda: array("I"))
    q = (
        TariffItem.objects.filter(
            workspace_id=ws, book_id=book, book__checksum=checksum, usable=True
        )
        .values_list("pk", "description", "hierarchy")
        .order_by("pk")
    )
    for pk, name, parents in q.iterator(chunk_size=800):
        vec = tokens(name + " " + name + " " + name + " " + parents)
        n = len(docs)
        docs.append((pk, sum(vec.values())))
        for word, weight in vec.items():
            postings[word].extend((n, weight))
    return docs, postings, sum(d[1] for d in docs) / (len(docs) or 1) or 1


def rank_book(book, query, title):
    docs, postings, mean = index(book.workspace_id, book.pk, book.checksum)
    scores = Counter()
    matched = defaultdict(list)
    for word, importance in query.items():
        postings_for_word = postings.get(word)
        if not postings_for_word:
            continue
        f = len(postings_for_word) // 2
        relevance = math.log(1 + (len(docs) - f + 0.5) / (f + 0.5))
        for offset in range(0, len(postings_for_word), 2):
            i, tf = postings_for_word[offset : offset + 2]
            scaled = 1.3 * (0.30 + 0.70 * docs[i][1] / mean)
            scores[i] += relevance * (tf * 2.3) / (tf + scaled) * math.log1p(importance)
            matched[i].append(word)
    if not scores:
        return []
    best = max(scores.values())
    candidates = []
    for i, score in scores.most_common(80):
        overlap = matched[i]
        # Do not infer a tariff from a generic material alone.
        if not (title.intersection(overlap) or len(overlap) >= 3):
            continue
        support = min(1, len(overlap) / max(2, len(title)))
        strength = round(50 * score / best * (0.4 + 0.6 * support), 3)
        candidates.append((docs[i][0], strength, sorted(overlap)[:12]))
    return candidates


def neighbours(d, query, classes):
    examples = [bag({k: getattr(c, k) for k in KEYS}) for c in classes]
    freq = Counter(w for v in [query, *examples] for w in v)

    def weights(vector):
        values = {
            word: (1 + math.log(n)) * (1 + math.log((2 + len(classes)) / (1 + freq[word])))
            for word, n in vector.items()
        }
        size = math.sqrt(sum(v * v for v in values.values())) or 1
        return {key: v / size for key, v in values.items()}

    target = weights(query)
    result = []
    for c, vec in zip(classes, examples, strict=True):
        overlap = query.keys() & vec.keys()
        exact = c.sku == d["sku"] and c.origin == d["origin"]
        if not exact and len(overlap) < 2:
            continue
        normalized = weights(vec)
        similarity = sum(target[w] * normalized[w] for w in sorted(overlap))
        if not exact and similarity < 0.38:
            continue
        result.append((round(similarity, 4), c, exact, sorted(overlap)[:10]))
    return sorted(result, key=lambda v: (not v[2], -v[0], -v[1].pk))[:12]


def current(d):
    return Classification.objects.filter(
        owner=d["owner"],
        sku=d["sku"],
        origin=d["origin"],
        jurisdiction=d["jurisdiction"],
        flow=d["flow"],
        state="active",
    ).first()


def verify_profile(d):
    owner = d["owner"]
    product = d.get("product")
    if product:
        ensure(
            product.owner_id == owner.pk
            and product.sku == d["sku"]
            and product.category == d["category"]
            and product.country == d["origin"]
            and product.state == "active",
            "所选商品的货主、SKU、原产地、货类或启用状态不符。",
        )
    ensure(owner.active, "客户已停用。")


def recommend(d):
    verify_profile(d)
    ws = d["owner"].workspace_id
    at = d["valid_from"]
    query = bag(d)
    title = set(tokens(d["name"]))
    schedules = list(
        TariffBook.objects.filter(
            workspace_id=ws,
            state="active",
            jurisdiction=d["jurisdiction"],
            flow=d["flow"],
            valid_from__lte=at,
            valid_until__gte=at,
        ).order_by("pk")
    )
    approved = (
        Classification.objects.filter(
            owner=d["owner"],
            state="active",
            valid_from__lte=at,
            valid_until__gte=at,
            item__book__state="active",
            category=d["category"],
        )
        .filter(Q(product__isnull=True) | Q(product__state="active"))
        .select_related("item__book")
    )
    peers = list(
        approved.filter(jurisdiction=d["jurisdiction"], flow=d["flow"]).order_by(
            "-approved_at", "-pk"
        )[:1500]
    )
    prior = current(d)
    if prior and prior not in peers and approved.filter(pk=prior.pk).exists():
        peers.append(prior)
    other = list(
        approved.filter(sku=d["sku"], origin=d["origin"])
        .exclude(jurisdiction=d["jurisdiction"], flow=d["flow"])
        .order_by("jurisdiction", "flow")[:60]
    )
    scores = Counter()
    words = {}
    history = defaultdict(list)
    for b in schedules:
        for pk, weight, terms in rank_book(b, query, title):
            scores[pk] += weight
            words[pk] = terms
    for sim, c, exact, overlap in neighbours(d, query, peers):
        hist = history[c.item_id]
        if len(hist) >= 4:
            continue
        scores[c.item_id] += (64 * sim + (45 if exact else 0)) / (1 + len(hist))
        hist.append(
            dict(
                id=c.pk,
                number=c.number,
                sku=c.sku,
                agreement=round(sim * 100),
                matched=overlap,
                corrected=bool(c.correction),
                exact=exact,
            )
        )
    ids = sorted(scores, key=lambda k: (-scores[k], k))[:5]
    items = (
        TariffItem.objects.filter(workspace_id=ws, book__in=schedules)
        .select_related("book")
        .in_bulk(ids)
    )
    ranking = [
        dict(
            id=i,
            code=items[i].code,
            book=items[i].book.number,
            score=round(scores[i], 2),
            words=words.get(i, []),
            history=history.get(i, []),
        )
        for i in ids
        if i in items
    ]
    differences = [
        dict(id=c.pk, number=c.number, jurisdiction=c.jurisdiction, flow=c.flow, code=c.item.code)
        for c in other
    ]
    report = dict(
        model=MODEL,
        ranking=ranking,
        peers=differences,
        examples=len(peers),
        sources=[b.number for b in schedules],
    )
    attrs = {
        k: d[k] for k in (*KEYS, "sku", "category", "origin", "jurisdiction", "flow", "valid_from")
    }
    token = canonical_digest(
        report,
        attrs,
        d["owner"].pk,
        d["owner"].version,
        (d["product"].pk, d["product"].version) if d.get("product") else None,
        [(b.pk, b.version, b.checksum) for b in schedules],
        prior.pk if prior else None,
    )
    return report, items, token
