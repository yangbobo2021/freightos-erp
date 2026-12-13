# SPDX-FileCopyrightText: 2026 yangbobo2021
"""File integrity and name retrieval. Matches are review prompts, never legal decisions."""

import csv
import gzip
import hashlib
import io
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from math import floor

from django.utils import timezone
from rapidfuzz import fuzz, process
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..localization import message as localized
from .models import ListArchive, ScreeningList

CSL = "https://data.trade.gov/downloadable_consolidated_screening_list/v1/consolidated.csv"
CSL_CODE = "US-CSL"
LIMIT = 64 * 1024 * 1024
MANUAL = ("agency", "id", "name", "aliases", "addresses", "programs", "reference")
CSL_KEYS = ("source", "_id", "name", "alt_names", "addresses", "programs", "source_information_url")
KINDS = {"name": "名称|Name", "alias": "别名|Alias"}


def parse(raw, fmt):
    ensure(0 < len(raw) <= LIMIT and b"\x00" not in raw, "名单为空、格式异常或超过 64 MiB。")
    try:
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        keys = CSL_KEYS if fmt == "csl" else MANUAL
        if fmt == "csl":
            ensure(raw.endswith((b"\r", b"\n")), "官方名单缺少末行终止符，请复核文件是否完整。")
        fields = rows.fieldnames or []
        ensure(
            len(fields) == len(set(fields)) and set(keys) <= set(fields),
            "CSV 表头有误，请检查字段与来源。",
        )
        if fmt != "csl":
            ensure(set(keys) == set(fields), "请使用指定列，避免遗漏其他数据。")
        seen = set()
        for n, r in enumerate(rows, 2):
            ensure(n <= 100001, "每次最多核验 100,000 条。")
            ensure(
                None not in r and all(v is not None for v in r.values()),
                localized("第 {0} 条列数不一致。", n),
            )
            a, k, name, alt, address, program, reference = [r[x].strip() for x in keys]
            ensure(a and k and name, localized("第 {0} 条缺少机构、来源编号或名称。", n))
            ensure((a, k) not in seen, localized("第 {0} 条机构和编号重复。", n))
            if fmt == "csl":
                ensure(
                    re.fullmatch(r"https://[^/\s]+(?:/\S*)?", reference),
                    localized("第 {0} 条缺少来源链接。", n),
                )
            ensure(fold(name), localized("第 {0} 条缺少可检索名称。", n))
            seen.add((a, k))
            aliases = tuple(dict.fromkeys(x.strip() for x in alt.split(";") if x.strip()))
            ensure(
                len(aliases) <= 500
                and max(map(len, [a, k, name, *aliases])) <= 1000
                and max(len(reference), len(address), len(program)) <= 6000,
                localized("第 {0} 条字段过长。", n),
            )
            yield dict(
                agency=a,
                key=k,
                name=name,
                aliases=aliases,
                address=address,
                program=program,
                reference=reference,
            )
        ensure(seen, "请至少导入一条记录。")
    except (csv.Error, UnicodeDecodeError) as exc:
        raise ValidationError("无法完整解析 UTF-8 CSV，请检查引号和编码。") from exc


def inspect(raw, fmt):
    sources = Counter()
    aliases = 0
    indexed = 0
    invalid = 0
    for item in parse(raw, fmt):
        sources[item["agency"]] += 1
        aliases += len(item["aliases"])
        missing = sum(1 for x in item["aliases"] if not fold(x))
        invalid += missing
        indexed += 1 + len(item["aliases"]) - missing
        ensure(indexed <= 350000, "名称和别名总数过多，请按来源分批。")
    return dict(
        rows=sum(sources.values()),
        aliases=aliases,
        unsearchable=invalid,
        sources=dict(sources),
        checksum=hashlib.sha256(raw).hexdigest(),
    )


def stage(board, raw, data, fmt="csv", fetched=False):
    ensure(
        data["as_of"] <= timezone.localdate() <= data["review_by"], "请核对数据时点和复核截止日。"
    )
    if fmt == "csl":
        ensure(data["code"] == CSL_CODE, "请指定美国合并名单。")
    else:
        ensure(data["code"] != CSL_CODE, "请使用官方名单导入命令。")
    ensure(
        re.fullmatch(r"[A-Z0-9_.-]+", data["code"]),
        "名单代码只能使用字母、数字、点、下划线和横线。",
    )
    ensure(
        not ScreeningList.objects.filter(
            workspace=board.ws, code=data["code"], edition=data["edition"]
        ).exists(),
        "已存在同一版本。",
    )
    info = inspect(raw, fmt)
    obj = board.add(
        ScreeningList, "SL", format=fmt, fetched=fetched, author=board.req.member, **data, **info
    )
    board.add(ListArchive, release=obj, payload=gzip.compress(raw, compresslevel=4, mtime=0))
    return obj


def fold(name):
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(sorted(re.findall(r"[^\W_]+", text)))


def catalogue(raw, fmt):
    entries = []
    names = []
    which = []
    for index, record in enumerate(parse(raw, fmt)):
        entries.append(record)
        for pos, name in enumerate([record["name"], *record["aliases"]]):
            key = fold(name)
            if key:
                names.append(key)
                which.append((index, pos))
        ensure(len(names) <= 350000, "名称和别名总数过多，请按来源分批。")
    return entries, names, which


@lru_cache(maxsize=3)
def index(space, pk, checksum, fmt):
    blob = ListArchive.objects.get(workspace_id=space, release_id=pk)
    try:
        raw = gzip.decompress(bytes(blob.payload))
    except (OSError, EOFError) as exc:
        raise ValidationError("名单原件已损坏，请暂停并检查来源。") from exc
    ensure(hashlib.sha256(raw).hexdigest() == checksum, "名单原件校验不符，请暂停并核验。")
    return catalogue(raw, fmt)


def match(catalog, name, threshold):
    key = fold(name)
    ensure(key, "参与方名称不完整，无法比对。")
    entries, names, which = catalog
    best = {}
    for _, score, i in process.extract_iter(key, names, scorer=fuzz.ratio, score_cutoff=threshold):
        j, pos = which[i]
        if j not in best or score > best[j][0]:
            best[j] = (score, pos)
    rows = []
    for j, (score, pos) in best.items():
        x = entries[j]
        value = x["aliases"][pos - 1] if pos else x["name"]
        rows.append(
            dict(
                score=floor(score),
                method="alias" if pos else "name",
                candidate={k: v for k, v in x.items() if k != "aliases"} | {"matched": value},
            )
        )
    return sorted(
        rows, key=lambda r: (-r["score"], r["candidate"]["agency"], r["candidate"]["key"])
    )


def lookup(f, name, threshold):
    return match(index(f.workspace_id, f.pk, f.checksum, f.format), name, threshold)
