# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run one local reader at a time per worker and retain the page and line of each reading."""

import contextlib
import hashlib
import json
import math
import os
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path
from threading import BoundedSemaphore

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .checks import FIELDS, normalize
from .extraction import read_parts
from .files import MAX_BYTES, MAX_TEXT
from .parsing import MAX_CHOICES

SUPPORTED = ("application/pdf", "image/png", "image/jpeg")
LANGUAGES = ("eng", "chi_sim")
SET = Path("/usr/share/tesseract-ocr/5/tessdata")
WORKER = Path(__file__).parent / "adapters" / "scan_worker.py"
SLOTS = BoundedSemaphore(1)
TIMEOUT = 45
MIN_SCORE = {"vision": 50, "tesseract": 70}


def engine():
    if sys.platform == "darwin":
        binary = Path(settings.VISION_READER)
        if binary.is_file() and os.access(binary, os.X_OK):
            return "vision"
    if sys.platform.startswith("linux") and WORKER.is_file():
        if (
            all(os.access(path, os.X_OK) for path in ("/usr/bin/tesseract", "/usr/bin/pdftoppm"))
            and all((SET / (lang + ".traineddata")).is_file() for lang in LANGUAGES)
            and (SET / "configs" / "tsv").is_file()
        ):
            return "tesseract"
    return ""


def enabled():
    return bool(engine())


def invoke(kind, mime, raw):
    args = (
        [str(settings.VISION_READER)]
        if kind == "vision"
        else [sys.executable, "-I", "-B", str(WORKER)]
    )
    env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8" if kind == "vision" else "C.UTF-8"}
    if kind == "tesseract":
        env["TESSDATA_PREFIX"] = str(SET)
    with subprocess.Popen(
        [*args, mime],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=settings.LOCAL_DIR,
        env=env,
        start_new_session=True,
    ) as proc:
        try:
            data, _ = proc.communicate(raw, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
        if proc.returncode or len(data) > 6 * 1024 * 1024:
            raise ValueError
    return json.loads(data)


def decode(payload, kind):
    pages = payload["pages"]
    scanned = payload["scanned"]
    lines = payload["lines"]
    if (
        type(pages) is not int
        or type(scanned) is not int
        or not 1 <= scanned <= min(5, pages)
        or not isinstance(lines, list)
        or len(lines) > 1500
    ):
        raise ValueError
    positions = []
    content = []
    sizes = Counter()
    remaining = MAX_TEXT
    previous = 0
    truncated = pages > scanned
    for row in lines:
        page = row["page"]
        score = row["confidence"]
        if (
            type(page) is not int
            or not max(1, previous) <= page <= scanned
            or type(score) not in (int, float)
            or not math.isfinite(score)
            or not 0 <= score <= 1
            or not isinstance(row["text"], str)
        ):
            raise ValueError
        previous = page
        line = " ".join(row["text"].replace("\x00", "").splitlines()).strip()
        if not line:
            continue
        if len(line) > remaining:
            truncated = True
            break
        sizes[page] += 1
        limited = bool(row.get("clipped"))
        truncated = truncated or limited
        content.append(line)
        positions.append(
            dict(page=page, offset=sizes[page], score=round(100 * score), clipped=limited)
        )
        remaining -= len(line) + 1
    if not content:
        raise ValidationError("未识别到文字，请换用清晰的图片或人工录入。")
    text = "\n".join(content)
    return dict(
        pages=pages,
        scanned=scanned,
        engine=kind,
        positions=positions,
        text=text,
        truncated=truncated,
        blank=[n for n in range(1, scanned + 1) if not sizes[n]],
        uncertain=[
            n for n, p in enumerate(positions, 1) if p["clipped"] or p["score"] < MIN_SCORE[kind]
        ],
        digest=hashlib.sha256(text.encode()).hexdigest(),
    )


def suggest(reading, keys=FIELDS):
    """Do not merge unrelated tables across pages or treat conflicting readings as facts."""
    positions = reading["positions"]
    pages = [[] for _ in range(reading["scanned"])]
    for line, pos in zip(reading["text"].split("\n"), positions, strict=True):
        pages[pos["page"] - 1].append("" if pos["clipped"] else line)
    choices = {}
    seen = {}
    offset = 0
    uncertain = set(reading["uncertain"])
    for lines, part in zip(
        pages, read_parts(["\n".join(lines) for lines in pages], keys), strict=True
    ):
        for key, rows in part.items():
            found = choices.setdefault(key, [])
            unique = seen.setdefault(key, set())
            for row in rows:
                num = offset + row["line"]
                start = offset + row.get("table_first", row["line"])
                value = normalize(key, row["value"])
                if value in unique:
                    continue
                if len(found) >= MAX_CHOICES:
                    found[-1]["truncated"] = True
                    break
                unique.add(value)
                position = positions[num - 1]
                candidate = dict(row, **position)
                candidate["line"] = num
                if row.get("table_first"):
                    candidate["table_first"] = start
                candidate["uncertain"] = any(n in uncertain for n in range(start, num + 1))
                found.append(candidate)
        offset += len(lines)
    return dict(
        choices=choices, fields={k: v[0]["value"] for k, v in choices.items() if len(v) == 1}
    )


def summary(reading, *, positions=False):
    keys = ["engine", "pages", "scanned", "truncated", "blank", "uncertain", "digest"]
    if positions:
        keys.append("positions")
    return {key: reading[key] for key in keys if key in reading}


def recognize(source, keys=FIELDS):
    kind = engine()
    if not kind or source.mime not in SUPPORTED:
        raise ValidationError("本机识别不可用。支持 JPG、PNG 和 PDF。")
    if not SLOTS.acquire(timeout=1):
        raise ValidationError("本机正在读取其他扫描件，请稍后重试。")
    try:
        raw = bytes(source.data)
        if not 0 < len(raw) <= MAX_BYTES:
            raise ValueError
        reading = decode(invoke(kind, source.mime, raw), kind)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
    ) as error:
        raise ValidationError("本机识别失败，请检查文件后重试或手动核对。") from error
    finally:
        SLOTS.release()
    return {**reading, **suggest(reading, keys)} if keys else reading
