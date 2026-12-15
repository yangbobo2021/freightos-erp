# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Boot named local verification instances beside each other with real application records."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from portfold.sandbox import directory, environment
from portfold.verification import ProductRunner

SCENARIO = """
import os,sys
from pathlib import Path
import django
django.setup()
from django.apps import apps
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient
from ops.models import Attachment,Enquiry
home=Path(sys.argv[1])
new=sys.argv[2]=="new"
assert settings.SANDBOX==home.name
assert settings.LOCAL_DIR==home and settings.FILE_UPLOAD_TEMP_DIR==str(home/"uploads")
assert settings.STATIC_ROOT==home/"static"
assert not settings.OPENAI_API_KEY and not settings.GLM_API_KEY and not settings.DEBUG
assert settings.SECRET_KEY!="not-a-real-key"
assert settings.SESSION_COOKIE_NAME=="portfold_sandbox_"+home.name+"_session"
assert settings.CSRF_COOKIE_NAME=="portfold_sandbox_"+home.name+"_csrf"
assert settings.ALLOWED_HOSTS==["localhost","127.0.0.1"]
assert Path(settings.DATABASES["default"]["NAME"])==home/"portfold.sqlite3"
if new:
    settings.MIGRATION_MODULES={a.label:None for a in apps.get_app_configs()}
    call_command("migrate",run_syncdb=True,interactive=False,verbosity=0)
c=APIClient(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")
before=c.get("/api/session/").json()
assert before["sandbox"]==home.name and before["setup"]==new
payload=dict(username="operator", password="Trial-account-946")
if new:
    payload.update(action="setup",name="Zhang",company=home.name)
else:
    payload["action"]="login"
r=c.post("/api/session/",payload,format="json",HTTP_X_CSRFTOKEN=before["csrf"])
assert r.status_code==200, r.status_code
after=r.json()
assert after["sandbox"]==home.name and len(after["workspaces"])==1
space=after["workspaces"][0]
assert space["name"]==home.name and not space["provider"]
if new:
    result=c.post("/api/inbox/",{"subject":"Draft in "+home.name,"file":SimpleUploadedFile("packing.txt",home.name.encode())},
        format="multipart",HTTP_X_WORKSPACE=str(space["id"]),HTTP_X_CSRFTOKEN=after["csrf"])
    assert result.status_code==201,result.status_code
assert Enquiry.objects.get().subject=="Draft in "+home.name
assert bytes(Attachment.objects.get().data)==home.name.encode()
"""


class LocalTrials(SimpleTestCase):
    def test_named_instances_keep_origins_logins_and_attachments_separate_on_restart(self):
        parent = settings.BASE_DIR / ".local" / "sandboxes"
        parent.mkdir(mode=0o700, exist_ok=True)
        with (
            tempfile.TemporaryDirectory(prefix="air-", dir=parent) as left,
            tempfile.TemporaryDirectory(prefix="sea-", dir=parent) as right,
        ):
            a, b = Path(left), Path(right)
            other = a / "unused"
            host = dict(
                os.environ,
                PORTFOLD_OPENAI_API_KEY="fake-provider-key",
                PORTFOLD_GLM_API_KEY_FILE=str(other),
                PORTFOLD_AI_PROVIDER="bigmodel",
                PORTFOLD_CDS_ENVIRONMENT="unavailable",
                PORTFOLD_DATABASE_URL="sqlite:///" + str(other),
                GUNICORN_CMD_ARGS="invalid",
                PORTFOLD_SECRET_KEY="not-a-real-key",
            )
            for home, step in ((a, "new"), (b, "new"), (a, "resume")):
                env = environment(home.name, host)
                self.assertNotIn("PORTFOLD_DATABASE_URL", env)
                self.assertNotIn("PORTFOLD_CDS_ENVIRONMENT", env)
                self.assertNotIn("PORTFOLD_SECRET_KEY", env)
                self.assertFalse(env["PORTFOLD_OPENAI_API_KEY"])
                self.assertNotIn("PORTFOLD_GLM_API_KEY_FILE", env)
                self.assertNotIn("PORTFOLD_AI_PROVIDER", env)
                self.assertFalse(env["GUNICORN_CMD_ARGS"])
                # Settings independently enforce separation if the host adds variables back.
                env.update(
                    PORTFOLD_DATABASE_URL=host["PORTFOLD_DATABASE_URL"],
                    PORTFOLD_DEBUG="1",
                    PORTFOLD_HOSTS="other.test",
                    PORTFOLD_STATIC_ROOT=str(other),
                    PORTFOLD_OPENAI_API_KEY="fake-provider-key",
                    PORTFOLD_GLM_API_KEY_FILE=str(other),
                    PORTFOLD_AI_PROVIDER="bigmodel",
                    PORTFOLD_SECRET_KEY="not-a-real-key",
                )
                result = subprocess.run(
                    [sys.executable, "-c", SCENARIO, str(home), step],
                    cwd=settings.BASE_DIR,
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=150,
                )
                self.assertEqual(result.returncode, 0, result.stderr[-1200:])
            self.assertFalse(other.exists())
            self.assertFalse(os.path.samefile(a / "portfold.sqlite3", b / "portfold.sqlite3"))
            self.assertFalse(os.path.samefile(a / "django.key", b / "django.key"))

    def test_reject_redirected_storage_and_production_test_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            location = Path(folder)
            for name in ("", "../base", "trial/2", "a" * 33, "临时"):
                with self.assertRaises(ValueError):
                    directory(location, name)
            target = directory(location, "west")
            file = target / "portfold.sqlite3"
            file.write_bytes(b"preserved")
            peer = directory(location, "east")
            (peer / "portfold.sqlite3").symlink_to(file)
            with self.assertRaises(ValueError):
                directory(location, "east")
            self.assertEqual(file.read_bytes(), b"preserved")
        for mode in ("production", "test"):
            result = subprocess.run(
                [sys.executable, "manage.py", "check"],
                cwd=settings.BASE_DIR,
                capture_output=True,
                text=True,
                env=dict(environment("reject", os.environ), PORTFOLD_ENV=mode),
                timeout=30,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("loopback launcher", result.stderr)
        with override_settings(PRODUCTION=True), self.assertRaises(CommandError):
            ProductRunner()
        with override_settings(SANDBOX="training"), self.assertRaises(CommandError):
            ProductRunner()
