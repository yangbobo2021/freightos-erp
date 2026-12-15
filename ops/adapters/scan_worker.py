# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Single-use Linux scan worker. Exchange one document through pipes only."""

import io
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict

from PIL import Image, ImageOps
from pypdf import PdfReader

MAX_INPUT = 8 * 1024 * 1024
MAX_LONG_EDGE = 2600
MAX_PIXELS = 40_000_000
MAX_PAGES = 5
MAX_LINES = 1500
MAX_LINE = 500
TESSERACT = "/usr/bin/tesseract"
RENDER = "/usr/bin/pdftoppm"
CJK_GAP = re.compile(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])")


def constrain():
    import resource

    for key, limit in (
        (resource.RLIMIT_AS, 896 * 1024 * 1024),
        (resource.RLIMIT_CPU, 40),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_FSIZE, 0),
    ):
        resource.setrlimit(key, (limit, limit))
    os.environ["OMP_THREAD_LIMIT"] = "1"


def run(command, data):
    return subprocess.run(
        command,
        input=data,
        check=True,
        timeout=24,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ).stdout


def image(data, mime):
    with Image.open(
        io.BytesIO(data), formats=["PNG" if mime == "image/png" else "JPEG"]
    ) as original:
        if (
            min(original.size) < 1
            or max(original.size) > 16000
            or original.width * original.height > MAX_PIXELS
            or getattr(original, "n_frames", 1) != 1
        ):
            raise ValueError
        original.thumbnail((MAX_LONG_EDGE, MAX_LONG_EDGE), Image.Resampling.LANCZOS)
        rotated = ImageOps.exif_transpose(original)
        if rotated.mode in ("RGBA", "LA", "PA") or "transparency" in rotated.info:
            alpha = rotated.convert("RGBA")
            output = Image.new("RGB", alpha.size, "white")
            output.paste(alpha, mask=alpha.getchannel("A"))
        else:
            output = rotated
        pixels = io.BytesIO()
        output.convert("L").save(pixels, format="PPM")
        return pixels.getvalue()


def render(data, page):
    pixels = run(
        [
            RENDER,
            "-gray",
            "-cropbox",
            "-singlefile",
            "-scale-to",
            str(MAX_LONG_EDGE),
            "-f",
            str(page),
            "-l",
            str(page),
            "-",
        ],
        data,
    )
    if not pixels.startswith(b"P5") or len(pixels) > MAX_LONG_EDGE**2 + 4096:
        raise ValueError
    return pixels


def parse_words(raw, page):
    """Rebuild physical lines. Use the weakest word to flag a line for human review."""
    lines = defaultdict(list)
    for line in raw.decode("utf-8").splitlines():
        fields = line.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        word = fields[11].replace("\x00", "").strip()
        if not word:
            continue
        score = float(fields[10])
        if not math.isfinite(score):
            raise ValueError
        group = tuple(fields[1:5])
        lines[group].append((word, max(0, min(100, score)) / 100))
    for words in lines.values():
        text = CJK_GAP.sub("", " ".join(w for w, _ in words))
        score = min(c for _, c in words)
        yield dict(
            text=text[:MAX_LINE],
            page=page,
            confidence=round(score, 4),
            clipped=len(text) > MAX_LINE,
        )


def read(data, mime):
    if (
        not data
        or len(data) > MAX_INPUT
        or mime not in ("image/png", "image/jpeg", "application/pdf")
    ):
        raise ValueError
    pdf = mime == "application/pdf"
    pages = 1
    if pdf:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError
        pages = len(reader.pages)
        if not pages:
            raise ValueError
    scanned = min(pages, MAX_PAGES)
    lines = []
    for page in range(1, scanned + 1):
        pixels = render(data, page) if pdf else image(data, mime)
        raw = run(
            [
                TESSERACT,
                "stdin",
                "stdout",
                "-l",
                "eng+chi_sim",
                "--psm",
                "6",
                "--dpi",
                "240",
                "tsv",
            ],
            pixels,
        )
        lines.extend(parse_words(raw, page))
        if len(lines) > MAX_LINES:
            raise ValueError
    return dict(pages=pages, scanned=scanned, lines=lines)


if __name__ == "__main__":
    try:
        constrain()
        payload = read(sys.stdin.buffer.read(MAX_INPUT + 1), sys.argv[1])
        sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode())
    except Exception:
        sys.exit(1)
