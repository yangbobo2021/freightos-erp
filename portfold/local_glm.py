# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Per-checkout private credentials for the loopback training service."""

import hashlib
import os
import stat
import sys
import tempfile
from pathlib import Path


def location():
    base = Path.home() / ("Library/Application Support" if sys.platform == "darwin" else ".config")
    checkout = hashlib.sha256(os.fsencode(Path(__file__).resolve().parents[1])).hexdigest()[:16]
    return base / "Portfold" / checkout / "glm-standard.key"


def check(path, directory=False):
    info = path.lstat()
    owned = info.st_uid == os.getuid() and not (info.st_mode & 0o077)
    kind = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    )
    if not owned or not kind:
        raise ValueError("需要当前用户独占的配置目录和密钥文件。")


def configured():
    path = location()
    if path.exists() or path.is_symlink():
        check(path.parent, directory=True)
        check(path)
        return path
    return None


def available():
    """Check the private file without opening it during a session refresh."""
    try:
        path = configured()
        return bool(path and 1 < path.stat().st_size <= 513)
    except (OSError, ValueError):
        return False


def read():
    """Resolve the current key only after the caller has checked authorization."""
    try:
        if path := configured():
            with path.open("rb") as source:
                data = source.read(514)
            if len(data) <= 513:
                return validate(data.decode("ascii").rstrip("\r\n"))
    except (OSError, ValueError):
        pass
    return ""


def validate(value):
    if (
        not value.isascii()
        or not value.isprintable()
        or " " in value
        or not 12 <= len(value) <= 512
    ):
        raise ValueError("输入应为单行密钥，请勿包含空格、变量名或引号。")
    if any(c in value for c in ("'", '"', "=", ":", "/")):
        raise ValueError("请只粘贴密钥本身。")
    return value


def store(value):
    validate(value)
    path = location()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    check(path.parent, directory=True)
    configured()
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as candidate:
        try:
            candidate.write(value + "\n")
            candidate.flush()
            os.fsync(candidate.fileno())
            os.replace(candidate.name, path)
        finally:
            Path(candidate.name).unlink(missing_ok=True)
