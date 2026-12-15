# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Start a fresh local TLS server on an isolated Linux CI runner and exercise actual freight workflows."""

import json
import os
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from argparse import Namespace
from decimal import Decimal
from pathlib import Path

import httpx

from .host import KEYS, ROOT, Instance, initialize, require, save

ORIGIN = "https://localhost:18443"
TARGET = "portfoldqa_recovered"
COMPANY = "澜桥物流验收"


def wait_certificate(server, certificate):
    for _ in range(25):
        try:
            raw = server.compose(
                "exec",
                "-T",
                "gateway",
                "cat",
                "/data/caddy/pki/authorities/local/root.crt",
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            certificate.write_bytes(raw.stdout)
            tls = ssl.create_default_context(cafile=str(certificate))
            with httpx.Client(base_url=ORIGIN, verify=tls, trust_env=False, timeout=5) as client:
                if client.get("/api/health/").json() == {"ok": True}:
                    return tls
        except (OSError, subprocess.CalledProcessError, httpx.HTTPError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("Local HTTPS did not become available")


def browser(folder, certificate, password):
    # Neither this certificate nor the profile is ever installed on the developer's host.
    home = folder / "temporary-browser"
    store = home / ".local/share/pki/nssdb"
    store.mkdir(parents=True)
    nss = ["certutil", "-d", "sql:" + str(store)]
    subprocess.run([*nss, "-N", "--empty-password"], check=True)
    subprocess.run([*nss, "-A", "-t", "C,,", "-n", "Portfold CI", "-i", certificate], check=True)
    (home / ".pki").symlink_to(home / ".local/share/pki", target_is_directory=True)
    env = dict(
        os.environ,
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        NODE_EXTRA_CA_CERTS=str(certificate),
        PORTFOLD_TEST_RUN_PASSWORD=password,
    )
    subprocess.run(
        ["node_modules/.bin/playwright", "test", "--config=https.config.ts"],
        check=True,
        cwd=ROOT / "web",
        env=env,
    )


def sign_in(client, password):
    profile = client.get("/api/session/")
    profile.raise_for_status()
    assert not profile.json()["setup"] and not profile.json()["user"]
    assert (
        "no-store" in profile.headers["Cache-Control"]
        and "Strict-Transport-Security" in profile.headers
    )
    assert all(c.secure for c in client.cookies.jar)
    headers = {"Origin": ORIGIN, "X-CSRFToken": profile.json()["csrf"]}
    blocked = client.post("/api/session/", json={"action": "setup"}, headers=headers)
    assert blocked.status_code == 403
    signed = client.post(
        "/api/session/",
        headers=headers,
        json={"action": "login", "username": "lin.test", "password": password},
    )
    signed.raise_for_status()
    assert any(
        c.name == "portfold_session" and c.secure and c.has_nonstandard_attr("HttpOnly")
        for c in client.cookies.jar
    )
    data = signed.json()
    assert any(w["training"] for w in data["workspaces"])
    office = next(w for w in data["workspaces"] if w["name"] == COMPANY)
    assert not office["training"] and office["role"] == "admin" and not office["extensions"]
    client.headers.update(
        {"X-Workspace": str(office["id"]), "X-CSRFToken": data["csrf"], "Origin": ORIGIN}
    )


def settlement(client):
    result = []
    for number, amount in (("AR-411", "1620.50"), ("AP-422", "1251.30")):
        data = client.get("/api/charges/", params={"q": number}).raise_for_status().json()
        line = next(row for row in data["results"] if row["invoice"] == number)
        assert line["state"] == "paid" and Decimal(line["paid"]) == Decimal(amount)
        assert Decimal(line["outstanding"]) == 0
        result.append(
            (
                line["number"],
                line["shipment_number"],
                line["version"],
                line["paid"],
                line["invoice"],
            )
        )
    assert result[0][1] == result[1][1]
    return result


def model_contract(server, *, installed=False):
    """Exercise provider changes only inside this disposable rehearsal instance."""
    root = server.folder
    dedicated = root / "keys" / "glm_standard"
    original = server.saved
    selected = dict(original, ai_provider="bigmodel", model="glm-5.3-flash")
    marker = "synthetic-rehearsal-only"

    def check(config, name, file, scope):
        save(root, config)
        candidate = Instance(root)
        data = candidate.compose(
            "--profile", "operations", "config", "--format", "json", capture_output=True
        ).stdout
        assert marker.encode() not in data
        compiled = json.loads(data)
        env = compiled["services"]["app"]["environment"]
        assert env["PORTFOLD_AI_PROVIDER"] == name
        assert env["PORTFOLD_GLM_TRAINING_ONLY"] == scope
        for k in ("OPENAI", "GLM"):
            path = env[f"PORTFOLD_{k}_API_KEY_FILE"]
            assert path == (
                "/run/secrets/optional_model" if (k == "GLM") == (name == "bigmodel") else ""
            )
        assert Path(compiled["secrets"]["optional_model"]["file"]) == root / "keys" / file
        for service in ("maintenance", "db", "gateway"):
            item = compiled["services"][service]
            assert "optional_model" not in {s["source"] for s in item.get("secrets", [])}
        if installed and name == "bigmodel":
            candidate.run(
                "app",
                "python",
                "-c",
                "from portfold import settings as s; "
                "assert s.PRODUCTION and not s.LOCAL_GLM; "
                "assert s.AI_PROVIDER == 'bigmodel' and s.GLM_MODEL == 'glm-5.3-flash'; "
                "assert s.GLM_API_KEY == 'synthetic-rehearsal-only' and not s.OPENAI_API_KEY; "
                f"assert s.AI_TRAINING_ONLY is {scope == '1'}",
            )

    def refused(config):
        save(root, config)
        try:
            Instance(root).apply("validate", [])
        except SystemExit:
            return
        raise AssertionError("Invalid model configuration accepted")

    require(not dedicated.exists(), "Use a fresh synthetic test instance.")
    try:
        check(original, "openai", "optional_model", "1")
        refused(selected)
        dedicated.symlink_to("optional_model")
        refused(selected)
        dedicated.unlink()
        dedicated.touch()
        refused(selected)
        dedicated.unlink()
        with dedicated.open("x") as source:
            source.write(marker)
        dedicated.chmod(0o444)
        refused(dict(original, model="glm-5.3-flash"))
        refused(dict(selected, glm_training_only="false"))
        refused(dict(selected, model="glm-5.3-flashx"))
        check(selected, "bigmodel", "glm_standard", "1")
        check(dict(selected, glm_training_only=False), "bigmodel", "glm_standard", "0")
        check(original, "openai", "optional_model", "1")
    finally:
        save(root, original)
        dedicated.unlink(missing_ok=True)


def inspect(server):
    server.apply("validate", [])
    config = server.compose(
        "--profile", "operations", "config", "--format", "json", capture_output=True
    ).stdout
    assert not any(
        (server.folder / "keys" / k).read_bytes() in config for k in KEYS if k != "optional_model"
    )
    apps = json.loads(config)["services"]
    assert not any(apps[s].get("ports") for s in ("app", "db", "maintenance"))
    assert all(p["host_ip"] == "127.0.0.1" for p in apps["gateway"]["ports"])
    assert not set(s["source"] for s in apps["app"]["secrets"]) & {"owner_password", "pg_admin"}
    server.apply("build", [])
    revision = subprocess.check_output(
        [
            "docker",
            "image",
            "inspect",
            "--format",
            '{{ index .Config.Labels "org.opencontainers.image.revision" }}',
            server.image,
        ],
        text=True,
    ).strip()
    assert revision == server.revision
    model_contract(server, installed=True)
    server.apply("db", [])
    server.apply("migrate", [])
    server.run(
        "app",
        "python",
        "-c",
        "import os,pathlib; assert os.geteuid()==10001 and not any(pathlib.Path(n).exists() for n in ['.git','ops/tests','web/tests','web/node_modules','/run/secrets/pg_admin','/run/secrets/owner_password','/archives','.local/django.key'])",
    )


def owner(server, *args, **kwargs):
    return server.compose(
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "maintenance",
        "python",
        "manage.py",
        *args,
        text=True,
        stdout=subprocess.PIPE,
        **kwargs,
    ).stdout.strip()


def transition(server, action):
    current = json.loads(owner(server, "departure", "status"))
    assert current["state"] == ("active" if action == "pause" else "paused")
    owner(
        server,
        "departure",
        action,
        "--confirm",
        current["confirm"],
        "--evidence",
        "Server rehearsal " + action,
    )


def exercise(server, folder):
    inspect(server)
    password = secrets.token_urlsafe(36)
    answer = f"{COMPANY}\nlin.test\n林远\n{password}\n"
    assert "Workspace ready" in owner(server, "bootstrap", "--training", input=answer)
    try:
        owner(server, "bootstrap", input=answer, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        assert "Already initialized" in error.stderr
    else:
        raise RuntimeError("Repeated bootstrap succeeded")
    server.apply("start", [])
    certificate = folder / "local-test.crt"
    tls = wait_certificate(server, certificate)
    redirect = httpx.get("http://localhost:18080/api/health/", trust_env=False)
    assert (
        redirect.status_code in (301, 308)
        and redirect.headers["Location"] == ORIGIN + "/api/health/"
    )
    with httpx.Client(base_url=ORIGIN, verify=tls, trust_env=False) as old:
        sign_in(old, password)
        assert old.get("/api/shipments/").raise_for_status().json()["count"] == 0
        browser(folder, certificate, password)
        expected = settlement(old)
        transition(server, "pause")
        assert old.get("/api/session/").status_code == 503
        server.apply("stop", [])
        archive = "/archives/paused.dump"
        owner(server, "snapshot", "backup", "--output", archive)
        assert "catalogue only" in owner(server, "snapshot", "verify", archive)
        assert "Content matched" in owner(server, "snapshot", "restore", archive, "--to", TARGET)
        recovered = Instance(server.folder, database=TARGET)
        recovered.apply("migrate", [])
        try:
            recovered.run("app", "python", "-m", "deployment.runtime", "check")
        except subprocess.CalledProcessError:
            pass
        else:
            raise RuntimeError("Paused service accepted")
        transition(recovered, "resume")
        recovered.apply("start", [])
        assert Instance(server.folder).database == TARGET
        wait_certificate(server, certificate)
        assert not old.get("/api/session/").raise_for_status().json()["user"]
        assert json.loads(owner(server, "departure", "status"))["state"] == "paused"
    with httpx.Client(base_url=ORIGIN, verify=tls, trust_env=False) as client:
        sign_in(client, password)
        assert settlement(client) == expected
        result = client.post(
            "/api/inbox/",
            json={"subject": "New work after cutover", "body": "Air shipment PVG to JFK"},
            headers={"Idempotency-Key": secrets.token_hex(16)},
        )
        assert result.status_code == 201
        print(
            "PASS deployed TLS, browser, paused service, restored balances, expired sessions, new order and original still offline."
        )


def main():
    require(
        sys.platform == "linux"
        and os.environ.get("CI") == "true"
        and os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
        "Use a fresh Linux runner with isolated browser binaries.",
    )
    require(__debug__, "Run with assertions enabled")
    os.umask(0o077)
    (ROOT / ".local").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".local", prefix="server-ci-") as lab:
        folder = Path(lab)
        instance = folder / "synthetic"
        initialize(instance, Namespace(host="localhost", http=None, https=None))
        server = Instance(instance)
        try:
            exercise(server, folder)
        except Exception:
            server.compose("ps", "-a")
            server.compose("logs", "--tail=50", "app", "gateway")
            raise
        finally:
            # Operate only on this call's randomly named temporary CI project.
            server.compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
