# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Pick a dedicated loopback data directory before importing the application."""

import re
from pathlib import Path


def directory(base: Path, name: str):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        raise ValueError(
            "Use 1–32 lowercase letters, numbers, underscores or hyphens, starting with a letter."
        )
    root = base / "sandboxes"
    home = root / name
    for folder in (base, root, home, home / "uploads"):
        if folder.is_symlink():
            raise ValueError("Choose a private sandbox directory without redirects.")
        folder.mkdir(exist_ok=True, mode=0o700)
        if folder != base and folder.stat().st_mode & 0o077:
            raise ValueError("The sandbox directory must be private.")
    for entry in home.iterdir():
        if entry.is_symlink() or (entry.is_file() and entry.stat().st_nlink > 1):
            raise ValueError("Use files belonging only to this sandbox.")
    return home


def environment(name, source):
    """Pass only runtime settings needed by Python and the system launcher."""
    runtime = {
        k: source[k]
        for k in ("PATH", "HOME", "TMPDIR", "TZ", "LANG", "LC_CTYPE", "LC_ALL")
        if k in source
    }
    runtime.update(
        PORTFOLD_ENV="local",
        PORTFOLD_SANDBOX=name,
        DJANGO_SETTINGS_MODULE="portfold.settings",
        PORTFOLD_OPENAI_API_KEY="",
        PORTFOLD_HOSTS="127.0.0.1,localhost",
        GUNICORN_CMD_ARGS="",
    )
    return runtime
