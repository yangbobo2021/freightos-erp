#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Isolated lifecycle check for the local launcher, including occupied ports."""

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    local = ROOT / ".local" / "sandboxes"
    local.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=local, prefix="check-") as name:
        folder = Path(name)

        def launch(action, fail=False):
            args = [sys.executable, "scripts/local.py", action, "--sandbox", folder.name]
            result = subprocess.run(
                args,
                cwd=ROOT,
                capture_output=True,
                text=True,
                env={**os.environ, "PORTFOLD_PORT": str(port)},
                timeout=600 if action in ("start", "restart") else 55,
            )
            if (result.returncode != 0) != fail:
                raise AssertionError(f"{action} {result.stdout} {result.stderr}")
            return result.stdout + result.stderr

        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            reserved.listen()
            port = reserved.getsockname()[1]
            assert "被占用" in launch("start", True)
        pid = folder / "portfold.pid"
        pid.write_text(str(os.getpid()))
        (folder / "server.json").write_text(
            json.dumps({"marker": "portfold-" + "c" * 24, "port": port})
        )
        assert "不匹配" in launch("stop", True)
        pid.unlink()
        try:
            launch("start")
            first = pid.read_text()
            launch("start")
            assert first == pid.read_text()
            launch("status")
            launch("restart")
            assert first != pid.read_text()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
            conn.request("GET", "/api/session/")
            state = json.loads(conn.getresponse().read())
            assert state["user"] is None and state["setup"] is True
            assert state["sandbox"] == folder.name and (folder / "portfold.sqlite3").is_file()
            assert (folder / "django.key").is_file() and (folder / "uploads").is_dir()
            conn.close()
        finally:
            launch("stop")
        assert "未运行" in launch("status", True)
        print("PASS local lifecycle and clean first-run setup")


if __name__ == "__main__":
    main()
