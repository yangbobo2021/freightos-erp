#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Operate one Portfold instance from committed sources and a private host directory."""

import argparse
import fcntl
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_FILES = ("initialize.sql", "compose.yaml", "Caddyfile")
SOURCES = (
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "manage.py",
    "ops",
    ":(exclude)ops/tests",
    "portfold",
    "scripts/read_handback.py",
    "deployment/uv.txt",
    "deployment/runtime.py",
    "web/package.json",
    "web/package-lock.json",
    "web/vite.config.ts",
    "web/tsconfig.json",
    "web/index.html",
    "web/kit-worker.js",
    "web/src",
)
KEYS = ("django", "owner_password", "app_password", "pg_admin", "optional_model")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def head():
    return git("rev-parse", "HEAD").decode().strip()


def require(condition, explanation):
    if not condition:
        raise SystemExit(explanation)


def validate(config):
    host = config["host"]
    labels = host.split(".")
    require(
        host == "localhost"
        or 1 < len(labels)
        and len(host) <= 253
        and labels[-1].isalpha()
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels),
        "Provide localhost or the full lowercase DNS name reserved for the service.",
    )
    http, https = config["http"], config["https"]
    if host == "localhost":
        require(
            1024 <= http <= 65535 and 1024 <= https <= 65535 and http != https,
            "Use two different high ports for the local rehearsal.",
        )
    else:
        require((http, https) == (80, 443), "Use the standard ports for public HTTPS.")
    require(re.fullmatch(r"pf[a-f0-9]{20}", config["project"]), "Unexpected project identifier.")
    require(
        re.fullmatch(r"[a-z][a-z0-9_]{0,62}", config["database"])
        and not config["database"].startswith("pg_"),
        "Expected a lowercase database name.",
    )
    require(re.fullmatch(r"[a-f0-9]{40}", config["revision"]), "Use an exact release commit.")
    require(re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", config["model"]), "Unexpected model name.")
    provider = config.get("ai_provider", "openai")
    require(provider in ("openai", "bigmodel"), "Choose openai or bigmodel.")
    require(
        type(config.get("glm_training_only", True)) is bool, "Use a boolean for glm_training_only."
    )
    if provider == "bigmodel":
        require(config["model"] == "glm-5.3-flash", "Use glm-5.3-flash for the Zhipu standard API.")
    else:
        require(not config["model"].lower().startswith("glm-"), "Select bigmodel for a GLM model.")


def require_model_file(folder):
    path = folder / "keys" / "glm_standard"
    require(path.is_file(), "Provide a separate keys/glm_standard file.")
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0,
        "Use a dedicated, non-empty keys/glm_standard file.",
    )


def model_environment(config, release_root):
    """Mount a distinct, fixed host file. Never reuse the previous provider's credential."""
    provider = config.get("ai_provider", "openai")
    glm = provider == "bigmodel"
    if glm:
        require(
            "PF_AI_PROVIDER" in (release_root / "compose.yaml").read_text(),
            "This release does not support Zhipu. Restore the previous model configuration first.",
        )
    mount = "/run/secrets/optional_model"
    return dict(
        PF_AI_PROVIDER=provider,
        PF_MODEL_SECRET="glm_standard" if glm else "optional_model",
        PF_GLM_TRAINING_ONLY="1" if config.get("glm_training_only", True) else "0",
        PF_OPENAI_FILE="" if glm else mount,
        PF_GLM_FILE=mount if glm else "",
    )


def private(folder):
    info = folder.lstat()
    require(
        stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077,
        "Use the original private host directory.",
    )


def save(folder, config):
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as f:
        json.dump(config, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, folder / "instance.json")


def initialize(folder, options):
    host = options.host
    config = dict(
        project="pf" + secrets.token_hex(10),
        host=host,
        revision=head(),
        database="portfold",
        model="gpt-6.3-astra",
        http=options.http or (18080 if host == "localhost" else 80),
        https=options.https or (18443 if host == "localhost" else 443),
        uid=os.getuid() or 10001,
        gid=os.getgid() or 10001,
    )
    validate(config)
    require(not folder.exists(), "Choose a new, empty instance path. Nothing has been changed.")
    require(
        not folder.is_relative_to(ROOT) or folder.is_relative_to(ROOT / ".local"),
        "Keep deployment state outside the source tree or in its ignored .local directory.",
    )
    folder.mkdir(mode=0o700)
    (folder / "releases").mkdir()
    (folder / "archives").mkdir()
    if not os.getuid():
        os.chown(folder / "archives", config["uid"], config["gid"])
    keys = folder / "keys"
    keys.mkdir()
    for key in KEYS:
        path = keys / key
        with path.open("x") as file:
            if key != "optional_model":
                file.write(secrets.token_urlsafe(64))
        # File-backed Compose secrets retain file modes. Only a container receiving
        # this individual bind mount can read it across UIDs. The host parent is 0700.
        path.chmod(0o444)
    save(folder, config)
    print("Created", config["project"], "for", host, "with independent credentials.")


def release(folder, revision):
    target = folder / "releases" / revision
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            for name in RELEASE_FILES:
                output = Path(tmp) / name
                output.write_bytes(git("show", f"{revision}:deployment/{name}"))
                output.chmod(0o444)
            os.rename(tmp, target)
    return target


