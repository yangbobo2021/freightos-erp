# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run the optional local OCR reader in an isolated, time-limited process."""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .extraction import extract
from .files import MAX_TEXT

SUPPORTED = ("application/pdf", "image/png", "image/jpeg")


def enabled():
    executable = Path(settings.VISION_READER)
    return sys.platform == "darwin" and executable.is_file() and os.access(executable, os.X_OK)


def recognize(source):
    if not enabled() or source.mime not in SUPPORTED:
        raise ValidationError("本机识别不可用。支持 JPG、PNG 和 PDF。")
    try:
        result = subprocess.run(
            [str(settings.VISION_READER), source.mime],
            input=bytes(source.data),
            capture_output=True,
            timeout=45,
            env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
            cwd=settings.LOCAL_DIR,
            check=True,
        )
        payload = json.loads(result.stdout)
        pages = int(payload["pages"])
        scanned = int(payload["scanned"])
        lines = payload["lines"]
        text = "\n".join(line["text"] for line in lines).replace("\x00", "")
        if not text.strip():
            raise ValidationError("未识别到文字，请换用清晰的图片或人工录入。")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        raise ValidationError("本机识别失败，请检查文件后重试或手动核对。") from error

    return {
        "pages": pages,
        "scanned": scanned,
        "truncated": len(text) > MAX_TEXT or pages > scanned,
        "text": text[:MAX_TEXT],
        "fields": extract(text[:MAX_TEXT]),
    }
