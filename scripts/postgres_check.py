#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run the suite in a disposable, socket-only PostgreSQL cluster."""

import argparse
import os
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def disposable():
    os.chdir(ROOT)
    os.umask(0o077)
    base = ROOT / ".local"
    base.mkdir(mode=0o700, exist_ok=True)
    binary = subprocess.check_output(["pg_config", "--bindir"], text=True).strip()
    with tempfile.TemporaryDirectory(prefix="pg-", dir=base) as home:
        directory = Path(home)
        cluster = directory / "db"
        user = "portfoldcheck"
        # Inherit no connection parameters pointing at an existing database.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "PORTFOLD_"))}
        env.update(
            PGHOST=home,
            PGUSER=user,
            PGPORT="58291",
            PATH=binary + os.pathsep + env["PATH"],
            PORTFOLD_ENV="test",
            DJANGO_SETTINGS_MODULE="portfold.settings",
            PORTFOLD_DATABASE_URL="postgresql:///portfoldcheck",
        )

        def run(*args):
            subprocess.run(args, env=env, check=True, stdin=subprocess.DEVNULL)

        if len(os.fsencode(home)) > 84 or "'" in home or "\n" in home:
            raise SystemExit("Use a shorter checkout path without quotes for the temporary socket.")
        run(
            "initdb",
            "--username",
            user,
            "--auth-local=trust",
            "--auth-host=reject",
            "--no-locale",
            "--encoding=UTF8",
            "--no-sync",
            "-D",
            cluster,
        )
        with (cluster / "postgresql.conf").open("a") as config:
            config.write(f"\nlisten_addresses=''\nunix_socket_directories='{home}'\nport=58291\n")
        ctl = ("pg_ctl", "-D", cluster, "-w")

        def interrupted(*_):
            raise SystemExit(130)

        signal.signal(signal.SIGTERM, interrupted)
        try:
            run(*ctl, "-l", directory / "postgres.log", "start")
            run("createdb", "portfoldcheck")
            yield env
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            if (cluster / "postmaster.pid").exists():
                run(*ctl, "-m", "fast", "stop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=("all", "base", "operator"), default="all")
    args = parser.parse_args()
    with disposable() as env:

        def run(*args):
            subprocess.run(args, env=env, check=True, stdin=subprocess.DEVNULL)

        observed = {
            k: os.environ[k]
            for k in ("PORTFOLD_CHECK_RUN", "PORTFOLD_CHECK_REVISION")
            if k in os.environ
        }
        subprocess.run(
            [sys.executable, "manage.py", "test", "--product", args.product],
            env=env | observed,
            check=True,
            stdin=subprocess.DEVNULL,
        )
        if args.product != "operator":
            run(sys.executable, "scripts/recovery_check.py", "--postgres")
            run(sys.executable, "scripts/upgrade_check.py", "--postgres")


if __name__ == "__main__":
    main()
