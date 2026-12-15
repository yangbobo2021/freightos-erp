# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Lexical similarity. Plain text and examples in, scores and shared tokens out."""

import math
import re
import unicodedata
from collections import Counter


def tokenize(text):
    words = []
    for word in re.findall(
        r"[a-z]{2,}|[\u3400-\u9fff]{2,}", unicodedata.normalize("NFKC", text.lower())
    ):
        if word.isascii():
            words.append(word)
        else:
            words.extend(word[i : i + 2] for i in range(len(word) - 1))
    return Counter(words)


def classify(text, examples, fallback):
    """Compare the user's instruction to example utterances using TF-IDF cosine similarity."""
    supported = []
    query = tokenize(text[:4096])
    corpus = [(strategy, tokenize(doc)) for strategy, docs in examples.items() for doc in docs]
    count = Counter(token for _, bag in corpus for token in bag)

    def vector(bag):
        raw = {
            k: math.log(1 + n) * math.log(1 + len(corpus) / count[k])
            for k, n in bag.items()
            if k in count
        }
        norm = math.sqrt(sum(v * v for v in raw.values())) or 1
        return {k: v / norm for k, v in raw.items()}

    target = vector(query)
    for key, bag in corpus:
        v = vector(bag)
        score = sum(w * target.get(k, 0) for k, w in v.items())
        if score:
            supported.append((round(score, 4), key, sorted(v.keys() & target.keys())))
    supported.sort(reverse=True)
    if not supported or supported[0][0] < 0.11:
        return fallback, []
    if (
        len(supported) > 1
        and supported[0][1] != supported[1][1]
        and supported[0][0] - supported[1][0] < 0.06
    ):
        return fallback, sorted(set(supported[0][2] + supported[1][2]))
    return supported[0][1], supported[0][2]
