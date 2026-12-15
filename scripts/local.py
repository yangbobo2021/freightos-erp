#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Manage only this checkout's loopback instance. No global launch agents or login items."""

import argparse
import fcntl
import http.client
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".local"
PYTHON = ROOT / ".venv/bin/python"
SERVER = ROOT / ".venv/bin/gunicorn"
HOST = "127.0.0.1"


def healthy(port):
    def fetch(path):
        client = http.client.HTTPConnection(HOST, port, timeout=2)
        try:
            client.request("GET", path)
            response = client.getresponse()
            if response.status != 200:
                return b""
            return response.read()
        finally:
            client.close()

    try:
        if json.loads(fetch("/api/health/")) != {"ok": True}:
            return False
        page = fetch("/").decode()
        assets = re.findall(r'"(/assets/[^"]+\.(?:js|css))"', page)
        return "Portfold" in page and len(assets) >= 2 and all(fetch(path) for path in assets)
    except (ValueError, OSError, http.client.HTTPException):
        return False


class LocalServer:
    def __init__(self, directory, port, sandbox=""):
        self.sandbox = sandbox
        self.home = directory
        self.port = port
        self.pidfile = directory / "portfold.pid"
        self.metadata = directory / "server.json"
        self.log = directory / "portfold.log"

    def status(self):
        if not self.pidfile.exists():
            return None
        try:
            pid = int(self.pidfile.read_text().strip())
            if pid <= 1:
                raise ValueError
            state = json.loads(self.metadata.read_text())
            marker = state["marker"]
            port = int(state["port"])
            if not isinstance(marker, str) or not re.fullmatch("portfold-[a-f0-9]{24}", marker):
                raise ValueError
        except (ValueError, KeyError, TypeError, FileNotFoundError) as exc:
            raise SystemExit(f"进程信息不完整，请人工核对 {self.pidfile}。") from exc
        result = subprocess.run(
            ["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True
        )
        if not result.stdout.strip() and result.returncode == 1:
            return None
        if result.returncode or marker not in result.stdout or "gunicorn" not in result.stdout:
            raise SystemExit("进程身份不匹配，已停止操作。请先核对 PID 文件。")
        self.port = port
        return pid

    def stop(self):
        pid = self.status()
        if pid is None:
            print("港序未运行")
            return
        os.kill(pid, signal.SIGTERM)
        for _ in range(200):
            if self.status() is None:
                print("港序已停止")
                return
            time.sleep(0.2)
        raise SystemExit(f"应用仍在完成请求，请稍后再试。日志位于 {self.log}")

    def start(self):
        if self.status():
            if not healthy(self.port):
                raise SystemExit("已启动的实例暂未就绪，请查看日志后使用 restart。")
            return
        with socket.socket() as test:
            test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                test.bind((HOST, self.port))
            except OSError as err:
                raise SystemExit(
                    f"端口 {self.port} 被占用，请设置 PORTFOLD_PORT 选择其他端口。"
                ) from err
        if not SERVER.is_file() or not (ROOT / "web/dist/index.html").is_file():
            raise SystemExit("请先运行 ./scripts/setup.sh 安装依赖并构建页面。")
        env = {
            **os.environ,
            "PORTFOLD_ENV": "local",
            "PORTFOLD_DEBUG": "0",
            "PORTFOLD_HOSTS": "127.0.0.1,localhost",
            "PORTFOLD_TRUST_PROXY": "0",
            "GUNICORN_CMD_ARGS": "",
        }
        env["PORTFOLD_SANDBOX"] = ""
        if self.sandbox:
            from portfold.sandbox import environment

            env = environment(self.sandbox, os.environ)
            env["TMPDIR"] = str(self.home / "uploads")
        elif not any(
            env.get(key)
            for key in (
                "PORTFOLD_AI_PROVIDER",
                "PORTFOLD_OPENAI_API_KEY",
                "PORTFOLD_OPENAI_API_KEY_FILE",
                "PORTFOLD_GLM_API_KEY",
                "PORTFOLD_GLM_API_KEY_FILE",
            )
        ):
            sys.path.insert(0, str(ROOT))
            from portfold.local_glm import configured

            try:
                credential = configured()
            except (OSError, ValueError):
                print("测试密钥目录或文件权限异常，已停用本机智谱接入。", file=sys.stderr)
            else:
                if credential:
                    env.update(
                        PORTFOLD_AI_PROVIDER="bigmodel",
                        PORTFOLD_GLM_API_KEY_FILE=str(credential),
                        PORTFOLD_GLM_TRAINING_ONLY="1",
                    )
        subprocess.run(
            [PYTHON, "manage.py", "migrate", "--noinput", "-v", "0"], env=env, check=True
        )
        subprocess.run([PYTHON, "manage.py", "departure", "ready"], env=env, check=True)
        marker = "portfold-" + secrets.token_hex(12)
        self.metadata.write_text(json.dumps({"port": self.port, "marker": marker}))
        subprocess.run(
            [
                SERVER,
                "portfold.wsgi:application",
                "--name",
                marker,
                "--bind",
                f"{HOST}:{self.port}",
                "--no-control-socket",
                "--pid",
                self.pidfile,
                "--daemon",
                "--error-logfile",
                self.log,
                "--workers",
                "1",
                "--threads",
                "4",
                "--graceful-timeout",
                "30",
                "--timeout",
                "120",
                "--umask",
                "077",
            ],
            env=env,
            check=True,
        )
        for _ in range(75):
            if self.status() and healthy(self.port):
                return
            time.sleep(0.2)
        raise SystemExit(f"应用未通过健康检查，请查看 {self.log}")

    def run(self, action):
        if action in ("restart", "stop"):
            port = self.port
            self.stop()
            self.port = port
            if action == "stop":
                return
        if action == "status":
            if not self.status() or not healthy(self.port):
                raise SystemExit("港序未运行或健康检查未通过")
        else:
            self.start()
        url = f"http://{HOST}:{self.port}/"
        label = f"隔离试用 · {self.sandbox}" if self.sandbox else "港序"
        print(f"{label}已就绪  {url}")
        if action == "open":
            if sys.platform == "darwin":
                subprocess.run(["open", url], check=True)
            else:
                webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "status", "stop", "restart", "open"])
    parser.add_argument(
        "--sandbox", metavar="NAME", help="使用指定名称的独立本机试用实例，默认端口 8128"
    )
    args = parser.parse_args()
    if os.environ.get("PORTFOLD_ENV") == "production":
        raise SystemExit("生产实例请使用独立进程管理。")
    os.chdir(ROOT)
    os.umask(0o077)
    BASE.mkdir(exist_ok=True, mode=0o700)
    port = int(os.environ.get("PORTFOLD_PORT", "8128" if args.sandbox else "8126"))
    if not 1024 <= port <= 65535:
        raise SystemExit("可用端口范围为 1024 至 65535。")
    directory = BASE
    if args.sandbox is not None:
        sys.path.insert(0, str(ROOT))
        from portfold.sandbox import directory as sandbox_home

        try:
            directory = sandbox_home(BASE, args.sandbox)
        except (OSError, ValueError) as error:
            raise SystemExit(str(error)) from error
    with (directory / "launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        LocalServer(directory, port, args.sandbox or "").run(args.action)


if __name__ == "__main__":
    main()
