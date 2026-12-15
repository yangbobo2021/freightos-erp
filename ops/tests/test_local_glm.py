# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise the actual terminal utility with a temporary home and fake input."""

import os
import pty
import select
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class LocalCredential(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = {"HOME": tmp.name, "PATH": os.environ["PATH"], "LC_ALL": "C"}
        self.command = [sys.executable, "-I", str(settings.BASE_DIR / "scripts/configure_glm.py")]

    def test_hidden_private_input_and_no_noninteractive_replacement(self):
        fake = b"test-standard.nonlive"
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with subprocess.Popen(
            self.command,
            env=self.env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
        ) as proc:
            os.close(slave)
            try:
                output = b""
                while "不显示字符".encode() not in output:
                    self.assertTrue(select.select([master], [], [], 5)[0])
                    block = os.read(master, 1024)
                    self.assertTrue(block)
                    output += block
                os.write(master, fake + b"\n")
                while select.select([master], [], [], 3)[0]:
                    try:
                        block = os.read(master, 1024)
                    except OSError:
                        break
                    if not block:
                        break
                    output += block
                self.assertEqual(proc.wait(timeout=4), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertNotIn(fake, output)
        (path,) = self.home.rglob("glm-standard.key")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        for args, success in [(("--status",), True), ((), False), (("--remove",), False)]:
            result = subprocess.run(
                [*self.command, *args], env=self.env, input=b"REPLACE\n", capture_output=True
            )
            self.assertEqual(result.returncode == 0, success)
            self.assertNotIn(fake, result.stdout + result.stderr)
            self.assertEqual(path.read_bytes(), fake + b"\n")
        path.chmod(0o644)
        result = subprocess.run([*self.command, "--status"], env=self.env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(fake, result.stdout + result.stderr)