class Instance:
    def __init__(self, folder, *, revision=None, database=None):
        self.folder = folder
        private(folder)
        private(folder / "keys")
        for key in KEYS:
            info = (folder / "keys" / key).lstat()
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and (key == "optional_model" or info.st_size >= 50),
                f"Check the {key} file.",
            )
        self.saved = json.loads((folder / "instance.json").read_text())
        self.config = self.saved.copy()
        config = self.config
        if revision:
            config["revision"] = head() if revision == "current" else revision
        if database:
            config["database"] = database
        validate(config)
        self.project = config["project"]
        self.revision = config["revision"]
        self.database = config["database"]
        self.image = f"portfold-{self.project}:{self.revision}"
        self.root = release(folder, self.revision)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PF_", "PORTFOLD_", "COMPOSE_"))
        }
        env.update({f"PF_{k.upper()}": str(v) for k, v in config.items()})
        env.update(model_environment(config, self.root))
        env.update(
            PF_STATE=str(folder),
            PF_IMAGE=self.image,
            PF_BIND="127.0.0.1" if config["host"] == "localhost" else "0.0.0.0",
        )
        self.env = env

    def compose(self, *args, **kw):
        # A revoked credential must never make it impossible to stop an existing service.
        if self.env["PF_AI_PROVIDER"] == "bigmodel" and args[:1] not in (("stop",), ("ps",)):
            require_model_file(self.folder)
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                self.project,
                "--env-file",
                os.devnull,
                "-f",
                str(self.root / "compose.yaml"),
                *args,
            ],
            cwd=self.folder,
            env=self.env,
            check=True,
            **kw,
        )

    def run(self, service, *args):
        flags = ["-T"] if not sys.stdin.isatty() else []
        self.compose("run", "--rm", "--no-deps", *flags, service, *args)

    def admin(self, *args):
        self.run("maintenance", "python", "manage.py", *args)

    def build(self):
        # Only committed sources from the requested revision can enter the tar stream.
        with tempfile.TemporaryFile() as source:
            subprocess.run(
                ["git", "archive", "--format=tar", self.revision, "--", *SOURCES],
                check=True,
                cwd=ROOT,
                stdout=source,
            )
            source.seek(0)
            subprocess.run(
                [
                    "docker",
                    "build",
                    "-t",
                    self.image,
                    "--build-arg",
                    f"REVISION={self.revision}",
                    "-",
                ],
                env=self.env,
                cwd=self.folder,
                stdin=source,
                check=True,
            )
        print("Built", self.image)

    def apply(self, action, command):
        if action == "build":
            self.build()
        elif action == "validate":
            self.compose("--profile", "operations", "config", "--quiet")
            print("Valid composition", self.project, self.revision, self.database)
        elif action == "db":
            self.compose("up", "--wait", "--wait-timeout", "160", "--no-recreate", "db")
        elif action == "migrate":
            self.admin("migrate", "--noinput")
            self.run("maintenance", "python", "-m", "deployment.runtime", "grant")
            self.admin("check", "--deploy", "--fail-level", "ERROR")
        elif action == "manage":
            require(command, "Provide a Django maintenance command.")
            self.admin(*command)
        elif action == "start":
            self.run("app", "python", "-m", "deployment.runtime", "check")
            self.compose(
                "up",
                "--no-deps",
                "--no-build",
                "--wait",
                "--wait-timeout",
                "180",
                "--force-recreate",
                "app",
            )
            self.compose(
                "up",
                "--no-deps",
                "--no-build",
                "--wait",
                "--wait-timeout",
                "90",
                "--force-recreate",
                "gateway",
            )
            if self.config != self.saved:
                save(self.folder, self.config)
            print(
                "Serving", self.config["host"], self.config["https"], self.database, self.revision
            )
        elif action == "stop":
            self.compose("stop", "gateway", "app")
        elif action == "shutdown":
            self.compose("stop", "gateway", "app", "db")
        elif action == "status":
            print(self.project, self.config["host"], self.revision, self.database, flush=True)
            self.compose("ps", "-a")


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    subs = cli.add_subparsers(dest="action", required=True)
    init = subs.add_parser("init")
    init.add_argument("--host", default="localhost")
    init.add_argument("--http", type=int)
    init.add_argument("--https", type=int)
    for name in (
        "validate",
        "build",
        "db",
        "migrate",
        "manage",
        "start",
        "status",
        "stop",
        "shutdown",
    ):
        sub = subs.add_parser(name)
        if name in ("validate", "migrate", "manage", "start", "build"):
            sub.add_argument("--revision", default="current" if name == "build" else None)
        if name in ("validate", "migrate", "manage", "start"):
            sub.add_argument("--database")
        if name == "manage":
            sub.add_argument("command", nargs=argparse.REMAINDER)
    opts = cli.parse_args()
    folder = opts.directory.resolve()
    if opts.action == "init":
        return initialize(folder, opts)
    private(folder)
    with (folder / "control.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        instance = Instance(
            folder,
            revision=getattr(opts, "revision", None),
            database=getattr(opts, "database", None),
        )
        instance.apply(opts.action, getattr(opts, "command", []))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
